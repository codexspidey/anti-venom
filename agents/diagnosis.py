import os
import logging
from typing import List, Dict, Any, Optional
from .memory import IncidentMemory

logger = logging.getLogger(__name__)

# Try to import groq, but fail gracefully if not installed
try:
    import groq
    GROQ_AVAILABLE = True
except ImportError:
    GROQ_AVAILABLE = False

class DiagnosisAgent:
    """Diagnoses root causes based on anomalies and memory, using rules and LLM."""

    def __init__(self, memory: IncidentMemory, llm_client: Optional[Any] = None):
        self.memory = memory
        
        self.llm_client = llm_client
        if not self.llm_client and GROQ_AVAILABLE and os.getenv("GROQ_API_KEY"):
            try:
                self.llm_client = groq.Groq(api_key=os.getenv("GROQ_API_KEY"))
            except Exception as e:
                logger.error(f"Failed to initialize Groq client: {e}")

    def diagnose(self, anomalies: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Diagnoses a list of anomalies and returns recommended actions."""
        if not anomalies:
            return {}

        # 1. Extract symptoms, tags, and affected services
        symptoms = [a['message'] for a in anomalies]
        tags = list(set(tag for a in anomalies for tag in a.get('tags', [])))
        # BUG FIX: Extract service names from anomaly 'service' field, NOT from tags.
        # Tags like 'redis_down' or 'dependency_failure' are not valid service names.
        affected_services = list(set(
            a.get('service', 'unknown') for a in anomalies
            if a.get('service') and a.get('service') != 'unknown'
        ))
        
        # 2. Query memory for similar incidents
        similar_incidents = self.memory.retrieve_similar(symptoms, tags, limit=3)
        
        # 3. Rule-based diagnosis
        # BUG FIX: Check redis_down/dependency_failure BEFORE container_crash.
        # When Redis is stopped, both tags appear. Redis needs restart_redis,
        # not restart_container, so dependency failure must take priority.
        root_cause = 'unknown'
        actions: List[str] = []
        confidence = 0.5
        reasoning = "Rule-based analysis applied."
        
        if 'redis_down' in tags or 'dependency_failure' in tags:
            root_cause = 'dependency_failure_redis'
            actions = ['restart_redis', 'wait_and_verify']
            # Also restart services that depend on Redis (api, worker — not redis itself)
            for svc in affected_services:
                if svc != 'redis':
                    actions.append(f'restart_container:{svc}')
            confidence = 0.9
        elif 'config_error' in tags:
            root_cause = 'config_corruption'
            # BUG FIX: Use recreate_container, not restart_container.
            # docker compose restart does NOT re-read env_file;
            # recreate (up -d --force-recreate) does.
            actions = ['restore_config']
            for svc in affected_services:
                actions.append(f'recreate_container:{svc}')
            confidence = 0.7
        elif 'container_crash' in tags:
            root_cause = 'container_crash'
            # Use actual service names from anomalies, not tags
            for svc in affected_services:
                actions.append(f'restart_container:{svc}')
            if not actions:
                actions = ['restart_container:api']  # safe fallback
            confidence = 0.8

        # Augment with memory
        if similar_incidents:
            best_match = similar_incidents[0]
            logger.info(f"Found similar resolved incident {best_match['id']}. Adapting actions.")
            confidence = min(1.0, confidence + 0.15)
            reasoning += " Boosted confidence based on similar past incidents."
            
            # Prepend successful past actions if not already present
            for act in best_match.get('actions_taken', []):
                if act not in actions:
                    actions.insert(0, act)

        # Deduplicate actions while preserving order
        seen: set = set()
        unique_actions: List[str] = []
        for act in actions:
            if act not in seen:
                seen.add(act)
                unique_actions.append(act)
        actions = unique_actions

        # 4. LLM-enhanced diagnosis
        if self.llm_client:
            try:
                prompt = self._build_llm_prompt(anomalies, similar_incidents, "Logs omitted for basic diagnosis")
                
                response = self.llm_client.chat.completions.create(
                    model="llama3-8b-8192",
                    messages=[
                        {"role": "system", "content": "You are a DevOps AI assistant diagnosing issues. Return concise advice."},
                        {"role": "user", "content": prompt}
                    ],
                    max_tokens=150
                )
                llm_advice = response.choices[0].message.content
                reasoning += f"\nLLM Insight: {llm_advice}"
            except Exception as e:
                logger.error(f"LLM diagnosis failed, falling back to rule-based: {e}")

        diagnosis = {
            "incident_id": None,  # Will be set by Verifier
            "symptoms": symptoms,
            "tags": tags,
            "root_cause": root_cause,
            "confidence": confidence,
            "recommended_actions": actions,
            "similar_incidents": [inc['id'] for inc in similar_incidents],
            "reasoning": reasoning
        }
        
        logger.info(f"Diagnosis completed: {root_cause} with {confidence*100}% confidence")
        return diagnosis

    def _build_llm_prompt(self, anomalies: List[Dict[str, Any]], similar_incidents: List[Dict[str, Any]], logs: str) -> str:
        """Constructs the prompt for the LLM."""
        prompt = "Analyze the following system anomalies:\n"
        for a in anomalies:
            prompt += f"- [{a.get('severity')}] {a.get('service')}: {a.get('message')}\n"
            
        prompt += f"\nRecent logs:\n{logs}\n"
        
        if similar_incidents:
            prompt += "\nSimilar past incidents that were resolved:\n"
            for inc in similar_incidents:
                prompt += f"- Cause: {inc.get('root_cause')}, Actions: {inc.get('actions_taken')}\n"
                
        prompt += "\nConfirm or refine the root cause and provide recommended actions in a brief summary."
        return prompt

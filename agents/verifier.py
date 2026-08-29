import time
import logging
from typing import Dict, Any
from .monitor import MonitorAgent
from .memory import IncidentMemory

logger = logging.getLogger(__name__)

class VerifierAgent:
    """Verifies if remediation actions resolved the incident."""

    def __init__(self, monitor: MonitorAgent, memory: IncidentMemory, cooldown: int = 15):
        self.monitor = monitor
        self.memory = memory
        self.cooldown = cooldown

    def verify(self, diagnosis: Dict[str, Any], remediation_result: Dict[str, Any]) -> Dict[str, Any]:
        """Waits and checks if the system returned to a healthy state."""
        logger.info(f"Waiting {self.cooldown} seconds before verification...")
        time.sleep(self.cooldown)
        
        logger.info("Running verification health checks...")
        all_new_anomalies = self.monitor.check_health()
        
        # Filter new anomalies to only those that match the original diagnosis tags
        # (This thread-isolation ensures independent concurrent incidents don't fail each other)
        original_tags = set(diagnosis.get('tags', []))
        new_anomalies = []
        for a in all_new_anomalies:
            if set(a.get('tags', [])).intersection(original_tags):
                new_anomalies.append(a)
        
        verified = False
        outcome = 'failed'
        remaining_issues = [a['message'] for a in new_anomalies]
        
        # Check if the specific initial anomalies are gone
        if len(new_anomalies) == 0:
            verified = True
            outcome = 'resolved'
            logger.info("Verification SUCCESS: Target systems healthy.")
        else:
            logger.warning(f"Verification FAILED: Target systems still anomalous. {remaining_issues}")
            
        # Build incident record and save to memory
        resolution_time = remediation_result.get('duration_seconds', 0.0) + self.cooldown
        record = self._build_incident_record(diagnosis, remediation_result, outcome, resolution_time)
        
        incident_id = self.memory.store_incident(record)
        diagnosis['incident_id'] = incident_id
        
        return {
            "verified": verified,
            "remaining_issues": remaining_issues,
            "incident_record": record
        }

    def _build_incident_record(
        self, 
        diagnosis: Dict[str, Any], 
        remediation_result: Dict[str, Any], 
        outcome: str, 
        resolution_time: float
    ) -> Dict[str, Any]:
        """Constructs the comprehensive record to be saved in IncidentMemory."""
        return {
            "symptoms": diagnosis.get('symptoms', []),
            "tags": diagnosis.get('tags', []),
            "root_cause": diagnosis.get('root_cause', 'unknown'),
            "actions_taken": remediation_result.get('actions_executed', []),
            "outcome": outcome,
            "resolution_time_seconds": resolution_time,
            "notes": f"Remediation success: {remediation_result.get('success')}. Verification: {outcome}."
        }

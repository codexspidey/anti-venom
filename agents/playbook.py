import os
import logging
from dataclasses import dataclass, field
from typing import List, Optional

logger = logging.getLogger(__name__)

@dataclass
class Playbook:
    name: str
    trigger_tags: List[str]
    trigger_root_cause: str
    actions: List[str]
    timeout: int = 60
    max_retries: int = 2
    escalate_after: int = 3

class PlaybookEngine:
    def __init__(self, playbooks_dir: str = 'playbooks'):
        self.playbooks_dir = playbooks_dir
        self.playbooks: List[Playbook] = []
        self._load_all()

    def _load_all(self) -> None:
        try:
            import yaml
        except ImportError:
            logger.warning("PyYAML not installed. Cannot load playbooks.")
            return

        if not os.path.exists(self.playbooks_dir):
            logger.warning(f"Playbooks directory not found: {self.playbooks_dir}")
            return

        if not os.path.isdir(self.playbooks_dir):
            logger.warning(f"Playbooks path is not a directory: {self.playbooks_dir}")
            return

        for filename in os.listdir(self.playbooks_dir):
            if filename.endswith(('.yml', '.yaml')):
                filepath = os.path.join(self.playbooks_dir, filename)
                pb = self._parse_playbook(filepath)
                if pb:
                    self.playbooks.append(pb)

    def _parse_playbook(self, path: str) -> Optional[Playbook]:
        try:
            import yaml
        except ImportError:
            return None

        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f)
            
            if not isinstance(data, dict):
                return None
            
            name = data.get('name', 'Unnamed Playbook')
            trigger = data.get('trigger', {})
            trigger_tags = trigger.get('tags', [])
            trigger_root_cause = trigger.get('root_cause', '')
            actions = data.get('actions', [])
            timeout = data.get('timeout', 60)
            max_retries = data.get('max_retries', 2)
            escalate_after = data.get('escalate_after', 3)

            return Playbook(
                name=name,
                trigger_tags=trigger_tags,
                trigger_root_cause=trigger_root_cause,
                actions=actions,
                timeout=timeout,
                max_retries=max_retries,
                escalate_after=escalate_after
            )
        except Exception as e:
            logger.error(f"Error parsing playbook {path}: {e}")
            return None

    def match(self, tags: List[str], root_cause: str) -> Optional[Playbook]:
        best_match = None
        best_score = -1
        
        for pb in self.playbooks:
            score = -1
            if pb.trigger_root_cause and pb.trigger_root_cause == root_cause:
                score = 1000  # High score for root_cause match
            else:
                overlap = len(set(pb.trigger_tags).intersection(set(tags)))
                if overlap > 0:
                    score = overlap

            if score > best_score:
                best_score = score
                best_match = pb

        return best_match

    def resolve_actions(self, playbook: Playbook, affected_services: List[str]) -> List[str]:
        resolved = []
        for action in playbook.actions:
            if '${affected_service}' in action:
                for service in affected_services:
                    resolved.append(action.replace('${affected_service}', service))
            else:
                resolved.append(action)
        return resolved

    def all_playbooks(self) -> List[Playbook]:
        return self.playbooks

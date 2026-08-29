import logging
import time
import argparse
import sys
import threading
from typing import Dict, Any, List
from concurrent.futures import ThreadPoolExecutor, as_completed

from .memory import IncidentMemory
from .monitor import MonitorAgent
from .diagnosis import DiagnosisAgent
from .remediation import RemediationAgent
from .verifier import VerifierAgent

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(name)s] %(levelname)s: %(message)s')
logger = logging.getLogger(__name__)

class SwarmOrchestrator:
    """Main control loop tying all swarm agents together."""

    def __init__(self, config: Dict[str, Any] = None):
        if config is None:
            config = {}
            
        self.poll_interval = config.get('poll_interval', 10)
        self.max_retries = config.get('max_retries', 2)
        
        # Initialize Agents
        self.memory = IncidentMemory(db_path=config.get('db_path', 'data/incidents.db'))
        self.monitor = MonitorAgent(
            prometheus_url=config.get('prometheus_url', 'http://localhost:9090'),
            compose_project=config.get('compose_project', 'anti-venom')
        )
        self.diagnosis = DiagnosisAgent(memory=self.memory)
        self.remediation = RemediationAgent(
            compose_project=config.get('compose_project', 'anti-venom'),
            compose_file=config.get('compose_file', 'docker-compose.yml')
        )
        self.verifier = VerifierAgent(
            monitor=self.monitor, 
            memory=self.memory, 
            cooldown=config.get('cooldown', 15)
        )
        self._service_locks: Dict[str, threading.Lock] = {}
        self._global_lock = threading.Lock()

    def _get_lock_for_group(self, group_name: str) -> threading.Lock:
        with self._global_lock:
            if group_name not in self._service_locks:
                self._service_locks[group_name] = threading.Lock()
            return self._service_locks[group_name]

    def _group_anomalies(self, anomalies: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
        """Groups anomalies by service, combining dependency failures into a global group."""
        groups = {}
        global_anomalies = []
        independent_anomalies = []
        
        for a in anomalies:
            tags = a.get('tags', [])
            if 'redis_down' in tags or 'dependency_failure' in tags or 'config_error' in tags:
                global_anomalies.append(a)
            else:
                independent_anomalies.append(a)
                
        if global_anomalies:
            groups['__global_dependency__'] = global_anomalies
            
        for a in independent_anomalies:
            svc = a.get('service', 'unknown')
            if svc not in groups:
                groups[svc] = []
            groups[svc].append(a)
            
        return groups

    def _run_incident_cycle(self, group_name: str, anomalies: List[Dict[str, Any]]) -> bool:
        """Runs the heal cycle for a specific group of anomalies. Returns True if resolved."""
        lock = self._get_lock_for_group(group_name)
        
        # Try to acquire lock. If we can't, someone else is remediating this group.
        if not lock.acquire(blocking=False):
            logger.info(f"Skipping group '{group_name}' as remediation is already in progress.")
            return False

        try:
            logger.warning(f"Initiating self-healing swarm for group '{group_name}' ({len(anomalies)} anomalies)...")
            retries = 0
            while retries <= self.max_retries:
                if retries > 0:
                    logger.info(f"Retrying healing process for '{group_name}' (Attempt {retries}/{self.max_retries})...")
                    
                diagnosis = self.diagnosis.diagnose(anomalies)
                logger.info(f"Diagnosis completed for '{group_name}': {diagnosis.get('root_cause')} | {diagnosis.get('reasoning')}")
                
                remediation_result = self.remediation.execute(diagnosis)
                logger.info(f"Remediation finished for '{group_name}'. Success: {remediation_result.get('success')}")
                
                verification = self.verifier.verify(diagnosis, remediation_result)
                
                if verification.get('verified'):
                    logger.info(f"Incident fully verified and resolved for '{group_name}'.")
                    return True
                    
                retries += 1
                
                # Check health again and filter for this specific group to see if we should retry
                all_anomalies = self.monitor.check_health()
                anomalies = self._group_anomalies(all_anomalies).get(group_name, [])
                if not anomalies:
                    logger.info(f"Anomalies for '{group_name}' cleared implicitly during retry.")
                    return True

            logger.critical(f"ESCALATION: Failed to resolve issue for '{group_name}' after {self.max_retries} retries.")
            return False
        finally:
            lock.release()

    def run_once(self) -> bool:
        """Executes a single monitoring and healing cycle. Returns True if healthy or resolved."""
        anomalies = self.monitor.check_health()
        
        if not anomalies:
            logger.info("All systems healthy. No anomalies detected.")
            return True
            
        grouped_anomalies = self._group_anomalies(anomalies)
        logger.warning(f"Detected {len(anomalies)} anomalies across {len(grouped_anomalies)} groups.")
        
        all_resolved = True
        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = []
            for group_name, group_anomalies in grouped_anomalies.items():
                futures.append(executor.submit(self._run_incident_cycle, group_name, group_anomalies))
                
            for future in as_completed(futures):
                if not future.result():
                    all_resolved = False
                    
        return all_resolved

    def run(self):
        """Continuous polling main loop."""
        logger.info("==================================================")
        logger.info("Starting Self-Healing DevOps Swarm Orchestrator...")
        logger.info("==================================================")
        
        try:
            while True:
                self.run_once()
                time.sleep(self.poll_interval)
        except KeyboardInterrupt:
            logger.info("Keyboard interrupt received. Shutting down...")
            self.shutdown()
            
    def shutdown(self):
        """Cleanup resources on exit."""
        logger.info("Swarm Orchestrator shutdown complete.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run the Self-Healing DevOps Swarm Orchestrator.")
    parser.add_argument('--poll-interval', type=int, default=10, help="Seconds between health checks")
    parser.add_argument('--cooldown', type=int, default=15, help="Seconds to wait before verifying fixes")
    parser.add_argument('--dry-run', action='store_true', help="Log actions without executing them")
    parser.add_argument('--compose-file', type=str, default='docker-compose.yml', help="Path to docker-compose file")
    parser.add_argument('--db-path', type=str, default='data/incidents.db', help="Path to SQLite memory database")
    parser.add_argument('--once', action='store_true', help="Run a single cycle and exit")
    
    args = parser.parse_args()
    
    if args.dry_run:
        import os
        os.environ['DRY_RUN'] = 'true'
        
    config = {
        'poll_interval': args.poll_interval,
        'cooldown': args.cooldown,
        'compose_file': args.compose_file,
        'db_path': args.db_path
    }
    
    orchestrator = SwarmOrchestrator(config=config)
    
    if args.once:
        success = orchestrator.run_once()
        sys.exit(0 if success else 1)
    else:
        orchestrator.run()

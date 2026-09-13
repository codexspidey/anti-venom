import logging
import time
import argparse
import sys
import threading
from datetime import datetime, timezone
from typing import Dict, Any, List
from concurrent.futures import ThreadPoolExecutor, as_completed

from .memory import IncidentMemory
from .monitor import MonitorAgent
from .diagnosis import DiagnosisAgent
from .remediation import RemediationAgent
from .verifier import VerifierAgent
from .reporter import ReportGenerator
from .topology import ServiceTopology
from .circuit_breaker import CircuitBreakerRegistry
from .notifier import NotificationManager
from .metrics import MetricsCollector, MetricsServer
from .playbook import PlaybookEngine
from .dashboard import DashboardRenderer, DashboardManager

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
        compose_file = config.get('compose_file', 'docker-compose.yml')
        self.topology = ServiceTopology(compose_file=compose_file)
        self.reporter = ReportGenerator(
            reports_dir=config.get('reports_dir', 'reports'),
            topology=self.topology,
        )
        self._service_locks: Dict[str, threading.Lock] = {}
        self._global_lock = threading.Lock()

        # --- New subsystems ---
        self.circuit_breakers = CircuitBreakerRegistry(
            failure_threshold=config.get('cb_failure_threshold', 3),
            window_seconds=config.get('cb_window_seconds', 300.0),
            recovery_timeout=config.get('cb_recovery_timeout', 120.0),
        )
        self.notifier = NotificationManager()
        self.metrics = MetricsCollector()
        self.playbooks = PlaybookEngine(
            playbooks_dir=config.get('playbooks_dir', 'playbooks'),
        )
        self._dashboard_renderer = DashboardRenderer()
        self._dashboard_manager: DashboardManager | None = None
        self._recent_events: List[str] = []
        self._active_incidents: List[str] = []
        self._active_incidents_lock = threading.Lock()

        # Optionally start Prometheus metrics server
        metrics_port = config.get('metrics_port', 0)
        self._metrics_server: MetricsServer | None = None
        if metrics_port:
            self._metrics_server = MetricsServer(self.metrics, port=metrics_port)
            self._metrics_server.start()

    def _get_lock_for_group(self, group_name: str) -> threading.Lock:
        with self._global_lock:
            if group_name not in self._service_locks:
                self._service_locks[group_name] = threading.Lock()
            return self._service_locks[group_name]

    def _group_anomalies(self, anomalies: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
        """Groups anomalies structurally: services connected by a dependency edge are grouped together."""
        groups = {}
        
        failing_services = set()
        for a in anomalies:
            svc = a.get('service', 'unknown')
            if svc != 'unknown':
                failing_services.add(svc)
            
            # If the anomaly relates to configuration, mark the shared config resource as failing
            tags = a.get('tags', [])
            if 'config_error' in tags or 'config_corruption' in tags:
                failing_services.add('config')
                
        # Build undirected adjacency list for failing services
        adj = {svc: set() for svc in failing_services}
        for svc in failing_services:
            for dep in self.topology.get_dependencies(svc):
                if dep in failing_services:
                    adj[svc].add(dep)
                    adj[dep].add(svc)
                    
        # Find connected components among failing services
        visited = set()
        components = []
        for svc in failing_services:
            if svc not in visited:
                comp = set()
                queue = [svc]
                while queue:
                    curr = queue.pop(0)
                    if curr not in visited:
                        visited.add(curr)
                        comp.add(curr)
                        queue.extend(adj[curr] - visited)
                components.append(comp)
                
        # Group anomalies by their connected component
        for comp in components:
            comp_list = sorted(comp)
            group_name = "_".join(comp_list)
            
            comp_anomalies = [a for a in anomalies if a.get('service') in comp]
            groups[group_name] = comp_anomalies
            
        # Handle anomalies without a valid service name
        unknown_anomalies = [a for a in anomalies if a.get('service', 'unknown') == 'unknown']
        if unknown_anomalies:
            groups['unknown'] = unknown_anomalies
            
        return groups

    def _run_incident_cycle(self, group_name: str, anomalies: List[Dict[str, Any]]) -> bool:
        """Runs the heal cycle for a specific group of anomalies. Returns True if resolved."""
        lock = self._get_lock_for_group(group_name)
        
        # Try to acquire lock. If we can't, someone else is remediating this group.
        if not lock.acquire(blocking=False):
            logger.info(f"Skipping group '{group_name}' as remediation is already in progress.")
            return False

        # Track active incidents for dashboard
        with self._active_incidents_lock:
            self._active_incidents.append(group_name)

        try:
            logger.warning(f"Initiating self-healing swarm for group '{group_name}' ({len(anomalies)} anomalies)...")
            detection_time = anomalies[0].get('timestamp') if anomalies else None

            # --- Circuit Breaker Gate ---
            cb = self.circuit_breakers.get(group_name)
            if not cb.should_allow():
                logger.warning(f"Circuit breaker OPEN for '{group_name}' — skipping remediation.")
                self._log_event(f"⛔ Circuit breaker OPEN for '{group_name}'")
                self.notifier.notify('incident.escalated', {
                    'service_group': group_name,
                    'reason': 'circuit_breaker_open',
                })
                return False

            # --- Notify: incident detected ---
            root_cause_initial = 'unknown'
            self.notifier.notify('incident.detected', {
                'service_group': group_name,
                'anomaly_count': len(anomalies),
            })
            self.metrics.inc_incidents_detected(group_name, root_cause_initial)
            self._log_event(f"🚨 Incident detected for '{group_name}' ({len(anomalies)} anomalies)")

            retries = 0
            cycle_start = time.time()
            while retries <= self.max_retries:
                if retries > 0:
                    logger.info(f"Retrying healing process for '{group_name}' (Attempt {retries}/{self.max_retries})...")
                    
                diagnosis = self.diagnosis.diagnose(anomalies)
                root_cause = diagnosis.get('root_cause', 'unknown')
                logger.info(f"Diagnosis completed for '{group_name}': {root_cause} | {diagnosis.get('reasoning')}")
                
                # Fetch full similar incidents for the report (diagnosis only stores IDs)
                similar_incidents = self.memory.retrieve_similar(
                    diagnosis.get('symptoms', []),
                    diagnosis.get('tags', []),
                    limit=3
                )
                
                remediation_result = self.remediation.execute(diagnosis)
                logger.info(f"Remediation finished for '{group_name}'. Success: {remediation_result.get('success')}")
                
                verification = self.verifier.verify(diagnosis, remediation_result)
                
                # Generate report for every completed cycle (success or failure)
                self._write_report(
                    anomalies, diagnosis, remediation_result,
                    verification, similar_incidents, group_name, detection_time
                )
                
                if verification.get('verified'):
                    logger.info(f"Incident fully verified and resolved for '{group_name}'.")
                    cb.record_success()
                    duration = time.time() - cycle_start
                    self.metrics.inc_incidents_resolved(group_name)
                    self.metrics.observe_remediation_duration(group_name, duration)
                    self.notifier.notify('incident.resolved', {
                        'service_group': group_name,
                        'root_cause': root_cause,
                        'confidence': diagnosis.get('confidence', 0),
                        'duration': f'{duration:.1f}s',
                    })
                    self._log_event(f"✅ Resolved '{group_name}' in {duration:.1f}s")
                    return True
                    
                retries += 1
                
                # Check health again and filter for this specific group to see if we should retry
                all_anomalies = self.monitor.check_health()
                anomalies = self._group_anomalies(all_anomalies).get(group_name, [])
                if not anomalies:
                    logger.info(f"Anomalies for '{group_name}' cleared implicitly during retry.")
                    cb.record_success()
                    self.metrics.inc_incidents_resolved(group_name)
                    self._log_event(f"✅ '{group_name}' cleared during retry")
                    return True

            # Max retries exhausted
            logger.critical(f"ESCALATION: Failed to resolve issue for '{group_name}' after {self.max_retries} retries.")
            cb.record_failure()
            self.metrics.inc_incidents_failed(group_name)
            self.notifier.notify('incident.escalated', {
                'service_group': group_name,
                'root_cause': root_cause,
                'reason': 'max_retries_exhausted',
            })
            self._log_event(f"❌ ESCALATION: '{group_name}' unresolved after {self.max_retries} retries")
            return False
        finally:
            with self._active_incidents_lock:
                if group_name in self._active_incidents:
                    self._active_incidents.remove(group_name)
            lock.release()

    def _write_report(
        self,
        anomalies: List[Dict[str, Any]],
        diagnosis: Dict[str, Any],
        remediation_result: Dict[str, Any],
        verification: Dict[str, Any],
        similar_incidents: List[Dict[str, Any]],
        group_name: str,
        detection_time: str = None,
    ):
        """Generate and write an incident report. Failures are logged but never
        propagated — report generation must never break the healing loop."""
        try:
            report = self.reporter.generate(
                anomalies=anomalies,
                diagnosis=diagnosis,
                remediation_result=remediation_result,
                verification=verification,
                similar_incidents=similar_incidents,
                detection_time=detection_time,
            )
            self.reporter.write_report(
                report_content=report,
                group_name=group_name,
                root_cause=diagnosis.get('root_cause', 'unknown'),
            )
        except Exception as e:
            logger.error(f"Failed to write incident report for '{group_name}': {e}")

    def _log_event(self, message: str) -> None:
        """Append a timestamped message to the recent events list for dashboard display."""
        ts = datetime.now(timezone.utc).strftime('%H:%M:%S')
        self._recent_events.append(f'[{ts}] {message}')
        # Keep the last 50 events
        if len(self._recent_events) > 50:
            self._recent_events = self._recent_events[-50:]

    def _update_metrics_gauges(self) -> None:
        """Push current memory and circuit breaker state into metrics gauges."""
        try:
            stats = self.memory.get_stats()
            self.metrics.set_memory_total(stats.get('total_incidents', 0))
            self.metrics.set_memory_mttr(stats.get('avg_resolution_time', 0.0))
            with self._active_incidents_lock:
                self.metrics.set_active_incidents(len(self._active_incidents))
            for group, state in self.circuit_breakers.get_all_states().items():
                self.metrics.set_circuit_breaker_state(group, state)
        except Exception:
            pass  # Never break the loop for metrics

    def get_dashboard_state(self) -> Dict[str, Any]:
        """Build a state snapshot for the terminal dashboard."""
        try:
            stats = self.memory.get_stats()
        except Exception:
            stats = {}
        return {
            'services': {},  # Populated by monitor during run
            'active_incidents': list(self._active_incidents),
            'circuit_breakers': self.circuit_breakers.get_all_states(),
            'memory_stats': {
                'total_incidents': stats.get('total_incidents', 0),
                'resolved_count': stats.get('resolved_count', 0),
                'avg_resolution_time': stats.get('avg_resolution_time', 0.0),
            },
            'recent_events': list(self._recent_events[-15:]),
            'topology_services': self.topology.all_services(),
            'topology_edges': dict(self.topology.edges),
        }

    def run_once(self) -> bool:
        """Executes a single monitoring and healing cycle. Returns True if healthy or resolved."""
        anomalies = self.monitor.check_health()
        self._update_metrics_gauges()
        
        if not anomalies:
            logger.info("All systems healthy. No anomalies detected.")
            self._log_event('✅ All systems healthy')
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

        self._update_metrics_gauges()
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
        if self._metrics_server:
            self._metrics_server.stop()
        if self._dashboard_manager:
            self._dashboard_manager.stop()
        logger.info("Swarm Orchestrator shutdown complete.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run the Self-Healing DevOps Swarm Orchestrator.")
    parser.add_argument('--poll-interval', type=int, default=10, help="Seconds between health checks")
    parser.add_argument('--cooldown', type=int, default=15, help="Seconds to wait before verifying fixes")
    parser.add_argument('--dry-run', action='store_true', help="Log actions without executing them")
    parser.add_argument('--compose-file', type=str, default='docker-compose.yml', help="Path to docker-compose file")
    parser.add_argument('--db-path', type=str, default='data/incidents.db', help="Path to SQLite memory database")
    parser.add_argument('--once', action='store_true', help="Run a single cycle and exit")
    parser.add_argument('--dashboard', action='store_true', help="Enable real-time terminal dashboard")
    parser.add_argument('--metrics-port', type=int, default=9100, help="Port for Prometheus metrics server (0 to disable)")
    parser.add_argument('--playbooks-dir', type=str, default='playbooks', help="Path to YAML remediation playbooks")
    
    args = parser.parse_args()
    
    if args.dry_run:
        import os
        os.environ['DRY_RUN'] = 'true'
        
    config = {
        'poll_interval': args.poll_interval,
        'cooldown': args.cooldown,
        'compose_file': args.compose_file,
        'db_path': args.db_path,
        'metrics_port': args.metrics_port,
        'playbooks_dir': args.playbooks_dir,
    }
    
    orchestrator = SwarmOrchestrator(config=config)
    
    if args.dashboard:
        orchestrator._dashboard_manager = DashboardManager(poll_interval=2.0)
        orchestrator._dashboard_manager.start(orchestrator.get_dashboard_state)
    
    if args.once:
        success = orchestrator.run_once()
        sys.exit(0 if success else 1)
    else:
        orchestrator.run()

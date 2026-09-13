import logging
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
from typing import Dict, List, Tuple

logger = logging.getLogger(__name__)

class MetricsCollector:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        
        # Counters
        self._incidents_detected: Dict[Tuple[str, str], int] = {}
        self._incidents_resolved: Dict[str, int] = {}
        self._incidents_failed: Dict[str, int] = {}
        
        # Histograms
        self._remediation_duration: Dict[str, List[float]] = {}
        self._buckets = [1.0, 5.0, 10.0, 30.0, 60.0, 120.0, float('inf')]
        
        # Gauges
        self._active_incidents = 0
        self._circuit_breaker_state: Dict[str, int] = {}
        self._memory_total = 0
        self._memory_mttr = 0.0

    def inc_incidents_detected(self, service_group: str, root_cause: str) -> None:
        with self._lock:
            key = (service_group, root_cause)
            self._incidents_detected[key] = self._incidents_detected.get(key, 0) + 1

    def inc_incidents_resolved(self, service_group: str) -> None:
        with self._lock:
            self._incidents_resolved[service_group] = self._incidents_resolved.get(service_group, 0) + 1

    def inc_incidents_failed(self, service_group: str) -> None:
        with self._lock:
            self._incidents_failed[service_group] = self._incidents_failed.get(service_group, 0) + 1

    def observe_remediation_duration(self, service_group: str, duration_seconds: float) -> None:
        with self._lock:
            if service_group not in self._remediation_duration:
                self._remediation_duration[service_group] = []
            self._remediation_duration[service_group].append(duration_seconds)

    def set_active_incidents(self, count: int) -> None:
        with self._lock:
            self._active_incidents = count

    def set_circuit_breaker_state(self, service_group: str, state: str) -> None:
        state_map = {'closed': 0, 'open': 1, 'half_open': 2}
        with self._lock:
            if state in state_map:
                self._circuit_breaker_state[service_group] = state_map[state]

    def set_memory_total(self, count: int) -> None:
        with self._lock:
            self._memory_total = count

    def set_memory_mttr(self, seconds: float) -> None:
        with self._lock:
            self._memory_mttr = seconds

    def render(self) -> str:
        lines = []
        with self._lock:
            # Incidents Detected
            lines.append("# HELP incidents_detected_total Total number of detected incidents")
            lines.append("# TYPE incidents_detected_total counter")
            for (sg, rc), count in self._incidents_detected.items():
                lines.append(f'incidents_detected_total{{service_group="{sg}",root_cause="{rc}"}} {count}')

            # Incidents Resolved
            lines.append("# HELP incidents_resolved_total Total number of resolved incidents")
            lines.append("# TYPE incidents_resolved_total counter")
            for sg, count in self._incidents_resolved.items():
                lines.append(f'incidents_resolved_total{{service_group="{sg}"}} {count}')

            # Incidents Failed
            lines.append("# HELP incidents_failed_total Total number of failed incidents")
            lines.append("# TYPE incidents_failed_total counter")
            for sg, count in self._incidents_failed.items():
                lines.append(f'incidents_failed_total{{service_group="{sg}"}} {count}')

            # Remediation Duration
            lines.append("# HELP remediation_duration_seconds Histogram of remediation durations")
            lines.append("# TYPE remediation_duration_seconds histogram")
            for sg, durations in self._remediation_duration.items():
                counts = {b: 0 for b in self._buckets}
                total_sum = 0.0
                for d in durations:
                    total_sum += d
                    for b in self._buckets:
                        if d <= b:
                            counts[b] += 1
                
                for b in self._buckets:
                    b_str = "+Inf" if b == float('inf') else str(b)
                    lines.append(f'remediation_duration_seconds_bucket{{service_group="{sg}",le="{b_str}"}} {counts[b]}')
                
                lines.append(f'remediation_duration_seconds_sum{{service_group="{sg}"}} {total_sum}')
                lines.append(f'remediation_duration_seconds_count{{service_group="{sg}"}} {len(durations)}')

            # Active Incidents
            lines.append("# HELP active_incidents Current active incidents")
            lines.append("# TYPE active_incidents gauge")
            lines.append(f'active_incidents {self._active_incidents}')

            # Circuit Breaker State
            lines.append("# HELP circuit_breaker_state Current state of circuit breaker (0: closed, 1: open, 2: half_open)")
            lines.append("# TYPE circuit_breaker_state gauge")
            for sg, state_val in self._circuit_breaker_state.items():
                lines.append(f'circuit_breaker_state{{service_group="{sg}"}} {state_val}')

            # Memory Total
            lines.append("# HELP memory_total Total memory items")
            lines.append("# TYPE memory_total gauge")
            lines.append(f'memory_total {self._memory_total}')

            # Memory MTTR
            lines.append("# HELP memory_mttr Mean Time To Resolution in memory")
            lines.append("# TYPE memory_mttr gauge")
            lines.append(f'memory_mttr {self._memory_mttr}')

        lines.append("")
        return "\n".join(lines)


class MetricsServer:
    def __init__(self, collector: MetricsCollector, port: int = 9100) -> None:
        self.collector = collector
        self.port = port
        self.server = None
        self.thread = None
        self._stop_event = threading.Event()

    def start(self) -> None:
        class MetricsHandler(BaseHTTPRequestHandler):
            collector = self.collector
            def do_GET(self_handler) -> None:
                if self_handler.path == '/metrics':
                    self_handler.send_response(200)
                    self_handler.send_header('Content-Type', 'text/plain; version=0.0.4')
                    self_handler.end_headers()
                    self_handler.wfile.write(self_handler.collector.render().encode('utf-8'))
                else:
                    self_handler.send_response(404)
                    self_handler.end_headers()

        self.server = HTTPServer(('', self.port), MetricsHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        logger.info(f"MetricsServer started on port {self.port}")

    def stop(self) -> None:
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        if self.thread:
            self.thread.join()
        logger.info("MetricsServer stopped")

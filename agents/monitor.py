import docker
import requests
import socket
import logging
from typing import List, Dict, Any
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

class MonitorAgent:
    """Agent responsible for continuously checking system health and detecting anomalies."""

    def __init__(
        self, 
        prometheus_url: str = 'http://localhost:9090', 
        docker_socket: str = 'unix://var/run/docker.sock', 
        compose_project: str = 'anti-venom'
    ):
        self.prometheus_url = prometheus_url
        self.docker_socket = docker_socket
        self.compose_project = compose_project
        try:
            self.docker_client = docker.DockerClient(base_url=self.docker_socket)
        except Exception as e:
            logger.error(f"Failed to initialize Docker client: {e}")
            self.docker_client = None

    def check_health(self) -> List[Dict[str, Any]]:
        """Runs all health checks and returns a list of detected anomalies."""
        anomalies = []
        now = datetime.now(timezone.utc).isoformat()

        if not self.docker_client:
            logger.error("Docker client not initialized. Cannot perform health checks.")
            return anomalies

        # 1. Container status checks
        try:
            containers = self.docker_client.containers.list(all=True, filters={"label": f"com.docker.compose.project={self.compose_project}"})
            for container in containers:
                service_name = container.labels.get('com.docker.compose.service', container.name)
                
                # If a service container isn't running
                if container.status not in ('running', 'restarting'):
                    anomalies.append({
                        "type": "container_crash",
                        "service": service_name,
                        "severity": "high",
                        "message": f"Container for {service_name} is in status: {container.status}",
                        "timestamp": now,
                        "tags": ["container_crash", service_name]
                    })
        except Exception as e:
            logger.error(f"Error checking Docker containers: {e}")

        # 2. Redis connectivity check
        redis_is_down = False
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(2)
                result = s.connect_ex(('localhost', 6379))
                if result != 0:
                    raise ConnectionError("Port not open")
        except Exception as e:
            redis_is_down = True
            anomalies.append({
                "type": "dependency_failure",
                "service": "redis",
                "severity": "critical",
                "message": f"Cannot connect to Redis on localhost:6379. Error: {e}",
                "timestamp": now,
                "tags": ["redis_down", "dependency_failure"]
            })

        # 3. API health check
        # BUG FIX: Parse response body, not just status code.
        # The API returns HTTP 200 even for degraded status, so we must
        # inspect the JSON body to detect config errors.
        try:
            res = requests.get('http://localhost:8000/health', timeout=3)
            if res.status_code != 200:
                anomalies.append({
                    "type": "service_degraded",
                    "service": "api",
                    "severity": "high",
                    "message": f"API health check failed with status {res.status_code}",
                    "timestamp": now,
                    "tags": ["api_degraded"]
                })
            else:
                # Parse the response body to check for degraded status
                try:
                    health_data = res.json()
                    if health_data.get('status') == 'degraded':
                        api_tags = ["api_degraded"]
                        # If Redis socket is reachable but API reports redis=false,
                        # this indicates a config error (e.g. wrong REDIS_URL)
                        if not redis_is_down and not health_data.get('redis', True):
                            api_tags.append("config_error")
                        else:
                            api_tags.append("dependency_failure")
                        anomalies.append({
                            "type": "service_degraded",
                            "service": "api",
                            "severity": "high",
                            "message": f"API reports degraded status: redis={health_data.get('redis')}",
                            "timestamp": now,
                            "tags": api_tags
                        })
                except (ValueError, KeyError):
                    pass  # Non-JSON response, skip body parsing
        except requests.exceptions.RequestException as e:
            anomalies.append({
                "type": "service_unreachable",
                "service": "api",
                "severity": "critical",
                "message": f"API is unreachable: {e}",
                "timestamp": now,
                "tags": ["api_unreachable"]
            })

        # 4. Worker health check
        try:
            res = requests.get('http://localhost:8001/', timeout=3)
            if res.status_code >= 500:
                anomalies.append({
                    "type": "service_degraded",
                    "service": "worker",
                    "severity": "high",
                    "message": f"Worker returned status {res.status_code}",
                    "timestamp": now,
                    "tags": ["worker_error"]
                })
        except requests.exceptions.RequestException as e:
             anomalies.append({
                "type": "service_unreachable",
                "service": "worker",
                "severity": "critical",
                "message": f"Worker is unreachable: {e}",
                "timestamp": now,
                "tags": ["worker_unreachable"]
            })

        # 5. Prometheus metrics (Best effort)
        try:
            # A dummy check just to show we handle prometheus
            res = requests.get(f'{self.prometheus_url}/api/v1/query?query=up', timeout=2)
            if res.status_code == 200:
                pass # Parse actual metrics if needed
        except requests.exceptions.RequestException:
            logger.debug("Prometheus unreachable, skipping metrics check.")

        if anomalies:
            logger.warning(f"Detected {len(anomalies)} anomalies")
            
        return anomalies

    def get_container_logs(self, service: str, tail: int = 50) -> str:
        """Fetch the most recent logs from a given service container."""
        if not self.docker_client:
            return "Docker client not available."
            
        try:
            containers = self.docker_client.containers.list(all=True, filters={
                "label": [f"com.docker.compose.project={self.compose_project}", f"com.docker.compose.service={service}"]
            })
            if not containers:
                return f"No container found for service {service}."
            
            container = containers[0]
            logs = container.logs(tail=tail, stdout=True, stderr=True)
            return logs.decode('utf-8')
        except Exception as e:
            logger.error(f"Error fetching logs for {service}: {e}")
            return f"Failed to fetch logs: {e}"

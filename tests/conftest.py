"""Shared fixtures for Anti-Venom test suite."""
import os
import sys
import pytest
import tempfile
import shutil
from unittest.mock import MagicMock, patch

# Ensure the project root is on the path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))


# ---------------------------------------------------------------------------
# Memory fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def tmp_db(tmp_path):
    """Provides a temporary SQLite database path that is cleaned up after test."""
    db_path = str(tmp_path / "test_incidents.db")
    yield db_path


@pytest.fixture
def memory(tmp_db):
    """Provides a fresh IncidentMemory instance backed by a temp database."""
    from agents.memory import IncidentMemory
    return IncidentMemory(db_path=tmp_db)


@pytest.fixture
def seeded_memory(memory):
    """IncidentMemory pre-loaded with sample incidents for testing similarity."""
    memory.store_incident({
        "id": "past-crash-001",
        "symptoms": ["Container for api is in status: exited"],
        "tags": ["container_crash", "api"],
        "root_cause": "container_crash",
        "actions_taken": ["restart_container:api"],
        "outcome": "resolved",
        "resolution_time_seconds": 12.5,
        "notes": "API container crashed and was restarted.",
    })
    memory.store_incident({
        "id": "past-redis-001",
        "symptoms": ["Cannot connect to Redis on localhost:6379. Error: Port not open"],
        "tags": ["redis_down", "dependency_failure"],
        "root_cause": "dependency_failure_redis",
        "actions_taken": ["restart_redis", "wait_and_verify"],
        "outcome": "resolved",
        "resolution_time_seconds": 25.0,
        "notes": "Redis was down, restarted successfully.",
    })
    memory.store_incident({
        "id": "past-config-001",
        "symptoms": ["API reports degraded status: redis=False"],
        "tags": ["api_degraded", "config_error"],
        "root_cause": "config_corruption",
        "actions_taken": ["restore_config", "recreate_container:api"],
        "outcome": "resolved",
        "resolution_time_seconds": 18.0,
        "notes": "Config was corrupted, restored from backup.",
    })
    memory.store_incident({
        "id": "past-failed-001",
        "symptoms": ["Container for worker is in status: exited"],
        "tags": ["container_crash", "worker"],
        "root_cause": "container_crash",
        "actions_taken": ["restart_container:worker"],
        "outcome": "failed",
        "resolution_time_seconds": 30.0,
        "notes": "Worker restart failed.",
    })
    return memory


# ---------------------------------------------------------------------------
# Mock Docker fixtures
# ---------------------------------------------------------------------------

def _make_mock_container(name: str, service: str, status: str = 'running',
                         project: str = 'anti-venom'):
    """Helper to create a mock Docker container object."""
    container = MagicMock()
    container.name = name
    container.status = status
    container.labels = {
        'com.docker.compose.service': service,
        'com.docker.compose.project': project,
    }
    container.logs.return_value = b"2026-08-29 INFO: Service started\\n"
    return container


@pytest.fixture
def mock_docker_client():
    """Provides a mock Docker client with configurable container list."""
    client = MagicMock()
    # Default: all containers healthy
    client.containers.list.return_value = [
        _make_mock_container('anti-venom-api-1', 'api', 'running'),
        _make_mock_container('anti-venom-worker-1', 'worker', 'running'),
        _make_mock_container('anti-venom-redis-1', 'redis', 'running'),
    ]
    return client


# ---------------------------------------------------------------------------
# Anomaly factory fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def anomaly_container_crash():
    """A container_crash anomaly for the api service."""
    return {
        "type": "container_crash",
        "service": "api",
        "severity": "high",
        "message": "Container for api is in status: exited",
        "timestamp": "2026-08-29T00:00:00+00:00",
        "tags": ["container_crash", "api"],
    }


@pytest.fixture
def anomaly_redis_down():
    """A dependency_failure anomaly for Redis."""
    return {
        "type": "dependency_failure",
        "service": "redis",
        "severity": "critical",
        "message": "Cannot connect to Redis on localhost:6379. Error: Port not open",
        "timestamp": "2026-08-29T00:00:00+00:00",
        "tags": ["redis_down", "dependency_failure"],
    }


@pytest.fixture
def anomaly_config_error():
    """An API degraded anomaly caused by config corruption."""
    return {
        "type": "service_degraded",
        "service": "api",
        "severity": "high",
        "message": "API reports degraded status: redis=False",
        "timestamp": "2026-08-29T00:00:00+00:00",
        "tags": ["api_degraded", "config_error"],
    }


@pytest.fixture
def anomaly_api_unreachable():
    """An api_unreachable anomaly."""
    return {
        "type": "service_unreachable",
        "service": "api",
        "severity": "critical",
        "message": "API is unreachable: ConnectionError",
        "timestamp": "2026-08-29T00:00:00+00:00",
        "tags": ["api_unreachable"],
    }


@pytest.fixture
def anomaly_worker_unreachable():
    """A worker_unreachable anomaly."""
    return {
        "type": "service_unreachable",
        "service": "worker",
        "severity": "critical",
        "message": "Worker is unreachable: ConnectionError",
        "timestamp": "2026-08-29T00:00:00+00:00",
        "tags": ["worker_unreachable"],
    }


# ---------------------------------------------------------------------------
# Config fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def config_dir(tmp_path):
    """Provides a temporary config directory with .env and .env.backup files."""
    config = tmp_path / "config"
    config.mkdir()
    good_config = "REDIS_URL=redis://redis:6379/0\nLOG_LEVEL=INFO\n"
    (config / ".env").write_text(good_config)
    (config / ".env.backup").write_text(good_config)
    yield config

"""
Integration test: end-to-end self-healing cycle with real Docker stack.

Requires the Docker Compose stack to be running:
    docker compose -p anti-venom up -d --build

Run with:
    pytest -m integration -v --timeout=120
"""
import os
import sys
import time
import subprocess
import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

# Skip entire module if Docker is not available
pytestmark = pytest.mark.integration


def _wait_for_healthy(url: str, timeout: int = 30) -> bool:
    """Poll a health endpoint until it returns 200 or timeout."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            r = requests.get(url, timeout=2)
            if r.status_code == 200:
                data = r.json()
                if data.get('status') == 'healthy':
                    return True
        except Exception:
            pass
        time.sleep(2)
    return False


def _is_stack_running() -> bool:
    """Check if the Docker Compose stack is running."""
    try:
        r = requests.get('http://localhost:8000/health', timeout=3)
        return r.status_code == 200
    except Exception:
        return False


@pytest.fixture(scope="module")
def docker_stack():
    """
    Ensures the Docker Compose stack is running for integration tests.
    If the stack is already running, uses it as-is.
    If not, starts it and tears it down after tests.
    """
    project_root = os.path.join(os.path.dirname(__file__), '..')
    was_running = _is_stack_running()

    if not was_running:
        # Ensure config exists
        config_dir = os.path.join(project_root, 'config')
        os.makedirs(config_dir, exist_ok=True)
        backup = os.path.join(config_dir, '.env.backup')
        env_file = os.path.join(config_dir, '.env')
        if os.path.exists(backup) and not os.path.exists(env_file):
            import shutil
            shutil.copy2(backup, env_file)

        # Start the stack
        subprocess.run(
            ['docker', 'compose', '-p', 'anti-venom', 'up', '-d', '--build'],
            cwd=project_root, check=True, capture_output=True, text=True,
            timeout=120
        )

    # Wait for services to be healthy
    assert _wait_for_healthy('http://localhost:8000/health', timeout=60), \
        "API service did not become healthy in time"
    assert _wait_for_healthy('http://localhost:8001/', timeout=30), \
        "Worker service did not become healthy in time"

    yield project_root

    if not was_running:
        # Tear down only if we started it
        subprocess.run(
            ['docker', 'compose', '-p', 'anti-venom', 'down', '-v', '--remove-orphans'],
            cwd=project_root, check=False, capture_output=True, timeout=60
        )


@pytest.fixture
def restore_after(docker_stack):
    """Ensures the stack is restored to healthy state after each test."""
    yield docker_stack
    # Restore config
    project_root = docker_stack
    config_backup = os.path.join(project_root, 'config', '.env.backup')
    config_target = os.path.join(project_root, 'config', '.env')
    if os.path.exists(config_backup):
        import shutil
        shutil.copy2(config_backup, config_target)
    # Bring everything back up
    subprocess.run(
        ['docker', 'compose', '-p', 'anti-venom', 'up', '-d'],
        cwd=project_root, check=False, capture_output=True, timeout=60
    )
    # Wait for recovery
    _wait_for_healthy('http://localhost:8000/health', timeout=30)


class TestIntegrationSelfHealing:
    """End-to-end test: inject failure → orchestrator detects and fixes it."""

    @pytest.mark.integration
    @pytest.mark.timeout(120)
    def test_crash_api_and_heal(self, restore_after):
        """
        1. Crash the API service via chaos injection
        2. Run the orchestrator in --once mode
        3. Assert: incident detected, remediation taken, service healed, memory updated
        """
        project_root = restore_after

        # Verify API is healthy before chaos
        r = requests.get('http://localhost:8000/health', timeout=3)
        assert r.status_code == 200
        assert r.json()['status'] == 'healthy'

        # --- Inject chaos: crash the API ---
        result = subprocess.run(
            [sys.executable, 'chaos/inject.py', 'crash', '--service', 'api'],
            cwd=project_root, capture_output=True, text=True, timeout=30
        )
        assert result.returncode == 0, f"Chaos injection failed: {result.stderr}"

        # Give Docker a moment to register the stop
        time.sleep(3)

        # Verify API is actually down
        with pytest.raises(requests.exceptions.ConnectionError):
            requests.get('http://localhost:8000/health', timeout=2)

        # --- Run orchestrator in --once mode ---
        # Use a temp DB so we can inspect memory after
        import tempfile
        db_fd, db_path = tempfile.mkstemp(suffix='.db')
        os.close(db_fd)

        try:
            orch_result = subprocess.run(
                [sys.executable, '-m', 'agents.orchestrator',
                 '--once', '--cooldown', '10', '--db-path', db_path,
                 '--compose-file', os.path.join(project_root, 'docker-compose.yml')],
                cwd=project_root, capture_output=True, text=True, timeout=90
            )

            # The orchestrator should have detected, diagnosed, and fixed the issue
            output = orch_result.stdout + orch_result.stderr
            print("Orchestrator output:\n", output)

            # Assert: anomalies were detected
            assert 'anomal' in output.lower() or 'container_crash' in output.lower() or \
                   'Detected' in output, \
                f"Orchestrator did not detect anomalies. Output: {output}"

            # Assert: remediation was executed
            assert 'remediation' in output.lower() or 'restart' in output.lower() or \
                   'Executing action' in output, \
                f"Orchestrator did not execute remediation. Output: {output}"

            # Assert: service is healthy again (give it time)
            assert _wait_for_healthy('http://localhost:8000/health', timeout=30), \
                "API did not recover after orchestrator ran"

            # Assert: incident was recorded in memory
            from agents.memory import IncidentMemory
            mem = IncidentMemory(db_path=db_path)
            stats = mem.get_stats()
            assert stats['total_incidents'] >= 1, \
                f"No incidents recorded in memory. Stats: {stats}"

            recent = mem.get_recent(1)
            assert len(recent) >= 1, "No recent incidents found"
            incident = recent[0]
            assert incident['root_cause'] in ('container_crash', 'dependency_failure_redis'), \
                f"Unexpected root cause: {incident['root_cause']}"
            assert len(incident['actions_taken']) > 0, \
                "No actions taken recorded"

        finally:
            # Clean up temp DB
            if os.path.exists(db_path):
                os.unlink(db_path)

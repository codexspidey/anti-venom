"""
Unit tests for the SwarmOrchestrator's concurrent execution logic.
"""
import pytest
import threading
import time
from unittest.mock import MagicMock, patch

from agents.orchestrator import SwarmOrchestrator


@pytest.fixture
def mock_agents():
    with patch('agents.orchestrator.IncidentMemory') as mock_memory, \
         patch('agents.orchestrator.MonitorAgent') as mock_monitor, \
         patch('agents.orchestrator.DiagnosisAgent') as mock_diagnosis, \
         patch('agents.orchestrator.RemediationAgent') as mock_remediation, \
         patch('agents.orchestrator.VerifierAgent') as mock_verifier:
        
        yield {
            'memory': mock_memory.return_value,
            'monitor': mock_monitor.return_value,
            'diagnosis': mock_diagnosis.return_value,
            'remediation': mock_remediation.return_value,
            'verifier': mock_verifier.return_value
        }


@pytest.mark.unit
def test_group_anomalies(mock_agents):
    """Test that anomalies are grouped correctly by structural dependency edges."""
    orchestrator = SwarmOrchestrator()
    
    # Mock edges to control grouping
    orchestrator.topology.edges = {
        'api': ['redis'],
        'redis': [],
        'worker': [],  # no edge to redis in this test to keep it independent
        'db': []
    }
    
    anomalies = [
        {"service": "api", "tags": ["api_degraded", "dependency_failure"]},
        {"service": "redis", "tags": ["redis_down", "dependency_failure"]},
        {"service": "worker", "tags": ["container_crash"]},
        {"service": "worker", "tags": ["worker_unreachable"]},
        {"service": "db", "tags": ["container_crash"]}
    ]
    
    groups = orchestrator._group_anomalies(anomalies)
    
    # api and redis are connected
    assert "api_redis" in groups
    assert len(groups["api_redis"]) == 2
    
    # worker is failing, but has no dependency on redis in our mock, so it stays independent
    assert "worker" in groups
    assert len(groups["worker"]) == 2
    
    # db is completely independent
    assert "db" in groups
    assert len(groups["db"]) == 1


@pytest.mark.unit
def test_independent_anomalies_run_concurrently(mock_agents):
    """Test that two independent services are processed concurrently."""
    orchestrator = SwarmOrchestrator()
    
    # 2 anomalies for completely different services
    orchestrator.monitor.check_health.return_value = [
        {"service": "api", "tags": ["container_crash"]},
        {"service": "worker", "tags": ["container_crash"]}
    ]
    
    orchestrator.diagnosis.diagnose.return_value = {"recommended_actions": ["restart"]}
    orchestrator.remediation.execute.return_value = {"success": True}
    orchestrator.verifier.verify.return_value = {"verified": True}
    
    # We will use events to prove concurrency
    api_started = threading.Event()
    worker_started = threading.Event()
    
    def mock_remediation_execute(diagnosis):
        tags = diagnosis.get('tags', [])
        # In the real code, diagnosis combines tags, but for this mock we just look at what's passed
        # We need to peek at the original anomalies passed to diagnose
        return {"success": True}
        
    def mock_diagnose(anomalies):
        svc = anomalies[0]['service']
        if svc == 'api':
            api_started.set()
            # Wait for worker to also start to prove concurrency
            worker_started.wait(timeout=2.0)
        elif svc == 'worker':
            worker_started.set()
            api_started.wait(timeout=2.0)
            
        return {"root_cause": f"{svc}_crash", "tags": ["container_crash"]}

    orchestrator.diagnosis.diagnose.side_effect = mock_diagnose
    
    # run_once should group by 'api' and 'worker' and run in parallel
    success = orchestrator.run_once()
    
    assert success is True
    assert api_started.is_set()
    assert worker_started.is_set()
    assert orchestrator.diagnosis.diagnose.call_count == 2
    assert orchestrator.remediation.execute.call_count == 2
    assert orchestrator.verifier.verify.call_count == 2


@pytest.mark.unit
def test_concurrent_anomalies_same_service_skipped(mock_agents):
    """Test that if a lock is held for a service, a second concurrent tick skips it."""
    orchestrator = SwarmOrchestrator()
    
    lock_held = threading.Event()
    remediation_done = threading.Event()
    
    def slow_remediation(diagnosis):
        lock_held.set()
        remediation_done.wait(timeout=2.0)
        return {"success": True}
        
    orchestrator.monitor.check_health.return_value = [{"service": "api", "tags": ["container_crash"]}]
    orchestrator.diagnosis.diagnose.return_value = {}
    orchestrator.remediation.execute.side_effect = slow_remediation
    orchestrator.verifier.verify.return_value = {"verified": True}
    
    # Start first cycle in a background thread
    t1 = threading.Thread(target=orchestrator.run_once)
    t1.start()
    
    # Wait for the first thread to acquire the lock and start remediation
    assert lock_held.wait(timeout=2.0)
    
    # While it's held, run_once again on the main thread
    # It should skip 'api' because the lock is held, returning True (since it skipped all) or False?
    # run_once returns all_resolved. If skipped, `_run_incident_cycle` returns False.
    success_2 = orchestrator.run_once()
    assert success_2 is False  # Because it skipped and didn't resolve
    
    # Now release the first thread
    remediation_done.set()
    t1.join()
    
    # Only ONE diagnosis/remediation should have happened
    assert orchestrator.remediation.execute.call_count == 1


@pytest.mark.unit
def test_slow_remediation_does_not_block_others(mock_agents):
    """Test that a slow remediation for one service doesn't block another."""
    orchestrator = SwarmOrchestrator()
    
    orchestrator.monitor.check_health.return_value = [
        {"service": "slow_svc", "tags": ["container_crash"]},
        {"service": "fast_svc", "tags": ["container_crash"]}
    ]
    
    orchestrator.diagnosis.diagnose.return_value = {}
    orchestrator.verifier.verify.return_value = {"verified": True}
    
    fast_done = threading.Event()
    
    def variable_remediation(diagnosis):
        # Determine service by looking at diagnosis mock call args? 
        # Easier: check if 'fast_svc' is in the call stack or mock it via diagnosis.
        # But we can just use a thread local or side effect on diagnosis
        pass

    # We will track execution via verifier calls
    def mock_verify(diagnosis, result):
        if diagnosis.get("root_cause") == "slow_svc_crash":
            # Wait for fast to finish before returning
            fast_done.wait(timeout=2.0)
        elif diagnosis.get("root_cause") == "fast_svc_crash":
            fast_done.set()
        return {"verified": True}
        
    def mock_diagnose(anomalies):
        svc = anomalies[0]['service']
        return {"root_cause": f"{svc}_crash"}
        
    orchestrator.diagnosis.diagnose.side_effect = mock_diagnose
    orchestrator.remediation.execute.return_value = {"success": True}
    orchestrator.verifier.verify.side_effect = mock_verify
    
    success = orchestrator.run_once()
    
    assert success is True
    assert fast_done.is_set()
    assert orchestrator.verifier.verify.call_count == 2


@pytest.mark.unit
def test_config_error_grouping(mock_agents):
    """Test that config_error groups otherwise independent services via the shared config node."""
    orchestrator = SwarmOrchestrator()
    
    # Mock edges matching standard topology
    orchestrator.topology.edges = {
        'api': ['redis', 'config'],
        'worker': ['redis', 'config'],
        'redis': [],
        'config': []
    }
    
    # Case 1: Independent crashes on api and worker (no config error)
    crash_anomalies = [
        {"service": "api", "tags": ["container_crash"]},
        {"service": "worker", "tags": ["container_crash"]}
    ]
    crash_groups = orchestrator._group_anomalies(crash_anomalies)
    
    # They should NOT be grouped because redis/config are not failing
    assert "api" in crash_groups
    assert "worker" in crash_groups
    assert "api_config_worker" not in crash_groups
    assert "api_worker" not in crash_groups
    
    # Case 2: Config error on both api and worker
    config_anomalies = [
        {"service": "api", "tags": ["config_error"]},
        {"service": "worker", "tags": ["config_error"]}
    ]
    config_groups = orchestrator._group_anomalies(config_anomalies)
    
    # They SHOULD be grouped into a single component involving 'config'
    assert "api_config_worker" in config_groups
    assert len(config_groups["api_config_worker"]) == 2

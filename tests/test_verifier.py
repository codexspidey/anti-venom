import pytest
from unittest.mock import patch, MagicMock
from agents.verifier import VerifierAgent
from agents.memory import IncidentMemory

@pytest.fixture
def mock_monitor():
    monitor = MagicMock()
    return monitor

@pytest.fixture
def verifier(mock_monitor, memory):
    return VerifierAgent(monitor=mock_monitor, memory=memory, cooldown=0)

@pytest.mark.unit
@patch('agents.verifier.time.sleep')
def test_verify_success(mock_sleep, verifier, mock_monitor, memory):
    mock_monitor.check_health.return_value = []
    
    diagnosis = {'symptoms': ['high latency'], 'root_cause': 'db overload'}
    remediation_result = {'success': True, 'actions_executed': ['restart_redis'], 'duration_seconds': 5.0}
    
    result = verifier.verify(diagnosis, remediation_result)
    
    assert result['verified'] is True
    assert result['incident_record']['outcome'] == 'resolved'
    
    recent_incidents = memory.get_recent(1)
    assert len(recent_incidents) == 1
    assert recent_incidents[0]['outcome'] == 'resolved'

@pytest.mark.unit
@patch('agents.verifier.time.sleep')
def test_verify_failure(mock_sleep, verifier, mock_monitor, memory):
    mock_monitor.check_health.return_value = [{'message': 'latency still high', 'tags': ['tag1']}]
    
    diagnosis = {'symptoms': ['high latency'], 'tags': ['tag1']}
    remediation_result = {'success': True}
    
    result = verifier.verify(diagnosis, remediation_result)
    
    assert result['verified'] is False
    assert result['incident_record']['outcome'] == 'failed'
    assert 'latency still high' in result['remaining_issues']
    
    recent_incidents = memory.get_recent(1)
    assert len(recent_incidents) == 1
    assert recent_incidents[0]['outcome'] == 'failed'

@pytest.mark.unit
@patch('agents.verifier.time.sleep')
def test_incident_record_structure(mock_sleep, verifier, mock_monitor):
    mock_monitor.check_health.return_value = []
    
    diagnosis = {'symptoms': ['A'], 'tags': ['B'], 'root_cause': 'C'}
    remediation_result = {'actions_executed': ['D'], 'success': True, 'duration_seconds': 10.0}
    
    result = verifier.verify(diagnosis, remediation_result)
    record = result['incident_record']
    
    assert 'symptoms' in record
    assert 'tags' in record
    assert 'root_cause' in record
    assert 'actions_taken' in record
    assert 'outcome' in record
    assert 'resolution_time_seconds' in record
    assert 'notes' in record
    
    assert record['symptoms'] == ['A']
    assert record['tags'] == ['B']
    assert record['root_cause'] == 'C'
    assert record['actions_taken'] == ['D']

@pytest.mark.unit
@patch('agents.verifier.time.sleep')
def test_cooldown_wait(mock_sleep, mock_monitor, memory):
    v = VerifierAgent(monitor=mock_monitor, memory=memory, cooldown=42)
    mock_monitor.check_health.return_value = []
    
    v.verify({}, {})
    mock_sleep.assert_called_once_with(42)

@pytest.mark.unit
@patch('agents.verifier.time.sleep')
def test_incident_stored_in_memory(mock_sleep, verifier, mock_monitor, memory):
    mock_monitor.check_health.return_value = []
    diagnosis = {}
    
    verifier.verify(diagnosis, {})
    
    assert len(memory.get_recent(10)) > 0

@pytest.mark.unit
@patch('agents.verifier.time.sleep')
def test_diagnosis_gets_incident_id(mock_sleep, verifier, mock_monitor):
    mock_monitor.check_health.return_value = []
    diagnosis = {}
    
    verifier.verify(diagnosis, {})
    
    assert 'incident_id' in diagnosis
    assert diagnosis['incident_id'] is not None

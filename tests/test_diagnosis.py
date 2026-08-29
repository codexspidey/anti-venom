import pytest
from unittest.mock import Mock, MagicMock
from agents.diagnosis import DiagnosisAgent
from agents.memory import IncidentMemory

@pytest.mark.unit
def test_empty_anomalies(memory):
    agent = DiagnosisAgent(memory=memory, llm_client=None)
    assert agent.diagnose([]) == {}

@pytest.mark.unit
def test_container_crash_api(memory, anomaly_container_crash):
    agent = DiagnosisAgent(memory=memory, llm_client=None)
    result = agent.diagnose([anomaly_container_crash])
    assert result.get('root_cause') == 'container_crash'
    assert 'restart_container:api' in result.get('recommended_actions', [])
    assert result.get('confidence') == 0.8

@pytest.mark.unit
def test_container_crash_worker(memory):
    anomaly = {
        'type': 'container_crash',
        'service': 'worker',
        'tags': ['container_crash'],
        'message': 'Worker container exited'
    }
    agent = DiagnosisAgent(memory=memory, llm_client=None)
    result = agent.diagnose([anomaly])
    assert result.get('root_cause') == 'container_crash'
    assert 'restart_container:worker' in result.get('recommended_actions', [])
    assert result.get('confidence') == 0.8

@pytest.mark.unit
def test_redis_down(memory, anomaly_redis_down):
    agent = DiagnosisAgent(memory=memory, llm_client=None)
    result = agent.diagnose([anomaly_redis_down])
    assert result.get('root_cause') == 'dependency_failure_redis'
    assert 'restart_redis' in result.get('recommended_actions', [])
    assert 'wait_and_verify' in result.get('recommended_actions', [])
    assert result.get('confidence') == 0.9

@pytest.mark.unit
def test_redis_down_with_container_crash(memory, anomaly_redis_down, anomaly_container_crash):
    agent = DiagnosisAgent(memory=memory, llm_client=None)
    # Redis down takes priority over container crash
    result = agent.diagnose([anomaly_redis_down, anomaly_container_crash])
    assert result.get('root_cause') == 'dependency_failure_redis'
    assert result.get('root_cause') != 'container_crash'
    assert 'restart_redis' in result.get('recommended_actions', [])
    assert result.get('confidence') == 0.9

@pytest.mark.unit
def test_config_error(memory, anomaly_config_error):
    agent = DiagnosisAgent(memory=memory, llm_client=None)
    result = agent.diagnose([anomaly_config_error])
    assert result.get('root_cause') == 'config_corruption'
    actions = result.get('recommended_actions', [])
    assert 'restore_config' in actions
    assert 'recreate_container:api' in actions
    assert 'restart_container:api' not in actions

@pytest.mark.unit
def test_unknown_failure(memory):
    anomaly = {
        'type': 'unknown_type',
        'service': 'api',
        'tags': ['some_unknown'],
        'message': 'Something happened'
    }
    agent = DiagnosisAgent(memory=memory, llm_client=None)
    result = agent.diagnose([anomaly])
    assert result.get('root_cause') == 'unknown'
    assert result.get('confidence') == 0.5

@pytest.mark.unit
def test_memory_augmentation(seeded_memory, anomaly_container_crash):
    agent = DiagnosisAgent(memory=seeded_memory, llm_client=None)
    result = agent.diagnose([anomaly_container_crash])
    assert result.get('confidence') > 0.8
    assert len(result.get('similar_incidents', [])) > 0
    # Assuming seeded memory has some actions taken
    assert len(result.get('recommended_actions', [])) > 0

@pytest.mark.unit
def test_memory_no_match(memory, anomaly_container_crash):
    agent = DiagnosisAgent(memory=memory, llm_client=None)
    result = agent.diagnose([anomaly_container_crash])
    assert result.get('confidence') == 0.8
    assert len(result.get('similar_incidents', [])) == 0

@pytest.mark.unit
def test_actions_deduplicated(seeded_memory, anomaly_container_crash):
    # Setup an anomaly and memory condition that would cause duplicate actions
    agent = DiagnosisAgent(memory=seeded_memory, llm_client=None)
    
    # Mocking memory retrieve_similar to ensure we get duplicates
    seeded_memory.retrieve_similar = MagicMock(return_value=[{
        'id': 'incident-1',
        'actions_taken': ['restart_container:api']
    }])
    
    result = agent.diagnose([anomaly_container_crash])
    actions = result.get('recommended_actions', [])
    
    # Verify no duplicates
    assert len(actions) == len(set(actions))
    assert 'restart_container:api' in actions

@pytest.mark.unit
def test_service_extracted_from_anomaly_not_tags(memory):
    anomaly = {
        'type': 'dependency_failure',
        'service': 'api',
        'tags': ['container_crash', 'redis_down', 'dependency_failure'],
        'message': 'Failed to connect to redis'
    }
    agent = DiagnosisAgent(memory=memory, llm_client=None)
    result = agent.diagnose([anomaly])
    actions = result.get('recommended_actions', [])
    assert 'restart_container:api' in actions
    # tags contain 'redis_down' so it does redis specific things
    # but the service should be parsed as 'api' not 'redis_down'
    assert any('api' in action for action in actions)

@pytest.mark.unit
def test_llm_client_not_set(memory, anomaly_container_crash):
    agent = DiagnosisAgent(memory=memory, llm_client=None)
    result = agent.diagnose([anomaly_container_crash])
    assert result.get('root_cause') == 'container_crash'

@pytest.mark.unit
def test_llm_client_failure_fallback(memory, anomaly_container_crash):
    mock_llm_client = MagicMock()
    mock_llm_client.chat.completions.create.side_effect = Exception("API Error")
    
    agent = DiagnosisAgent(memory=memory, llm_client=mock_llm_client)
    result = agent.diagnose([anomaly_container_crash])
    
    assert result.get('root_cause') == 'container_crash'
    assert 'API Error' not in result.get('reasoning')
    assert 'Rule-based analysis applied.' in result.get('reasoning')

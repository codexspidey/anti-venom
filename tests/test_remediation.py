import os
import subprocess
from unittest.mock import patch, call
import pytest
from agents.remediation import RemediationAgent

@pytest.fixture
def agent():
    return RemediationAgent(compose_project='test_project', compose_file='test-compose.yml')

@pytest.mark.unit
@patch('agents.remediation.subprocess.run')
def test_restart_container_success(mock_run, agent):
    mock_run.return_value.stdout = "restarted"
    diagnosis = {'recommended_actions': ['restart_container:api']}
    
    result = agent.execute(diagnosis)
    
    mock_run.assert_called_once_with(
        ['docker', 'compose', '-p', 'test_project', '-f', 'test-compose.yml', 'restart', 'api'],
        check=True, capture_output=True, text=True, timeout=30
    )
    assert result['success'] is True
    assert 'restart_container:api' in result['actions_executed']

@pytest.mark.unit
@patch('agents.remediation.subprocess.run')
def test_recreate_container_success(mock_run, agent):
    mock_run.return_value.stdout = "recreated"
    diagnosis = {'recommended_actions': ['recreate_container:api']}
    
    result = agent.execute(diagnosis)
    
    mock_run.assert_called_once_with(
        ['docker', 'compose', '-p', 'test_project', '-f', 'test-compose.yml', 'up', '-d', '--force-recreate', 'api'],
        check=True, capture_output=True, text=True, timeout=30
    )
    assert result['success'] is True
    assert 'recreate_container:api' in result['actions_executed']

@pytest.mark.unit
@patch('agents.remediation.subprocess.run')
def test_restart_redis_success(mock_run, agent):
    mock_run.return_value.stdout = "redis restarted"
    diagnosis = {'recommended_actions': ['restart_redis']}
    
    result = agent.execute(diagnosis)
    
    mock_run.assert_called_once_with(
        ['docker', 'compose', '-p', 'test_project', '-f', 'test-compose.yml', 'restart', 'redis'],
        check=True, capture_output=True, text=True, timeout=30
    )
    assert result['success'] is True
    assert 'restart_redis' in result['actions_executed']

@pytest.mark.unit
def test_restore_config_success(monkeypatch, tmp_path, agent):
    monkeypatch.chdir(tmp_path)
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    
    backup_file = config_dir / ".env.backup"
    backup_file.write_text("BACKUP=true")
    
    env_file = config_dir / ".env"
    env_file.write_text("CORRUPTED=true")
    
    diagnosis = {'recommended_actions': ['restore_config']}
    result = agent.execute(diagnosis)
    
    assert result['success'] is True
    assert 'restore_config' in result['actions_executed']
    assert env_file.read_text() == "BACKUP=true"

@pytest.mark.unit
def test_restore_config_missing_backup(monkeypatch, tmp_path, agent):
    monkeypatch.chdir(tmp_path)
    
    diagnosis = {'recommended_actions': ['restore_config']}
    result = agent.execute(diagnosis)
    
    assert result['success'] is False
    # No actions succeeded completely, but it should be recorded as failed in details

@pytest.mark.unit
@patch('agents.remediation.time.sleep')
def test_wait_and_verify(mock_sleep, agent):
    diagnosis = {'recommended_actions': ['wait_and_verify']}
    result = agent.execute(diagnosis)
    
    mock_sleep.assert_called_once_with(10)
    assert result['success'] is True
    assert 'wait_and_verify' in result['actions_executed']

@pytest.mark.unit
def test_unknown_action(agent):
    diagnosis = {'recommended_actions': ['unknown_action']}
    result = agent.execute(diagnosis)
    
    assert result['success'] is False
    assert any("Failed: unknown_action" in detail for detail in result['details'])

@pytest.mark.unit
@patch('agents.remediation.subprocess.run')
def test_subprocess_timeout(mock_run, agent):
    mock_run.side_effect = subprocess.TimeoutExpired(cmd="docker", timeout=30)
    diagnosis = {'recommended_actions': ['restart_redis']}
    
    result = agent.execute(diagnosis)
    
    assert result['success'] is False
    assert any("Command timed out" in str(detail) or "Failed" in detail for detail in result['details'])

@pytest.mark.unit
@patch('agents.remediation.subprocess.run')
def test_subprocess_error(mock_run, agent):
    mock_run.side_effect = subprocess.CalledProcessError(returncode=1, cmd="docker", stderr="error")
    diagnosis = {'recommended_actions': ['restart_redis']}
    
    result = agent.execute(diagnosis)
    
    assert result['success'] is False
    assert any("Failed" in detail for detail in result['details'])

@pytest.mark.unit
def test_dry_run_mode(monkeypatch):
    monkeypatch.setenv("DRY_RUN", "true")
    agent = RemediationAgent(compose_project='test')
    
    diagnosis = {'recommended_actions': ['restart_redis', 'restart_container:api']}
    result = agent.execute(diagnosis)
    
    assert result['success'] is True
    assert result['actions_executed'] == ['restart_redis', 'restart_container:api']
    assert all("Dry run skipped" in detail for detail in result['details'])

@pytest.mark.unit
@patch('agents.remediation.subprocess.run')
def test_action_failure_stops_remaining(mock_run, agent):
    # First succeeds, second fails
    mock_run.side_effect = [
        subprocess.CompletedProcess(args=['docker'], returncode=0, stdout="ok"),
        subprocess.CalledProcessError(returncode=1, cmd="docker", stderr="error")
    ]
    
    diagnosis = {'recommended_actions': ['restart_container:api', 'restart_redis', 'wait_and_verify']}
    result = agent.execute(diagnosis)
    
    assert result['success'] is False
    # Only 2 actions should have been attempted
    assert len(result['actions_executed']) == 2
    assert 'wait_and_verify' not in result['actions_executed']
    assert mock_run.call_count == 2

@pytest.mark.unit
def test_execute_empty_actions(agent):
    diagnosis = {'recommended_actions': []}
    result = agent.execute(diagnosis)
    
    assert result['success'] is True
    assert result['actions_executed'] == []

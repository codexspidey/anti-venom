import pytest
from unittest.mock import patch, MagicMock
import socket
import requests
from agents.monitor import MonitorAgent

def side_effect_healthy(url, *args, **kwargs):
    response = MagicMock()
    response.status_code = 200
    if url == 'http://localhost:8000/health':
        response.json.return_value = {"status": "healthy", "redis": True}
    return response

@pytest.mark.unit
@patch('agents.monitor.docker.DockerClient')
@patch('agents.monitor.requests.get')
@patch('agents.monitor.socket.socket')
def test_all_healthy(mock_socket, mock_requests_get, mock_docker_class, mock_docker_client):
    mock_docker_class.return_value = mock_docker_client
    mock_requests_get.side_effect = side_effect_healthy
    
    mock_socket_instance = MagicMock()
    mock_socket_instance.connect_ex.return_value = 0
    mock_socket.return_value.__enter__.return_value = mock_socket_instance
    
    agent = MonitorAgent()
    agent.docker_client = mock_docker_client
    
    anomalies = agent.check_health()
    assert len(anomalies) == 0

@pytest.mark.unit
@patch('agents.monitor.docker.DockerClient')
@patch('agents.monitor.requests.get')
@patch('agents.monitor.socket.socket')
def test_container_crashed(mock_socket, mock_requests_get, mock_docker_class, mock_docker_client):
    mock_requests_get.side_effect = side_effect_healthy
    
    mock_socket_instance = MagicMock()
    mock_socket_instance.connect_ex.return_value = 0
    mock_socket.return_value.__enter__.return_value = mock_socket_instance
    
    # containers: 0 is api, 1 is worker, 2 is redis
    mock_docker_client.containers.list.return_value[0].status = 'exited'
    
    agent = MonitorAgent()
    agent.docker_client = mock_docker_client
    
    anomalies = agent.check_health()
    assert len(anomalies) == 1
    assert anomalies[0]['type'] == 'container_crash'
    assert anomalies[0]['service'] == 'api'
    assert 'container_crash' in anomalies[0]['tags']

@pytest.mark.unit
@patch('agents.monitor.docker.DockerClient')
@patch('agents.monitor.requests.get')
@patch('agents.monitor.socket.socket')
def test_redis_socket_down(mock_socket, mock_requests_get, mock_docker_class, mock_docker_client):
    mock_requests_get.side_effect = side_effect_healthy
    
    mock_socket_instance = MagicMock()
    mock_socket_instance.connect_ex.return_value = 1
    mock_socket.return_value.__enter__.return_value = mock_socket_instance
    
    agent = MonitorAgent()
    agent.docker_client = mock_docker_client
    
    anomalies = agent.check_health()
    assert len(anomalies) == 1
    assert anomalies[0]['type'] == 'dependency_failure'
    assert set(['redis_down', 'dependency_failure']).issubset(set(anomalies[0]['tags']))

@pytest.mark.unit
@patch('agents.monitor.docker.DockerClient')
@patch('agents.monitor.requests.get')
@patch('agents.monitor.socket.socket')
def test_api_returns_degraded_redis_up(mock_socket, mock_requests_get, mock_docker_class, mock_docker_client):
    def side_effect_degraded(url, *args, **kwargs):
        response = MagicMock()
        response.status_code = 200
        if url == 'http://localhost:8000/health':
            response.json.return_value = {"status": "degraded", "redis": False}
        return response
        
    mock_requests_get.side_effect = side_effect_degraded
    
    mock_socket_instance = MagicMock()
    mock_socket_instance.connect_ex.return_value = 0
    mock_socket.return_value.__enter__.return_value = mock_socket_instance
    
    agent = MonitorAgent()
    agent.docker_client = mock_docker_client
    
    anomalies = agent.check_health()
    assert len(anomalies) == 1
    assert 'config_error' in anomalies[0]['tags']
    assert 'api_degraded' in anomalies[0]['tags']
    assert 'dependency_failure' not in anomalies[0]['tags']

@pytest.mark.unit
@patch('agents.monitor.docker.DockerClient')
@patch('agents.monitor.requests.get')
@patch('agents.monitor.socket.socket')
def test_api_returns_degraded_redis_down(mock_socket, mock_requests_get, mock_docker_class, mock_docker_client):
    def side_effect_degraded(url, *args, **kwargs):
        response = MagicMock()
        response.status_code = 200
        if url == 'http://localhost:8000/health':
            response.json.return_value = {"status": "degraded", "redis": False}
        return response
        
    mock_requests_get.side_effect = side_effect_degraded
    
    mock_socket_instance = MagicMock()
    mock_socket_instance.connect_ex.return_value = 1
    mock_socket.return_value.__enter__.return_value = mock_socket_instance
    
    agent = MonitorAgent()
    agent.docker_client = mock_docker_client
    
    anomalies = agent.check_health()
    assert len(anomalies) == 2
    api_anomaly = [a for a in anomalies if a['service'] == 'api'][0]
    assert 'dependency_failure' in api_anomaly['tags']
    assert 'config_error' not in api_anomaly['tags']

@pytest.mark.unit
@patch('agents.monitor.docker.DockerClient')
@patch('agents.monitor.requests.get')
@patch('agents.monitor.socket.socket')
def test_api_unreachable(mock_socket, mock_requests_get, mock_docker_class, mock_docker_client):
    def side_effect_api_fail(url, *args, **kwargs):
        if url == 'http://localhost:8000/health':
            raise requests.exceptions.ConnectionError("API down")
        response = MagicMock()
        response.status_code = 200
        return response
        
    mock_requests_get.side_effect = side_effect_api_fail
    
    mock_socket_instance = MagicMock()
    mock_socket_instance.connect_ex.return_value = 0
    mock_socket.return_value.__enter__.return_value = mock_socket_instance
    
    agent = MonitorAgent()
    agent.docker_client = mock_docker_client
    
    anomalies = agent.check_health()
    assert len(anomalies) == 1
    assert 'api_unreachable' in anomalies[0]['tags']

@pytest.mark.unit
@patch('agents.monitor.docker.DockerClient')
@patch('agents.monitor.requests.get')
@patch('agents.monitor.socket.socket')
def test_worker_unreachable(mock_socket, mock_requests_get, mock_docker_class, mock_docker_client):
    def side_effect_worker_fail(url, *args, **kwargs):
        if url == 'http://localhost:8001/':
            raise requests.exceptions.ConnectionError("Worker down")
        response = MagicMock()
        response.status_code = 200
        if url == 'http://localhost:8000/health':
            response.json.return_value = {"status": "healthy", "redis": True}
        return response
        
    mock_requests_get.side_effect = side_effect_worker_fail
    
    mock_socket_instance = MagicMock()
    mock_socket_instance.connect_ex.return_value = 0
    mock_socket.return_value.__enter__.return_value = mock_socket_instance
    
    agent = MonitorAgent()
    agent.docker_client = mock_docker_client
    
    anomalies = agent.check_health()
    assert len(anomalies) == 1
    assert 'worker_unreachable' in anomalies[0]['tags']

@pytest.mark.unit
@patch('agents.monitor.docker.DockerClient')
def test_docker_client_init_failure(mock_docker_class):
    mock_docker_class.side_effect = Exception("Docker not running")
    agent = MonitorAgent()
    anomalies = agent.check_health()
    assert len(anomalies) == 0
    assert agent.docker_client is None

@pytest.mark.unit
@patch('agents.monitor.docker.DockerClient')
def test_get_container_logs_success(mock_docker_class, mock_docker_client):
    agent = MonitorAgent()
    agent.docker_client = mock_docker_client
    
    container = MagicMock()
    container.logs.return_value = b'log line 1\nlog line 2'
    mock_docker_client.containers.list.return_value = [container]
    
    logs = agent.get_container_logs('api')
    assert logs == 'log line 1\nlog line 2'

@pytest.mark.unit
@patch('agents.monitor.docker.DockerClient')
def test_get_container_logs_no_container(mock_docker_class, mock_docker_client):
    agent = MonitorAgent()
    agent.docker_client = mock_docker_client
    
    mock_docker_client.containers.list.return_value = []
    
    logs = agent.get_container_logs('unknown_service')
    assert logs == 'No container found for service unknown_service.'

@pytest.mark.unit
@patch('agents.monitor.docker.DockerClient')
@patch('agents.monitor.requests.get')
@patch('agents.monitor.socket.socket')
def test_prometheus_unreachable_no_crash(mock_socket, mock_requests_get, mock_docker_class, mock_docker_client):
    def side_effect_prometheus_fail(url, *args, **kwargs):
        if url == 'http://localhost:9090/api/v1/query?query=up':
            raise requests.exceptions.ConnectionError("Prometheus down")
        response = MagicMock()
        response.status_code = 200
        if url == 'http://localhost:8000/health':
            response.json.return_value = {"status": "healthy", "redis": True}
        return response
        
    mock_requests_get.side_effect = side_effect_prometheus_fail
    
    mock_socket_instance = MagicMock()
    mock_socket_instance.connect_ex.return_value = 0
    mock_socket.return_value.__enter__.return_value = mock_socket_instance
    
    agent = MonitorAgent()
    agent.docker_client = mock_docker_client
    
    anomalies = agent.check_health()
    assert len(anomalies) == 0

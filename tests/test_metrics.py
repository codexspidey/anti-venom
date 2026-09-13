import pytest
from agents.metrics import MetricsCollector

@pytest.mark.unit
def test_counter_increment():
    collector = MetricsCollector()
    collector.inc_incidents_detected("web", "db_timeout")
    collector.inc_incidents_detected("web", "db_timeout")
    
    output = collector.render()
    assert 'incidents_detected_total{service_group="web",root_cause="db_timeout"} 2' in output

@pytest.mark.unit
def test_histogram_observation():
    collector = MetricsCollector()
    collector.observe_remediation_duration("api", 2.5)
    collector.observe_remediation_duration("api", 15.0)
    
    output = collector.render()
    assert 'remediation_duration_seconds_bucket{service_group="api",le="1.0"} 0' in output
    assert 'remediation_duration_seconds_bucket{service_group="api",le="5.0"} 1' in output
    assert 'remediation_duration_seconds_bucket{service_group="api",le="30.0"} 2' in output
    assert 'remediation_duration_seconds_bucket{service_group="api",le="+Inf"} 2' in output
    assert 'remediation_duration_seconds_sum{service_group="api"} 17.5' in output
    assert 'remediation_duration_seconds_count{service_group="api"} 2' in output

@pytest.mark.unit
def test_gauge_set():
    collector = MetricsCollector()
    collector.set_active_incidents(5)
    collector.set_memory_total(100)
    collector.set_memory_mttr(45.5)
    
    output = collector.render()
    assert 'active_incidents 5' in output
    assert 'memory_total 100' in output
    assert 'memory_mttr 45.5' in output

@pytest.mark.unit
def test_render_prometheus_format():
    collector = MetricsCollector()
    collector.inc_incidents_resolved("frontend")
    
    output = collector.render()
    assert '# HELP incidents_resolved_total Total number of resolved incidents' in output
    assert '# TYPE incidents_resolved_total counter' in output
    assert 'incidents_resolved_total{service_group="frontend"} 1' in output

@pytest.mark.unit
def test_circuit_breaker_state_mapping():
    collector = MetricsCollector()
    collector.set_circuit_breaker_state("db", "closed")
    collector.set_circuit_breaker_state("cache", "open")
    collector.set_circuit_breaker_state("api", "half_open")
    
    output = collector.render()
    assert 'circuit_breaker_state{service_group="db"} 0' in output
    assert 'circuit_breaker_state{service_group="cache"} 1' in output
    assert 'circuit_breaker_state{service_group="api"} 2' in output

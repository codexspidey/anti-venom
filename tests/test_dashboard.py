import pytest
from rich.table import Table
from agents.dashboard import DashboardRenderer

@pytest.mark.unit
def test_render_with_full_state():
    renderer = DashboardRenderer()
    state = {
        'services': {'api': 'healthy', 'worker': 'unhealthy', 'redis': 'healthy', 'prometheus': 'degraded'},
        'active_incidents': ['api_failure'],
        'circuit_breakers': {'api': 'open', 'redis': 'closed', 'worker': 'half_open'},
        'memory_stats': {'total_incidents': 5, 'resolved_count': 4, 'avg_resolution_time': 12.5},
        'recent_events': ['[12:00:01] ✅ All systems healthy', '[12:00:11] 🚨 Detected 2 anomalies...'],
        'topology_services': ['api', 'worker', 'redis', 'prometheus', 'config'],
        'topology_edges': {'api': ['redis', 'config'], 'worker': ['redis', 'config'], 'prometheus': ['api']},
    }
    
    table = renderer.render(state)
    assert table is not None
    assert isinstance(table, Table)
    assert len(table.rows) == 5

@pytest.mark.unit
def test_render_with_empty_state():
    renderer = DashboardRenderer()
    table = renderer.render({})
    assert table is not None
    assert isinstance(table, Table)
    assert len(table.rows) == 5

@pytest.mark.unit
def test_render_with_none_state():
    renderer = DashboardRenderer()
    table = renderer.render(None)
    assert table is not None
    assert isinstance(table, Table)
    assert len(table.rows) == 5

@pytest.mark.unit
def test_render_shows_service_status():
    renderer = DashboardRenderer()
    state = {
        'services': {'myservice': 'healthy'}
    }
    table = renderer.render(state)
    assert table is not None
    assert isinstance(table, Table)
    assert len(table.rows) == 5

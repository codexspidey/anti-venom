"""Unit tests for agents.topology.ServiceTopology."""
import os
import pytest
from agents.topology import ServiceTopology


@pytest.fixture
def compose_file(tmp_path):
    """Write a minimal docker-compose.yml for testing."""
    content = """
services:
  redis:
    image: redis:7-alpine
  api:
    build: ./app/api
    env_file: ./config/.env
    depends_on:
      redis:
        condition: service_healthy
  worker:
    build: ./app/worker
    env_file:
      - ./config/.env
    depends_on:
      redis:
        condition: service_healthy
  prometheus:
    image: prom/prometheus
    depends_on:
      - api
"""
    path = tmp_path / 'docker-compose.yml'
    path.write_text(content)
    return str(path)


@pytest.fixture
def topology(compose_file):
    return ServiceTopology(compose_file=compose_file)


# ------------------------------------------------------------------
# Parsing tests
# ------------------------------------------------------------------

@pytest.mark.unit
def test_parses_all_services(topology):
    services = topology.all_services()
    assert services == ['api', 'config', 'prometheus', 'redis', 'worker']


@pytest.mark.unit
def test_parses_depends_on_dict(topology):
    """api depends_on redis as a dict with condition, and env_file config."""
    deps = topology.get_dependencies('api')
    assert 'redis' in deps
    assert 'config' in deps


@pytest.mark.unit
def test_parses_depends_on_list(topology):
    """prometheus depends_on api as a plain list."""
    assert topology.get_dependencies('prometheus') == ['api']


@pytest.mark.unit
def test_leaf_service_has_no_dependencies(topology):
    assert topology.get_dependencies('redis') == []


@pytest.mark.unit
def test_get_dependents(topology):
    assert sorted(topology.get_dependents('redis')) == ['api', 'worker']
    assert topology.get_dependents('api') == ['prometheus']
    assert topology.get_dependents('prometheus') == []


@pytest.mark.unit
def test_fallback_when_file_missing():
    topo = ServiceTopology(compose_file='/nonexistent/docker-compose.yml')
    # Should fall back to hardcoded defaults
    assert 'api' in topo.services
    assert 'redis' in topo.services
    assert 'config' in topo.services
    assert topo.get_dependencies('api') == ['redis', 'config']


# ------------------------------------------------------------------
# Mermaid rendering tests
# ------------------------------------------------------------------

@pytest.mark.unit
def test_mermaid_output_starts_with_graph_td(topology):
    output = topology.render_mermaid()
    assert output.startswith('graph TD')


@pytest.mark.unit
def test_mermaid_contains_edges(topology):
    output = topology.render_mermaid()
    assert 'api["api"] --> redis["redis"]' in output
    assert 'worker["worker"] --> redis["redis"]' in output
    assert 'prometheus["prometheus"] --> api["api"]' in output


@pytest.mark.unit
def test_mermaid_highlights_root_cause(topology):
    output = topology.render_mermaid(root_cause_services=['redis'])
    assert 'style redis fill:#d32f2f' in output


@pytest.mark.unit
def test_mermaid_highlights_affected(topology):
    output = topology.render_mermaid(
        root_cause_services=['redis'],
        affected_services=['api', 'worker'],
    )
    assert 'style redis fill:#d32f2f' in output
    assert 'style api fill:#f57c00' in output
    assert 'style worker fill:#f57c00' in output


@pytest.mark.unit
def test_mermaid_affected_not_duplicated_with_root_cause(topology):
    """If a service is in both root_cause and affected, it should only get
    root_cause styling (red), not affected (amber)."""
    output = topology.render_mermaid(
        root_cause_services=['redis'],
        affected_services=['redis', 'api'],
    )
    # redis should appear as root cause style, not affected
    lines = output.split('\n')
    redis_styles = [l for l in lines if 'style redis' in l]
    assert len(redis_styles) == 1
    assert '#d32f2f' in redis_styles[0]


@pytest.mark.unit
def test_mermaid_no_highlights_when_empty(topology):
    output = topology.render_mermaid()
    assert 'style' not in output


# ------------------------------------------------------------------
# Integration with reporter (topology in report)
# ------------------------------------------------------------------

@pytest.mark.unit
def test_report_includes_topology_section(topology):
    from agents.reporter import ReportGenerator
    reporter = ReportGenerator(reports_dir='/tmp', topology=topology)
    report = reporter.generate(
        anomalies=[{
            'service': 'redis', 'severity': 'critical',
            'message': 'Redis down', 'tags': ['redis_down', 'dependency_failure'],
        }],
        diagnosis={'root_cause': 'dependency_failure_redis', 'confidence': 0.9},
        remediation_result={'success': True, 'actions_executed': ['restart_redis']},
        verification={'verified': True},
    )
    assert '## Topology' in report
    assert '```mermaid' in report
    assert 'graph TD' in report
    # Redis should be highlighted as root cause
    assert 'style redis fill:#d32f2f' in report


@pytest.mark.unit
def test_report_without_topology_still_works():
    from agents.reporter import ReportGenerator
    reporter = ReportGenerator(reports_dir='/tmp', topology=None)
    report = reporter.generate(
        anomalies=[{'service': 'api', 'message': 'crash', 'severity': 'high'}],
        diagnosis={'root_cause': 'container_crash', 'confidence': 0.8},
        remediation_result={},
        verification={'verified': True},
    )
    assert '# Incident:' in report
    assert '## Topology' not in report  # No crash, just no section

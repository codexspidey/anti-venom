"""Unit tests for agents.reporter.ReportGenerator."""
import pytest
from agents.reporter import ReportGenerator


@pytest.fixture
def reporter(tmp_path):
    return ReportGenerator(reports_dir=str(tmp_path / 'reports'))


@pytest.fixture
def full_context():
    """A complete, realistic incident context for testing."""
    anomalies = [
        {
            'type': 'dependency_failure',
            'service': 'redis',
            'severity': 'critical',
            'message': 'Cannot connect to Redis on localhost:6379. Error: Port not open',
            'timestamp': '2026-08-29T12:00:00+00:00',
            'tags': ['redis_down', 'dependency_failure'],
        },
    ]
    diagnosis = {
        'incident_id': 'inc-001',
        'symptoms': ['Cannot connect to Redis on localhost:6379. Error: Port not open'],
        'tags': ['redis_down', 'dependency_failure'],
        'root_cause': 'dependency_failure_redis',
        'confidence': 0.95,
        'recommended_actions': ['restart_redis', 'wait_and_verify'],
        'similar_incidents': ['past-redis-001'],
        'reasoning': 'Rule-based analysis applied. Boosted confidence based on similar past incidents.',
    }
    remediation_result = {
        'actions_executed': ['restart_redis', 'wait_and_verify'],
        'success': True,
        'details': ['Success: restart_redis', 'Success: wait_and_verify'],
        'duration_seconds': 12.4,
    }
    verification = {
        'verified': True,
        'remaining_issues': [],
        'incident_record': {
            'symptoms': ['Cannot connect to Redis on localhost:6379. Error: Port not open'],
            'tags': ['redis_down', 'dependency_failure'],
            'root_cause': 'dependency_failure_redis',
            'actions_taken': ['restart_redis', 'wait_and_verify'],
            'outcome': 'resolved',
            'resolution_time_seconds': 27.4,
            'notes': 'Remediation success: True. Verification: resolved.',
        },
    }
    similar_incidents = [
        {
            'id': 'past-redis-001',
            'root_cause': 'dependency_failure_redis',
            'outcome': 'resolved',
            'actions_taken': ['restart_redis', 'wait_and_verify'],
            'score': 0.91,
        },
    ]
    return anomalies, diagnosis, remediation_result, verification, similar_incidents


# ------------------------------------------------------------------
# Resolved incident produces all expected sections
# ------------------------------------------------------------------

@pytest.mark.unit
def test_resolved_report_has_all_sections(reporter, full_context):
    anomalies, diagnosis, remediation, verification, similar = full_context
    report = reporter.generate(anomalies, diagnosis, remediation, verification, similar)

    assert '# Incident:' in report
    assert '## Detected Symptoms' in report
    assert '## Diagnosis' in report
    assert '## Remediation' in report
    assert '## Verification' in report
    assert '## Similar Past Incidents' in report
    assert 'UNRESOLVED' not in report


@pytest.mark.unit
def test_resolved_report_content(reporter, full_context):
    anomalies, diagnosis, remediation, verification, similar = full_context
    report = reporter.generate(anomalies, diagnosis, remediation, verification, similar)

    assert 'Redis dependency failure' in report
    assert 'redis' in report.lower()
    assert '`restart_redis`' in report
    assert 'Resolved' in report
    assert '27.4s' in report
    assert '95%' in report
    assert 'past-redis-001' in report
    assert '0.91' in report


# ------------------------------------------------------------------
# Failed/unresolved incident flags failure at the top
# ------------------------------------------------------------------

@pytest.mark.unit
def test_failed_report_flags_unresolved(reporter, full_context):
    anomalies, diagnosis, remediation, verification, similar = full_context

    verification['verified'] = False
    verification['remaining_issues'] = ['Redis still unreachable']
    verification['incident_record']['outcome'] = 'failed'

    report = reporter.generate(anomalies, diagnosis, remediation, verification, similar)

    lines = report.split('\n')
    # The UNRESOLVED banner must appear before the title
    unresolved_idx = next(i for i, l in enumerate(lines) if 'UNRESOLVED' in l)
    title_idx = next(i for i, l in enumerate(lines) if l.startswith('# Incident:'))
    assert unresolved_idx < title_idx

    assert 'NOT Resolved' in report
    assert 'Redis still unreachable' in report


# ------------------------------------------------------------------
# Zero similar past incidents produces a valid report
# ------------------------------------------------------------------

@pytest.mark.unit
def test_report_with_no_similar_incidents(reporter, full_context):
    anomalies, diagnosis, remediation, verification, _ = full_context
    diagnosis['similar_incidents'] = []

    report = reporter.generate(anomalies, diagnosis, remediation, verification, similar_incidents=[])

    assert '## Similar Past Incidents' in report
    assert 'No similar past incidents' in report
    # No crash
    assert '# Incident:' in report


# ------------------------------------------------------------------
# Defensive: missing or partial data from upstream agents
# ------------------------------------------------------------------

@pytest.mark.unit
def test_report_with_empty_diagnosis(reporter):
    report = reporter.generate(
        anomalies=[{'service': 'api', 'severity': 'high', 'message': 'down'}],
        diagnosis={},
        remediation_result={},
        verification={},
    )
    assert '# Incident:' in report
    assert 'UNRESOLVED' in report  # verified defaults to False


@pytest.mark.unit
def test_report_with_none_inputs(reporter):
    report = reporter.generate(
        anomalies=None,
        diagnosis=None,
        remediation_result=None,
        verification=None,
    )
    assert '# Incident:' in report
    assert 'No anomaly data available' in report


@pytest.mark.unit
def test_report_with_empty_anomalies(reporter):
    report = reporter.generate(
        anomalies=[],
        diagnosis={'root_cause': 'unknown', 'confidence': 0.5},
        remediation_result={'actions_executed': [], 'success': False},
        verification={'verified': False},
    )
    assert '# Incident:' in report
    assert 'No anomaly data available' in report
    assert 'No remediation actions' in report


# ------------------------------------------------------------------
# File writing
# ------------------------------------------------------------------

@pytest.mark.unit
def test_write_report_creates_file(reporter, full_context):
    anomalies, diagnosis, remediation, verification, similar = full_context
    report = reporter.generate(anomalies, diagnosis, remediation, verification, similar)
    path = reporter.write_report(report, 'redis', 'dependency_failure_redis')

    assert path.endswith('.md')
    with open(path) as f:
        content = f.read()
    assert content == report


@pytest.mark.unit
def test_write_report_filenames_unique(reporter, full_context):
    anomalies, diagnosis, remediation, verification, similar = full_context
    report = reporter.generate(anomalies, diagnosis, remediation, verification, similar)

    path1 = reporter.write_report(report, 'redis', 'dep_fail', timestamp='20260829_120000')
    path2 = reporter.write_report(report, 'api', 'crash', timestamp='20260829_120000')
    assert path1 != path2

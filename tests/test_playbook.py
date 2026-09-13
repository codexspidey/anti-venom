import pytest
import os
import yaml
from agents.playbook import PlaybookEngine, Playbook

@pytest.fixture
def temp_playbooks_dir(tmp_path):
    playbooks_dir = tmp_path / "playbooks"
    playbooks_dir.mkdir()
    
    pb1 = {
        "name": "Root Cause Playbook",
        "trigger": {
            "tags": ["some_tag"],
            "root_cause": "specific_root_cause"
        },
        "actions": ["restart", "notify"]
    }
    with open(playbooks_dir / "pb1.yml", "w") as f:
        yaml.dump(pb1, f)
        
    pb2 = {
        "name": "Tags Playbook",
        "trigger": {
            "tags": ["tag1", "tag2"],
            "root_cause": ""
        },
        "actions": ["do_something", "recreate_container:${affected_service}"]
    }
    with open(playbooks_dir / "pb2.yml", "w") as f:
        yaml.dump(pb2, f)
        
    return str(playbooks_dir)

@pytest.mark.unit
def test_load_playbooks_from_directory(temp_playbooks_dir):
    engine = PlaybookEngine(temp_playbooks_dir)
    playbooks = engine.all_playbooks()
    assert len(playbooks) == 2
    names = [p.name for p in playbooks]
    assert "Root Cause Playbook" in names
    assert "Tags Playbook" in names

@pytest.mark.unit
def test_match_by_root_cause(temp_playbooks_dir):
    engine = PlaybookEngine(temp_playbooks_dir)
    match = engine.match(tags=[], root_cause="specific_root_cause")
    assert match is not None
    assert match.name == "Root Cause Playbook"

@pytest.mark.unit
def test_match_by_tags(temp_playbooks_dir):
    engine = PlaybookEngine(temp_playbooks_dir)
    match = engine.match(tags=["tag1", "other_tag"], root_cause="unknown")
    assert match is not None
    assert match.name == "Tags Playbook"

@pytest.mark.unit
def test_match_priority_root_cause_over_tags(temp_playbooks_dir):
    engine = PlaybookEngine(temp_playbooks_dir)
    # Both tag and root cause match different playbooks.
    # Root cause gives score 1000, tag overlap gives 1.
    match = engine.match(tags=["tag1"], root_cause="specific_root_cause")
    assert match is not None
    assert match.name == "Root Cause Playbook"

@pytest.mark.unit
def test_no_match_returns_none(temp_playbooks_dir):
    engine = PlaybookEngine(temp_playbooks_dir)
    match = engine.match(tags=["unknown_tag"], root_cause="unknown")
    assert match is None

@pytest.mark.unit
def test_resolve_actions_substitution(temp_playbooks_dir):
    engine = PlaybookEngine(temp_playbooks_dir)
    playbooks = engine.all_playbooks()
    pb = next(p for p in playbooks if p.name == "Tags Playbook")
    actions = engine.resolve_actions(pb, ["web_service"])
    assert actions == ["do_something", "recreate_container:web_service"]

@pytest.mark.unit
def test_resolve_actions_multiple_services(temp_playbooks_dir):
    engine = PlaybookEngine(temp_playbooks_dir)
    playbooks = engine.all_playbooks()
    pb = next(p for p in playbooks if p.name == "Tags Playbook")
    actions = engine.resolve_actions(pb, ["svc1", "svc2"])
    assert actions == ["do_something", "recreate_container:svc1", "recreate_container:svc2"]

@pytest.mark.unit
def test_missing_directory_graceful():
    engine = PlaybookEngine("/tmp/non_existent_dir_for_test")
    assert len(engine.all_playbooks()) == 0

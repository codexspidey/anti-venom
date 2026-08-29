import pytest
import sqlite3
import uuid
import time

@pytest.mark.unit
def test_store_and_retrieve_incident(memory):
    incident_data = {
        "id": "test-id-1",
        "symptoms": ["Symptom A"],
        "tags": ["tag1"],
        "root_cause": "test_cause",
        "actions_taken": ["action1"],
        "outcome": "resolved",
        "resolution_time_seconds": 10.5,
        "notes": "some notes"
    }
    
    returned_id = memory.store_incident(incident_data)
    assert returned_id == "test-id-1"
    
    retrieved = memory.get_incident("test-id-1")
    assert retrieved is not None
    assert retrieved["id"] == "test-id-1"
    assert retrieved["symptoms"] == ["Symptom A"]
    assert retrieved["tags"] == ["tag1"]
    assert retrieved["root_cause"] == "test_cause"
    assert retrieved["actions_taken"] == ["action1"]
    assert retrieved["outcome"] == "resolved"
    assert retrieved["resolution_time_seconds"] == 10.5
    assert retrieved["notes"] == "some notes"

@pytest.mark.unit
def test_store_generates_uuid(memory):
    incident_data = {
        "symptoms": ["Test"],
        "tags": ["test"],
        "outcome": "resolved"
    }
    
    returned_id = memory.store_incident(incident_data)
    assert returned_id is not None
    
    try:
        uuid_obj = uuid.UUID(returned_id)
        assert str(uuid_obj) == returned_id
    except ValueError:
        pytest.fail("Generated ID is not a valid UUID")
        
    retrieved = memory.get_incident(returned_id)
    assert retrieved is not None
    assert retrieved["id"] == returned_id

@pytest.mark.unit
def test_store_custom_id(memory):
    incident_data = {
        "id": "custom-id-99",
        "symptoms": ["Test"],
        "tags": ["test"],
        "outcome": "resolved"
    }
    
    returned_id = memory.store_incident(incident_data)
    assert returned_id == "custom-id-99"
    
    retrieved = memory.get_incident("custom-id-99")
    assert retrieved is not None
    assert retrieved["id"] == "custom-id-99"

@pytest.mark.unit
def test_get_incident_not_found(memory):
    retrieved = memory.get_incident("nonexistent-id")
    assert retrieved is None

@pytest.mark.unit
def test_get_recent(memory):
    memory.store_incident({"id": "inc-1", "outcome": "resolved"})
    time.sleep(0.01)
    memory.store_incident({"id": "inc-2", "outcome": "resolved"})
    time.sleep(0.01)
    memory.store_incident({"id": "inc-3", "outcome": "resolved"})
    
    recent = memory.get_recent(2)
    assert len(recent) == 2
    assert recent[0]["id"] == "inc-3"
    assert recent[1]["id"] == "inc-2"

@pytest.mark.unit
def test_get_recent_empty_db(memory):
    recent = memory.get_recent(5)
    assert recent == []

@pytest.mark.unit
def test_retrieve_similar_by_tags(seeded_memory):
    similar = seeded_memory.retrieve_similar(symptoms=[], tags=["container_crash"])
    assert len(similar) >= 1
    assert similar[0]["id"] == "past-crash-001"
    
    for inc in similar:
        assert inc["outcome"] != "failed"

@pytest.mark.unit
def test_retrieve_similar_by_symptoms(seeded_memory):
    similar = seeded_memory.retrieve_similar(symptoms=["API reports degraded status: redis=False"], tags=[])
    assert len(similar) >= 1
    assert similar[0]["id"] == "past-config-001"

@pytest.mark.unit
def test_retrieve_similar_no_match(seeded_memory):
    similar = seeded_memory.retrieve_similar(symptoms=["completely random symptom"], tags=["random_tag"])
    assert len(similar) == 0

@pytest.mark.unit
def test_retrieve_similar_excludes_failed(seeded_memory):
    similar = seeded_memory.retrieve_similar(symptoms=[], tags=["worker"])
    assert len(similar) == 0

@pytest.mark.unit
def test_retrieve_similar_scoring_order(seeded_memory):
    similar = seeded_memory.retrieve_similar(symptoms=[], tags=["container_crash", "api", "api_degraded"])
    assert len(similar) == 2
    
    assert similar[0]["id"] == "past-crash-001"
    assert similar[1]["id"] == "past-config-001"

@pytest.mark.unit
def test_retrieve_similar_limit(seeded_memory):
    similar = seeded_memory.retrieve_similar(
        symptoms=["Container for api is in status: exited", "Cannot connect to Redis on localhost:6379. Error: Port not open"], 
        tags=["container_crash", "redis_down"], 
        limit=1
    )
    assert len(similar) == 1

@pytest.mark.unit
def test_get_stats(seeded_memory):
    stats = seeded_memory.get_stats()
    assert stats["total_incidents"] == 4
    assert stats["resolved_count"] == 3
    assert stats["avg_resolution_time"] == (12.5 + 25.0 + 18.0) / 3
    assert len(stats["most_common_tags"]) > 0

@pytest.mark.unit
def test_get_stats_empty_db(memory):
    stats = memory.get_stats()
    assert stats["total_incidents"] == 0
    assert stats["resolved_count"] == 0
    assert stats["avg_resolution_time"] == 0.0
    assert stats["most_common_tags"] == []

@pytest.mark.unit
def test_duplicate_id_raises(memory):
    memory.store_incident({"id": "dup-id", "outcome": "resolved"})
    with pytest.raises(sqlite3.IntegrityError):
        memory.store_incident({"id": "dup-id", "outcome": "failed"})

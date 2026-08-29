import sqlite3
import json
import os
import uuid
import logging
import threading
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

logger = logging.getLogger(__name__)

class IncidentMemory:
    """SQLite-based incident memory store for tracking and learning from incidents."""

    def __init__(self, db_path: str = 'data/incidents.db'):
        self.db_path = db_path
        self._write_lock = threading.Lock()
        
        # Ensure data directory exists
        os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        
        self._init_db()

    def _init_db(self):
        """Initializes the database schema."""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS incidents (
                    id TEXT PRIMARY KEY,
                    timestamp TEXT NOT NULL,
                    symptoms TEXT NOT NULL,
                    tags TEXT NOT NULL,
                    root_cause TEXT,
                    actions_taken TEXT,
                    outcome TEXT,
                    resolution_time_seconds REAL,
                    notes TEXT,
                    embedding BLOB DEFAULT NULL
                )
            ''')
            conn.commit()

    def store_incident(self, incident: Dict[str, Any]) -> str:
        """Stores a new incident and returns its generated UUID."""
        incident_id = incident.get('id', str(uuid.uuid4()))
        timestamp = incident.get('timestamp', datetime.now(timezone.utc).isoformat())
        symptoms = json.dumps(incident.get('symptoms', []))
        tags = json.dumps(incident.get('tags', []))
        root_cause = incident.get('root_cause', '')
        actions_taken = json.dumps(incident.get('actions_taken', []))
        outcome = incident.get('outcome', 'unknown')
        resolution_time = incident.get('resolution_time_seconds', 0.0)
        notes = incident.get('notes', '')

        with self._write_lock:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    INSERT INTO incidents (
                        id, timestamp, symptoms, tags, root_cause, 
                        actions_taken, outcome, resolution_time_seconds, notes
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', (incident_id, timestamp, symptoms, tags, root_cause, actions_taken, outcome, resolution_time, notes))
                conn.commit()
            
        logger.info(f"Stored incident {incident_id} with outcome '{outcome}'")
        return incident_id

    def retrieve_similar(self, symptoms: List[str], tags: List[str], limit: int = 5) -> List[Dict[str, Any]]:
        """
        Retrieves similar past incidents based on simple keyword/tag matching.
        
        EXTENSION POINT: 
        Currently uses basic Jaccard-like tag/symptom overlap scoring. 
        In the future, utilize the 'embedding' column for dense vector similarity 
        (e.g., pgvector style or cosine similarity with SentenceTransformers).
        """
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM incidents WHERE outcome = 'resolved'")
            rows = cursor.fetchall()

        scored_incidents = []
        for row in rows:
            incident = dict(row)
            row_symptoms = set(json.loads(incident['symptoms']))
            row_tags = set(json.loads(incident['tags']))
            
            # Simple scoring mechanism
            tag_matches = len(set(tags).intersection(row_tags))
            symptom_matches = len(set(symptoms).intersection(row_symptoms))
            score = (tag_matches * 2) + symptom_matches
            
            if score > 0:
                incident['symptoms'] = list(row_symptoms)
                incident['tags'] = list(row_tags)
                incident['actions_taken'] = json.loads(incident['actions_taken'])
                incident['score'] = score
                scored_incidents.append(incident)
                
        # Sort by score DESC, then timestamp DESC
        scored_incidents.sort(key=lambda x: (x['score'], x['timestamp']), reverse=True)
        return scored_incidents[:limit]

    def get_incident(self, incident_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves a specific incident by ID."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,))
            row = cursor.fetchone()
            
            if row:
                incident = dict(row)
                incident['symptoms'] = json.loads(incident['symptoms'])
                incident['tags'] = json.loads(incident['tags'])
                incident['actions_taken'] = json.loads(incident['actions_taken'])
                return incident
        return None

    def get_recent(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Gets the most recent incidents."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM incidents ORDER BY timestamp DESC LIMIT ?", (limit,))
            rows = cursor.fetchall()
            
        results = []
        for row in rows:
            incident = dict(row)
            incident['symptoms'] = json.loads(incident['symptoms'])
            incident['tags'] = json.loads(incident['tags'])
            incident['actions_taken'] = json.loads(incident['actions_taken'])
            results.append(incident)
        return results

    def get_stats(self) -> Dict[str, Any]:
        """Calculates and returns statistics about past incidents."""
        stats = {
            "total_incidents": 0,
            "resolved_count": 0,
            "avg_resolution_time": 0.0,
            "most_common_tags": []
        }
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM incidents")
            stats["total_incidents"] = cursor.fetchone()[0]
            
            cursor.execute("SELECT COUNT(*) FROM incidents WHERE outcome = 'resolved'")
            stats["resolved_count"] = cursor.fetchone()[0]
            
            cursor.execute("SELECT AVG(resolution_time_seconds) FROM incidents WHERE outcome = 'resolved'")
            avg_time = cursor.fetchone()[0]
            stats["avg_resolution_time"] = avg_time if avg_time else 0.0
            
            # Rough tag frequency
            cursor.execute("SELECT tags FROM incidents")
            all_tags_rows = cursor.fetchall()
            
            tag_counts = {}
            for row in all_tags_rows:
                tags = json.loads(row[0])
                for t in tags:
                    tag_counts[t] = tag_counts.get(t, 0) + 1
                    
            sorted_tags = sorted(tag_counts.items(), key=lambda x: x[1], reverse=True)
            stats["most_common_tags"] = sorted_tags[:5]
            
        return stats

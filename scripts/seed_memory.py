#!/usr/bin/env python3
"""
Standalone script to pre-populate the incident memory database with realistic historical incidents.
Demonstrates learning from past incidents on the first run.
"""

import os
import sys
import argparse
import logging
import sqlite3

# Insert the parent directory into sys.path so the agents package can be found
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from agents.memory import IncidentMemory

# Setup basic logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

INCIDENTS = [
    {
        "id": "seed-redis-001",
        "symptoms": ["ConnectionError: Error 111 connecting to redis:6379. Connection refused."],
        "tags": ["redis_down", "dependency_failure"],
        "root_cause": "Redis container stopped unexpectedly",
        "actions_taken": ["restart_redis", "wait_and_verify"],
        "outcome": "resolved",
        "resolution_time_seconds": 22.5,
        "notes": "Restarted redis container and verified connectivity."
    },
    {
        "id": "seed-redis-002",
        "symptoms": ["OOMKilled", "Redis connection timeout"],
        "tags": ["redis_down", "dependency_failure"],
        "root_cause": "Redis ran out of memory",
        "actions_taken": ["restart_redis", "wait_and_verify", "restart_container:api"],
        "outcome": "resolved",
        "resolution_time_seconds": 35.0,
        "notes": "Restarted redis after OOM, then restarted API to reconnect."
    },
    {
        "id": "seed-redis-003",
        "symptoms": ["TimeoutError: Timeout reading from socket"],
        "tags": ["redis_down", "dependency_failure"],
        "root_cause": "Redis hung under high load",
        "actions_taken": ["restart_redis", "wait_and_verify"],
        "outcome": "resolved",
        "resolution_time_seconds": 18.3,
        "notes": "Restarted redis to clear hung state."
    },
    {
        "id": "seed-crash-001",
        "symptoms": ["Container api exited with code 137 (OOMKilled)"],
        "tags": ["container_crash", "api"],
        "root_cause": "API container consumed too much memory",
        "actions_taken": ["restart_container:api"],
        "outcome": "resolved",
        "resolution_time_seconds": 8.5,
        "notes": "Restarted API container."
    },
    {
        "id": "seed-crash-002",
        "symptoms": ["Container worker exited with code 139 (Segmentation fault)"],
        "tags": ["container_crash", "worker"],
        "root_cause": "Worker container segfaulted during task processing",
        "actions_taken": ["restart_container:worker"],
        "outcome": "resolved",
        "resolution_time_seconds": 9.2,
        "notes": "Restarted worker container."
    },
    {
        "id": "seed-crash-003",
        "symptoms": ["Container api exited with code 1"],
        "tags": ["container_crash", "api"],
        "root_cause": "API container crashed on startup due to unhandled exception",
        "actions_taken": ["restart_container:api"],
        "outcome": "resolved",
        "resolution_time_seconds": 7.8,
        "notes": "Restarted API container, came back up."
    },
    {
        "id": "seed-crash-004",
        "symptoms": ["Container worker exited with code 1", "CrashLoopBackOff"],
        "tags": ["container_crash", "worker"],
        "root_cause": "Worker missing critical dependency causing crash loop",
        "actions_taken": ["restart_container:worker"],
        "outcome": "failed",
        "resolution_time_seconds": 45.0,
        "notes": "Restart failed to resolve, requires manual intervention."
    },
    {
        "id": "seed-config-001",
        "symptoms": ["ValueError: Invalid REDIS_URL format", "API returning 500s"],
        "tags": ["api_degraded", "config_error"],
        "root_cause": "Bad REDIS_URL in .env file",
        "actions_taken": ["restore_config", "recreate_container:api"],
        "outcome": "resolved",
        "resolution_time_seconds": 15.0,
        "notes": "Restored .env from backup and recreated API."
    },
    {
        "id": "seed-config-002",
        "symptoms": ["KeyError: 'DATABASE_URL'", "Multiple containers failing"],
        "tags": ["api_degraded", "config_error"],
        "root_cause": "Corrupted .env file affecting all services",
        "actions_taken": ["restore_config", "recreate_container:api", "recreate_container:worker"],
        "outcome": "resolved",
        "resolution_time_seconds": 28.7,
        "notes": "Restored .env and recreated both API and worker."
    },
    {
        "id": "seed-config-003",
        "symptoms": ["FileNotFoundError: .env", "Configuration missing"],
        "tags": ["api_degraded", "config_error"],
        "root_cause": "Missing .env file",
        "actions_taken": ["restore_config", "recreate_container:api"],
        "outcome": "resolved",
        "resolution_time_seconds": 12.4,
        "notes": "Restored missing .env and recreated API."
    }
]

def seed_incidents(db_path: str) -> None:
    db_dir = os.path.dirname(db_path)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    
    # Initialize IncidentMemory
    try:
        memory = IncidentMemory(db_path=db_path)
    except TypeError:
        # Fallback if initialization requires different args
        memory = IncidentMemory()
        
    new_incidents = 0
    existing_incidents = 0
    
    # We will connect directly to sqlite to check existence 
    # since we don't know the exact API of IncidentMemory for checking by ID.
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    try:
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='incidents'")
        has_incidents_table = cursor.fetchone() is not None
    except sqlite3.Error:
        has_incidents_table = False
        
    for inc in INCIDENTS:
        incident_id = inc["id"]
        exists = False
        
        if has_incidents_table:
            try:
                # Try to query by id
                cursor.execute("SELECT 1 FROM incidents WHERE id=?", (incident_id,))
                if cursor.fetchone():
                    exists = True
            except sqlite3.Error:
                pass 
                
        if exists:
            logger.info(f"Incident {incident_id} already exists. Skipping.")
            existing_incidents += 1
        else:
            logger.info(f"Inserting incident {incident_id}...")
            try:
                # Based on typical implementations, IncidentMemory.store_incident might take kwargs
                if hasattr(memory, 'store_incident'):
                    try:
                        memory.store_incident(**inc)
                    except TypeError:
                        # Fallback for method signature variations
                        memory.store_incident(inc)
                else:
                    # Direct insert as fallback if store_incident is not available
                    # Assuming table structure matches the dictionary roughly
                    cols = ", ".join(inc.keys())
                    placeholders = ", ".join(["?"] * len(inc))
                    values = tuple(str(v) if isinstance(v, (list, dict)) else v for v in inc.values())
                    cursor.execute(f"INSERT INTO incidents ({cols}) VALUES ({placeholders})", values)
                    conn.commit()
                new_incidents += 1
            except Exception as e:
                logger.error(f"Failed to insert incident {incident_id}: {e}")
                    
    conn.close()
    
    print(f"\nSeeded {new_incidents} new incidents ({existing_incidents} already existed)")

def main():
    parser = argparse.ArgumentParser(description="Seed incident memory database with historical data.")
    parser.add_argument("--db-path", type=str, default="data/incidents.db", help="Path to the SQLite database file")
    args = parser.parse_args()
    
    db_path = os.path.abspath(args.db_path)
    logger.info(f"Seeding incidents into database: {db_path}")
    seed_incidents(db_path)

if __name__ == "__main__":
    main()

import os
import time
import json
import logging
import random
from http.server import HTTPServer, BaseHTTPRequestHandler
import threading
import redis
from typing import Dict, Any, Optional

# Logging setup
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    level=LOG_LEVEL,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s"
)
logger = logging.getLogger("worker")

# Config
REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
WORKER_POLL_INTERVAL = float(os.getenv("WORKER_POLL_INTERVAL", "2.0"))

# State
tasks_processed = 0
redis_connected = False

class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/":
            self.send_response(200)
            self.send_header("Content-type", "application/json")
            self.end_headers()
            
            response = {
                "status": "healthy" if redis_connected else "degraded",
                "redis": redis_connected,
                "tasks_processed": tasks_processed
            }
            self.wfile.write(json.dumps(response).encode())
        else:
            self.send_response(404)
            self.end_headers()
            
    def log_message(self, format: str, *args: Any) -> None:
        # Suppress default HTTP logging to keep stdout clean
        pass

def start_health_server() -> None:
    server = HTTPServer(("0.0.0.0", 8001), HealthHandler)
    logger.info("Starting health server on port 8001")
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

def get_redis_client() -> Optional[redis.Redis]:
    global redis_connected
    try:
        client = redis.from_url(REDIS_URL, decode_responses=True)
        client.ping()
        redis_connected = True
        return client
    except Exception as e:
        redis_connected = False
        logger.error(f"Redis connection failed: {e}")
        return None

def process_tasks() -> None:
    global tasks_processed, redis_connected
    logger.info("Worker started, waiting for tasks...")
    
    while True:
        client = get_redis_client()
        
        if not client:
            logger.warning("Waiting for Redis connection, retrying in 5 seconds...")
            time.sleep(5)
            continue
            
        try:
            # Note: Using scan_iter is safer than keys() for large datasets
            for key in client.scan_iter(match="task:*", count=100):
                task_data_str = client.get(key)
                if not task_data_str:
                    continue
                    
                task_data = json.loads(task_data_str)
                
                # Check if task is pending
                if task_data.get("status") == "pending":
                    logger.info(f"Found pending task: {key}")
                    
                    # Update status to processing
                    task_data["status"] = "processing"
                    client.set(key, json.dumps(task_data))
                    
                    # Simulate work
                    sleep_time = random.uniform(1.0, 3.0)
                    logger.info(f"Processing {key} (simulating {sleep_time:.2f}s of work)")
                    time.sleep(sleep_time)
                    
                    # Complete task
                    task_data["status"] = "completed"
                    task_data["completed_at"] = time.time()
                    client.set(key, json.dumps(task_data))
                    
                    tasks_processed += 1
                    logger.info(f"Completed task {key}. Total processed: {tasks_processed}")
                    
            # Sleep before next polling iteration
            time.sleep(WORKER_POLL_INTERVAL)
            
        except redis.RedisError as e:
            redis_connected = False
            logger.error(f"Redis error during processing: {e}. Retrying in 5s.")
            time.sleep(5)
        except Exception as e:
            logger.error(f"Unexpected error: {e}")
            time.sleep(5)

if __name__ == "__main__":
    start_health_server()
    process_tasks()

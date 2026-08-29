import os
import time
import uuid
import logging
import json
from contextlib import asynccontextmanager
from typing import Dict, Any, Optional

from fastapi import FastAPI, Request, HTTPException, status, Response
from fastapi.responses import JSONResponse
import redis.asyncio as redis
from prometheus_client import Counter, Histogram, Gauge, generate_latest, CONTENT_TYPE_LATEST

# Logging setup
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    level=LOG_LEVEL,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s"
)
logger = logging.getLogger("api")

# Config
REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
API_PORT = int(os.getenv("API_PORT", 8000))

# Metrics
REQUEST_COUNT = Counter(
    "request_count", 
    "Total request count", 
    ["method", "endpoint", "status"]
)
REQUEST_LATENCY = Histogram(
    "request_latency_seconds", 
    "Request latency in seconds",
    ["method", "endpoint"]
)
REDIS_CONNECTED = Gauge("redis_connected", "Redis connection status (1=connected, 0=disconnected)")
UPTIME_SECONDS = Gauge("uptime_seconds", "Uptime in seconds")

start_time = time.time()
redis_client: Optional[redis.Redis] = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    global redis_client
    logger.info(f"Connecting to Redis at {REDIS_URL}")
    redis_client = redis.from_url(REDIS_URL, decode_responses=True)
    try:
        await redis_client.ping()
        REDIS_CONNECTED.set(1)
        logger.info("Successfully connected to Redis")
    except Exception as e:
        REDIS_CONNECTED.set(0)
        logger.warning(f"Failed to connect to Redis on startup: {e}")
    
    yield
    
    if redis_client:
        await redis_client.close()

app = FastAPI(lifespan=lifespan, title="Anti-Venom API")

@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    start = time.time()
    method = request.method
    # Handle path for prometheus labels to avoid cardinality explosion
    endpoint = request.url.path
    if endpoint.startswith("/tasks/") and len(endpoint.split("/")) > 2:
        endpoint = "/tasks/{task_id}"

    try:
        response = await call_next(request)
        status_code = response.status_code
    except Exception as e:
        status_code = 500
        REQUEST_COUNT.labels(method=method, endpoint=endpoint, status=status_code).inc()
        raise e
    finally:
        latency = time.time() - start
        REQUEST_LATENCY.labels(method=method, endpoint=endpoint).observe(latency)
        REQUEST_COUNT.labels(method=method, endpoint=endpoint, status=status_code).inc()

    return response

@app.get("/health")
async def health_check() -> Dict[str, Any]:
    uptime = time.time() - start_time
    UPTIME_SECONDS.set(uptime)
    
    redis_status = False
    if redis_client:
        try:
            await redis_client.ping()
            redis_status = True
            REDIS_CONNECTED.set(1)
        except Exception:
            REDIS_CONNECTED.set(0)
            redis_status = False

    if redis_status:
        return {"status": "healthy", "redis": True, "uptime": uptime}
    else:
        return {"status": "degraded", "redis": False, "uptime": uptime}

@app.get("/metrics")
async def metrics():
    uptime = time.time() - start_time
    UPTIME_SECONDS.set(uptime)
    
    # Check redis connection status for metrics
    if redis_client:
        try:
            await redis_client.ping()
            REDIS_CONNECTED.set(1)
        except Exception:
            REDIS_CONNECTED.set(0)
            
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

@app.post("/tasks", status_code=status.HTTP_201_CREATED)
async def create_task(request: Request) -> Dict[str, Any]:
    try:
        data = await request.json()
    except Exception:
        data = {}
        
    title = data.get("title", "Untitled Task")
    
    # Ensure Redis is available
    if not redis_client:
        raise HTTPException(status_code=503, detail="Service Unavailable: Redis not configured")
        
    try:
        await redis_client.ping()
    except Exception:
        raise HTTPException(status_code=503, detail="Service Unavailable: Redis connection failed")
        
    task_id = str(uuid.uuid4())
    task_key = f"task:{task_id}"
    task_data = {
        "title": title,
        "status": "pending",
        "created_at": time.time()
    }
    
    try:
        await redis_client.set(task_key, json.dumps(task_data))
        return {"task_id": task_id, "status": "pending"}
    except Exception as e:
        logger.error(f"Error saving task to Redis: {e}")
        raise HTTPException(status_code=503, detail="Service Unavailable: Error saving to Redis")

@app.get("/tasks/{task_id}")
async def get_task(task_id: str) -> Dict[str, Any]:
    if not redis_client:
        raise HTTPException(status_code=503, detail="Service Unavailable: Redis not configured")
        
    try:
        task_data = await redis_client.get(f"task:{task_id}")
    except Exception as e:
        logger.error(f"Error retrieving task from Redis: {e}")
        raise HTTPException(status_code=503, detail="Service Unavailable: Redis error")
        
    if not task_data:
        raise HTTPException(status_code=404, detail="Task not found")
        
    return json.loads(task_data)

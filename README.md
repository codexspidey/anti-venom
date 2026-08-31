# Anti-Venom: Self-Healing DevOps Swarm

Anti-Venom is a multi-agent system designed to autonomously detect, diagnose, and remediate failures in containerized applications without human intervention. The system incorporates a persistent memory layer that records and learns from historical incidents, optimizing the speed and accuracy of future remediations.

---

## Architecture

```text
┌─────────────────────────────────────────────────────────┐
│                    Docker Compose Stack                 │
│  ┌─────────┐    ┌──────────┐    ┌───────────────────┐   │
│  │  Redis  │◄───│  Worker  │    │   API (FastAPI)   │   │
│  │  :6379  │    │  :8001   │    │   :8000           │   │
│  └─────────┘    └──────────┘    │  /health /metrics │   │
│                                 │  /tasks           │   │
│                                 └───────────────────┘   │
│  ┌─────────────────┐                                    │
│  │   Prometheus    │  ◄── scrapes /metrics              │
│  │   :9090         │                                    │
│  └─────────────────┘                                    │
└─────────────────────────────────────────────────────────┘
        │ Docker API + HTTP health checks
        ▼
┌─────────────────────────────────────────────────────────┐
│              Self-Healing Agent Swarm                   │
│                                                         │
│  ┌──────────────┐     ┌──────────────────┐              │
│  │ Monitor Agent│────▶│ Diagnosis Agent  │              │
│  │ (detect)     │     │ (root-cause)     │◄── Memory    │
│  └──────────────┘     └────────┬─────────┘   (SQLite)   │
│                                │                        │
│                      ┌────────▼─────────┐               │
│                      │ Remediation Agent│               │
│                      │ (fix via Docker) │               │
│                      └────────┬─────────┘               │
│                               │                         │
│                      ┌────────▼─────────┐               │
│                      │ Verifier Agent   │──▶ Memory     │
│                      │ (confirm fix)    │   (store)     │
│                      └──────────────────┘               │
└─────────────────────────────────────────────────────────┘
```

### Agent Pipeline

The system operates on a sequential pipeline to ensure reliable incident resolution:

* **Monitor**: Periodically polls the Docker API, application HTTP endpoints, and Prometheus metrics to detect anomalies.
* **Diagnosis**: Correlates anomalies to identify root causes, queries the memory layer for historically similar issues, and supports optional LLM validation (via Groq).
* **Remediation**: Safely executes idempotent Docker Compose actions to restore service availability.
* **Verifier**: Validates system recovery post-remediation and enforces cooldown periods.
* **Memory**: A local, SQLite-backed storage layer utilizing `sentence-transformers` (`all-MiniLM-L6-v2`) to compute text embeddings and execute in-memory cosine similarity searches. It gracefully degrades to keyword and tag matching if the embedding model is unavailable or the database is unpopulated. The system is designed to be fully offline by default.

### Supported Failure Modes

| # | Failure Type | Injection Method | Automated Remediation |
|---|--------------|------------------|-----------------------|
| 1 | Container crash | Terminate API or worker process | Restart the affected container |
| 2 | Config corruption | Write invalid Redis URL to configuration | Restore known-good configuration backup and recreate containers |
| 3 | Dependency failure | Terminate Redis container | Restart Redis container |

---

## Prerequisites

* Docker and Docker Compose (v2)
* Python 3.11+
* `pip` (Python package manager)
* *Optional*: Groq API key for LLM-enhanced diagnosis (the system functions independently using rule-based fallback).

---

## Quick Start

### 1. Initialization
Clone the repository and enter the project directory:
```bash
git clone <repository_url>
cd anti-venom
```

### 2. Startup
Install dependencies and build the Docker Compose stack:
```bash
chmod +x scripts/start.sh scripts/demo.sh
./scripts/start.sh
```
This script handles Python environment setup, container orchestration, and waits for health checks to pass.

### 3. Execution
Start the orchestrator loop:
```bash
python -m agents.orchestrator
```
The orchestrator polls the system state every 10 seconds to detect and resolve issues.

### 4. Failure Injection
In a separate terminal, use the chaos injection CLI to trigger failures:
```bash
# Crash the API service
python chaos/inject.py crash --service api

# Corrupt configuration files
python chaos/inject.py config-corrupt

# Terminate Redis
python chaos/inject.py redis-down

# Random failure injection
python chaos/inject.py random
```

Monitor the orchestrator terminal to observe the agent swarm detecting, diagnosing, and resolving the injected failures in real-time.

---

## Live Demo

A demonstration script is provided to automate the setup and failure injection process:

```bash
# Terminal 1: Start stack and orchestrator
./scripts/start.sh
python -m agents.orchestrator

# Terminal 2: Inject failure
./scripts/demo.sh crash --service api

# Inject again to observe memory-accelerated diagnosis
./scripts/demo.sh crash --service api
```

---

## Project Structure

```text
anti-venom/
├── docker-compose.yml          # Core stack: api, worker, redis, prometheus
├── prometheus.yml              # Prometheus scrape configuration
├── requirements.txt            # Python dependencies
├── .env.example                # Environment variable template
├── app/
│   ├── api/                    # FastAPI application layer
│   └── worker/                 # Redis-backed background processor
├── agents/                     # Self-healing swarm logic
│   ├── memory.py               # SQLite storage and vector retrieval
│   ├── monitor.py              # Health and anomaly detection
│   ├── diagnosis.py            # Root-cause analysis engine
│   ├── remediation.py          # Docker command execution
│   ├── verifier.py             # Post-action validation
│   ├── reporter.py             # Markdown incident report generation
│   └── orchestrator.py         # Control loop
├── chaos/                      # Failure injection utilities
│   └── inject.py               
├── config/                     # Mounted service configurations
│   ├── .env                    # Active configuration (susceptible to corruption)
│   └── .env.backup             # Known-good configuration state
├── reports/                    # Auto-generated incident reports (gitignored)
├── scripts/
│   ├── start.sh                # Initialization script
│   └── demo.sh                 # Demonstration script
└── data/                       
    └── incidents.db            # SQLite incident database (created at runtime)
```

---

## Incident Reports

After every healing cycle (resolved or failed), the orchestrator automatically generates a Markdown incident report and writes it to the `reports/` directory. Reports are designed to give a human engineer immediate context without digging through logs.

Each report includes:
- A human-readable title and outcome status
- Detection timestamp and total resolution duration
- The detected symptoms, formatted readably
- Root cause diagnosis with confidence score and reasoning
- Exact remediation actions executed and their results
- Verification outcome and remaining issues (if any)
- Similar past incidents retrieved from memory, with similarity scores

Failed incidents are flagged with an `UNRESOLVED` banner at the top of the report.

A full example is available at [`reports/example_redis_incident.md`](reports/example_redis_incident.md). Here is a truncated snippet:

```markdown
# Incident: Redis dependency failure (api, redis)

| Field | Value |
|-------|-------|
| **Outcome** | Resolved |
| **Detected** | 2026-08-29T14:32:10+00:00 |
| **Duration** | 29.2s |
| **Root cause** | `dependency_failure_redis` |
| **Confidence** | 95% |

## Detected Symptoms

- **redis** (critical): Cannot connect to Redis on localhost:6379
- **api** (high): API reports degraded status: redis=False

## Remediation

1. `restart_redis` — Success: restart_redis
2. `wait_and_verify` — Success: wait_and_verify
3. `restart_container:api` — Success: restart_container:api
```

---

## Memory Layer

The memory layer enables the system to continuously learn from operational history, accelerating future incident response.

### Mechanism

1. **Storage**: Every incident (resolved, failed, or escalated) is persistently recorded alongside its symptoms, tags, root cause hypothesis, applied actions, and resolution time.
2. **Retrieval**: During active anomalies, the Diagnosis Agent queries memory for similar past incidents using vector embeddings (cosine similarity) or weighted keyword matching.
3. **Application**: If matching historical incidents are identified, previously successful actions are prioritized and diagnosis confidence is increased.

### Inspection

You can inspect the SQLite memory database programmatically:

```bash
# Check memory statistics
python -c "from agents.memory import IncidentMemory; print(IncidentMemory().get_stats())"

# View recent incident history
python -c "
from agents.memory import IncidentMemory
import json
for inc in IncidentMemory().get_recent(5):
    print(json.dumps(inc, indent=2))
"
```

### Schema

| Column | Type | Description |
|--------|------|-------------|
| `id` | TEXT (UUID) | Unique incident identifier |
| `timestamp` | TEXT | ISO 8601 detection timestamp |
| `symptoms` | TEXT (JSON) | Serialized list of symptom descriptors |
| `tags` | TEXT (JSON) | Categorization tags (e.g., `container_crash`) |
| `root_cause` | TEXT | Diagnosed root cause |
| `actions_taken` | TEXT (JSON) | Serialized list of executed remediation actions |
| `outcome` | TEXT | Final status (`resolved`, `failed`, or `escalated`) |
| `resolution_time_seconds` | REAL | Total time elapsed from detection to resolution |
| `notes` | TEXT | Freeform analytical notes |
| `embedding` | BLOB | Serialized numpy vector for semantic similarity |

---

## Configuration

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `GROQ_API_KEY` | *(unset)* | Optional Groq API key for LLM-based diagnosis |
| `DRY_RUN` | `false` | Log intended remediation actions without execution |
| `POLL_INTERVAL` | `10` | Frequency of health check polling in seconds |
| `COOLDOWN` | `15` | Required wait time before verifying a fix |
| `DB_PATH` | `data/incidents.db` | Relative path to the SQLite memory database |

### Orchestrator CLI Arguments

```text
Options:
  --poll-interval  Seconds between health checks (default: 10)
  --cooldown       Seconds before verification (default: 15)
  --dry-run        Log actions without executing
  --compose-file   Path to docker-compose.yml
  --db-path        Path to SQLite database
  --once           Execute a single monitoring cycle and exit
```

---

## Testing

The test suite utilizes `pytest` and segregates fast unit tests from slower, Docker-dependent integration tests.

### Unit Tests
Unit tests execute entirely in-memory using mocked Docker and Redis clients.

```bash
pytest -m unit -v
```

### Integration Tests
Integration tests provision a localized Docker Compose stack, inject failures, and assert orchestrator recovery.

```bash
./scripts/start.sh
pytest -m integration -v
```

---

## LLM Integration (Optional)

The swarm is designed to operate entirely offline utilizing strict, rule-based diagnostic algorithms. However, an LLM can be integrated to provide deeper analytical reasoning.

### Setup (Groq)

```bash
export GROQ_API_KEY=gsk_your_key_here
python -m agents.orchestrator
```

When enabled, the Diagnosis Agent utilizes the LLM to:
* Validate or refine rule-based root cause hypotheses
* Propose supplementary remediation steps
* Log human-readable incident reasoning

If the API key is omitted or the dependency is uninstalled, the system defaults to rule-based diagnosis without degradation in accuracy for standard failure modes.

---

## Future Roadmap

* **Pre-seeded Memory**: Initialize the database with curated example incidents for immediate out-of-the-box memory retrieval hits.
* **Prometheus Integration**: Parse native metrics to detect latency anomalies and error rate violations.
* **Observability Dashboard**: Implement a Grafana configuration to visualize incident frequency, resolution times, and system health.
* **Agent Orchestration**: Migrate to LangGraph for parallel, graph-based agent routing and diagnosis.
* **Expanded Failure Modes**: Introduce testing for CPU saturation, network partitioning, and I/O pressure.
* **Infrastructure Evolution**: Deprecate Docker Compose in favor of a Kubernetes Operator pattern.
* **Alerting**: Webhook integration for escalations upon failed autonomous resolution.

---

## License

MIT License

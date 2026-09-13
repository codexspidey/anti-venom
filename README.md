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
│                      │ Remediation Agent│◄── Playbooks  │
│                      │ (fix via Docker) │   (YAML)      │
│                      └────────┬─────────┘               │
│                               │                         │
│                      ┌────────▼─────────┐               │
│                      │ Verifier Agent   │──▶ Memory     │
│                      │ (confirm fix)    │   (store)     │
│                      └──────────────────┘               │
│                                                         │
│  Cross-Cutting:                                         │
│  ┌────────────────┐ ┌──────────┐ ┌───────────────────┐  │
│  │ Circuit Breaker│ │ Notifier │ │ Metrics (:9100)   │  │
│  │ (storm guard)  │ │ (webhooks│ │ (Prometheus fmt)  │  │
│  └────────────────┘ └──────────┘ └───────────────────┘  │
│                                                         │
│  ┌────────────────────────────────────────────────────┐  │
│  │           Terminal Dashboard (rich TUI)            │  │
│  └────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────┘
```

### Agent Pipeline

The system operates on a sequential pipeline to ensure reliable incident resolution:

* **Monitor**: Periodically polls the Docker API, application HTTP endpoints, and Prometheus metrics to detect anomalies.
* **Diagnosis**: Correlates anomalies to identify root causes, queries the memory layer for historically similar issues, and supports optional LLM validation (via Groq).
* **Remediation**: Safely executes idempotent Docker Compose actions to restore service availability. Actions can be defined in declarative YAML playbooks.
* **Verifier**: Validates system recovery post-remediation and enforces cooldown periods.
* **Memory**: A local, SQLite-backed storage layer utilizing `sentence-transformers` (`all-MiniLM-L6-v2`) to compute text embeddings and execute in-memory cosine similarity searches. It gracefully degrades to keyword and tag matching if the embedding model is unavailable or the database is unpopulated. The system is designed to be fully offline by default.

### Cross-Cutting Subsystems

| Subsystem | Purpose |
|---|---|
| **Circuit Breaker** | Prevents remediation storms — if a service group fails N times within a time window, remediation is temporarily disabled and the incident is escalated |
| **Webhook Notifications** | Sends incident lifecycle events (detected / resolved / escalated) to Slack, Discord, or any HTTP webhook endpoint |
| **Prometheus Metrics** | Self-monitoring — the orchestrator exports its own operational metrics on `:9100/metrics` (incidents detected, resolved, MTTR, circuit breaker states) |
| **Playbook Engine** | YAML-defined remediation playbooks per failure type, enabling infrastructure-as-code remediation without modifying Python |
| **Terminal Dashboard** | Real-time TUI (via `rich`) showing system health, active incidents, circuit breaker states, memory stats, and recent agent activity |
| **Pre-Seeded Memory** | Ships 10 realistic historical incidents covering all failure modes for immediate out-of-the-box learning |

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
Install dependencies, seed incident memory, and build the Docker Compose stack:
```bash
chmod +x scripts/start.sh scripts/demo.sh
./scripts/start.sh
```
This script handles Python environment setup, memory seeding, container orchestration, and waits for health checks to pass.

### 3. Execution
Start the orchestrator loop:
```bash
python -m agents.orchestrator
```
The orchestrator polls the system state every 10 seconds to detect and resolve issues.

#### With Live Dashboard
```bash
python -m agents.orchestrator --dashboard
```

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
python -m agents.orchestrator --dashboard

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
│   ├── topology.py             # Service dependency graph (parsed from docker-compose)
│   ├── orchestrator.py         # Control loop
│   ├── circuit_breaker.py      # Remediation storm prevention
│   ├── notifier.py             # Webhook notification system
│   ├── metrics.py              # Prometheus self-monitoring exporter
│   ├── playbook.py             # YAML remediation playbook engine
│   └── dashboard.py            # Rich terminal dashboard
├── playbooks/                  # Declarative remediation playbooks
│   ├── redis_failure.yml       # Redis dependency failure playbook
│   ├── container_crash.yml     # Container crash playbook
│   └── config_corruption.yml   # Config corruption playbook
├── chaos/                      # Failure injection utilities
│   └── inject.py               
├── config/                     # Mounted service configurations
│   ├── .env                    # Active configuration (susceptible to corruption)
│   └── .env.backup             # Known-good configuration state
├── reports/                    # Auto-generated incident reports (gitignored)
├── scripts/
│   ├── start.sh                # Initialization script
│   ├── demo.sh                 # Demonstration script
│   └── seed_memory.py          # Pre-populate incident memory database
├── tests/                      # Pytest suite (120+ unit tests)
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
- A Mermaid topology diagram highlighting the root-cause and affected services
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

## Circuit Breaker

The circuit breaker prevents remediation storms — when a service group repeatedly fails despite remediation attempts, the circuit trips open and further remediation is paused until a recovery timeout elapses.

### States

| State | Behavior |
|---|---|
| **CLOSED** | Normal operation — remediation proceeds |
| **OPEN** | Tripped — remediation is skipped, incident is escalated via webhook |
| **HALF_OPEN** | Testing — one remediation attempt is allowed to see if the issue is resolved |

### Configuration

| Parameter | Default | Description |
|---|---|---|
| `cb_failure_threshold` | `3` | Consecutive failures before tripping open |
| `cb_window_seconds` | `300` | Time window for counting failures |
| `cb_recovery_timeout` | `120` | Seconds before OPEN → HALF_OPEN transition |

---

## Remediation Playbooks

Remediation logic can be defined in declarative YAML playbooks under `playbooks/`, enabling infrastructure-as-code remediation without modifying Python code.

### Example Playbook

```yaml
# playbooks/redis_failure.yml
name: Redis Dependency Failure
trigger:
  tags: [redis_down, dependency_failure]
  root_cause: dependency_failure_redis
actions:
  - restart_redis
  - wait_and_verify
  - "restart_container:${affected_service}"
timeout: 60
max_retries: 2
escalate_after: 3
```

Playbooks support variable substitution (`${affected_service}`) and are automatically loaded on orchestrator startup.

---

## Webhook Notifications

The system sends incident lifecycle events to configured webhook endpoints. Supports Slack, Discord, and generic HTTP webhooks.

### Supported Events

| Event | Description |
|---|---|
| `incident.detected` | New anomaly group detected |
| `incident.resolved` | Incident successfully resolved |
| `incident.failed` | Remediation failed |
| `incident.escalated` | Max retries exhausted or circuit breaker tripped |

### Configuration

Set environment variables to enable webhook notifications:

```bash
export SLACK_WEBHOOK_URL=https://hooks.slack.com/services/...
export DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/...
export WEBHOOK_URL=https://your-endpoint.com/hook  # Generic HTTP
```

---

## Prometheus Self-Monitoring

The orchestrator exports its own operational metrics on port 9100 in Prometheus text format:

```bash
curl http://localhost:9100/metrics
```

### Exposed Metrics

| Metric | Type | Description |
|---|---|---|
| `incidents_detected_total` | Counter | Total detected incidents (labels: service_group, root_cause) |
| `incidents_resolved_total` | Counter | Total resolved incidents |
| `incidents_failed_total` | Counter | Total failed incidents |
| `remediation_duration_seconds` | Histogram | Remediation duration distribution |
| `active_incidents` | Gauge | Currently active incident count |
| `circuit_breaker_state` | Gauge | Per-group circuit breaker state (0=closed, 1=open, 2=half_open) |
| `memory_total` | Gauge | Total incidents in memory |
| `memory_mttr` | Gauge | Mean time to resolution |

---

## Memory Layer

The memory layer enables the system to continuously learn from operational history, accelerating future incident response.

### Mechanism

1. **Storage**: Every incident (resolved, failed, or escalated) is persistently recorded alongside its symptoms, tags, root cause hypothesis, applied actions, and resolution time.
2. **Retrieval**: During active anomalies, the Diagnosis Agent queries memory for similar past incidents using vector embeddings (cosine similarity) or weighted keyword matching.
3. **Application**: If matching historical incidents are identified, previously successful actions are prioritized and diagnosis confidence is increased.

### Pre-Seeded Memory

The system ships with 10 realistic pre-seeded incidents covering all failure modes. Memory is automatically seeded during `./scripts/start.sh` or can be manually triggered:

```bash
python scripts/seed_memory.py --db-path data/incidents.db
```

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
| `SLACK_WEBHOOK_URL` | *(unset)* | Slack incoming webhook URL for notifications |
| `DISCORD_WEBHOOK_URL` | *(unset)* | Discord webhook URL for notifications |
| `WEBHOOK_URL` | *(unset)* | Generic HTTP webhook URL for notifications |

### Orchestrator CLI Arguments

```text
Options:
  --poll-interval   Seconds between health checks (default: 10)
  --cooldown        Seconds before verification (default: 15)
  --dry-run         Log actions without executing
  --compose-file    Path to docker-compose.yml
  --db-path         Path to SQLite database
  --once            Execute a single monitoring cycle and exit
  --dashboard       Enable real-time terminal dashboard
  --metrics-port    Port for Prometheus metrics server (default: 9100, 0 to disable)
  --playbooks-dir   Path to YAML remediation playbooks (default: playbooks)
```

---

## Testing

The test suite utilizes `pytest` and segregates fast unit tests from slower, Docker-dependent integration tests. The suite contains **120+ unit tests** covering all agent modules and cross-cutting subsystems.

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

* **Prometheus Integration**: Parse native metrics to detect latency anomalies and error rate violations.
* **Observability Dashboard**: Implement a Grafana configuration to visualize incident frequency, resolution times, and system health.
* **Agent Orchestration**: Migrate to LangGraph for parallel, graph-based agent routing and diagnosis.
* **Expanded Failure Modes**: Introduce testing for CPU saturation, network partitioning, and I/O pressure.
* **Infrastructure Evolution**: Deprecate Docker Compose in favor of a Kubernetes Operator pattern.

---

## License

MIT License

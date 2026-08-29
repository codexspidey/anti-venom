# 🐍 Anti-Venom: Self-Healing DevOps Swarm

A multi-agent system that **autonomously detects, diagnoses, and fixes failures** in a containerized application — no human intervention required. Features a persistent **memory layer** that learns from past incidents, making repeated fixes faster.

---

## Architecture

```
┌─────────────────────────────────────────────────────────┐
│                    Docker Compose Stack                  │
│  ┌─────────┐    ┌──────────┐    ┌───────────────────┐  │
│  │  Redis   │◄───│  Worker   │    │   API (FastAPI)    │  │
│  │  :6379   │    │  :8001   │    │   :8000           │  │
│  └─────────┘    └──────────┘    │  /health /metrics  │  │
│                                  │  /tasks            │  │
│                                  └───────────────────┘  │
│  ┌─────────────────┐                                    │
│  │   Prometheus     │  ◄── scrapes /metrics              │
│  │   :9090          │                                    │
│  └─────────────────┘                                    │
└─────────────────────────────────────────────────────────┘
        │ Docker API + HTTP health checks
        ▼
┌─────────────────────────────────────────────────────────┐
│              Self-Healing Agent Swarm                    │
│                                                         │
│  ┌──────────────┐     ┌──────────────────┐             │
│  │ Monitor Agent │────▶│ Diagnosis Agent   │             │
│  │ (detect)      │     │ (root-cause)      │◄── Memory  │
│  └──────────────┘     └────────┬─────────┘   (SQLite)  │
│                                │                        │
│                      ┌────────▼─────────┐              │
│                      │ Remediation Agent │              │
│                      │ (fix via Docker)  │              │
│                      └────────┬─────────┘              │
│                               │                        │
│                      ┌────────▼─────────┐              │
│                      │ Verifier Agent    │──▶ Memory    │
│                      │ (confirm fix)     │   (store)    │
│                      └──────────────────┘              │
└─────────────────────────────────────────────────────────┘
```

### Agent Pipeline (sequential, reliable)

* **Monitor**: Checks Docker API, HTTP, Prometheus.
* **Diagnosis**: Maps anomalies to root causes, queries memory for similar issues, supports optional Groq LLM validation.
* **Remediation**: Executes Docker Compose actions safely.
* **Verifier**: Verifies recovery, initiates cooldown.
* **Memory**: Local SQLite-backed memory store. Uses `sentence-transformers` (`all-MiniLM-L6-v2`) to compute text embeddings and perform fast in-memory cosine similarity searches. It degrades gracefully to keyword/tag matching if the model isn't available or the DB is empty. Fully offline by default, no API keys required.

### 3 Supported Failure Modes

| # | Failure | Injection | Auto-Fix |
|---|---------|-----------|----------|
| 1 | Container crash | Kill api or worker | Restart the crashed container |
| 2 | Config corruption | Write bad Redis URL to config | Restore config from backup + recreate containers |
| 3 | Dependency failure | Stop Redis | Restart Redis container |

---

## Prerequisites

- **Docker** + **Docker Compose** (v2)
- **Python 3.11+**
- **pip** (Python package manager)
- Optional: **Groq API key** (for LLM-enhanced diagnosis — system works without it)

---

## Quick Start

### 1. Clone and enter the project
```bash
cd anti-venom
```

### 2. Start everything
```bash
chmod +x scripts/start.sh scripts/demo.sh
./scripts/start.sh
```

This will:
- Install Python agent dependencies
- Build and start Docker Compose stack (api, worker, redis, prometheus)
- Wait for health checks to pass

### 3. Run the agent swarm
```bash
python -m agents.orchestrator
```

The orchestrator will poll every 10 seconds, detect issues, and fix them automatically.

### 4. Inject a failure (in another terminal)
```bash
# Crash the API service
python chaos/inject.py crash --service api

# Corrupt configuration
python chaos/inject.py config-corrupt

# Kill Redis
python chaos/inject.py redis-down

# Random failure
python chaos/inject.py random
```

### 5. Watch the magic ✨
Switch back to the orchestrator terminal and watch the agents detect the failure, diagnose it, execute a fix, and verify recovery — all logged in real-time.

---

## Live Demo Script

```bash
# Terminal 1: Start the stack and run the orchestrator
./scripts/start.sh
python -m agents.orchestrator

# Terminal 2: Inject a failure
./scripts/demo.sh crash --service api

# Watch Terminal 1: agents detect → diagnose → fix → verify
# Inject again to see memory speed up the second diagnosis!
./scripts/demo.sh crash --service api
```

---

## Project Structure

```
anti-venom/
├── docker-compose.yml          # Stack: api + worker + redis + prometheus
├── prometheus.yml              # Prometheus scrape config
├── requirements.txt            # Agent dependencies
├── .env.example                # Example environment variables
├── .gitignore
│
├── app/
│   ├── api/                    # FastAPI service
│   │   ├── Dockerfile
│   │   ├── main.py             # /health, /metrics, /tasks endpoints
│   │   └── requirements.txt
│   └── worker/                 # Background task processor
│       ├── Dockerfile
│       ├── main.py             # Polls Redis for pending tasks
│       └── requirements.txt
│
├── agents/                     # Self-healing agent swarm
│   ├── __init__.py
│   ├── memory.py               # SQLite incident store + similarity retrieval
│   ├── monitor.py              # Health check + anomaly detection
│   ├── diagnosis.py            # Root-cause analysis (rules + optional LLM)
│   ├── remediation.py          # Docker-based fix execution
│   ├── verifier.py             # Post-fix verification + memory storage
│   └── orchestrator.py         # Main loop: detect → diagnose → fix → verify
│
├── chaos/                      # Failure injection tools
│   ├── __init__.py
│   └── inject.py               # CLI: crash, config-corrupt, redis-down, restore
│
├── config/                     # Mounted config for Docker services
│   ├── .env                    # Active config (may be corrupted by chaos)
│   └── .env.backup             # Known-good backup (restored by remediation)
│
├── scripts/
│   ├── start.sh                # One-command startup
│   └── demo.sh                 # One-command demo (inject + watch)
│
└── data/                       # Created at runtime
    └── incidents.db            # SQLite memory store
```

---

## Memory Layer

The memory layer is the **key differentiator** — it gives the system a genuine "learns over time" quality.

### How It Works

1. **Every incident is stored** — whether resolved or failed — including symptoms, tags, root cause hypothesis, actions taken, outcome, and resolution time.

2. **On new incidents**, the Diagnosis Agent queries memory for similar past incidents using tag/keyword matching (tags weighted 2x vs symptoms).

3. **If similar resolved incidents are found**, their successful actions are prepended to the action list and confidence is boosted — the system recalls what worked before.

### Inspecting the Memory

```bash
# Python one-liner to check stats
python -c "from agents.memory import IncidentMemory; m = IncidentMemory(); print(m.get_stats())"

# View recent incidents
python -c "
from agents.memory import IncidentMemory
import json
m = IncidentMemory()
for inc in m.get_recent(5):
    print(json.dumps(inc, indent=2))
"
```

### Schema

| Column | Type | Description |
|--------|------|-------------|
| `id` | TEXT (UUID) | Unique incident identifier |
| `timestamp` | TEXT (ISO 8601) | When the incident was detected |
| `symptoms` | TEXT (JSON) | List of symptom descriptions |
| `tags` | TEXT (JSON) | Categorization tags (e.g., `container_crash`, `redis_down`) |
| `root_cause` | TEXT | Diagnosed root cause |
| `actions_taken` | TEXT (JSON) | List of remediation actions executed |
| `outcome` | TEXT | `resolved`, `failed`, or `escalated` |
| `resolution_time_seconds` | REAL | Total time from detection to resolution |
| `notes` | TEXT | Freeform notes |
| `embedding` | BLOB | **Extension point** for future vector similarity |

---

## Configuration

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `GROQ_API_KEY` | *(unset)* | Optional Groq API key for LLM-enhanced diagnosis |
| `DRY_RUN` | `false` | Log actions without executing them |
| `POLL_INTERVAL` | `10` | Seconds between health check cycles |
| `COOLDOWN` | `15` | Seconds to wait before verifying a fix |
| `DB_PATH` | `data/incidents.db` | Path to SQLite memory database |

### Orchestrator CLI Options

```bash
python -m agents.orchestrator --help

Options:
  --poll-interval  Seconds between health checks (default: 10)
  --cooldown       Seconds before verification (default: 15)
  --dry-run        Log actions without executing
  --compose-file   Path to docker-compose.yml
  --db-path        Path to SQLite database
  --once           Run single cycle and exit
```

---

## Testing

The project uses `pytest` with markers to separate fast unit tests from slower integration tests.

### Unit Tests
Unit tests run entirely in memory with mocked Docker and Redis clients. They are fast and run on every commit.

```bash
# Run all unit tests
pytest -m unit -v
```

### Integration Tests
Integration tests spin up the real Docker Compose stack, inject a failure, and verify the orchestrator can heal it.

```bash
# Ensure the stack is running first
./scripts/start.sh

# Run the integration test
pytest -m integration -v
```

---

## LLM Integration (Optional)

The system works **entirely without an LLM** using rule-based diagnosis for all 3 failure modes. Adding an LLM enhances the diagnosis with richer reasoning.

### Setup with Groq (free tier)

```bash
export GROQ_API_KEY=gsk_your_key_here
python -m agents.orchestrator
```

The Diagnosis Agent will use Groq's Llama 3 model to:
- Confirm or refine the rule-based root cause
- Suggest additional remediation steps
- Provide human-readable reasoning in logs

### Fallback Behavior

If `GROQ_API_KEY` is not set or the `groq` package isn't installed, the system falls back to pure rule-based diagnosis with no degradation in fix accuracy for the supported failure modes.

---

## What's Next

### Near-term Improvements
- [ ] **Embedding-based similarity**: Replace keyword matching with sentence-transformers + cosine similarity using the `embedding` column
- [ ] **Pre-seeded memory**: Ship with 2-3 example incidents per failure type for immediate "memory hits"
- [ ] **Richer Prometheus integration**: Parse actual metric values for latency spikes, error rate thresholds
- [ ] **Grafana dashboard**: Visualize incidents, resolution times, and system health

### Advanced Extensions
- [ ] **LangGraph orchestration**: Replace the simple loop with a proper agent graph for parallel diagnosis
- [ ] **More failure modes**: CPU spikes (via `stress`), network partitions, disk pressure
- [ ] **Web UI**: Real-time incident dashboard showing agent reasoning and memory
- [ ] **Kubernetes migration**: Replace Docker Compose with K8s + operator pattern
- [ ] **Webhook/Slack alerts**: Escalation notifications when auto-fix fails
- [ ] **A/B remediation**: Try multiple fix strategies and learn which works best

---

## Tech Stack

| Component | Technology | Purpose |
|-----------|------------|---------|
| Container orchestration | Docker Compose | Run api + worker + redis + prometheus |
| API service | FastAPI + Uvicorn | HTTP endpoints + Prometheus metrics |
| Worker | Python + Redis | Background task processing |
| Monitoring | Prometheus | Metrics scraping |
| Agent runtime | Python 3.11+ | All agent logic |
| Memory store | SQLite | Incident history + similarity retrieval |
| LLM (optional) | Groq API (Llama 3) | Enhanced diagnosis reasoning |
| Chaos injection | Custom Python CLI | Controlled failure injection |

---

## License

MIT

---

*Built with 🐍 Anti-Venom — because the best incident response is the one that handles itself.*

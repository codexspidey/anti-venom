#!/usr/bin/env bash
set -euo pipefail

echo '🐍 Anti-Venom: Self-Healing DevOps Swarm'
echo '========================================='

# Create data directory for SQLite
mkdir -p data

# Create config directory and default env if not exists
mkdir -p config
if [ ! -f config/.env ]; then
    cp config/.env.backup config/.env 2>/dev/null || echo -e 'REDIS_URL=redis://redis:6379/0\nLOG_LEVEL=INFO' > config/.env
fi

# Install agent dependencies
echo '📦 Installing agent dependencies...'
pip install -r requirements.txt -q

# Pre-seed incident memory
echo '🧠 Seeding incident memory...'
python scripts/seed_memory.py || echo 'Memory seeding skipped (non-critical)'

# Build and start Docker Compose stack
echo '🐳 Starting Docker Compose stack...'
docker compose -p anti-venom up -d --build

# Wait for services to be healthy
echo '⏳ Waiting for services to be healthy...'
sleep 10

# Check health
echo '🏥 Checking service health...'
curl -s http://localhost:8000/health | python -m json.tool || echo 'API not ready yet'
curl -s http://localhost:8001/ | python -m json.tool || echo 'Worker not ready yet'

echo ''
echo '✅ Stack is up! Run the agents with:'
echo '   python -m agents.orchestrator'
echo ''
echo '📊 With live dashboard:'
echo '   python -m agents.orchestrator --dashboard'
echo ''
echo '💉 Inject chaos with:'
echo '   python chaos/inject.py crash --service api'
echo '   python chaos/inject.py config-corrupt'
echo '   python chaos/inject.py redis-down'
echo '   python chaos/inject.py random'


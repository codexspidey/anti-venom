#!/usr/bin/env bash
set -euo pipefail

echo '🎬 Anti-Venom Live Demo'
echo '======================='
echo ''
echo 'This script injects a failure and lets the swarm heal it.'
echo ''
echo 'Make sure the stack is running: ./scripts/start.sh'
echo 'Make sure the orchestrator is running: python -m agents.orchestrator'
echo ''

# Pick a random failure or accept an argument
FAILURE=${1:-random}

echo "💉 Injecting failure: $FAILURE"
echo ''
python chaos/inject.py $FAILURE

echo ''
echo '👀 Watch the orchestrator terminal to see the swarm detect and fix the issue.'
echo ''
echo '📊 Check the memory store after resolution:'
echo '   python -c "from agents.memory import IncidentMemory; m = IncidentMemory(); print(m.get_stats())"'

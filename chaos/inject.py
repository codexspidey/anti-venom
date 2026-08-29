import argparse
import subprocess
import random
import logging
import shutil
import sys
import os

try:
    import docker
except ImportError:
    print("Error: 'docker' package not found. Please install it with 'pip install docker'.")
    sys.exit(1)

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

COMPOSE_PROJECT = "anti-venom"
CONFIG_FILE = "config/.env"
BACKUP_FILE = "config/.env.backup"

def get_container(service_name):
    """Get the container matching the service name."""
    client = docker.from_env()
    containers = client.containers.list(filters={"label": [f"com.docker.compose.service={service_name}", f"com.docker.compose.project={COMPOSE_PROJECT}"]})
    if containers:
        return containers[0]
    return None

def crash_service(service, dry_run=False):
    """Crash a service by stopping its container immediately."""
    logger.info(f"Injecting failure: Crashing service '{service}'")
    if dry_run:
        logger.info(f"[DRY RUN] Would stop container for service '{service}'")
        return

    container = get_container(service)
    if container:
        logger.info(f"Stopping container '{container.name}'...")
        container.stop(timeout=1)
        logger.info(f"Container '{container.name}' stopped successfully.")
    else:
        logger.warning(f"Could not find running container for service '{service}'. Trying fallback subprocess...")
        subprocess.run(["docker", "compose", "-p", COMPOSE_PROJECT, "stop", service], check=False)

def corrupt_config(dry_run=False):
    """Corrupt the shared configuration and restart services to pick it up."""
    logger.info("Injecting failure: Corrupting shared configuration file")
    if dry_run:
        logger.info("[DRY RUN] Would write bad REDIS_URL to config and recreate containers")
        return
    
    try:
        with open(CONFIG_FILE, "w") as f:
            f.write("REDIS_URL=redis://nonexistent:9999/0\nLOG_LEVEL=INFO\n")
        logger.info(f"Corrupted {CONFIG_FILE}.")
        logger.info("Restarting api and worker to pick up corrupted config...")
        subprocess.run(["docker", "compose", "-p", COMPOSE_PROJECT, "up", "-d", "--force-recreate", "api", "worker"], check=True)
        logger.info("Configuration corrupted and services restarted.")
    except Exception as e:
        logger.error(f"Failed to corrupt config: {e}")

def redis_down(dry_run=False):
    """Bring down the Redis service."""
    logger.info("Injecting failure: Bringing down Redis")
    if dry_run:
        logger.info("[DRY RUN] Would stop the Redis container")
        return

    container = get_container("redis")
    if container:
        logger.info(f"Stopping container '{container.name}'...")
        container.stop(timeout=1)
        logger.info(f"Redis container '{container.name}' stopped.")
    else:
        logger.warning("Redis container not found. Trying fallback subprocess...")
        subprocess.run(["docker", "compose", "-p", COMPOSE_PROJECT, "stop", "redis"], check=False)

def restore_all(dry_run=False):
    """Restore everything to a healthy state."""
    logger.info("Restoring system to healthy state")
    if dry_run:
        logger.info("[DRY RUN] Would restore config backup and start stack")
        return

    # Restore config
    if os.path.exists(BACKUP_FILE):
        shutil.copy(BACKUP_FILE, CONFIG_FILE)
        logger.info(f"Restored {CONFIG_FILE} from backup.")
    else:
        logger.warning(f"Backup file {BACKUP_FILE} not found!")

    # Bring everything back up
    logger.info("Starting Docker Compose stack...")
    subprocess.run(["docker", "compose", "-p", COMPOSE_PROJECT, "up", "-d"], check=True)
    logger.info("System restored.")

def random_chaos(dry_run=False):
    """Select a random failure mode and execute it."""
    actions = [
        lambda: crash_service("api", dry_run),
        lambda: crash_service("worker", dry_run),
        lambda: corrupt_config(dry_run),
        lambda: redis_down(dry_run)
    ]
    action = random.choice(actions)
    action()

def main():
    parser = argparse.ArgumentParser(description="Chaos Injection for Anti-Venom DevOps Swarm")
    parser.add_argument("action", choices=["crash", "config-corrupt", "redis-down", "restore", "random"], help="Action to perform")
    parser.add_argument("--service", choices=["api", "worker"], default="api", help="Service to crash (if action is 'crash')")
    parser.add_argument("--dry-run", action="store_true", help="Print what would be done without actually doing it")

    args = parser.parse_args()

    # Make sure we're in the right directory
    if not os.path.exists("docker-compose.yml"):
        logger.warning("docker-compose.yml not found in current directory. Ensure you're in the project root.")

    if args.action == "crash":
        crash_service(args.service, args.dry_run)
    elif args.action == "config-corrupt":
        corrupt_config(args.dry_run)
    elif args.action == "redis-down":
        redis_down(args.dry_run)
    elif args.action == "restore":
        restore_all(args.dry_run)
    elif args.action == "random":
        random_chaos(args.dry_run)

if __name__ == "__main__":
    main()

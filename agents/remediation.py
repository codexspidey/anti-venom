import os
import subprocess
import logging
import time
from typing import Dict, Any, List

logger = logging.getLogger(__name__)

class RemediationAgent:
    """Executes deterministic, idempotent remediation actions to fix issues."""

    def __init__(self, compose_project: str, compose_file: str = 'docker-compose.yml'):
        self.compose_project = compose_project
        self.compose_file = compose_file
        self.dry_run = os.getenv('DRY_RUN', 'false').lower() == 'true'

    def execute(self, diagnosis: Dict[str, Any]) -> Dict[str, Any]:
        """Executes the recommended actions from a diagnosis."""
        actions_to_execute = diagnosis.get('recommended_actions', [])
        
        logger.info(f"Starting remediation. Actions: {actions_to_execute}. Dry-run: {self.dry_run}")
        
        start_time = time.time()
        actions_executed = []
        overall_success = True
        details = []
        
        for action in actions_to_execute:
            if self.dry_run:
                logger.info(f"[DRY RUN] Would execute: {action}")
                actions_executed.append(action)
                details.append(f"Dry run skipped: {action}")
                continue
                
            try:
                result = self._execute_action(action)
                actions_executed.append(action)
                # BUG FIX: Only report success AFTER confirming the action succeeded.
                # Previously, "Success: action" was appended before the success check,
                # producing contradictory details like ["Success: X", "Failed: X"].
                if result.get('success'):
                    details.append(f"Success: {action}")
                else:
                    overall_success = False
                    details.append(f"Failed: {action} — {result.get('error', 'unknown error')}")
                    break  # Stop executing further actions if one fails
            except Exception as e:
                logger.error(f"Failed to execute action {action}: {e}")
                overall_success = False
                details.append(f"Exception on {action}: {e}")
                break
                
        duration = time.time() - start_time
        return {
            "actions_executed": actions_executed,
            "success": overall_success,
            "details": details,
            "duration_seconds": duration
        }

    def _execute_action(self, action: str) -> Dict[str, Any]:
        """Dispatches and runs a specific action idempotently."""
        logger.info(f"Executing action: {action}")
        
        if action.startswith('restart_container:'):
            service = action.split(':')[1]
            return self._run_subprocess(['docker', 'compose', '-p', self.compose_project, '-f', self.compose_file, 'restart', service])
            
        elif action.startswith('recreate_container:'):
            service = action.split(':')[1]
            return self._run_subprocess(['docker', 'compose', '-p', self.compose_project, '-f', self.compose_file, 'up', '-d', '--force-recreate', service])
            
        elif action == 'restart_redis':
            return self._run_subprocess(['docker', 'compose', '-p', self.compose_project, '-f', self.compose_file, 'restart', 'redis'])
            
        elif action == 'restore_config':
            # Restore .env backup safely
            config_backup = 'config/.env.backup'
            config_target = 'config/.env'
            if os.path.exists(config_backup):
                import shutil
                try:
                    os.makedirs('config', exist_ok=True)
                    shutil.copy2(config_backup, config_target)
                    return {"success": True, "output": "Config restored successfully"}
                except Exception as e:
                    return {"success": False, "error": f"Failed to restore config: {e}"}
            else:
                return {"success": False, "error": f"Backup config not found at {config_backup}"}
                
        elif action == 'wait_and_verify':
            time.sleep(10)
            return {"success": True, "output": "Waited for cooldown"}
            
        else:
            logger.warning(f"Unknown action requested: {action}")
            return {"success": False, "error": f"Unknown action: {action}"}

    def _run_subprocess(self, cmd: List[str], timeout: int = 30) -> Dict[str, Any]:
        """Helper to run subprocess commands safely."""
        try:
            result = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=timeout)
            return {"success": True, "output": result.stdout}
        except subprocess.TimeoutExpired as e:
            logger.error(f"Command timed out: {cmd}")
            return {"success": False, "error": str(e)}
        except subprocess.CalledProcessError as e:
            logger.error(f"Command failed: {cmd}, Error: {e.stderr}")
            return {"success": False, "error": e.stderr}

import logging
import threading
import time
from datetime import datetime
from typing import Dict, Any, Callable, Optional

from rich.live import Live
from rich.table import Table
from rich.panel import Panel
from rich.columns import Columns
from rich.text import Text

logger = logging.getLogger(__name__)

class DashboardRenderer:
    def __init__(self) -> None:
        pass

    def render(self, state: Optional[Dict[str, Any]]) -> Table:
        main_table = Table.grid(expand=True)
        main_table.add_column()
        
        if state is None:
            state = {}
            
        try:
            # 1. Header
            header_text = Text(f"🐍 Anti-Venom Self-Healing Dashboard - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", style="bold cyan")
            header_panel = Panel(header_text, border_style="blue")
            main_table.add_row(header_panel)

            # 2. Service Health Panel
            services = state.get('services', {})
            circuit_breakers = state.get('circuit_breakers', {})
            
            health_table = Table(show_header=True, header_style="bold magenta", expand=True)
            health_table.add_column("Service")
            health_table.add_column("Status")
            health_table.add_column("Circuit Breaker")
            
            for svc, status in services.items():
                if status == "healthy":
                    status_icon = "✅"
                elif status == "unhealthy":
                    status_icon = "❌"
                else:
                    status_icon = "⚠️"
                    
                cb_state = circuit_breakers.get(svc, "closed")
                if cb_state == "closed":
                    cb_icon = "🟢 closed"
                elif cb_state == "open":
                    cb_icon = "🔴 open"
                elif cb_state == "half_open":
                    cb_icon = "🟡 half_open"
                else:
                    cb_icon = cb_state
                    
                health_table.add_row(svc, f"{status_icon} {status}", cb_icon)
                
            main_table.add_row(Panel(health_table, title="Service Health", border_style="green"))

            # 3. Active Incidents Panel
            incidents = state.get('active_incidents', [])
            if incidents:
                incidents_text = Text("\n".join([f"🔄 {inc}" for inc in incidents]), style="bold red")
            else:
                incidents_text = Text("No active incidents", style="bold green")
            main_table.add_row(Panel(incidents_text, title="Active Incidents", border_style="yellow"))

            # 4. Memory Stats Panel
            mem_stats = state.get('memory_stats', {})
            total = mem_stats.get('total_incidents', 0)
            resolved = mem_stats.get('resolved_count', 0)
            mttr = mem_stats.get('avg_resolution_time', 0.0)
            success_rate = (resolved / total * 100) if total > 0 else 100.0
            
            stats_text = Text(f"Total Incidents: {total} | Resolved: {resolved} | MTTR: {mttr:.2f}s | Success Rate: {success_rate:.1f}%")
            main_table.add_row(Panel(stats_text, title="Memory Stats", border_style="cyan"))

            # 5. Recent Activity Panel
            events = state.get('recent_events', [])
            last_events = events[-10:] if events else ["No recent activity"]
            events_text = Text("\n".join(last_events))
            main_table.add_row(Panel(events_text, title="Recent Activity", border_style="white"))

        except Exception as e:
            logger.error(f"Error rendering dashboard: {e}")
            main_table.add_row(Panel(Text(f"Error rendering dashboard: {e}", style="bold red")))

        return main_table

class DashboardManager:
    def __init__(self, poll_interval: float = 2.0) -> None:
        self.poll_interval = poll_interval
        self.renderer = DashboardRenderer()
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._live: Optional[Live] = None

    @property
    def is_running(self) -> bool:
        return self._running

    def start(self, state_fn: Callable[[], Optional[Dict[str, Any]]]) -> None:
        if self._running:
            return
            
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, args=(state_fn,), daemon=True)
        self._thread.start()

    def _run_loop(self, state_fn: Callable[[], Optional[Dict[str, Any]]]) -> None:
        self._live = Live(self.renderer.render({}), refresh_per_second=1.0 / self.poll_interval if self.poll_interval > 0 else 1)
        try:
            self._live.start()
            while self._running:
                try:
                    state = state_fn()
                    renderable = self.renderer.render(state)
                    self._live.update(renderable)
                except Exception as e:
                    logger.error(f"Error updating dashboard: {e}")
                time.sleep(self.poll_interval)
        except Exception as e:
            logger.error(f"Dashboard run loop error: {e}")
        finally:
            if self._live:
                self._live.stop()

    def stop(self) -> None:
        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=self.poll_interval * 2)

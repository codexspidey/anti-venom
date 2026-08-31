"""Service topology graph parsed from docker-compose.yml."""
import logging
import os
from typing import Dict, List, Optional, Set

logger = logging.getLogger(__name__)

try:
    import yaml
    YAML_AVAILABLE = True
except ImportError:
    YAML_AVAILABLE = False


class ServiceTopology:
    """Directed dependency graph: an edge from A→B means 'A depends on B'.

    The graph is populated by parsing a docker-compose.yml file so that it
    stays in sync with the actual infrastructure definition.  If the file
    cannot be parsed, the class falls back to a hardcoded default graph.
    """

    # Fallback used when docker-compose.yml is unavailable or unparseable
    _DEFAULT_GRAPH: Dict[str, List[str]] = {
        'api': ['redis', 'config'],
        'worker': ['redis', 'config'],
        'prometheus': ['api'],
        'redis': [],
        'config': [],
    }

    def __init__(self, compose_file: str = 'docker-compose.yml'):
        self.services: Set[str] = set()
        self.edges: Dict[str, List[str]] = {}  # service -> [services it depends on]
        self._compose_file = compose_file

        if not self._parse_compose(compose_file):
            logger.warning(
                'Could not parse %s — using hardcoded default topology.',
                compose_file,
            )
            self.edges = dict(self._DEFAULT_GRAPH)
            self.services = set(self.edges.keys())

    # ------------------------------------------------------------------
    # Parsing
    # ------------------------------------------------------------------

    def _parse_compose(self, path: str) -> bool:
        """Parse ``depends_on`` from a docker-compose file.  Returns True on
        success."""
        if not YAML_AVAILABLE:
            logger.debug('PyYAML not installed; cannot parse compose file.')
            return False
        if not os.path.isfile(path):
            logger.debug('Compose file %s not found.', path)
            return False
        try:
            with open(path, 'r') as f:
                data = yaml.safe_load(f)
            services_block = data.get('services', {})
            for svc_name, svc_def in services_block.items():
                self.services.add(svc_name)
                deps = svc_def.get('depends_on', [])
                if isinstance(deps, dict):
                    # depends_on with conditions, e.g. {redis: {condition: ...}}
                    self.edges[svc_name] = list(deps.keys())
                elif isinstance(deps, list):
                    self.edges[svc_name] = list(deps)
                else:
                    self.edges[svc_name] = []
                    
                # Parse env_file as a shared configuration resource dependency
                env_files = svc_def.get('env_file', [])
                if isinstance(env_files, str):
                    env_files = [env_files]
                if env_files:
                    self.edges[svc_name].append('config')
                    self.services.add('config')

            # Ensure every dependency target is also a node
            for deps in list(self.edges.values()):
                for d in deps:
                    self.services.add(d)
                    if d not in self.edges:
                        self.edges[d] = []
            return True
        except Exception as e:
            logger.error('Failed to parse compose file %s: %s', path, e)
            return False

    # ------------------------------------------------------------------
    # Query helpers
    # ------------------------------------------------------------------

    def get_dependencies(self, service: str) -> List[str]:
        """Return the list of services that *service* directly depends on."""
        return list(self.edges.get(service, []))

    def get_dependents(self, service: str) -> List[str]:
        """Return services that directly depend on *service*."""
        return [s for s, deps in self.edges.items() if service in deps]

    def all_services(self) -> List[str]:
        """Return a sorted list of all known services."""
        return sorted(self.services)

    # ------------------------------------------------------------------
    # Mermaid rendering
    # ------------------------------------------------------------------

    def render_mermaid(
        self,
        root_cause_services: Optional[List[str]] = None,
        affected_services: Optional[List[str]] = None,
    ) -> str:
        """Render the topology as a Mermaid ``graph TD`` block.

        *root_cause_services* are styled in red, *affected_services* in amber,
        and everything else stays the default colour.
        """
        root_cause_services = set(root_cause_services or [])
        affected_services = set(affected_services or []) - root_cause_services

        lines = ['graph TD']

        # Emit edges (or isolated nodes)
        emitted_nodes: Set[str] = set()
        for svc in sorted(self.services):
            deps = self.edges.get(svc, [])
            if deps:
                for dep in sorted(deps):
                    lines.append(f'    {svc}["{svc}"] --> {dep}["{dep}"]')
                    emitted_nodes.update([svc, dep])
            elif svc not in emitted_nodes:
                # Isolated node (no outgoing edges and not yet referenced)
                lines.append(f'    {svc}["{svc}"]')
                emitted_nodes.add(svc)

        # Style definitions
        if root_cause_services or affected_services:
            lines.append('')
        for svc in sorted(root_cause_services):
            if svc in self.services:
                lines.append(f'    style {svc} fill:#d32f2f,stroke:#b71c1c,color:#fff')
        for svc in sorted(affected_services):
            if svc in self.services:
                lines.append(f'    style {svc} fill:#f57c00,stroke:#e65100,color:#fff')

        return '\n'.join(lines)

"""Generates human-readable Markdown incident reports."""
import os
import re
import logging
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)

# Map internal root_cause identifiers to readable titles
_ROOT_CAUSE_TITLES = {
    'dependency_failure_redis': 'Redis dependency failure',
    'config_corruption': 'Configuration file corruption',
    'container_crash': 'Container process crash',
}


class ReportGenerator:
    """Produces a single Markdown incident report from the full context of one
    healing cycle (anomalies, diagnosis, remediation, verification, memory)."""

    def __init__(self, reports_dir: str = 'reports', topology=None):
        self.reports_dir = reports_dir
        self.topology = topology

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def generate(
        self,
        anomalies: List[Dict[str, Any]],
        diagnosis: Dict[str, Any],
        remediation_result: Dict[str, Any],
        verification: Dict[str, Any],
        similar_incidents: Optional[List[Dict[str, Any]]] = None,
        detection_time: Optional[str] = None,
    ) -> str:
        """Build a complete Markdown report string.  Every upstream value is
        treated defensively — missing or ``None`` fields never cause a crash."""

        diagnosis = diagnosis or {}
        remediation_result = remediation_result or {}
        verification = verification or {}
        anomalies = anomalies or []
        similar_incidents = similar_incidents or []

        resolved = verification.get('verified', False)
        root_cause = diagnosis.get('root_cause', 'unknown')
        title = self._build_title(root_cause, anomalies)
        det_time = detection_time or datetime.now(timezone.utc).isoformat()
        duration = self._format_duration(remediation_result, verification)

        sections: List[str] = []

        # -- Failure banner (top of report, only for unresolved) -----------
        if not resolved:
            sections.append(
                '> **UNRESOLVED** — This incident was **not** successfully '
                'remediated. Manual intervention is required.\n'
            )

        # -- Title ---------------------------------------------------------
        sections.append(f'# {title}\n')

        # -- Metadata table ------------------------------------------------
        outcome_label = 'Resolved' if resolved else 'NOT Resolved'
        sections.append('| Field | Value |')
        sections.append('|-------|-------|')
        sections.append(f'| **Outcome** | {outcome_label} |')
        sections.append(f'| **Detected** | {det_time} |')
        sections.append(f'| **Duration** | {duration} |')
        sections.append(f'| **Root cause** | `{root_cause}` |')
        confidence = diagnosis.get('confidence', 0)
        sections.append(f'| **Confidence** | {confidence:.0%} |')
        sections.append('')

        # -- Detected symptoms ---------------------------------------------
        sections.append('## Detected Symptoms\n')
        if anomalies:
            for a in anomalies:
                svc = a.get('service', 'unknown')
                sev = a.get('severity', 'unknown')
                msg = a.get('message', 'No message')
                sections.append(f'- **{svc}** ({sev}): {msg}')
        else:
            sections.append('_No anomaly data available._')
        sections.append('')

        # -- Diagnosis & Reasoning -----------------------------------------
        sections.append('## Diagnosis\n')
        readable_cause = _ROOT_CAUSE_TITLES.get(root_cause, root_cause)
        sections.append(f'**Root cause:** {readable_cause}\n')
        reasoning = diagnosis.get('reasoning', 'No reasoning recorded.')
        sections.append(f'{reasoning}\n')

        sim_ids = diagnosis.get('similar_incidents', [])
        if sim_ids:
            sections.append(
                f'_Confidence boosted to {confidence:.0%} because '
                f'{len(sim_ids)} similar past incident(s) were found in memory._'
            )
        sections.append('')

        # -- Remediation ---------------------------------------------------
        sections.append('## Remediation\n')
        actions = remediation_result.get('actions_executed', [])
        success = remediation_result.get('success', False)
        details = remediation_result.get('details', [])

        if actions:
            for i, act in enumerate(actions, 1):
                detail = details[i - 1] if (i - 1) < len(details) else ''
                sections.append(f'{i}. `{act}` — {detail}' if detail else f'{i}. `{act}`')
        else:
            sections.append('_No remediation actions were executed._')

        rem_dur = remediation_result.get('duration_seconds', 0)
        sections.append(f'\n**Remediation result:** {"Success" if success else "Failed"} '
                        f'({rem_dur:.1f}s)')
        sections.append('')

        # -- Verification --------------------------------------------------
        sections.append('## Verification\n')
        if resolved:
            sections.append('All health checks passed after remediation. '
                            'The incident is considered **resolved**.')
        else:
            remaining = verification.get('remaining_issues', [])
            sections.append('Health checks **failed** after remediation.\n')
            if remaining:
                sections.append('Remaining issues:')
                for issue in remaining:
                    sections.append(f'- {issue}')
        sections.append('')

        # -- Topology diagram ----------------------------------------------
        if self.topology:
            try:
                # Identify the root-cause service from diagnosis
                root_cause_svcs = []
                if root_cause:
                    for token in root_cause.split('_'):
                        if token in self.topology.services:
                            root_cause_svcs.append(token)

                # All other anomalous services are "affected"
                root_set = set(root_cause_svcs)
                affected_svcs = []
                for a in anomalies:
                    svc = a.get('service', '')
                    if svc and svc not in root_set:
                        affected_svcs.append(svc)

                mermaid = self.topology.render_mermaid(
                    root_cause_services=root_cause_svcs,
                    affected_services=affected_svcs,
                )
                sections.append('## Topology\n')
                sections.append('```mermaid')
                sections.append(mermaid)
                sections.append('```')
                sections.append('')
            except Exception as e:
                logger.warning(f'Failed to render topology diagram: {e}')

        # -- Similar past incidents ----------------------------------------
        sections.append('## Similar Past Incidents\n')
        if similar_incidents:
            for inc in similar_incidents[:3]:
                inc_id = inc.get('id', 'unknown')
                score = inc.get('score', 0)
                inc_cause = inc.get('root_cause', 'unknown')
                inc_outcome = inc.get('outcome', 'unknown')
                inc_actions = ', '.join(inc.get('actions_taken', []))
                sections.append(f'- **{inc_id}** (similarity {score:.2f}) — '
                                f'cause: {inc_cause}, outcome: {inc_outcome}, '
                                f'actions: {inc_actions}')
        else:
            sections.append('_No similar past incidents found in memory._')
        sections.append('')

        # -- Footer --------------------------------------------------------
        sections.append('---')
        sections.append(f'_Report generated by Anti-Venom ReportGenerator at '
                        f'{datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")}_')

        return '\n'.join(sections)

    def write_report(
        self,
        report_content: str,
        group_name: str,
        root_cause: str,
        timestamp: Optional[str] = None,
    ) -> str:
        """Write *report_content* to ``reports/<timestamp>_<group>_<desc>.md``
        and return the file path.  Creates the directory if needed."""
        os.makedirs(self.reports_dir, exist_ok=True)

        ts = timestamp or datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
        safe_group = re.sub(r'[^a-zA-Z0-9_-]', '', group_name)
        short_desc = re.sub(r'[^a-zA-Z0-9_-]', '_', root_cause)[:40]
        filename = f'{ts}_{safe_group}_{short_desc}.md'
        filepath = os.path.join(self.reports_dir, filename)

        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(report_content)

        logger.info(f'Incident report written to {filepath}')
        return filepath

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _build_title(root_cause: str, anomalies: List[Dict[str, Any]]) -> str:
        readable = _ROOT_CAUSE_TITLES.get(root_cause)
        if readable:
            services = sorted({a.get('service', '') for a in anomalies if a.get('service')})
            svc_str = ', '.join(services) if services else 'unknown service'
            return f'Incident: {readable} ({svc_str})'
        if anomalies:
            return f'Incident: {anomalies[0].get("message", root_cause)}'
        return f'Incident: {root_cause}'

    @staticmethod
    def _format_duration(remediation_result: Dict[str, Any],
                         verification: Dict[str, Any]) -> str:
        record = verification.get('incident_record', {})
        total = record.get('resolution_time_seconds', 0)
        if total:
            return f'{total:.1f}s'
        rem = remediation_result.get('duration_seconds', 0)
        if rem:
            return f'{rem:.1f}s (remediation only)'
        return 'unknown'

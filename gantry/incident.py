"""As-operated evidence projected from one report and project-bound unit observations."""
from .indexed import entry_values
from .model import Fault, digest


FIELDS = ('hardware', 'firmware', 'configuration')
UNKNOWN = {'unknown', 'not_acquired', 'not_captured', 'unverified'}


def _field_value(value):
    if not isinstance(value, str) or not value.strip() or value.strip().lower() in UNKNOWN:
        return None
    return value.strip()


def _unit_observations(service, s, project, unit_id, at):
    unit = s['entries'].get(unit_id, {})
    if (unit.get('type') != 'unit' or unit.get('retracted') or unit['zone'] != project['zone']
            or unit['data'].get('project_id') != project['id'] or at is None):
        return []
    # Each independent observer reports a complete configuration at one instant.
    # Keep tied observations; receipt order cannot resolve agreement or conflict.
    latest = {}
    for entry in entry_values(s['entries'], 'configuration_observation'):
        if entry.get('retracted') or entry['zone'] != project['zone']:
            continue
        data = entry['data']
        if data['unit'] != unit_id or not isinstance(data['source'], str):
            continue
        try:
            timestamp = service._timestamp(data['occurred_at'])
        except Fault:
            continue  # Legacy observations without a comparable time cannot anchor this event.
        if timestamp > at:
            continue
        prior, group = latest.get(data['source'], (timestamp, []))
        if timestamp > prior:
            group = []
        if timestamp >= prior:
            group.append(entry)
            latest[data['source']] = (timestamp, group)
    return sorted((e for _, group in latest.values() for e in group), key=lambda e: e['revision_id'])


def project_incident(service, s, actor, project, signal):
    if signal.get('kind') != 'observation' or not signal.get('unit'):
        return None
    try:
        at = service._timestamp(signal['occurred_at'])
    except Fault:
        # Older monitoring integrations allowed non-timezone timestamps.
        at = None
    sources = [(signal.get('observed_configuration') or {}, {
        'source': signal['integration_id'], 'revision_id': signal['revision_id'],
        'observed_at': signal['occurred_at']})]
    for obs in _unit_observations(service, s, project, signal['unit'], at):
        data = obs['data']
        config = s['revisions'].get(data['configuration'], {})
        if (config.get('type') != 'configuration' or config['zone'] != project['zone']
                or config.get('retracted') or s['entries'].get(config['id'], {}).get('retracted')):
            continue
        # A configuration carrying a project identity cannot describe another project.
        if config['data'].get('project_id', project['id']) != project['id']:
            continue
        sources.append((config['data']['slots'], {'source': data['source'],
            'revision_id': obs['revision_id'], 'configuration_revision': config['revision_id'],
            'observed_at': data['occurred_at']}))
    fields = {}
    for name in (*FIELDS, 'state_id'):
        evidence = []
        unresolved = False
        for slots, origin in sources:
            value = _field_value(slots.get(name))
            if value is None:
                if name in slots:  # Preserve explicit unknowns separately from omitted fields.
                    evidence.append(dict(origin, value=None))
                continue
            if name == 'state_id':
                try:
                    service._field_project_state(s, actor, project['id'], value)
                except Fault:
                    # Unresolvable or inaccessible version references cannot authorize a start.
                    unresolved = True
                    continue
            evidence.append(dict(origin, value=value))
        values = {row['value'] for row in evidence if row['value'] is not None}
        status = 'conflict' if len(values) > 1 else 'reported' if values and not unresolved else 'unknown'
        fields[name] = dict(status=status, value=next(iter(values)) if status == 'reported' else None,
                            evidence=evidence)
    state = fields.pop('state_id')
    attachments = []
    missing = 0
    for revision in signal.get('artifact_revisions', []):
        try:
            service._field_project_artifact(s, actor, project, revision)
        except Fault:
            missing += 1
        else:
            attachments.append(revision)
    incident = {'signal_id': signal['id'], 'signal_revision': signal['revision_id'],
        'unit': signal['unit'], 'title': signal['title'], 'occurred_at': signal['occurred_at'], 'fields': fields,
        'state_evidence': state, 'artifact_revisions': attachments, 'unavailable_artifact_count': missing,
        'observed_state_id': state['value'] if at is not None and all(f['status'] != 'conflict' for f in fields.values()) else None}
    incident['basis_id'] = digest(incident)
    return incident


def investigated_source(s, link):
    """Read the report as submitted to this session, even after later corrections."""
    original = s['revisions'][link['source_revision']]
    return {**original['data'], 'revision_id': original['revision_id']}


def incident_report(s, state):
    """Bound the offline symptom excerpt; keep the full report in its source revision."""
    incident = state.get('incident')
    if not incident:
        return {}
    original = s['revisions'][incident['signal_revision']]
    body = original['data']['body']
    return {'incident_report': {'title': original['data']['title'], 'body': body[:4000],
        'body_truncated': len(body) > 4000, 'session_id': state['session_id'],
        'signal_id': original['id'], 'revision_id': original['revision_id'],
        'artifact_revisions': incident['artifact_revisions']}}

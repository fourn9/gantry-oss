"""Conservative physical applicability. A procedure attests only its declared branches.

The station is responsible for sensing the assembly and executing the branches.
Core checks the attestation against the frozen plan and content-addressed snapshot.
It cannot discover an uninstrumented sensor, branch or physical change.
"""
import re

from .model import Fault, canonical, digest, require
from .store import Store


def _valid(test, code):
    require(test, code, 'Measurement applicability evidence is incomplete or inconsistent')


def _id(value):
    return (isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,160}', value)
            and value.lower() not in {'unknown','unspecified','unverified','none','null','missing','n.a.'})


def _version(obj, fields):
    return (isinstance(obj, dict) and set(obj) == {'version', *fields}
            and type(obj['version']) is int and obj['version'] == 1)


def _path(path):
    return len(Store.safe_name(path)) <= 512


def declaration(check):
    spec = check.get('evidence_scope')
    versions = ('requirement_revision','criterion_revision','procedure_revision')
    _valid(_version(spec, (*versions,'branches','subject_path')) and all(_id(spec[k]) for k in versions)
           and _path(spec['subject_path']) and spec['subject_path'] != check['report'],
           'scope_declaration_invalid')
    branches = spec['branches']
    _valid(isinstance(branches, dict) and 1 <= len(branches) <= 32 and
           all(_id(k) and isinstance(v, list) and len(v) <= 32 and
               all(_path(p) and p != check['report'] for p in v) and len(set(v)) == len(v)
               for k,v in branches.items()) and sum(map(len,branches.values())) <= 64
           and len(canonical(spec).encode()) <= 6144, 'scope_declaration_invalid')
    return spec


def _exceptions(obj):
    flags = []
    for key, reason in (('exceptions','scope_exception'), ('counterevidence','scope_counterevidence')):
        values = obj.get(key)
        _valid(isinstance(values, list) and len(values) <= 16 and all(_id(i) for i in values),
               'scope_exceptions_unknown')
        if values:
            flags.append(reason)
    return flags


def _physical(data):
    fields = ('unit','assembly','configuration')
    _valid(_version(data, (*fields,'exceptions','counterevidence')) and all(_id(data[k]) for k in fields),
           'physical_state_unknown')
    return _exceptions(data)


def _coverage(spec, observed, subject_hash, before, after):
    _valid(observed is not None,'scope_observation_missing')
    _valid(_version(observed, ('observer','subject_sha256','branches','exceptions','counterevidence'))
           and _id(observed['observer']) and isinstance(observed['branches'],dict)
           and len(canonical(observed).encode()) <= 12288,'scope_observation_invalid')
    flags = _exceptions(observed)
    if observed['subject_sha256'] != subject_hash:
        flags.append('physical_state_mismatch')
    if observed['branches'].keys() != spec['branches'].keys():
        flags.append('branch_coverage_incomplete')
    _valid(all(isinstance(trace,dict) and set(trace)=={'trace_id','dependencies'}
               and _id(trace['trace_id']) and isinstance(trace['dependencies'],dict)
               for trace in observed['branches'].values()),'scope_observation_invalid')
    for branch, declared in spec['branches'].items():
        if branch not in observed['branches']:
            continue
        trace = observed['branches'][branch]
        actual = trace['dependencies']
        if set(declared) != actual.keys():
            flags.append('dependency_coverage_incomplete')
            continue
        for path, value in actual.items():
            if (not value or before.get(path,{}).get('hash') != value or
                    after.get(path,{}).get('hash') != value):
                flags.append('dependency_observation_mismatch')
    return flags


def capture_scope(check, report, before, after, read_subject):
    """Bind independent input declarations and station-reported execution traces."""
    spec = declaration(check)
    path = spec['subject_path']
    subject = read_subject(path)
    flags = _physical(subject)
    subject_hash = before[path]['hash']
    if after.get(path,{}).get('hash') != subject_hash:
        flags.append('physical_state_mismatch')
    observed = report.get('scope_observation')
    flags.extend(_coverage(spec, observed, subject_hash, before, after))
    return {'subject':subject, 'subject_sha256':subject_hash, 'declared':spec,
            'observed':observed, 'criteria_sha256':digest(check['criteria']),
            'components':check['components'],
            'coverage':'incomplete' if flags else 'attested_for_declared_branches'}, list(dict.fromkeys(flags))


def submission_pins(core, check, report, manifest, *, files=None, context=None):
    """Independent Crew proof must cover the same physical premises as a Runner read."""
    if 'evidence_scope' not in check:
        _valid('source_scope' not in check, 'evidence_required')
        return {}
    from . import feature_provenance, inspection
    from .measurement_evidence import _EvidenceFiles
    files = files or _EvidenceFiles(core.store)
    try:
        proof, flags = capture_scope(check, report, manifest, manifest,
            lambda path: files.verified_json(manifest.get(path), 16384))
        _valid(not flags, 'scope_incomplete')
        spec = proof['declared']
        paths = {p for branch in spec['branches'].values() for p in branch} | {spec['subject_path']}
        if 'source_scope' in check:
            def read(path):
                paths.add(path)
                return files.verified_bytes(manifest.get(path),1024**2)
            feature_provenance.prove(check, manifest, context, read)
        for path in paths:
            _valid(not files.check(manifest.get(path), verify=True), 'scope_unavailable')
        return {p:manifest[p]['hash'] for p in paths}
    except inspection.INVALID as exc:
        raise Fault('evidence_required', 'Verify the physical subject and every declared branch') from exc


def _changed(item, path, before, after, reason):
    if before == after:
        return
    if not any(c['path'] == path for c in item['changes']):
        item['changes'].append(dict(path=path, before=before, after=after))
    item['reasons'].append(reason if after else 'scope_dependency_missing')


def compare_scope(item, check, manifest, files):
    """Only compare to the target after the source is authorized."""
    proof = item.get('scope_evidence')
    if not proof:
        return
    spec = declaration(check)
    old = proof['declared']
    flags = item['reasons']
    for key, code in (('criterion_revision','criterion_changed'),('procedure_revision','procedure_changed'),
                      ('requirement_revision','requirement_definition_changed'),('branches','dependency_scope_changed'),
                      ('subject_path','subject_binding_changed')):
        if old[key] != spec[key]:
            flags.append(code)
    if proof['criteria_sha256'] != digest(check['criteria']):
        flags.append('criterion_changed')
    path = spec['subject_path']
    info = manifest.get(path)
    subject = files.verified_json(info,16384)
    flags.extend(_physical(subject))
    item['target_subject'] = subject
    _changed(item,path,proof['subject_sha256'],info['hash'],'physical_state_changed')
    # A potentially new branch is decidable only if its declared prerequisites exist.
    actual = {p:h for trace in proof['observed']['branches'].values()
              for p,h in trace['dependencies'].items()} if proof['coverage']=='attested_for_declared_branches' else {}
    for path in sorted({p for deps in spec['branches'].values() for p in deps}):
        info = manifest.get(path)
        if path in actual:
            _changed(item,path,actual[path],(info or {}).get('hash'),'observed_dependency_changed')
        if not info:
            flags.append('scope_dependency_missing')
        else:
            reason = files.check(info, verify=True)
            if reason:
                flags.append(reason)


# Only positive, attributable change evidence can justify running the current check.
# Any future unknown failure code defaults to hold.
_RERUN = {'input_changed','physical_state_changed','observed_dependency_changed','criterion_changed',
          'procedure_changed','requirement_definition_changed','dependency_scope_changed',
          'subject_binding_changed','conditions_changed','check_definition_changed'}


def finalize(item, partial):
    reasons = list(dict.fromkeys(item['reasons']))
    proof = item.get('scope_evidence')
    if proof is None:
        reasons.append('scope_not_recorded')
    if partial:
        reasons.append('measurement_view_partial')
    if item['status'] not in {'pass','fail'}:
        reasons.append('observation_unknown')
    decision = ('hold' if set(reasons) - _RERUN else 'rerun' if reasons else 'reusable')
    item.update(decision=decision, decision_reasons=list(dict.fromkeys(reasons)))
    if item.get('scope_required') and decision == 'hold':
        item.update(applicability='hold', action='Resolve missing or conflicting evidence before deciding.')

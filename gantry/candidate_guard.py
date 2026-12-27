"""Policy shared by direct clients and the scoped project adapter."""
from .connection_policy import clean_bytes, safe_path
from .model import Fault, canonical, require

# Whole text replaces a file. No patch interpretation or commands from the model.
PATH = {'type': 'string', 'minLength': 1, 'maxLength': 512}
BASIS = {'type': 'string', 'minLength': 64, 'maxLength': 64}
INPUTS = {'type': 'array', 'minItems': 1, 'maxItems': 4, 'items': PATH}
EDITS = {'type': 'array', 'minItems': 1, 'maxItems': 4, 'items': {
    'type': 'object', 'additionalProperties': False, 'required': ['path', 'content'],
    'properties': {'path': PATH, 'content': {'type': 'string', 'maxLength': 16384}}}}
LIMIT = 48000


def changed(work, args):
    """Suppress repeated content only after a fresh access, policy and input check."""
    if args.get('if_work_basis') == work['work_basis']:
        return dict(state_id=work['state_id'], work_basis=work['work_basis'],
                    unchanged=True, formal_adoption=False)
    return work


def text(raw):
    try:
        require(len(raw) <= 16384 and b'\x00' not in raw, 'invalid_input', 'Use small UTF-8 text inputs')
        return clean_bytes(raw).decode()
    except UnicodeError:
        raise Fault('invalid_input', 'Use UTF-8 text') from None


def replacements(inputs, edits):
    result = {}
    seen = set()
    try:
        require(len(canonical(edits).encode()) <= LIMIT, 'invalid_input', 'Reduce the candidate size')
        for edit in edits:
            path = safe_path(edit['path'])
            require(path in inputs and path not in seen, 'scope_denied', 'Use distinct displayed inputs')
            seen.add(path)
            raw = edit['content'].encode()
            if text(raw) != inputs[path]:
                result[path] = raw
    except UnicodeError:
        raise Fault('invalid_input', 'Use UTF-8 text') from None
    require(result, 'invalid_input', 'No input changed')
    return result


def permitted(progress, *, saved):
    if progress is None:
        return True
    consultation = progress.get('consultation', {})
    if consultation.get('required'):
        return False
    if progress['status'] in ('common', 'conditional'):
        return True
    return (saved and progress['status'] == 'prefix_only' and bool(progress.get('frontier'))
            and not any(progress.get(k) for k in ('blocked_signals', 'infeasible_scenarios', 'conflicts', 'commitments'))
            and all(k not in progress or progress[k]['status'] == 'covered' for k in ('portfolio', 'sizing'))
            and ('timing' not in progress or progress['timing']['status'] == 'estimated')
            and all(q['recommendation'] in ('ask', 'defer', 'tie') for q in consultation.get('questions', [])))

"""Stateless row deltas over a *fresh*, authorized engineering brief.

No history or original values live in the cursor. Its signed row fingerprints
are a transport optimization only, never authority for a decision or a write.
"""
import base64
from collections import defaultdict, deque
import copy
import hmac
import json

from .engineering_brief import authority
from .model import canonical, digest, Fault, require

# Always resend current gaps, unresolved dependency edges and waiters.
BULK = ('measurements','requirements','open_checks','changes','components','impacts')
MAX_AGE_MS = 24*3600*1000
MAX_CURSOR = 24000


def _signature(actor, data):
    key = bytes.fromhex(actor['token_hash'])
    return hmac.digest(key, b'gantry.engineering.delta.v1\0'+data,'sha256')


def _restore(core,s,actor,token,scope,now):
    if not token or len(token)>MAX_CURSOR:
        return None
    try:
        raw = base64.b64decode(token,altchars=b'-_',validate=True)
        tag, data = raw[:32], raw[32:]
        if not hmac.compare_digest(tag, _signature(actor,data)):
            return None
        old = json.loads(data)
        if (old['scope']!=scope or set(old['hashes'])!=set(BULK) or not 0 <= now-old['at'] <= MAX_AGE_MS
                or not 0 <= s['seq']-old['seq'] <= 4096):
            return None
        for sid in set(old['states']):
            core._continuity_state(s,actor,sid)
        return old
    except (ValueError,TypeError,KeyError,Fault,RecursionError):
        return None


def _digest_row(row):
    return base64.urlsafe_b64encode(bytes.fromhex(digest(row))).decode().rstrip('=')


def refresh(core, s, actor, session, current, token):
    """Return an entire replacement whenever a prior read is not trustworthy."""
    def full(reason, cursor=None):
        return {**current,'refresh':dict(mode='full', reason=reason, cursor=cursor, sha256=digest(current))}
    if current['partial']:
        return full('partial')
    if current.get('next_page'):
        return full('paged')
    now = core.clock()
    scope = digest([current['schema'], authority(s,actor,session),current['purpose'],current['target']['project_id']])
    old = _restore(core,s,actor,token,scope,now)
    hashes = {k:[_digest_row(row) for row in current[k]] for k in BULK}
    checksum = digest(current)
    data = canonical(dict(scope=scope, at=now, seq=s['seq'], hashes=hashes, sha256=checksum,
                          states=[current['target'][k] for k in ('state_id','baseline_state_id')])).encode()
    cursor = base64.urlsafe_b64encode(_signature(actor,data)+data).decode()
    if len(cursor)>MAX_CURSOR:
        return full('window_exceeded')
    if old is None:
        return full('reset' if token is not None else 'initial', cursor)
    result = dict(current)
    order, removed = {}, {}
    for group in BULK:
        remaining = defaultdict(deque)
        for i, key in enumerate(old['hashes'][group]):
            remaining[key].append(i)
        values, refs = [], []
        for key, row in zip(hashes[group],current[group]):
            if remaining[key]:
                refs.append(remaining[key].popleft())
            else:
                values.append(row)
                refs.append(-len(values))
        result[group], order[group] = values, refs
        removed[group] = sorted(i for unused in remaining.values() for i in unused)
    result['refresh'] = dict(mode='delta', previous_cursor_sha256=digest(token), previous_sha256=old['sha256'],
                             order=order, removed=removed, cursor=cursor, sha256=checksum)
    return result if len(canonical(result).encode())<=98304 else full('window_exceeded')


def apply_engineering_delta(previous, response):
    """Merge a response locally. A full response replaces all prior rows, even on reset."""
    info = response.get('refresh',{})
    if info.get('mode')=='full':
        return copy.deepcopy(response)
    old = previous.get('refresh',{})
    body = {k:v for k,v in previous.items() if k!='refresh'}
    require(info.get('mode')=='delta' and old.get('mode')=='full' and old.get('cursor')
            and digest(old['cursor'])==info.get('previous_cursor_sha256')
            and digest(body)==info.get('previous_sha256'), 'stale_basis', 'Request a fresh engineering brief')
    result = {k:v for k,v in response.items() if k!='refresh'}
    try:
        for group in BULK:
            result[group] = [body[group][i] if i>=0 else response[group][-i-1] for i in info['order'][group]]
    except (TypeError,KeyError,IndexError) as exc:
        raise Fault('stale_basis','Incomplete delta. Fetch a fresh brief') from exc
    require(digest(result)==info.get('sha256'),'stale_basis','Rows do not match the current read. Refresh')
    result['refresh'] = dict(mode='full', reason='merged',cursor=info.get('cursor'),sha256=info['sha256'])
    return copy.deepcopy(result)

"""Selected JSON values from immutable bytes, not inferred engineering semantics."""
from decimal import Decimal, InvalidOperation
import json
import math
import re
from .model import Fault, require
from .connection_policy import SECRET


def extract(service, s, actor, a, fx, n, con):
    service.allowed(actor, 'record')
    state=service._continuity_state(s,actor,a['state_id'])
    manifest=service._manifest(s,state['snapshot']); info=manifest.get(a['path'])
    require(info and info['size']<=1024**2,'invalid_input','Saved JSON source up to 1 MiB required')
    raw=b''.join(service.store.verified_parts(info))
    data = checked_document(raw)
    sources=[];fields=[];missing=[]
    for item in a['fields']:
        pointer=item['pointer']
        value = scalar_at(data, pointer)
        sources.append({'revision_id':state['snapshot'],'path':a['path'],'sha256':info['hash'],'locator':pointer or 'whole-document'})
        fields.append({k:v for k,v in item.items() if k!='pointer'} | {'value':value,
            'classification':'unknown' if value is None else 'declared','source_index':len(sources)-1,
            'method':'json-pointer/v1; source value extracted; units/frame/time supplied by caller'})
        if value is None:missing.append(item['name']+': missing or null at '+pointer)
    return service.cmd_record_evidence_view(s,actor,{
        'state_id':state['id'],'subject_id':a['subject_id'],'profile':a['profile'],
        'extractor':'saved-json-pointer/v1','sources':sources,'fields':fields,'missing':missing,
        'extensions':{'coverage':'selected scalar pointers only','unselected_native_data':'preserved in source artifact',
            'semantics':'caller-declared units/frame/time; not physical verification'}},fx,n,con)

def _transfer_integer(token):
    require(token != '-0', 'invalid_input', 'JSON integer transfer would discard the negative zero sign')
    return int(token)


def _roundtrippable(token):
    """A transfer must preserve the decimal value, including neighbouring fields."""
    value = float(token)
    require(math.isfinite(value) and Decimal(token) == Decimal(repr(value)), 'invalid_input',
            'Numeric precision would be lost. Preserve the original JSON and request an exact export')
    return value


def checked_document(raw, *, transfer=False):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, 'invalid_input', 'Duplicate JSON key')
            result[key] = value
        return result

    def constant(_):
        raise Fault('invalid_input', 'Nonfinite JSON constant')

    try:
        data = json.loads(raw, object_pairs_hook=pairs, parse_constant=constant,
                          parse_int=_transfer_integer if transfer else int,
                          parse_float=_roundtrippable if transfer else float)
        rendered = json.dumps(data).encode()
        if transfer:
            # The writer uses UTF-8. Reject isolated surrogates even outside the selected field.
            json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
    except (ValueError, InvalidOperation, RecursionError) as exc:
        raise Fault('invalid_input', 'Valid bounded JSON required') from exc
    require(not SECRET.search(rendered), 'credential_detected', 'Potential credential; content not retained')
    return data


def scalar_at(data, pointer):
    require(pointer=='' or pointer.startswith('/'),'invalid_input','JSON pointer must be empty or start with slash')
    require(not re.search(r'~(?![01])',pointer),'invalid_input','Invalid JSON pointer escape')
    value=data
    for part in ([] if pointer=='' else pointer[1:].split('/')):
        key=part.replace('~1','/').replace('~0','~')
        if isinstance(value,list):
            require(bool(re.fullmatch(r'0|[1-9][0-9]*',key)),'invalid_input','Canonical array index required')
            value=value[int(key)] if len(key)<10 and int(key)<len(value) else None
        elif isinstance(value,dict):value=value.get(key)
        else:value=None
    require(value is None or type(value) in (str,int,float,bool),'invalid_input','Select scalar fields, not entire documents')
    require(type(value) is not float or math.isfinite(value),'invalid_input','Finite numeric field required')
    return value

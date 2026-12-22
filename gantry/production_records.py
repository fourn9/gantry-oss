"""Identifiers and bounded projection reads shared by production commands."""
import json
from .continuity_adapter import SECRET
from .manifest_store import unpack
from .model import canonical, digest, identifier, require


def unit_key(project_id, serial):
    return 'serial_' + digest([project_id, identifier(serial)])


def group_key(policy_id, check_id, code):
    return 'symptom_' + digest([policy_id, check_id, code])


def policy_key(project_id, version):
    return 'inspection_' + digest([project_id, version])


def safe_payload(data):
    encoded = canonical(data).encode()
    require(len(encoded) <= 96 * 1024 and not SECRET.search(encoded), 'invalid_input',
            'Submit a bounded, sanitized report. Store larger evidence in a project artifact.')


def page(con, collection, subject, args):
    limit = args.get('limit', 50)
    records = con.execute('SELECT body FROM records WHERE collection=? AND subject_id=? AND created_seq>? '
                          'ORDER BY created_seq,id LIMIT ?', (collection,subject,args.get('after',0),limit+1)).fetchall()
    rows = [unpack(con,json.loads(body)) for body, in records[:limit]]
    return {'items':rows, 'cursor':rows[-1]['created_seq'] if rows else args.get('after',0),
            'has_more':len(records)>limit}

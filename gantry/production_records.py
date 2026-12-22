"""Identifiers and bounded projection reads shared by production commands."""
from .continuity_adapter import SECRET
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


def page(s, con, collection, subject, args):
    limit = args.get('limit', 50)
    ids = con.execute('SELECT id FROM records WHERE collection=? AND subject_id=? AND created_seq>? '
                      'ORDER BY created_seq,id LIMIT ?', (collection,subject,args.get('after',0),limit+1)).fetchall()
    rows = [s[collection][r[0]] for r in ids[:limit]]
    return {'items':rows, 'cursor':rows[-1]['created_seq'] if rows else args.get('after',0),
            'has_more':len(ids)>limit}

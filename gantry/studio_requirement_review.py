"""Reviewer findings anchored to a shared work version and its actual source files."""
from .contracts import S, register
from .model import require


SOURCE = {'type': 'object', 'additionalProperties': False,
          'properties': {'role': {'enum': ['design', 'control', 'test', 'other']},
                         'path': S, 'hash': {'type': 'string', 'pattern': '^[a-f0-9]{64}$'}},
          'required': ['role', 'path', 'hash']}
FIELDS = {
    'work_id': S, 'state_id': S, 'requirement_id': S, 'revision_id': S,
    'finding': {'type': 'string', 'minLength': 1, 'maxLength': 2000},
    'disposition': {'enum': ['discrepancy', 'reviewed']},
    'sources': {'type': 'array', 'minItems': 2, 'maxItems': 12, 'items': SOURCE},
    'mentions': {'type': 'array', 'maxItems': 20, 'items': S},
}
register('studio_record_requirement_review', FIELDS, list(FIELDS))


def review_from_message(message):
    return {**message['requirement_review'], 'id': message['id'], 'thread_id': message['thread_id'],
            'state_id': message['state_id'], 'finding': message['body'],
            'author': message['author'], 'at': message['at']}


def requirement_reviews(s, actor, con, state, *, requirement=None):
    session = s['dev_sessions'][state['session_id']]
    # Delegated access to a baseline snapshot alone does not grant access to its discussions.
    if actor['id'] not in session['actors'] and actor['id'] != session['owner'] and 'admin' not in actor['permissions']:
        return {'requirement_reviews': [], 'requirement_reviews_truncated': False}
    where = ["collection='studio_messages'", 'session_id=?', 'state_id=?',
             "json_type(body,'$.value.requirement_review')='object'"]
    args = [session['id'], state['id']]
    if requirement:
        where.extend(["json_extract(body,'$.value.requirement_review.requirement_id')=?",
                      "json_extract(body,'$.value.requirement_review.revision_id')=?"])
        args.extend([requirement['requirement_id'], requirement['revision_id']])
    rows = con.execute('SELECT id FROM records WHERE ' + ' AND '.join(where) +
                       ' ORDER BY created_seq DESC,id DESC LIMIT 51', args).fetchall()
    return {'requirement_reviews': [review_from_message(s['studio_messages'][r[0]]) for r in rows[:50]],
            'requirement_reviews_truncated': len(rows) > 50}


class RequirementReviewMixin:
    def cmd_studio_record_requirement_review(self, s, actor, a, fx, n, con):
        self.allowed(actor, 'record')
        ref = {k: a[k] for k in ('requirement_id', 'revision_id')}
        target = {'work_id': a['work_id'], 'state_id': a['state_id'], 'anchor': {'kind': 'requirement', **ref}}
        work, session, state, _ = self._studio_target(s, actor, target)
        shared = con.execute("SELECT 1 FROM records WHERE collection='dev_shares' AND session_id=? AND state_id=? "
                             "AND COALESCE(json_extract(body,'$.value.change_id'),json_extract(body,'$.change_id'))=? LIMIT 1",
                             (session['id'], state['id'], work['id'])).fetchone()
        require(shared, 'invalid_state', 'Share this work version before recording its review')
        manifest = self._manifest(s, state['snapshot'])
        paths = set()
        for source in a['sources']:
            path = source['path']
            require(path not in paths, 'invalid_input', 'Choose distinct source files')
            require(path in manifest and manifest[path]['hash'] == source['hash'],
                    'invalid_input', 'A selected source does not match this shared version')
            paths.add(path)
        metadata = {'work_id': work['id'], **ref, 'disposition': a['disposition'], 'sources': a['sources']}
        message = self._studio_record_comment(s, actor, {**target, 'body': a['finding'], 'mentions': a['mentions']},
                                              fx, n, con, review=metadata)
        return {'review': review_from_message(message), 'message': message}

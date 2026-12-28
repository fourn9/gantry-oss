"""A project can hand off a set of native tool exports as one immutable input."""
import re
import unicodedata

from .model import digest, identifier, require, uid
from .production_records import safe_payload


def job_key(source_id, job):
    return 'import_' + digest([source_id,identifier(job)])


def _portable(name, dirs, files):
    """Do not create ambiguous files on a case-insensitive Runner."""
    parts = unicodedata.normalize('NFC',name).casefold().split('/')
    require(all(not re.fullmatch(r'(?:con|nul|aux|prn|com[1-9]|lpt[1-9])(?:\..*)?',p)
                and not p.endswith((' ','.')) for p in parts), 'invalid_input','Reserved path component')
    parents = {'/'.join(parts[:i]) for i in range(1,len(parts))}
    key = '/'.join(parts)
    require(not parents.intersection(files) and key not in dirs and key not in files,
            'invalid_input','Conflicting file or directory names')
    dirs.update(parents)
    files.add(key)


def _available(s, revision):
    source = s['revisions'].get(revision)
    current = source and s['entries'].get(source['id'])
    return bool(current and not source.get('retracted') and not current.get('retracted'))


class ToolInputsMixin:
    def _tool_selection(self, s, state):
        """A candidate may change files without silently changing its external basis."""
        snap = state.get('source_bundle') or state.get('snapshot')
        bundle = s.get('tool_bundles',{}).get(snap)
        if not bundle:
            require(not state.get('source_bundle'), 'integrity_error','Missing tool bundle')
            return None
        inputs, current, available = [], True, _available(s,snap)
        for pin in bundle['inputs']:
            latest = s.get('tool_heads',{}).get(pin['source_id'],{})
            usable = _available(s,pin['snapshot'])
            same = latest.get('latest') == pin['revision_id']
            available = available and usable
            current = current and same
            inputs.append({**pin,'current':same,'available':usable,
                           'latest_id':latest.get('latest'),'latest_revision':latest.get('revision')})
        return {**bundle,'inputs':inputs,'current':current,'available':available,
                'blocked':not available or (bundle['freshness']=='require_latest' and not current),
                'coverage':'Saved inputs only. Latest refers to imports in this ledger, not live tool state.'}

    def _tool_blocked(self, s, state):
        return (self._tool_selection(s,state) or {}).get('blocked',False)

    def _project_selection(self, s, project, state):
        selection = self._tool_selection(s,state)
        if selection:
            require(selection['project_id']==project['id'],'scope_denied','Source bundle belongs to another project')
        return selection

    def cmd_get_tool_inputs(self, s, actor, a, fx, n, con):
        project = self._project(s,actor,a['project_id'])
        result = self._project_selection(s,project,a)
        require(result, 'not_found','No tool inputs for this snapshot')
        return result

    def cmd_compose_tool_inputs(self, s, actor, a, fx, n, con):
        self.allowed(actor,'record')
        project = self._project(s,actor,a['project_id'])
        safe_payload(a)
        inputs, files = [], {}
        sources, mounts, dirs, paths = set(), set(), set(), set()
        size = 0
        for part in a['inputs']:
            mount = identifier(part['mount'])
            require(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}',mount) and mount.lower() not in mounts,
                    'invalid_input','Choose distinct, portable top-level directories')
            mounts.add(mount.lower())
            item = self._dev_get(s,'tool_revisions',part['revision_id'])
            require(item['project_id']==project['id'],'scope_denied','Source belongs to another project')
            key = item['subject_id']
            if 'job_id' in part:
                job = self._dev_get(s,'tool_import_jobs',job_key(key,part['job_id']))
                require(job['revision_id']==item['id'],'conflict','Job is for another revision')
            require(key not in sources,'invalid_input','Select one revision per tool object')
            sources.add(key)
            if a['freshness']=='require_latest':
                require(s['tool_heads'][key]['latest']==item['id'],'stale_basis','An imported revision has advanced')
            artifact = self._dev_artifact(s,item['snapshot'])
            require(artifact['zone']==project['zone'],'scope_denied','Source zone mismatch')
            inputs.append({**part,'source_id':key,**{k:item[k] for k in
                ('source','object_id','revision','category','snapshot')}})
            for path, info in artifact['data']['files'].items():
                name = self.store.safe_name(mount+'/'+path)
                _portable(name,dirs,paths)
                size += info['size']
                require(size<=1024**3 and len(files)<10000,'invalid_input','Composition exceeds 1 GiB or 10,000 files')
                require('chunks' not in info,'invalid_input','Select a complete tool export')
                self.store.read_blob(info['hash'],expected_size=info['size'])
                files[name] = info
        # Reuse verified blobs. A plain manifest also works with offline restore.
        artifact = self._entry(uid('artifact'),'artifact_snapshot',project['zone'],
            dict(files=files,source=dict(type='tool_inputs',project_id=project['id']),restorable=True,
                 capture_scope='Selected native tool exports, mounted by directory',
                 missing_dependencies=['unsaved edits','unsubmitted dependencies','live tool state']),None)
        self._save_entry(s,fx,artifact)
        snapshot = artifact['revision_id']
        meta = dict(project_id=project['id'],actor=actor['id'],snapshot=snapshot,
                    file_count=len(files),bytes=size,created_at=self.clock(),summary=a['summary'])
        upload = dict(meta,id=uid('upload'),category='other',session_id=None)
        self._dev_save(s,fx,'product_uploads',upload)
        bundle = dict(meta,id=snapshot,subject_id=project['id'],inputs=inputs,upload_id=upload['id'],
                      freshness=a['freshness'],created_seq=s['seq']+1)
        return self._dev_save(s,fx,'tool_bundles',bundle)

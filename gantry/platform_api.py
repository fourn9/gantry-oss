"""Application integration. One metadata envelope per project and committed command."""
from .contracts import CONTRACTS
from .interfaces import SURFACES
from .model import digest, identifier, require
from .production_records import page, safe_payload
from .tool_inputs import ToolInputsMixin, job_key

# Do not forward payload contents, free text, secrets, execution leases, or paths.
PROJECT_RECORDS = {'product_projects','product_integrations','product_signals','product_sessions',
                   'product_uploads','tool_revisions','tool_import_jobs','tool_bundles','production_activity'}
SESSION_RECORDS = {'dev_sessions','dev_changes','dev_shares','dev_states','dev_evaluations',
                   'dev_contracts','dev_executions','change_reviews','bot_tasks','bot_issues'}


def tool_key(a):
    return 'tool_' + digest([a['project_id'],identifier(a['source']),identifier(a['object_id'])])


def revision_key(source_id, revision):
    return 'external_' + digest([source_id, revision])


def associated_project(s, table, obj):
    if table=='product_projects':
        return obj['id']
    if table in PROJECT_RECORDS:
        return obj.get('project_id')
    if table in SESSION_RECORDS:
        sid = obj['id'] if table=='dev_sessions' else obj.get('session_id')
        return s.get('product_sessions',{}).get(sid,{}).get('project_id')
    return None


class PlatformMixin(ToolInputsMixin):
    def cmd_describe_api(self, s, actor, a, fx, n, con):
        ops = SURFACES[a['surface']]
        if 'allowed_commands' in actor:
            ops = ops.intersection(actor['allowed_commands'])
        result = {'version':'v1','surface':a['surface'],'ledger_id':s['ledger_id'],'caller':actor['id'],
                  'boundary':'Operations allowed by the route and credential ceiling. Resource, role and state checks still apply.'}
        if 'operation' in a:
            name = a['operation']
            require(name in ops, 'not_found','Operation unavailable')
            return {**result,'operation':name,'read_only':name in self.READS, **CONTRACTS[name]}
        return {**result,'operations':[{'name':name,'read_only':name in self.READS} for name in sorted(ops)]}

    def _project_events(self, s, actor, command, effects):
        """Runs in the write transaction. Workspaces upgraded in place start at the first new change."""
        by_project = {}
        for effect in effects:
            table, obj = effect['table'],effect['value']
            pid = associated_project(s,table,obj)
            if not pid:
                continue
            row = by_project.setdefault(pid, {'resources':{},'partial':False})
            if table=='production_activity':
                row['production'] = {k:obj[k] for k in ('id','kind','unit','reference','stage','policy_id',
                                                        'process_change_id','process_revision','station','signal_id') if k in obj}
            if len(row['resources'])>=64:
                row['partial'] = True
                continue
            row['resources'][(table, obj['id'])] = {'type':table,'id':obj['id'],
                **{k:obj[k] for k in ('version','revision_id','session_id','state_id') if k in obj}}
        for pid, row in by_project.items():
            seq = s['seq']+1
            row.update(id='activity_' + digest([pid,seq]),subject_id=pid,project_id=pid,
                       created_seq=seq,command=command,actor=actor['id'],recorded_at=self.clock(),
                       resources=list(row['resources'].values()))
            self._dev_save(s,effects,'project_activity',row)

    def cmd_project_events(self, s, actor, a, fx, n, con):
        self._project(s,actor,a['project_id'])
        return page(con,'project_activity',a['project_id'],a)

    def cmd_get_tool_revision(self, s, actor, a, fx, n, con):
        self._project(s,actor,a['project_id'])
        source_id = tool_key(a)
        if 'job_id' in a:
            job = self._dev_get(s,'tool_import_jobs',job_key(source_id,a['job_id']))
            revision = self._dev_get(s,'tool_revisions',job['revision_id'])
            require(a.get('revision',revision['revision'])==revision['revision'],'conflict','Job revision mismatch')
            return {**revision,'import_job':job}
        key = (revision_key(source_id,a['revision']) if 'revision' in a
               else self._dev_get(s,'tool_heads',source_id)['latest'])
        return self._dev_get(s,'tool_revisions',key)

    def cmd_submit_tool_revision(self, s, actor, a, fx, n, con):
        self.allowed(actor,'record')
        self._project(s,actor,a['project_id'])
        source_id = tool_key(a)
        key = revision_key(source_id,a['revision'])
        head = s.get('tool_heads',{}).get(source_id,{})
        data = {k:v for k,v in a.items() if k not in {'basis','intent','files','job_id','attempts'}}
        safe_payload(data)
        job = None
        attempts = {}
        if 'attempts' in a:
            from .tool_attempts import checked
            require('job_id' in a,'invalid_input','Name the tool job for these attempts')
            attempts['attempts'] = checked(a['attempts'])
        if 'job_id' in a:
            jid = job_key(source_id,a['job_id'])
            safe_payload({'job_id':a['job_id']})
            job = s.get('tool_import_jobs',{}).get(jid)
            require(not job or (job['revision_id']==key and job.get('attempts')==a.get('attempts')),
                    'conflict','Import job already bound to another revision or attempt history')
        require(a['revision'].strip(), 'invalid_input','A native revision is required')
        existing = s.get('tool_revisions',{}).get(key)
        fingerprint = digest([actor['id'],data,a['files']])
        if existing:
            require(existing['fingerprint']==fingerprint, 'conflict','Source revision reused with different input')
            row = existing
        else:
            require(head.get('revision')==a['expected_revision'], 'stale_basis','Refresh the imported predecessor')
            upload = self.cmd_upload_project_files(s,actor,{k:a[k] for k in ('project_id','category','summary','files')},
                                                   fx,n,con)
            row = dict(data,id=key, subject_id=source_id,created_seq=s['seq']+1, actor=actor['id'],
                       snapshot=upload['snapshot'],upload_id=upload['id'],fingerprint=fingerprint,
                       coverage='Submitted files only. Unsaved changes and unsubmitted dependencies are unknown.')
            self._dev_save(s,fx,'tool_heads',dict(id=source_id,latest=key,revision=a['revision']))
            self._dev_save(s,fx,'tool_revisions',row)
        if 'job_id' not in a:
            return row
        if not job:
            job = self._dev_save(s,fx,'tool_import_jobs',dict(id=jid,job_id=a['job_id'],actor=actor['id'],
                project_id=a['project_id'],subject_id=source_id,revision_id=key,created_seq=s['seq']+1,**attempts))
        return {**row,'import_job':job}

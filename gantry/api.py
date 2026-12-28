"""Gantry HTTP clients. Use one credential per principal. No model or cloud SDK required."""
import base64
from pathlib import Path

from .client import Client
from .engineering_delta import apply_engineering_delta
from .interfaces import SURFACES
from .model import digest, require


class _Surface(Client):
    @property
    def prefix(self):
        return '/v1/'+self.surface+'/'

    def call(self, command, arguments=None, key=None):
        from .service import Service
        require(command in SURFACES[self.surface],'not_found','Operation unavailable on this API')
        require(command in Service.READS or isinstance(key,str) and 1<=len(key)<=200,
                'invalid_input','A stable idempotency key is required for writes')
        return super().call(command,arguments,key)

    def describe(self, operation=None):
        payload = {'surface':self.surface}
        if operation:
            payload['operation'] = operation
        return self.call('describe_api',payload)

    def unit(self, project_id, unit):
        return self.call('get_production_unit',dict(project_id=project_id,unit=unit))

    def observation(self, project_id, observation_id):
        return self.call('get_production_observation',dict(project_id=project_id,observation_id=observation_id))

    def tool_inputs(self, project_id, snapshot):
        return self.call('get_tool_inputs',dict(project_id=project_id,snapshot=snapshot))

    def context(self, state_id, *, baseline_state_id=None, purpose=None, with_cursor=False, since=None,
                progress_path=None, page=None):
        args = {'state_id':state_id}
        if page is not None:
            args['page'] = page
        if progress_path is not None:
            args['progress_path'] = progress_path
        if purpose is not None:
            args['purpose'] = purpose
        if with_cursor:
            args['with_cursor'] = True
        if since is not None:
            args['since'] = since
        if baseline_state_id:
            args['baseline_state_id'] = baseline_state_id
        return self.call('get_engineering_context',args)

    def tool_revision(self, project_id, source, object_id, *, revision=None, job_id=None):
        args = dict(project_id=project_id,source=source,object_id=object_id)
        if revision is not None:
            args['revision'] = revision
        if job_id is not None:
            args['job_id'] = job_id
        return self.call('get_tool_revision',args)

    def change_trace(self, *, change_id=None, state_id=None, offset=0, limit=20):
        require((change_id is None) != (state_id is None), 'invalid_input', 'Name one change or state')
        scope = dict(change_id=change_id) if change_id is not None else dict(state_id=state_id)
        return self.call('get_change_trace',dict(scope,offset=offset,limit=limit))

    def work_phase(self, change_id, state_id, action, *, key, phase=None, span_id=None, parent_id=None):
        args = dict(change_id=change_id,state_id=state_id,action=action)
        args.update({k:v for k,v in dict(phase=phase,span_id=span_id,parent_id=parent_id).items() if v is not None})
        return self.call('record_work_phase',args,key)

    def calculation_options(self, state_id, *, plan_path, check_id, recipe, goals, strategy='combined'):
        return self.call('get_calculation_options',dict(state_id=state_id,plan_path=plan_path,
                         check_id=check_id,recipe=recipe,goals=goals,strategy=strategy))

    def record_calculation_comparison(self, options, *, key):
        """Submit the original question and fingerprint. Core recomputes all answers."""
        require(options.get('fingerprint'), 'stale_basis', 'Refresh calculation options first')
        args = {k:options[k] for k in ('state_id','plan_path','check_id','recipe','strategy')}
        args['goals'] = [{k:g[k] for k in ('id','value','unit','tolerance')} for g in options['goals']]
        return self.call('record_calculation_comparison',dict(args,if_fingerprint=options['fingerprint']),key)


class EngineeringClient(_Surface):
    """Direct agent use. Propose checks here. Execute approved recipes with a separate Runner."""
    surface = 'engineering'

    def work(self, state_id, *, if_work_basis=None):
        """Read complete editable inputs and the owner-approved check for this exact head."""
        args = dict(state_id=state_id)
        if if_work_basis is not None:
            args['if_work_basis'] = if_work_basis
        return self.call('get_engineering_work', args)

    def prepare_candidate(self, work, *, edits, rationale, key):
        """Submit complete text edits and request an offline check, without selecting the draft."""
        return self.call('prepare_engineering_candidate', dict(state_id=work['state_id'],
                         work_basis=work['work_basis'], edits=edits, rationale=rationale), key)

    def request_saved_check(self, work, *, rationale, key):
        """Request the approved check on an unshared head without writing files."""
        return self.call('request_saved_engineering_check', dict(state_id=work['state_id'],
                         work_basis=work['work_basis'], rationale=rationale), key)

    def check_result(self, contract_id, *, if_result_basis=None):
        """Read current evidence for this proposal, including negative results."""
        args = dict(contract_id=contract_id)
        if if_result_basis is not None:
            args['if_result_basis'] = if_result_basis
        return self.call('get_engineering_check_result', args)

    def knowledge(self, state_id, query, **options):
        return self.call('search_engineering_knowledge',dict(state_id=state_id,query=query,**options))

    def investigate(self, project_id, unit, check_id, **options):
        return self.call('get_unit_investigation',dict(project_id=project_id,unit=unit,check_id=check_id,**options))

    def preview(self, project_id, unit, *, expected_head, policy_version, changes, touched):
        return self.call('preview_unit_rework',dict(project_id=project_id,unit=unit,expected_head=expected_head,
                         policy_version=policy_version,changes=changes,touched=touched))

    def propose_action(self, investigation, *, key, **plan):
        failure = investigation['failure']
        return self.call('propose_unit_action',dict(project_id=failure['project_id'],unit=failure['unit'],
            failure_id=failure['id'],expected_head=investigation['current']['head'],
            check_id=investigation['check_id'],**plan),key)

    def request_checks(self, action_id, *, expected_head, station, stage, key):
        return self.call('request_unit_checks', dict(action_id=action_id,expected_head=expected_head,
                                                  station=station,stage=stage),key)

    def request_check(self, state_id, *, recipe, recipe_hash, verdict_file, title, rationale, acceptance, key,
                      engineering_basis=None, measurement=None):
        return self.call('request_engineering_check',dict(state_id=state_id,recipe=recipe,recipe_hash=recipe_hash,
                         verdict_file=verdict_file,title=title,rationale=rationale,acceptance=acceptance,
                         **({'measurement':measurement} if measurement is not None else {}),
                         **({'engineering_basis':engineering_basis} if engineering_basis is not None else {})),key)


class PlatformClient(_Surface):
    """For application, operator, station or Runner clients using distinct credentials."""
    surface = 'platform'

    def configure_production(self, policy, *, key):
        return self.call('configure_production',policy,key)

    def station_work(self, project_id, station, unit):
        return self.call('get_station_work',dict(project_id=project_id,station=station,unit=unit))

    def station_requests(self, project_id, station, *, after=0, limit=50):
        return self.call('list_station_requests',dict(project_id=project_id,station=station,after=after,limit=limit))

    def report(self, observation, *, key=None):
        # Preserve the predecessor observed by the source. Never auto-rebase on retry.
        return self.call('record_production_event',observation,key or 'observation:'+digest(observation))

    def submit_revision(self, project_id, source, object_id, revision, expected_revision, files, *,
                        category, summary, key=None, job_id=None, attempts=None):
        args = dict(project_id=project_id,source=source,object_id=object_id,revision=revision,
                    expected_revision=expected_revision,category=category,summary=summary,
                    files={path:base64.b64encode(content).decode('ascii') for path,content in files.items()})
        if job_id is not None:
            args['job_id'] = job_id
        if attempts is not None:
            args['attempts'] = attempts
        return self.call('submit_tool_revision',args,key or 'tool:'+digest(args))

    def events(self, project_id, *, after=0, limit=50):
        return self.call('project_events',dict(project_id=project_id,after=after,limit=limit))

    def compose(self, project_id, mounts, *, freshness, summary, key, jobs=None):
        jobs = {} if jobs is None else jobs
        require(isinstance(jobs,dict) and set(jobs)<=set(mounts),'invalid_input','Job needs a matching mount')
        inputs = [dict(mount=k,revision_id=v,**({'job_id':jobs[k]} if k in jobs else {}))
                  for k,v in sorted(mounts.items())]
        return self.call('compose_tool_inputs',dict(project_id=project_id,inputs=inputs,
                         freshness=freshness,summary=summary),key)

    def consume(self, project_id, cursor_file, handler, *, limit=50):
        """One bounded page, at least once. Deduplicate side effects by event ID."""
        import os
        from .project_connect import locked, load, save
        path = Path(cursor_file).absolute()
        require(path.parent.is_dir() and not path.parent.is_symlink() and path.parent.stat().st_uid==os.getuid()
                and path.parent.stat().st_mode & 0o077 == 0 and not path.is_symlink(),
                'scope_denied','Use an existing private cursor directory and a regular cursor file')
        access = self.describe()
        owner = dict(ledger_id=access['ledger_id'],caller=access['caller'],project_id=project_id)
        with locked(str(path)+'.lock'):
            checkpoint = load(path) if path.exists() else {'owner':owner,'cursor':0}
            require(isinstance(checkpoint,dict) and checkpoint.get('owner')==owner and
                    type(checkpoint.get('cursor')) is int and checkpoint['cursor']>=0,
                    'scope_denied','Cursor belongs to another consumer or is invalid')
            batch = self.events(project_id,after=checkpoint['cursor'],limit=limit)
            for event in batch['items']:
                seq = event['created_seq']
                require(event['project_id']==project_id and seq>checkpoint['cursor'],
                        'integrity_error','Unexpected or out-of-order project event')
                handler(event)
                checkpoint['cursor'] = seq
                save(path,checkpoint)
            return dict(processed=len(batch['items']),cursor=checkpoint['cursor'],has_more=batch['has_more'])

    def run_check(self, contract_id, recipes, journal_dir, *, interval=.25):
        """Run only an operator-provided local recipe matching the contract. POSIX Runner."""
        from .runner import run_contract
        return run_contract(self,contract_id,recipes,journal_dir,interval)

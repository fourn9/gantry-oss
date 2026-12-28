"""Direct use by a developer or their agent. Decisions remain with the caller."""
from .development import in_scope
from .model import canonical, require
from .production_records import safe_payload
from . import engineering_brief


def brief(plan):
    """Avoid returning full manifests and opaque dataset rows to every agent."""
    rows = plan.get('items', [])
    items = [{k:row[k] for k in ('check_id','plan_path','applicability','reasons','source_state_id',
                                 'execution_id','status','action','decision','decision_reasons') if k in row}
             for row in rows[:30]]
    for item in items:
        if item.get('decision')=='hold':
            item['action'] = 'Resolve missing or conflicting evidence before deciding.'
    return {'items':items, 'partial':bool(plan.get('partial') or len(rows)>len(items))}


def assessment_summary(report):
    result = {k:report[k] for k in ('id','state_id','baseline_state_id','status','partial','change_count')}
    for k, values in (('gaps', report['gaps']), ('affected_components', report['impact']['affected_components']),
                      ('open_checks', [c['id'] for c in report['open_checks']])):
        result[k] = values[:30]
        result['partial'] |= len(values)>30
    return result


def bounded_context(fields):
    """Omit whole optional sections, never silently crop a requirement or turn it into a negative."""
    compact = {'omitted':[], 'partial':False}
    priority = ('seq','project_id','session_id','state_id','snapshot','active_state','selected','detail',
                'status','boundary','source_current','tool_inputs','assessment','measurement_plan')
    remaining = 94 * 1024  # reserve room for delimiters, omitted section names and flags
    for name in dict.fromkeys((*priority,*fields)):
        if name not in fields:
            continue
        value = fields[name]
        size = len(canonical({name:value}).encode())
        if size > remaining:
            compact['omitted'].append(name)
        else:
            compact[name] = value
            remaining -= size
    compact['partial'] = bool(compact['omitted'] or any(
        (compact.get(k) or {}).get('partial') for k in ('measurement_plan','assessment'))
        or compact.get('production',{}).get('truncated'))
    return compact


class EngineeringMixin:
    def cmd_get_engineering_work(self, s, actor, a, fx, n, con):
        from .engineering_candidate import view
        from .candidate_guard import changed
        return changed(view(self, s, actor, a['state_id'], con), a)

    def cmd_prepare_engineering_candidate(self, s, actor, a, fx, n, con):
        from .engineering_candidate import propose
        return propose(self, s, actor, a, fx, n, con, saved=False)

    def cmd_request_saved_engineering_check(self, s, actor, a, fx, n, con):
        from .engineering_candidate import propose
        return propose(self, s, actor, a, fx, n, con, saved=True)

    def cmd_get_engineering_check_result(self, s, actor, a, fx, n, con):
        from .engineering_candidate import continuation
        return continuation(self, s, actor, a, con)

    def cmd_search_engineering_knowledge(self, s, actor, a, fx, n, con):
        from .engineering_knowledge import search
        return search(self,s,actor,a,con)

    def cmd_get_engineering_context(self, s, actor, a, fx, n, con):
        require('page' not in a or ('purpose' in a and not {'progress_path','since','with_cursor'} & a.keys()),
                'invalid_input', 'Continue a full brief with the original purpose and page token')
        require('progress_path' not in a or (a.get('purpose') == 'plan' and not a.get('with_cursor')
                and 'since' not in a), 'invalid_input', 'Use a full plan read for conditional work')
        require('purpose' in a or not ('since' in a or 'with_cursor' in a),
                'invalid_input','Delta reads require an explicit purpose')
        detail = self._development_view(s,actor,a['state_id'],con,preview=False)
        state = detail['state']
        d = self._dev_session(s,actor,state['session_id'])
        link = s.get('product_sessions',{}).get(d['id'],{})
        signal = s.get('product_signals',{}).get(link.get('signal_id'))
        base = a.get('baseline_state_id')
        if not base and state['parents']:
            parent = s['dev_states'][state['parents'][0]]
            if parent['session_id']==d['id']:
                base = parent['id']
        if a.get('purpose'):
            from .design_assessment import build
            report = build(self,s,actor,base or state['id'],state['id'],con,for_decision=True)
            result = engineering_brief.build(self,s,actor,detail,d,report,a['purpose'],a.get('page'))
            if 'progress_path' in a:
                from .engineering_progress import project
                result['work_progress'] = project(self, s, actor, detail, con, a['progress_path'])
            if a.get('with_cursor') or 'since' in a:
                from .engineering_delta import refresh
                return refresh(self,s,actor,d,result,a.get('since'))
            return result
        assessment = None
        if base:
            report = self.cmd_get_design_assessment(s, actor, {'baseline_state_id':base,'state_id':state['id']}, [],[],con)
            assessment = assessment_summary(report)
        coverage = detail['requirement_coverage']
        context = state['context']
        return bounded_context({'seq':s['seq'], 'project_id':link.get('project_id'),'session_id':d['id'],
                'state_id':state['id'],'snapshot':state['snapshot'],'active_state':d.get('active_state'),
                'selected':d.get('active_state')==state['id'],'parents':state['parents'],
                'status':detail['status'], 'summary':state['summary'], 'unfinished':state['unfinished'],
                'requirements':context.get('requirements',[]),'constraints':context.get('constraints',[]),
                'requirement_refs':context.get('requirement_refs',[]),
                'requirements_linked':coverage['configured'],
                'open_requirements':[r['requirement_id'] for r in coverage['items'] if r['status']!='met'],
                'missing':state['capture'].get('missing',[]),
                'assessment':assessment, 'measurement_plan':brief(detail['measurement_plan']),
                'tool_inputs':detail['tool_inputs'],
                'delegation':{k:d[k] for k in ('mode','version','generation','recipes','write_scope')},
                'source_current':bool(signal and signal['revision_id']==link.get('source_revision')) if link.get('signal_id') else None,
                **self._production_context(s,actor,signal,con),
                'detail':{'command':'get_development_state','state_id':state['id']},
                'boundary':'Declared evidence only. Inspect missing sections before deciding. A proposed check, a pass, and formal adoption are distinct.'})

    def cmd_request_engineering_check(self, s, actor, a, fx, n, con):
        safe_payload(a)
        state = self._continuity_state(s,actor,a['state_id'])
        d = self._dev_session(s,actor,state['session_id'])
        require(d.get('active_state')==state['id'] and d['recipes'].get(a['recipe'])==a['recipe_hash'],
                'stale_basis','Refresh the active state and delegated recipe')
        engineering_brief.recheck(self,s,actor,a,state['id'],con,{'plan','verify'})
        return self._request_verdict(s,actor,d,state,a,a['verdict_file'],fx,n,con)

    def _request_verdict(self, s, actor, session, state, request, output, fx, n, con, *, process_id=None, draft=None):
        require(not self._tool_blocked(s,state),'stale_basis','Refresh tool inputs')
        self._dev_paths([output])
        require(output not in self._manifest(s,state['snapshot']) and in_scope(output,session['write_scope']),
                'scope_denied','Verdict must be a new output within the delegated scope')
        evidence = [state['id']] + ([process_id] if process_id else [])
        milestone = self._milestone(s,fx,n,session,'submission',request['title'],evidence)
        contract = dict(title=request['title'],input_snapshot=state['snapshot'],write_scope=[output],
                        recipe=request['recipe'],recipe_hash=request['recipe_hash'],expected_outputs=[output],
                        completion=dict(description=request['acceptance'],require_exit_zero=True,
                                        required_files=[output],verdict_file=output),
                        dependencies=[],hypothesis=request['acceptance'],rationale=request['rationale'])
        if request.get("measurement"):
            contract["completion"]["measurement"] = request["measurement"]
        if process_id:
            contract['process_change_id'] = process_id
        else:
            contract['engineering_check'] = True
        return self._propose_development_contract(s,actor,dict(session_id=session['id'],milestone_id=milestone['id'],
                   input_state=state['id'],evidence=evidence,contract=contract),fx,n,con,draft=draft)

    def cmd_record_work_phase(self,s,actor,a,fx,n,con):
        from .work_trace import record
        return record(self,s,actor,a,fx)

    def cmd_get_change_trace(self,s,actor,a,fx,n,con):
        from .work_trace import view
        return view(self,s,actor,a)

    def cmd_get_calculation_options(self,s,actor,a,fx,n,con):
        from .calculation import options
        return options(self,s,actor,a,con)

    def cmd_record_calculation_comparison(self,s,actor,a,fx,n,con):
        from .calculation import record
        return record(self,s,actor,a,fx,con)

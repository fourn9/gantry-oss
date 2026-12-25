"""A small navigation index over existing version-bound development records."""
from .model import canonical, digest


def handoff_index(source):
    assessment=source.get('design_assessment', {})
    def page(rows, pointer, budget=2000, original=None):
        items=[]; used=0
        for row in rows[:20]:
            size=len(canonical(row).encode())+1
            if used+size > budget: break
            items.append(row); used+=size
        return {'items':items,'total':len(rows),'omitted':len(rows)-len(items),
            'sha256':digest(rows if original is None else original),'pointer':pointer,'source':'full_context'}
    children=[]
    for index, child in enumerate(source.get('children', [])):
        reports=child.get('reports', [])
        children.append({k:child.get(k) for k in ('id','status','output_state')} | {
            'report_sha256':digest(reports[-1]) if reports else None,
            'reports_pointer':f'/children/{index}/reports'})
    result = {'baseline_state_id':source['task']['state_id'],
        'current_state_id':source['development']['state']['id'],
        'changes':page(assessment.get('changes', []), '/design_assessment/changes'),
        'open_checks':page(assessment.get('open_checks', []), '/design_assessment/open_checks'),
        'gaps':page(assessment.get('gaps', []), '/design_assessment/gaps'),
        'children':page(children,'/children',original=source.get('children', [])),
        'assessment_partial':assessment.get('partial',False),
        'formal_adoption':False,
        'meaning':'Navigation only, not new evidence or permission. Read referenced reports before relying on omitted details. '
                  'Completed child work does not mean verified or adopted. Recheck current versions at execution.'}
    plan = source['development'].get('measurement_plan', {})
    rows = plan.get('items',[])
    if rows or plan.get('partial'):
        from .engineering_brief import measurement, outcome
        current = (plan.get('target_state_id') == result['current_state_id']
                   and all('decision' in r and 'decision_reasons' in r for r in rows))
        values = [measurement(r,'handoff') for r in rows] if current else []
        info = page(values,'/development/measurement_plan/items',budget=3000,original=rows)
        info['partial'] = bool(not current or plan.get('partial') or info['omitted'])
        result.update(measurements=info,measurement_outcome=outcome(rows,info['partial']))
    if source.get('handoff') and source['task'].get('handoff_from'):
        transfer = source['handoff']
        notes = page(transfer.get('unfinished', []), '/handoff/unfinished')
        summary = transfer.get('summary', '')
        result['transfer'] = {k:transfer[k] for k in ('id','from_bot_id','state_id','restart_state_id') if k in transfer}
        result['transfer'].update(summary=summary[:800], summary_truncated=len(summary)>800,
            unfinished=notes['items'], omitted_unfinished=notes['omitted'],
            full_notes={'pointer':'/handoff','source':'full_context','sha256':digest(transfer)})
        if transfer.get('restart_state_id'):
            result['transfer']['instruction'] = ('The former checkpoint is historical. Verify the pinned '
                'restart_state_id with your own tool run before reporting a result.')
    return result

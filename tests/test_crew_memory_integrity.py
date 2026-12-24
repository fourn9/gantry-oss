"""Cross-role memory regressions with real ledgers and synthetic reports."""
import hashlib
import unittest

import test_bot_learning as fixtures


class CrewMemoryIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.c = fixtures.BotLearningTests()
        self.c.setUp()
        self.addCleanup(self.c.tearDown)
        self.designer = self.c.clients['designer']

    def task(self, role='designer', **kwargs):
        return self.c.task(role, title='Clamp clearance during fixture alignment',
                           dependencies=['mechanical.txt'], **kwargs)

    def finish(self, role, ref, status):
        report = self.c.answer(status=status)
        del report['edits']
        return self.c.clients[role].call('finish_bot_task', {**ref, 'report': report})

    def reflect(self, role, ref, **fields):
        client = self.c.clients[role]
        self.finish(role, ref, 'failed')
        jobs = client.call('list_bot_reflections', {'bot_id': role})['items']
        job = next(j for j in jobs if j['task_id'] == ref['task_id'])
        lesson = dict(kind='procedure', observation='Clamp fouled', strategy='Inspect spacers first',
                      when_to_use='Same assembly', when_not_to_use=['New geometry'], paths=['mechanical.txt'],
                      tags=['clamp'], evidence=[ref['task_id']], supersedes=[], contradicts=[])
        lesson.update(fields)
        result = client.call('complete_bot_reflection', {'reflection_id': job['id'], 'version': job['version'],
            'output': {'lessons': [lesson], 'feedback': [], 'unknowns': ['Physical behavior']}})
        return result['memory_ids'][0]

    def teach(self, **fields):
        with self.c.worker('designer') as worker:
            ref = self.c.claimed(worker, self.task())
            self.c.plan(ref)
            return self.reflect('designer', ref, **fields)

    def recalled(self, ref, mid):
        packet = self.designer.call('prepare_bot_learning', ref)
        by_id = {m['id']: m for m in packet['recall']['items']}
        self.assertIn(mid, list(by_id))
        return by_id[mid]

    def test_shared_procedure_survives_role_label_but_not_a_different_runtime(self):
        from gantry.bot_worker import environment_manifest
        c = self.c
        mid = self.teach()
        source = environment_manifest(c.configs['designer'])
        for role, overrides, allowed in (
                ('control', {}, True),
                ('mechanical', {'tools':['different rig']}, False),
                ('lead', {'name':'bench 7'}, False)):
            with self.subTest(role=role):
                c.configs[role].update(overrides)
                declaration = environment_manifest(c.configs[role])
                self.assertNotEqual(declaration, source)
                c.owner.call('configure_bot_runtime', {'bot_id':role, 'version':1,
                    'principal_id':role, 'enabled':True, 'environment':declaration})
                task = self.task(role)
                with c.worker(role) as worker:
                    ref = c.claimed(worker, task, role)
                    packet = c.clients[role].call('prepare_bot_learning',ref)
                    item = next(m for m in packet['recall']['items'] if m['id']==mid)
                    self.assertEqual('environment_changed' not in item['applicability_flags'], allowed)
                    self.assertEqual('apply' in item['allowed_uses'], allowed)
                    plan = c.plan_output(packet)
                    for row in plan['decisions']:
                        if row['memory_id']==mid: row['use']='apply'
                    submit = lambda: c.clients[role].call('submit_bot_learning_plan',
                        {**ref, 'plan_id':packet['id'], 'output':plan})
                    if allowed:
                        submit()
                        self.finish(role,ref,'completed')
                    else:
                        c.fault('stale_basis', submit)
        self.assertTrue(c.owner.call('replay')['matched'])

    def test_unrelated_shared_notes_do_not_exhaust_replanning(self):
        c = self.c
        c.configs['designer']['learning_mode'] = 'selective'
        c.enable_learning()
        self.teach()
        other = c.task('control', title='Telemetry', dependencies=['control.txt'])
        task = self.task()
        calls = []
        respond = c.learning_infer([])
        with c.worker('control') as peer:
            peer_ref = c.claimed(peer, other, 'control')

            def infer(ctx, *args):
                if ctx.get('operation') == 'plan_from_experience':
                    calls.append(ctx['packet']['id'])
                    if len(calls) <= 4:
                        c.seed(peer_ref, 'Telemetry sequence ' + str(len(calls)), name='control')
                return respond(ctx, *args)

            with c.worker('designer', infer) as worker:
                worker.tick()
        result = c.owner.call('get_bot_task', {'task_id': task['id']})['task']
        self.assertEqual((result['status'], len(calls)), ('completed', 1))
        self.assertTrue(c.owner.call('replay')['matched'])

    def test_late_peer_contradiction_prevents_completion_using_old_plan(self):
        c = self.c
        mid = self.teach()
        with c.worker('designer') as worker, c.worker('control') as peer:
            ref = c.claimed(worker, self.task())
            packet = self.designer.call('prepare_bot_learning', ref)
            plan = c.plan_output(packet)
            next(d for d in plan['decisions'] if d['memory_id'] == mid)['use'] = 'apply'
            self.designer.call('submit_bot_learning_plan', {**ref, 'plan_id': packet['id'], 'output': plan})
            other = c.claimed(peer, self.task('control'), 'control')
            control = c.clients['control']
            current = control.call('prepare_bot_learning', other)
            control.call('submit_bot_learning_plan', {**other, 'plan_id': current['id'],
                                                      'output': c.plan_output(current)})
            self.reflect('control', other, contradicts=[mid], strategy='Check sensor pose first')
            c.fault('stale_basis', lambda: self.finish('designer', ref, 'completed'))
            self.assertNotIn('apply', self.recalled(ref, mid)['allowed_uses'])

    def test_matching_status_notes_do_not_displace_applicable_procedure(self):
        mid = self.teach()
        task = self.task()
        with self.c.worker('designer') as worker:
            ref = self.c.claimed(worker, task)
            for i in range(24):
                self.c.seed(ref, task['title'] + ' archived status ' + str(i))
            self.assertIn('apply', self.recalled(ref, mid)['allowed_uses'])

    def test_changed_dependency_requires_recheck_even_if_lesson_omitted_it(self):
        c = self.c
        ids = [self.teach(paths=paths) for paths in ([], ['control.txt'], ['mechanical.txt'])]
        change = c.owner.call('begin_change', {'state_id': c.base['id'], 'title': 'Revision',
            'purpose': 'New geometry', 'write_scope': ['mechanical.txt'], 'dependencies': [], 'assignee': 'admin'})
        saved = c.owner.call('checkpoint_change', {'change_id': change['id'], 'version': change['version'],
            'snapshot': c.artifact({'mechanical.txt': '2', 'control.txt': '1'}),
            'summary': 'Updated', 'rationale': 'Fixture', 'unfinished': ['Inspection'],
            'work_status': 'paused', 'capture': {'scope': 'files', 'missing': []}})
        with c.worker('designer') as worker:
            ref = c.claimed(worker, self.task(state_id=saved['state']['id']))
            for mid in ids:
                with self.subTest(memory=mid):
                    item = self.recalled(ref, mid)
                    # Ensure capture itself happened. The legacy fallback also
                    # denies reuse but cannot reconstruct the original receipt.
                    self.assertEqual(item['input_hashes'].get('mechanical.txt'), hashlib.sha256(b'1').hexdigest())
                    self.assertIn('input_changed', item['applicability_flags'])
                    self.assertNotIn('apply', item['allowed_uses'])

    def test_planned_output_remains_unresolved_without_fabricated_hash(self):
        future = {'path': 'evidence/later.json', 'status': 'planned', 'reason': 'After integration'}
        mid = self.teach(unresolved_paths=[future])
        with self.c.worker('designer') as worker:
            lesson = self.recalled(self.c.claimed(worker, self.task()), mid)
            self.assertEqual(lesson['lesson']['unresolved_paths'], [future])
            self.assertNotIn(future['path'], lesson['input_hashes'])
            self.assertNotIn('apply', lesson['allowed_uses'])
        self.assertTrue(self.c.owner.call('replay')['matched'])

    def test_late_contradiction_replans_in_worker_without_repeating_edit(self):
        import json
        import hashlib
        c = self.c
        c.configs['designer'].update(agent_loop=True)
        c.enable_learning()
        mid = self.teach()
        other = self.task('control')
        job = self.task()
        actions = []
        plans = []
        with c.worker('control') as peer:
            p = c.claimed(peer, other, 'control')
            control = c.clients['control']
            first = control.call('prepare_bot_learning', p)
            control.call('submit_bot_learning_plan', {**p, 'plan_id': first['id'], 'output': c.plan_output(first)})

            def infer(ctx, schema, directory):
                if ctx.get('operation') == 'plan_from_experience':
                    packet = ctx['packet']
                    out = c.plan_output(packet)
                    if not plans:
                        next(d for d in out['decisions'] if d['memory_id'] == mid)['use'] = 'apply'
                    else:
                        self.assertEqual(packet['replaces_plan_id'], plans[0]['id'])
                        self.assertIn(mid, packet['reassessment']['memory_ids'])
                        self.assertNotIn('apply', next(m['allowed_uses'] for m in packet['recall']['items'] if m['id'] == mid))
                    plans.append(packet)
                    return {'output': out}
                if ctx.get('operation') == 'reflect_on_experience':
                    return {'output': {'lessons': [], 'feedback': [], 'unknowns': []}}
                if not actions:
                    action, args = 'edit', {'path': 'mechanical.txt', 'content': '2',
                                            'expected_hash': hashlib.sha256(b'1').hexdigest()}
                elif len(actions) == 1:
                    self.reflect('control', p, contradicts=[mid])
                    action, args = 'finish', c.answer(summary='Obsolete')
                else:
                    action, args = 'finish', c.answer(summary='Reassessed')
                actions.append(action)
                return {'output': {'action': action, 'arguments_json': json.dumps(args), 'rationale': 'Fixture'}}

            with c.worker('designer', infer) as w:
                outcome = w.tick()
                self.assertFalse([r for r in outcome if r.get('reason')], str(outcome)[:800])
        full = c.owner.call('get_bot_task', {'task_id': job['id']})
        self.assertEqual((full['task']['status'], len(plans)), ('completed', 2))
        self.assertEqual(actions, ['edit', 'finish', 'finish'])
        self.assertEqual(full['task']['reports'][-1]['report']['summary'], 'Reassessed')
        self.assertEqual(len(full['own_change']['checkpoints']), 1)
        self.assertTrue(c.owner.call('replay')['matched'])

    def test_organization_share_index_deduplicates_before_paging(self):
        from gantry.bot_memory_index import page
        from contextlib import closing
        c = self.c
        mid = self.teach()
        with c.worker('designer') as worker:
            ref = c.claimed(worker, self.task())
            for i in range(7):
                c.seed(ref, 'Private review note ' + str(i))
            with closing(c.service.store.connect()) as con:
                ids = []
                cursor = ''
                while True:
                    current, cursor = page(con, 'designer', 'team', cursor, 3)
                    ids.extend(current)
                    if not cursor:
                        break
            self.assertEqual(len(set(ids)), 9)
            self.assertEqual(len(ids), 9)
            self.assertEqual(ids[0], mid)

    def test_self_report_does_not_count_as_executed_or_consulted(self):
        c = self.c
        mid = self.teach()
        with c.worker('designer') as worker:
            ref = c.claimed(worker, self.task())
            packet = self.designer.call('prepare_bot_learning', ref)
            out = c.plan_output(packet)
            out['consult_bot_ids'] = ['control']
            self.designer.call('submit_bot_learning_plan', {**ref, 'plan_id': packet['id'], 'output': out})
            self.finish('designer', ref, 'failed')
            jobs = self.designer.call('list_bot_reflections', {'bot_id': 'designer'})['items']
            job = next(j for j in jobs if j['task_id'] == ref['task_id'])
            report = self.designer.call('complete_bot_reflection', {'reflection_id': job['id'], 'version': 1,
                'output': {'lessons': [], 'unknowns': [], 'feedback': [{'memory_id': mid, 'outcome': 'helpful',
                    'reason': 'Claimed benefit', 'evidence': [ref['task_id']]}]}})
            memory = self.recalled(c.claimed(worker, self.task()), mid)
        self.assertEqual(report['plan_followthrough']['planned_without_request'], ['control'])
        self.assertEqual(report['plan_followthrough']['linked_memory_ids'], [])
        self.assertEqual(memory['reported_utility']['helpful'], 1)
        self.assertEqual(memory['completed_action_linked_utility']['helpful'], 0)

    def test_both_sides_of_a_dispute_and_projection_backfill(self):
        from gantry import bot_memory_index
        from contextlib import closing
        c = self.c
        prior = self.teach()
        new = self.teach(contradicts=[prior])
        with closing(c.service.store.connect()) as con:
            # Simulate an earlier projection, then open with the current code.
            for name in ('crew_memory_v1','crew_share_v1','crew_memory_delete_v1','crew_share_delete_v1'):
                con.execute('DROP TRIGGER ' + name)
            con.execute('DROP TABLE crew_sources')
            con.execute('DROP TABLE crew_corrections')
            bot_memory_index.schema(con)
            ids, cursor = bot_memory_index.page(con, 'control', 'team', '', limit=1)
            self.assertEqual(ids, [new])
            self.assertIsNotNone(cursor)
            self.assertEqual(con.execute('SELECT source FROM crew_corrections WHERE target=?', (prior,)).fetchone()[0], new)
        with c.worker('designer') as worker:
            ref = c.claimed(worker, self.task())
            first = self.designer.call('prepare_bot_learning', {**ref, 'limit': 1})['recall']
            self.assertEqual(first['items'][0]['id'], new)
            self.assertIn('independent_check_required', first['items'][0]['applicability_flags'])
            self.assertIn('replacement_or_contradiction', self.recalled(ref, prior)['applicability_flags'])
        self.assertTrue(c.owner.call('replay')['matched'])

    def test_ordinary_outcome_attaches_the_edit_not_every_file(self):
        c = self.c
        job = c.task('designer')
        with c.worker('designer') as w:
            w.tick()
        result = self.designer.call('list_persistent_memories', {'bot_id':'designer'})
        item = next(r for r in result['items'] if r.get('job_id') == job['id'])
        self.assertEqual(item['paths'], ['mechanical.txt'])
        self.assertEqual(item['capture_counts']['changed'], 1)
        self.assertFalse(item['capture_incomplete'])

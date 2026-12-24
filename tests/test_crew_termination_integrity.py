"""Real task, message and Studio transitions with anonymous scripted reports."""
import unittest

import test_bot_learning as learning
import test_studio_bots as studio


class CrewTerminationIntegrityTests(unittest.TestCase):
    def fixture(self):
        self.c = learning.BotLearningTests()
        self.c.setUp()
        self.addCleanup(self.c.tearDown)
        return self.c

    def finish(self, bot, ref, status, summary, **details):
        report = self.c.answer(status=status, summary=summary, **details)
        report.pop('edits')
        return self.c.clients[bot].call('finish_bot_task', {**ref, 'report': report})['task']

    def cancel(self, task):
        return self.c.owner.call('cancel_bot_task', {
            'task_id': task['id'], 'version': task['version'], 'reason': 'Owner stopped this investigation'})

    def consultation(self, outcome, *, interim=False):
        c = self.fixture()
        source = c.task('designer')
        designer = c.clients['designer']
        with c.worker('designer') as worker:
            ref = c.claimed(worker, source)
            asked = designer.call('ask_bot', {**ref, 'to_bot_id': 'control',
                'question': 'Which interface is supported?', 'evidence': [c.base['id']]})
            self.finish('designer', ref, 'waiting', 'Need interface data')
            response = asked['response_task']
            if outcome == 'cancelled' and not interim:
                self.cancel(response)
            else:
                with c.worker('control') as peer:
                    reply = c.claimed(peer, response, 'control')
                    if interim:
                        c.clients['control'].call('ask_bot', {**reply, 'to_bot_id': 'mechanical',
                            'question': 'Provide geometry', 'evidence': [c.base['id']]})
                        self.cancel(self.finish('control', reply, 'waiting', 'Awaiting geometry'))
                    else:
                        self.finish('control', reply, outcome, 'Peer report ' + outcome)
            current = designer.call('get_bot_task', {'task_id': source['id']})
            self.assertEqual(current['task']['status'], 'pending')
            c.claimed(worker, current['task'])  # The requester can actually resume.
        self.assertTrue(c.owner.call('replay')['matched'])
        question, = current['consultations']
        self.assertEqual(question['response_task_id'], response['id'])
        answers = [m for m in current['messages'] if m['kind'] == 'answer']
        return question, answers

    def test_successful_reply_preserves_attribution(self):
        question, answers = self.consultation('completed')
        self.assertEqual(question['status'], 'answered')
        answer, = answers
        self.assertEqual(answer['reply_to'], question['id'])
        self.assertEqual(answer['principal_id'], 'control')
        self.assertEqual(answer['body'], 'Peer report completed')

    def test_unsuccessful_responses_do_not_create_answers(self):
        for outcome, interim in [('failed', False), ('blocked', False),
                                 ('cancelled', False), ('cancelled', True)]:
            with self.subTest(outcome=outcome, interim=interim):
                question, answers = self.consultation(outcome, interim=interim)
                self.assertEqual([a['body'] for a in answers], [])
                self.assertNotIn(question['status'], {'open', 'answered', 'resolved'})
                self.assertFalse(question.get('answer_id'))

    def studio_result(self, outcome):
        c = self.fixture()
        _, work = studio.StudioBotTests.work(c)
        req = c.owner.call('studio_request_bot', studio.StudioBotTests.request(c, work, 'assign', bot_id='lead'))
        def lead_task():
            return c.owner.call('get_bot_task', {'task_id': req['task_id']})
        with c.worker('lead') as lead:
            task = lead_task()['task']
            self.finish('lead', c.claimed(lead, task, 'lead'), 'waiting', 'Awaiting design',
                        assignments=[c.assignment('designer', candidate_id='A')])
            with c.worker('designer') as peer:
                self.assertEqual(peer.tick()[0]['task']['status'], 'completed')
            resumed = lead_task()
            ref = c.claimed(lead, resumed['task'], 'lead')
            change = resumed['candidate_changes'][0]['change']
            staged = c.clients['lead'].call('integrate_bot_task', {**ref, 'state_id': task['state_id'],
                'changes': [{'id': change['id'], 'version': change['version']}], 'summary': 'Draft pending checks'})
            if outcome == 'cancelled':
                self.cancel(staged['task'])
            else:
                self.finish('lead', ref, outcome, 'Final report ' + outcome)
        original = c.owner.call('studio_work', {'work_id': work['id']})
        self.assertEqual(original['work']['head'], work['head'])
        request, = original['bot_requests']
        self.assertEqual(request['status'], outcome)
        candidate = c.owner.call('studio_work', {'work_id': request['result_work_id']})
        self.assertEqual(candidate['selected']['state']['snapshot'], staged['state']['snapshot'])
        status = candidate['selected']['status']
        self.assertEqual(status['sharing'], 'shared')
        self.assertEqual(status['verification'], 'unverified')
        self.assertEqual(status['adoption'], 'unadopted')
        self.assertTrue(c.owner.call('replay')['matched'])
        return candidate, original['threads'][0]['messages'][-1]

    def test_interim_integration_only_completes_on_success(self):
        for outcome in ('completed', 'failed', 'blocked', 'cancelled'):
            with self.subTest(outcome=outcome):
                candidate, message = self.studio_result(outcome)
                if outcome != 'cancelled':
                    self.assertIn('Final report ' + outcome, message['body'])
                self.assertEqual(candidate['work']['status'], candidate['selected']['status']['work'])
                self.assertEqual(candidate['work']['status'] == 'completed', outcome == 'completed')

    def test_cancellation_names_owner_and_does_not_replay_an_interim_report(self):
        _, message = self.studio_result('cancelled')
        self.assertIn('Owner stopped this investigation', message['body'])
        self.assertNotIn('Awaiting design', message['body'])
        self.assertEqual(message['author'], 'admin')
        self.assertNotEqual(message.get('bot_id'), 'lead')

    def test_cancelled_reply_can_be_acknowledged_but_does_not_count_as_verification_or_a_wait(self):
        c = self.fixture()
        asker = c.task('designer')
        client = c.clients['designer']
        with c.worker('designer') as worker:
            ref = c.claimed(worker, asker)
            req = client.call('ask_bot', {**ref,'to_bot_id':'control','question':'Interface?', 'evidence':[]})
            self.finish('designer',ref,'waiting','Waiting on control')
            self.cancel(req['response_task'])
            current = client.call('get_bot_task',{'task_id':asker['id']})
            question, = current['consultations']
            self.assertEqual(question['outcome']['actor'], 'admin')
            self.assertFalse(question['outcome']['answered'])
            ref = c.claimed(worker,current['task'])
            c.fault('dependency_pending',lambda:self.finish('designer',ref,'completed','Skipped'))
            client.call('resolve_bot_question',{**ref,'message_id':question['id'],
                'reason':'Leave the interface open and ask separately','evidence':[req['response_task']['id']]})
            c.fault('invalid_input',lambda:self.finish('designer',ref,'waiting','Empty wait'))
            self.finish('designer',ref,'completed','Reported remaining work')
            result = client.call('get_bot_task',{'task_id':asker['id']})['consultations'][0]
            self.assertEqual(result['status'], 'resolved')
            self.assertFalse(result['outcome']['answered'])

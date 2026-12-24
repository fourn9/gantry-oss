"""Owner decisions are separate from agent presence and delegation."""
import unittest

import test_studio_bots as fixtures


class StudioAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.c = fixtures.StudioBotTests()
        self.c.setUp()
        self.addCleanup(self.c.tearDown)
        self.project, self.work = self.c.work()

    def lead(self, actor=None):
        view = (actor or self.c.owner).call('studio_team',{'project_id':self.project['id']})
        return next(row for row in view['sessions'][0]['bots'] if row['bot']['id']=='lead')

    def test_owner_distinguishes_online_from_standing_delegation(self):
        c = self.c
        self.assertNotIn('continuation',self.lead(c.clients['control']))
        self.assertEqual(self.lead()['continuation']['status'],'one_off')
        cfg = dict(bot_id='lead',session_id=c.sid,version=0,enabled=True,dependencies=['control.txt'],
                   write_scope=['mechanical.txt'],completion=['Review linked evidence'])
        c.owner.call('configure_bot_continuation',cfg)
        self.assertEqual(self.lead()['continuation']['status'],'offline')
        with c.worker('lead'):
            self.assertEqual(self.lead()['continuation']['status'],'awaiting_watch')
            c.owner.call('configure_bot_continuation',{**cfg,'version':1,'routine':{'first_due_at':100,'interval_ms':90000}})
            item = self.lead()['continuation']
            self.assertEqual((item['status'],item['next_due_at'],item['version']),('configured',100,2))
            self.assertNotIn('basis', item)
            self.assertEqual(c.owner.call('list_bot_tasks',{'session_id':c.sid})['items'], [])
        self.assertNotIn('continuation',self.lead(c.clients['control']))
        self.assertTrue(c.owner.call('replay')['matched'])

    def test_subtree_stop_requires_review_of_current_targets(self):
        c = self.c
        c.owner.call('studio_request_bot',c.request(self.work,'assign', bot_id='lead',write_scope=c.scope('lead')))
        with c.worker('lead') as w:
            w.tick()
        view=lambda:c.owner.call('studio_work',{'work_id':self.work['id']})['bot_requests'][0]
        row = view()
        self.assertTrue(row['can_stop'])
        descendants = row['stop_scope']['descendants']
        self.assertEqual(len(descendants),2)
        args = dict(task_id=row['task_id'],version=row['task_version'],reason='Changed assignment',
            include_descendants=True,expected_descendants=descendants)
        with c.worker('mechanical') as w:
            w.tick()
        c.fault('stale_basis', lambda:c.owner.call('cancel_bot_task',args))
        fresh = view()
        c.owner.call('cancel_bot_task',{**args,'version':fresh['task_version'],
            'expected_descendants':fresh['stop_scope']['descendants']})
        self.assertFalse(view()['can_stop'])
        items = c.owner.call('list_bot_tasks',{'session_id':c.sid})['items']
        self.assertEqual(len(items),4)
        self.assertEqual({task['status'] for task in items},{'cancelled'})
        self.assertTrue(c.owner.call('replay')['matched'])

import unittest

from gantry.model import Fault
import test_continuity as fixtures


class WorkTrace(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.ContinuityTests()
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.change = self.f.begin(self.f.initialize())
        self.state = self.f.checkpoint(self.change)['state']
        self.f.service.clock = lambda: self.now

    def event(self, t, action='start', **args):
        self.now = t
        return self.f.call('record_work_phase', dict(action=action,change_id=self.change['id'],
            state_id=self.state['id'],**args))['id']

    def test_nested_intervals_do_not_double_count_pause_or_wait(self):
        root = self.event(1,phase='edit')
        child = self.event(6,phase='acquire',parent_id=root)
        self.event(9,'finish',span_id=child)
        self.event(11,'pause',span_id=root)
        waiting = self.event(12,phase='wait')
        self.event(19,'finish',span_id=waiting)
        self.event(21,'resume',span_id=root)
        self.event(26,'finish',span_id=root)
        record = self.f.call('get_change_trace',dict(change_id=self.change['id']))
        self.assertEqual(record['times']['observed_wall_ms'],25)
        self.assertEqual(record['times']['active_union_ms'],15)
        self.assertEqual(record['times']['wait_only_ms'],7)
        self.assertEqual(record['times']['unknown_ms'],3)
        self.assertEqual(record['times']['by_phase_ms'],{'edit':15,'acquire':3,'wait':7})
        self.assertTrue(self.f.call('replay')['matched'])

    def test_missing_stop_and_empty_history_are_not_zero(self):
        self.assertIsNone(self.f.call('get_change_trace',dict(change_id=self.change['id']))['times']['active_union_ms'])
        ident = self.event(2,phase='consult')
        with self.assertRaises(Fault):
            self.event(4,'resume',span_id=ident)
        data = self.f.call('get_change_trace',dict(change_id=self.change['id']))
        self.assertTrue(data['times']['open'])
        self.assertIsNone(data['times']['active_union_ms'])
        self.event(8,'finish',span_id=ident)
        with self.assertRaises(Fault):
            self.event(9,'finish',span_id=ident)

    def test_child_cannot_precede_parent_or_be_left_open_after_its_parent(self):
        root = self.event(11,phase='decide')
        with self.assertRaises(Fault):
            self.event(10,phase='consult',parent_id=root)
        child = self.event(12,phase='consult',parent_id=root)
        with self.assertRaises(Fault):
            self.event(15,'finish',span_id=root)
        self.event(16,'finish',span_id=child)
        with self.assertRaises(Fault):
            self.event(14,'finish',span_id=root)
        self.event(17,'finish',span_id=root)

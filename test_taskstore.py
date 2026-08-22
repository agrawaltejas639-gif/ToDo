"""Unit tests for TaskStore (the pure-data layer of todo_widget.pyw).

Run:  python -m unittest test_taskstore -v

The model lives in a .pyw file, so it is loaded explicitly via importlib.
Tests run entirely against temp files — the real tasks.json is never touched,
and no Tk window is ever created.
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE_PATH = os.path.join(HERE, 'todo_widget.pyw')

# Load the module from its .pyw extension
_loader = importlib.machinery.SourceFileLoader('todo_widget', MODULE_PATH)
_spec = importlib.util.spec_from_loader('todo_widget', _loader)
tw = importlib.util.module_from_spec(_spec)
sys.modules['todo_widget'] = tw
_loader.exec_module(tw)


def make_store(data: dict | None = None) -> tuple:
    """Create a TaskStore backed by a temp file. Returns (store, path)."""
    tmpdir = tempfile.mkdtemp(prefix='goals_test_')
    path = os.path.join(tmpdir, 'tasks.json')
    if data is not None:
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f)
    return tw.TaskStore(path), path


class TestMigrationAndNormalization(unittest.TestCase):
    def test_legacy_single_list_format_migrates(self):
        legacy = [{'id': 1, 'text': 'old task'}, {'id': 2, 'text': 'x', 'done': True}]
        tmpdir = tempfile.mkdtemp()
        path = os.path.join(tmpdir, 'tasks.json')
        with open(path, 'w') as f:
            json.dump(legacy, f)
        s = tw.TaskStore(path)
        self.assertIn('Personal', s.all_lists)
        self.assertEqual(len(s.all_lists['Personal']), 2)
        self.assertEqual(s.nid, 3)

    def test_normalize_adds_missing_fields(self):
        data = {'lists': {'Personal': [{'id': 1, 'text': 'bare'}]},
                'next_id': 2, 'active_list': 'Personal'}
        s, _ = make_store(data)
        t = s.tasks[0]
        for field in ('priority', 'due', 'notes', 'subtasks', 'done',
                      'completed_at', 'reminded_for'):
            self.assertIn(field, t, f'missing normalized field: {field}')

    def test_corrupt_json_falls_back_to_bak(self):
        tmpdir = tempfile.mkdtemp()
        path = os.path.join(tmpdir, 'tasks.json')
        good = {'lists': {'Personal': [{'id': 7, 'text': 'saved'}]},
                'next_id': 8, 'active_list': 'Personal'}
        with open(path + '.bak', 'w') as f:
            json.dump(good, f)
        with open(path, 'w') as f:
            f.write('{corrupt!!!')
        s = tw.TaskStore(path)
        self.assertEqual(len(s.tasks), 1)
        self.assertEqual(s.tasks[0]['text'], 'saved')


class TestCrudAndUndo(unittest.TestCase):
    def setUp(self):
        data = {'lists': {'A': [], 'B': []}, 'next_id': 1, 'active_list': 'A'}
        self.s, _ = make_store(data)

    def test_add_task_inserts_at_top_and_bumps_id(self):
        t1 = self.s.add_task('first')
        t2 = self.s.add_task('second')
        self.assertEqual([t['text'] for t in self.s.tasks], ['second', 'first'])
        self.assertEqual(t2['id'], t1['id'] + 1)

    def test_undo_restores_into_original_list_even_after_switch(self):
        """THE bug: delete a task in list A, switch to list B, Ctrl+Z must
        restore it into A (not into whatever list happens to be active)."""
        t = self.s.add_task('belonging to A')
        self.s.delete_task(t['id'])       # delete while viewing A
        self.s.switch_list('B')           # user moves on to another list
        res = self.s.pop_undo()
        self.assertIsNotNone(res)
        idx, restored, list_name = res
        self.assertEqual(list_name, 'A')
        self.assertIs(self.s.current_list, 'A')       # view followed the task
        self.assertIn(restored, self.s.all_lists['A'])
        self.assertNotIn(restored, self.s.all_lists['B'])

    def test_undo_of_wrong_list_delete_is_a_noop(self):
        """Deleting an id that isn't in the active list does nothing."""
        t = self.s.add_task('in A')
        self.s.switch_list('B')
        self.assertIsNone(self.s.delete_task(t['id']))
        self.assertIs(self.s.pop_undo(), None)
        self.assertIn(t, self.s.all_lists['A'])

    def test_undo_same_list_keeps_position(self):
        a = self.s.add_task('a')
        b = self.s.add_task('b')
        self.s.delete_task(a['id'])
        idx, restored, lst = self.s.pop_undo()
        self.assertEqual(lst, 'A')
        self.assertEqual([t['text'] for t in self.s.tasks], [b['text'], a['text']])

    def test_undo_when_owning_list_deleted_falls_back_gracefully(self):
        t = self.s.add_task('doomed list item')
        self.s.add_list('C')
        self.s.delete_task(t['id'])
        self.s.delete_list('A')          # removes the owning list
        res = self.s.pop_undo()
        self.assertIsNotNone(res)
        _, restored, lst = res
        self.assertIn(restored, self.s.all_lists[lst])

    def test_undo_stack_capped_at_max(self):
        tasks = [self.s.add_task(f't{i}') for i in range(tw.MAX_UNDO_STACK + 5)]
        for t in tasks:
            self.s.delete_task(t['id'])
        self.assertLessEqual(len(self.s._undo_stack), tw.MAX_UNDO_STACK)


class TestReminders(unittest.TestCase):
    def setUp(self):
        today = date.today().isoformat()
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        self.today, self.yesterday, self.tomorrow = today, yesterday, tomorrow
        data = {
            'lists': {'Personal': [
                {'id': 1, 'text': 'overdue', 'done': False, 'due': yesterday},
                {'id': 2, 'text': 'due today', 'done': False, 'due': today},
                {'id': 3, 'text': 'future', 'done': False, 'due': tomorrow},
                {'id': 4, 'text': 'no due', 'done': False},
                {'id': 5, 'text': 'done overdue', 'done': True, 'due': yesterday},
            ]},
            'next_id': 6, 'active_list': 'Personal',
        }
        self.s, _ = make_store(data)

    def test_overdue_fires_once_then_persists(self):
        fired = self.s.get_overdue()
        self.assertEqual(sorted(t['id'] for t in fired), [1, 2])
        # Marked on the task itself -> survives reload
        self.s.save()
        s2 = tw.TaskStore(self.s.data_file)
        self.assertEqual(s2.get_overdue(), [])   # no re-fire after restart

    def test_changing_due_rearms_reminder(self):
        self.s.get_overdue()
        t1 = next(t for t in self.s.tasks if t['id'] == 1)
        self.s.set_due(t1, self.tomorrow)         # push out
        self.s.set_due(t1, self.yesterday)        # overdue again
        fired = self.s.get_overdue()
        self.assertEqual([t['id'] for t in fired], [1])

    def test_undone_task_rearm_reminder(self):
        t5 = next(t for t in self.s.tasks if t['id'] == 5)
        self.s.get_overdue()
        self.assertFalse(any(t['id'] == 5 for t in self.s.get_overdue()))
        self.s.toggle_done(t5)                    # mark not-done
        fired = self.s.get_overdue()
        self.assertIn(5, [t['id'] for t in fired])


class TestPersistence(unittest.TestCase):
    def test_save_round_trip_atomic_no_tmp_leftover(self):
        empty = {'lists': {'Personal': []}, 'next_id': 1, 'active_list': 'Personal'}
        s, path = make_store(empty)
        s.add_task('persist me')
        s.save()   # first save: no pre-existing file, so no .bak yet
        self.assertFalse(os.path.exists(path + '.tmp'),
                         'atomic tmp file should be replaced away')
        s.add_task('second')
        s.save()   # second save: .bak now captures the previous good state
        self.assertTrue(os.path.exists(path))
        self.assertTrue(os.path.exists(path + '.bak'))
        self.assertFalse(os.path.exists(path + '.tmp'),
                         'atomic tmp file should be replaced away')
        with open(path) as f:
            payload = json.load(f)
        texts = [t['text'] for t in payload['lists']['Personal']]
        self.assertEqual(texts, ['second', 'persist me'])
        s2 = tw.TaskStore(path)
        self.assertEqual(s2.tasks[0]['text'], 'second')

    def test_geometry_param_updates_state(self):
        s, _ = make_store(None)
        s.save(geometry='300x400+10+20')
        self.assertEqual(s.geometry, '300x400+10+20')


class TestListsAndQueries(unittest.TestCase):
    def setUp(self):
        data = {'lists': {'Work': [{'id': 1, 'text': 'w1', 'done': False}],
                          'Home': [{'id': 2, 'text': 'h1', 'done': False},
                                   {'id': 3, 'text': 'h2', 'done': True}]},
                'next_id': 4, 'active_list': 'Work'}
        self.s, _ = make_store(data)

    def test_pending_count_scoped_vs_global(self):
        self.assertEqual(self.s.pending_count(), 1)       # Work only
        self.assertEqual(self.s.pending_count_all(), 2)   # both lists

    def test_move_task_between_lists(self):
        t = self.s.tasks[0]
        self.assertTrue(self.s.move_task(t, 'Home'))
        self.assertNotIn(t, self.s.all_lists['Work'])
        self.assertIn(t, self.s.all_lists['Home'])

    def test_rename_list_follows_current(self):
        self.assertTrue(self.s.rename_list('Work', 'Job'))
        self.assertEqual(self.s.current_list, 'Job')
        self.assertIs(self.s.tasks, self.s.all_lists['Job'])

    def test_last_list_cannot_be_deleted(self):
        name = self.s.current_list
        others = [n for n in self.s.all_lists if n != name]
        for n in others:
            self.s.delete_list(n)
        self.assertFalse(self.s.delete_list(name))

    def test_sort_by_priority_and_search(self):
        self.s.add_list('P')
        self.s.switch_list('P')
        hi = self.s.add_task('alpha'); hi['priority'] = 'high'
        lo = self.s.add_task('beta'); lo['priority'] = 'low'
        mid = self.s.add_task('gamma'); mid['priority'] = 'med'
        # Manual mode preserves insertion order (newest first)
        self.assertEqual([t['text'] for t in self.s.get_filtered('all', '')],
                         ['gamma', 'beta', 'alpha'])
        # Priority mode: high -> med -> low
        self.s.sort_mode = 'priority'
        self.assertEqual([t['text'] for t in self.s.get_filtered('all', '')],
                         ['alpha', 'gamma', 'beta'])
        self.assertEqual([t['text'] for t in self.s.get_filtered('all', 'alp')],
                         ['alpha'])

    def test_markdown_export_contains_tasks(self):
        md = self.s.format_all_md()
        self.assertIn('# Goals — All Lists', md)
        self.assertIn('- [ ] w1', md)
        self.assertIn('- [x] h2', md)


class TestStats(unittest.TestCase):
    def test_stats_counts_and_streak(self):
        today = date.today()
        data = {
            'lists': {'L': [
                {'id': 1, 'text': 'a', 'done': True, 'completed_at': today.isoformat()},
                {'id': 2, 'text': 'b', 'done': True,
                 'completed_at': (today - timedelta(days=1)).isoformat()},
                {'id': 3, 'text': 'c', 'done': True,
                 'completed_at': (today - timedelta(days=3)).isoformat()},
                {'id': 4, 'text': 'd', 'done': False},
            ]},
            'next_id': 5, 'active_list': 'L',
        }
        s, _ = make_store(data)
        stats = s.compute_stats()
        self.assertEqual(stats['total'], 4)
        self.assertEqual(stats['done'], 3)
        self.assertEqual(stats['pending'], 1)
        self.assertEqual(stats['rate'], 75)
        self.assertEqual(stats['done_today'], 1)
        self.assertEqual(stats['streak'], 2)   # today + yesterday


if __name__ == '__main__':
    unittest.main(verbosity=2)

import unittest
from lp.collab import apply_edits

P = {'boards': [{'id': 'b1', 'nodes': [{'id': 'n1', 'position': {'x': 0, 'y': 0}, 'data': {'text': 'a'}},
                                        {'id': 'n2', 'data': {}}], 'edges': []}], 'name': '舊'}


class Collab(unittest.TestCase):
    def test_set_nested_by_id(self):
        out = apply_edits(P, [{'type': 'set', 'path': ['boards', {'id': 'b1'}, 'nodes', {'id': 'n1'}, 'position'], 'value': {'x': 120, 'y': -88}}])
        self.assertEqual(out['boards'][0]['nodes'][0]['position'], {'x': 120, 'y': -88})
        self.assertEqual(P['boards'][0]['nodes'][0]['position'], {'x': 0, 'y': 0})   # 原物件不動

    def test_add_delete_order(self):
        out = apply_edits(P, [{'type': 'set', 'path': ['boards', {'id': 'b1'}, 'nodes', {'id': 'n3'}], 'value': {'id': 'n3'}},
                              {'type': 'delete', 'path': ['boards', {'id': 'b1'}, 'nodes', {'id': 'n1'}]},
                              {'type': 'order', 'path': ['boards', {'id': 'b1'}, 'nodes'], 'ids': ['n3', 'n2']},
                              {'type': 'delete', 'path': ['name']}])
        self.assertEqual([n['id'] for n in out['boards'][0]['nodes']], ['n3', 'n2'])
        self.assertNotIn('name', out)

    def test_blocked_and_missing(self):
        out = apply_edits(P, [{'type': 'set', 'path': ['__proto__', 'x'], 'value': 1},
                              {'type': 'delete', 'path': ['boards', {'id': 'nope'}, 'nodes']}])
        self.assertEqual(out, P)


if __name__ == '__main__':
    unittest.main()

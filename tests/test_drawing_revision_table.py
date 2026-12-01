import unittest

from swcli.hosts.windows_drawing_revision_tables import _description


class RevisionTableTests(unittest.TestCase):
    def test_description_identifies_revision_and_semantic_column(self):
        snapshot = {"revisions": [{"row": 2, "id": 7, "revision": "A"}], "columns": [302, 303, 304]}
        self.assertEqual(_description(snapshot, "A"), (2, 1))
        with self.assertRaisesRegex(RuntimeError, "resolve exactly once"):
            _description(snapshot, "B")
        snapshot["columns"].append(303)
        with self.assertRaisesRegex(RuntimeError, "resolve exactly once"):
            _description(snapshot, "A")

"""Owned-host shutdown must account for hidden documents and failed reads."""

import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from swcli.daemon import server


class OwnedShutdownTests(unittest.TestCase):
    def shutdown(self, count, inventory):
        client, replies, exited = Mock(), Mock(), Mock()
        app = SimpleNamespace(
            RevisionNumber="33.5.0", GetProcessID=lambda: 1234, ActiveDoc=None,
            GetDocumentCount=count, GetDocuments=inventory, ExitApp=lambda: exited(),
        )
        stop = dict(request_id="stop", operation="__daemon.shutdown__", parameters={})
        with (
            patch.dict(sys.modules, {
                "pythoncom": Mock(), "win32com": SimpleNamespace(client=client),
                "win32com.client": client,
            }),
            patch.object(server, "acquire_resident_app", return_value=(app, True)),
            patch.object(server, "wait_windows_host_ready", return_value=0),
            patch.object(server, "DocumentRegistry", return_value=SimpleNamespace(experiment_restore_failed=False)),
            patch.object(server, "_describe_app", return_value={}),
            patch.object(server, "_wait_for_worker_request", side_effect=[stop, None]),
        ):
            server._worker_main(Mock(), replies, Mock(), True, 120, False)
        self.assertEqual(replies.put.call_count, 1)
        response = replies.put.call_args.args[0]
        self.assertEqual(response["request_id"], "stop")
        return response["success"], exited.call_count

    def test_native_empty_inventory(self):
        for empty in (None, (), []):
            with self.subTest(empty=empty):
                self.assertEqual(self.shutdown(0, empty), (True, 1))

    def test_hidden_or_unconfirmed_inventory_blocks_stop_and_final_exit(self):
        hidden = (SimpleNamespace(Visible=False),)
        for count, inventory in ((1, hidden), (1, None), (0, hidden), (False, None),
                                 (-1, ()), (None, None), (0, ""), (0, False)):
            with self.subTest(count=count, inventory=inventory):
                self.assertEqual(self.shutdown(count, inventory), (False, 0))

    def test_failed_inventory_reads_do_not_authorize_exit(self):
        def fail():
            raise RuntimeError("inventory unavailable")

        for count, inventory in ((fail, ()), (0, fail)):
            with self.subTest(count=count, inventory=inventory):
                self.assertEqual(self.shutdown(count, inventory), (False, 0))

    def test_finally_rechecks_after_shutdown_acknowledgement(self):
        counts = iter((0, 1))
        self.assertEqual(self.shutdown(lambda: next(counts), ()), (True, 0))

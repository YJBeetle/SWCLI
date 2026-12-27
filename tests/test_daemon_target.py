"""An explicit SOLIDWORKS PID must never fall back to the active instance."""

import contextlib
import io
import json
import os
import sys
import tempfile
from unittest import TestCase, mock

from swcli.cli import main
from swcli.daemon import main as daemon, target
from swcli.daemon_manager import DaemonManager
from swcli.mcp import DaemonBridge


SELECTED = target.SharedTarget(77, 134025664113331489)
OPTS = ["--attach-existing", "--attach-pid", "77"]


def health(pid=77):
    return {"success": True, "result": {
        "host_connected": True, "worker_alive": True,
        "host": {"process_id": pid, "owned_by_daemon": False, "shared_interactive": True},
    }}


def refused():
    exc = ConnectionRefusedError()
    exc._swcli_transport_phase = "connect"
    return exc


class TargetTests(TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(mock.patch.dict(os.environ, {}, clear=True))
        self.manager = DaemonManager()
        stack.enter_context(mock.patch.object(sys, "platform", "win32"))
        self.wine = stack.enter_context(mock.patch.object(target.windows_tray, "is_wine", return_value=False))
        self.session = stack.enter_context(mock.patch.object(target.windows_tray, "_session", return_value=1))
        self.candidates = stack.enter_context(mock.patch.object(target.windows_tray, "_candidates", return_value=(12, 77)))
        self.created = stack.enter_context(mock.patch.object(target, "_creation_time", return_value=SELECTED.created))
        self.api = mock.Mock()
        self.wait = mock.Mock(WAIT_TIMEOUT=258)
        self.wait.WaitForSingleObject.return_value = 258
        stack.enter_context(mock.patch.dict(sys.modules, win32api=self.api, win32event=self.wait,
                                            win32con=mock.Mock(SYNCHRONIZE=0x100000)))

    def test_missing_opt_in_or_invalid_pid_never_probes_or_launches(self):
        with mock.patch.object(self.manager, "_start") as start:
            for pid in (False, True, 77.0, "77", 0, -1, 2**32):
                reply = self.manager.start(attach_existing=True, attach_pid=pid)
                self.assertEqual(reply["error"]["code"], "InvalidHostTarget")
            self.assertFalse(self.manager.start(attach_pid=77)["success"])
        self.api.OpenProcess.assert_not_called()
        start.assert_not_called()

    def test_no_cross_machine_cross_session_or_delegated_pid(self):
        for endpoint, launcher in (("remote:1234", None), ("127.0.0.1:18495", "launcher")):
            manager = DaemonManager(endpoint=endpoint, host_launcher=launcher)
            with mock.patch.object(manager, "_start") as start:
                self.assertEqual(manager.start(attach_existing=True, attach_pid=77)["error"]["code"],
                                 "InvalidHostTarget")
            start.assert_not_called()
        with mock.patch.object(self.manager, "_start") as start:
            self.wine.return_value = True
            self.assertFalse(self.manager.start(attach_existing=True, attach_pid=77)["success"])
            self.wine.return_value = False
            self.session.return_value = 0
            self.assertFalse(self.manager.start(attach_existing=True, attach_pid=77)["success"])
            self.session.return_value = 1
            self.candidates.return_value = (12,)
            self.assertFalse(self.manager.start(attach_existing=True, attach_pid=77)["success"])
        self.api.OpenProcess.assert_not_called()
        start.assert_not_called()

    def test_recycled_pid_and_changed_inventory_release_handle(self):
        with self.assertRaisesRegex(RuntimeError, "creation time"):
            with target.pin(77, SELECTED.created - 1):
                self.fail("reused PID accepted")
        with target.pin(77) as (actual, verify):
            self.assertEqual(actual, SELECTED)
            self.candidates.return_value = (12, 77, 88)
            with self.assertRaises(RuntimeError):
                verify()
        self.assertEqual(self.api.OpenProcess.return_value.Close.call_count, 2)

    def test_cli_refuses_wrong_existing_host_or_stale_handle_without_switch(self):
        with mock.patch.object(DaemonManager, "_call", side_effect=[health(12), health(), health()]), \
                mock.patch("swcli.daemon_manager._windows_starter") as starter:
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                self.assertEqual(main(["daemon", "start", *OPTS, "--json"]), 1)
            detail = json.loads(stream.getvalue())["error"]
            self.assertEqual((detail["code"], detail["process_id"], detail["requested_pid"]),
                             ("HostTargetConflict", 12, 77))
            self.assertTrue(self.manager.start(attach_existing=True, attach_pid=77)["result"]["already_running"])
            self.wait.WaitForSingleObject.side_effect = [258, 258, 0]
            stale = self.manager.start(attach_existing=True, attach_pid=77)
            self.assertEqual(stale["error"]["code"], "HostTargetUnavailable")
        starter.assert_not_called()

    def test_scheduled_launch_rechecks_pid_ownership_and_worker(self):
        for problem, code in (("pid", "HostTargetConflict"), ("owned", "HostModeConflict"),
                              ("recovery_required", "HostNotReady")):
            state = health(12 if problem == "pid" else 77)["result"]
            if problem == "owned":
                state["host"]["owned_by_daemon"] = True
            if problem == "recovery_required":
                state["recovery_required"] = True
            ready = {"success": True, "result": {"health": state}}
            with mock.patch.object(self.manager, "_call", side_effect=refused()), \
                    mock.patch("swcli.windows_client_startup.in_client_job", return_value=True), \
                    mock.patch("swcli.windows_client_startup.start_resident_daemon", return_value=ready) as broker:
                result = self.manager.start(attach_existing=True, attach_pid=77)
                self.assertEqual(result["error"]["code"], code)
                self.assertEqual(broker.call_args.kwargs["target"], SELECTED)

    def test_inconclusive_health_never_starts(self):
        for error in (TimeoutError(), ConnectionResetError(), ConnectionRefusedError()):
            with mock.patch.object(self.manager, "_call", side_effect=error), \
                    mock.patch("swcli.daemon_manager._windows_starter") as starter:
                reply = self.manager.start(attach_existing=True, attach_pid=77)
                self.assertFalse(reply["success"] or reply["outcome_unknown"])
                starter.assert_not_called()

    def test_start_carries_creation_time_and_rechecks_readiness(self):
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.dict(os.environ, {"LOCALAPPDATA": directory}), \
                mock.patch.object(self.manager, "_call", side_effect=refused()), \
                mock.patch("swcli.windows_client_startup.in_client_job", return_value=False), \
                mock.patch.object(daemon, "call_daemon", side_effect=[refused(), health(12)]) as rpc, \
                mock.patch.object(daemon, "background_python", return_value="pythonw"), \
                mock.patch.object(daemon.subprocess, "Popen") as spawn:
            result = self.manager.start(attach_existing=True, attach_pid=77)
        self.assertEqual(result["error"]["code"], "HostTargetConflict")
        self.assertEqual(rpc.call_args_list[0].kwargs["connect_timeout_seconds"], 3.0)
        self.assertEqual(spawn.call_args.args[0][-5:], ["--attach-existing", *SELECTED.arguments()])

    def test_foreground_checks_target_and_disables_cross_pid_reconnect(self):
        with mock.patch.object(daemon, "SwclidServer") as server, \
                mock.patch.object(daemon, "WorkerManager") as worker, \
                mock.patch.object(target.windows_tray, "start_tray") as tray, \
                contextlib.redirect_stdout(io.StringIO()):
            worker.return_value.host = health()["result"]["host"]
            self.assertEqual(main(["daemon", "serve", *OPTS]), 0)
            self.assertEqual(worker.call_args.kwargs["confirmed_target"][0], 77)
            self.assertTrue(worker.call_args.kwargs["attach_existing"])
            tray.return_value.ready.assert_called_once_with(worker.return_value, allow_reconnect=False)
            server.return_value.serve_forever.assert_called_once_with()
            worker.reset_mock()
            self.assertEqual(main(["daemon", "serve", *OPTS, "--attach-filetime", "2"]), 1)
            self.assertEqual(main(["daemon", "serve", "--attach-pid", "77"]), 1)
            self.assertEqual(main(["daemon", "serve", *OPTS, "--allow-remote"]), 1)
            self.assertEqual(main(["daemon", "serve", *OPTS, "--host-platform", "linux-wine"]), 1)
            worker.assert_not_called()

    def test_forwarder_must_not_drop_target(self):
        with mock.patch("subprocess.run") as run, contextlib.redirect_stderr(io.StringIO()) as stderr:
            self.assertEqual(main(["--daemon-utils", "launcher", "daemon", "serve", *OPTS]), 1)
        self.assertIn("cannot be forwarded", stderr.getvalue())
        run.assert_not_called()

    def test_mcp_requires_explicit_sharing_and_preserves_pid(self):
        bridge = DaemonBridge()
        with mock.patch.object(bridge.manager, "start", return_value={"success": True}) as start:
            for args in ({"attach_pid": 77}, {"attach_pid": 77, "attach_existing": False},
                         {"attach_pid": True, "attach_existing": True}, {"attach_pid": 0, "attach_existing": True}):
                self.assertFalse(bridge.call("daemon_start", args)["success"])
            start.assert_not_called()
            self.assertTrue(bridge.call("daemon_start", dict(attach_pid=77, attach_existing=True))["success"])
            start.assert_called_once_with(attach_pid=77, attach_existing=True)

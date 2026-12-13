"""Exercise the actual resident worker with fake COM, never launch CAD."""
from queue import Queue
from unittest import TestCase, mock

from swcli import drawing_dimension as d9
from swcli.daemon import server
from swcli.hosts.native_sequence import native_api_sequence
import test_drawing_dimension as candidate


class D9WorkerTests(TestCase):
    def test_creation_refusal_precedes_probe_and_preserves_recipes(self):
        trial = candidate.D9ProductTests()
        trial.setUp()
        self.addCleanup(trial.doCleanups)
        trial.f.app.GetProcessID = 1234
        request = trial.request(d9.CREATE)
        before = trial.docs.view_generation
        trial.docs.pose_generation = marker = object()
        pythoncom, client = mock.Mock(), mock.Mock()
        responses, lifecycle = Queue(), Queue()
        with mock.patch.dict("sys.modules", {"pythoncom":pythoncom, "win32com":mock.Mock(client=client), "win32com.client":client}), \
                mock.patch.object(server,"acquire_resident_app",return_value=(trial.f.app,True)), \
                mock.patch.object(server,"wait_windows_host_ready",return_value=0), \
                mock.patch.object(server,"DocumentRegistry",return_value=trial.docs), \
                mock.patch.object(server,"_describe_app",return_value={}), \
                mock.patch.object(server,"_wait_for_worker_request",side_effect=[request,None]), \
                mock.patch.object(server,"native_api_sequence",side_effect=AssertionError("no command setters")) as sequence, \
                mock.patch.object(server,"_com_value",side_effect=[1234, trial.f.doc]) as com:
            server._worker_main(mock.Mock(),responses,lifecycle,False,120,False)
        response = responses.get_nowait()
        d9.validate_reply(d9.CREATE,response,request)
        self.assertFalse(response["success"])
        sequence.assert_not_called()
        # The worker's final lifecycle check is outside this operation; it is
        # allowed to ask whether an owned host is empty, never part of D9.
        self.assertEqual(com.call_args_list,[mock.call(trial.f.app,"GetProcessID"), mock.call(trial.f.app,"ActiveDoc")])
        self.assertIs(trial.docs.view_generation,before)
        self.assertIs(trial.docs.pose_generation,marker)

    def test_preflight_bypasses_command_setters_and_does_not_consume_view_ticket(self):
        trial = candidate.D9ProductTests()
        trial.setUp()
        self.addCleanup(trial.doCleanups)
        trial.f.app.GetProcessID = 1234
        request = trial.request(d9.PREFLIGHT)
        before = trial.docs.view_generation
        pythoncom, client = mock.Mock(), mock.Mock()
        responses, lifecycle = Queue(), Queue()
        with mock.patch.dict("sys.modules", {"pythoncom":pythoncom,"win32com":mock.Mock(client=client),"win32com.client":client}), \
                mock.patch.object(server,"acquire_resident_app",return_value=(trial.f.app,True)), \
                mock.patch.object(server,"wait_windows_host_ready",return_value=0), \
                mock.patch.object(server,"DocumentRegistry",return_value=trial.docs), \
                mock.patch.object(server,"_describe_app",return_value={}), \
                mock.patch.object(server,"_wait_for_worker_request",side_effect=[request,None]), \
                mock.patch("swcli.hosts.windows_document_preferences_guard.require_native_windows"), \
                mock.patch.object(server,"native_api_sequence",wraps=native_api_sequence) as sequence:
            server._worker_main(mock.Mock(),responses,lifecycle,False,120,False)
        response = responses.get_nowait()
        self.assertTrue(response["success"],response)
        d9.validate_reply(d9.PREFLIGHT,response,request)
        sequence.assert_called_once_with(trial.f.app,enabled=False)
        self.assertIs(trial.docs.view_generation,before)

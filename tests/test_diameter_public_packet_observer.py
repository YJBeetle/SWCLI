"""The Windows packet witness must preserve the original installed dispatcher."""
from contextlib import redirect_stderr
from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest import mock

from swcli.document_diameter_precision import READ_PROFILE, SET_PRECISION
from swcli.hosts.native_trace import trace_native_request

script = Path(__file__).resolve().parents[1] / "scripts/ci/observe-diameter-public-daemon.py"
spec = spec_from_file_location("diameter_packet_observer", script)
driver = module_from_spec(spec)
spec.loader.exec_module(driver)


class DiameterPacketObserverTests(unittest.TestCase):
    def setUp(self):
        self.path = str(Path.cwd() / "working-cli-3.SLDPRT")
        self.document = SimpleNamespace(GetPathName=lambda: self.path)
        self.app = SimpleNamespace(GetOpenDocumentByName=mock.Mock(return_value=self.document), GetProcessID=lambda: 42)
        self.receipt = {"ok": True, "document": {"path": self.path, "document_id": "d-ab12cd"}}
        self.original = mock.Mock(return_value=self.receipt)
        self.dispatch = driver.wrap_dispatch(self.original, {"follows_document": "Sketch1"})

    def invoke(self, operation):
        logs = StringIO()
        with mock.patch.dict(os.environ, {"SWCLI_TRACE_NATIVE_CALLS": "1"}), redirect_stderr(logs):
            with trace_native_request("native-request-id", operation):
                result = self.dispatch(self.app, operation, {}, document_id="d-ab12cd")
        self.assertIs(result, self.receipt)
        self.original.assert_called_once_with(self.app, operation, {}, document_id="d-ab12cd")
        return [json.loads(line) for line in logs.getvalue().splitlines() if driver.EVENT in line]

    def test_success_joins_exact_owned_profile_without_changing_response(self):
        raw = {"follows_document": {"precision": [-2, -2, -2, -2], "geometry": [6., 0., 0., 0.]}}
        with mock.patch.object(driver, "witness", return_value=raw) as observe:
            record, = self.invoke(READ_PROFILE)
        observe.assert_called_once_with(self.app, self.document, {"follows_document": "Sketch1"})
        self.app.GetOpenDocumentByName.assert_called_once_with(self.path)
        self.assertEqual(record, {"event": driver.EVENT, "ok": True, "request_id": "native-request-id",
                         "worker_pid": os.getpid(), "host_pid": 42, "document_id": "d-ab12cd",
                         "path": self.path, "witness": raw})

    def test_observer_failure_does_not_replace_public_read(self):
        with mock.patch.object(driver, "witness", side_effect=RuntimeError("first observation error")):
            record, = self.invoke(READ_PROFILE)
        self.assertFalse(record["ok"])
        self.assertEqual(record["error"], {"type": "RuntimeError", "message": "first observation error"})

    def test_write_operation_uses_only_the_original_dispatch(self):
        with mock.patch.object(driver, "witness") as observe:
            self.assertEqual(self.invoke(SET_PRECISION), [])
        observe.assert_not_called()
        self.app.GetOpenDocumentByName.assert_not_called()

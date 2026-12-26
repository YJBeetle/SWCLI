import contextlib
import io
import json
import os
import unittest
from unittest.mock import patch

from jsonschema import ValidationError

from swcli import cli
from swcli.daemon.client import call_daemon
from swcli.mcp import DaemonBridge
from swcli.sdk import Client


class EntrySelectorTests(unittest.TestCase):
    def test_empty_cli_targets_never_dispatch_writes(self):
        commands = (["document", "close", "--discard"], ["document", "save"],
                    ["dimension", "set", "m-abc123", "--value-mm", "3"])
        with patch("swcli.cli.call_daemon") as rpc:
            for command in commands:
                for key, argv in (("document_id", [*command, "--document", ""]),
                                  ("session_id", ["--session", "", *command])):
                    with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()) as err:
                        with self.assertRaises(SystemExit) as caught:
                            cli.main(argv)
                        self.assertEqual(caught.exception.code, 2)
                        self.assertIn(key, err.getvalue())
            rpc.assert_not_called()

    def test_empty_context_rejected_before_transport(self):
        with patch("swcli.daemon.client.socket.create_connection") as connect:
            for key in ("document_id", "session_id"):
                with self.assertRaisesRegex(ValueError, key):
                    call_daemon("document.close", {"discard": True}, **{key: ""})
            connect.assert_not_called()
        with patch("swcli.mcp.call_daemon") as rpc:
            with self.assertRaisesRegex(ValueError, "session_id"):
                DaemonBridge(session_id="")
            bridge = DaemonBridge(session_id="s")
            for key in ("document_id", "session_id"):
                self.assertFalse(bridge.call("execute", {
                    "operation": "document.save", "parameters": {}, key: "",
                })["success"])
            rpc.assert_not_called()
        with patch("swcli.sdk.client.call_daemon") as rpc:
            with self.assertRaises(ValueError):
                Client(session_id="")
            with self.assertRaises(ValidationError):
                Client(session_id="s").document.save(document_id="")
            rpc.assert_not_called()

    def test_omitted_context_and_active_selector_still_work(self):
        with patch.dict(os.environ, {"SWCLI_SESSION_ID": ""}), patch("swcli.cli.call_daemon") as rpc:
            rpc.return_value = {"success": False, "error": {"code": "Unavailable", "message": "offline"},
                                "api_version": "swcli/v1", "duration_ms": 0, "request_id": "r"}
            with contextlib.redirect_stdout(io.StringIO()):
                cli.main(["--request-id", "r", "document", "save", "--json"])
            self.assertIsNone(rpc.call_args.kwargs["document_id"])
            self.assertIsNone(rpc.call_args.kwargs["session_id"])
        with patch("swcli.daemon.client.socket.create_connection") as connect, \
                patch("swcli.daemon.client.ClientSecurity.from_environment") as security:
            security.return_value.wrap.side_effect = lambda connection, host: connection
            connection = connect.return_value.__enter__.return_value
            connection.makefile.return_value.readline.return_value = b'{"request_id":"r"}'
            for context in ({}, {"session_id": "s", "document_id": "active"}):
                call_daemon("document.save", request_id="r", **context)
                request = json.loads(connection.sendall.call_args.args[0])
                self.assertEqual({k: request[k] for k in ("document_id", "session_id") if k in request}, context)

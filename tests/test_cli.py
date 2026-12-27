import contextlib
import io
import json
import os
import unittest
from unittest import mock

from swcli.cli import (
    _capabilities_mismatch,
    _typed_operation,
    _typed_payload,
    build_parser,
    main,
    translate_parameter_paths,
)
from swcli.operation_schemas import (
    operation_schemas,
    operation_result_schemas,
    validate_operation_request,
)
from swcli.hosts.windows_documents import supported_export_formats


class CliTests(unittest.TestCase):

    def test_diameter_discovery_maps_exact_sketch_and_read_context(self):
        parser = build_parser()
        args = parser.parse_args(
            [
                "--session",
                "reader",
                "dimension",
                "discover-diameter",
                "s-ab12cd",
                "--document",
                "d-ab12cd",
                "--if-update-stamp",
                "0",
                "--json",
            ]
        )
        self.assertEqual(args.session, "reader")
        self.assertEqual(
            _typed_operation(args),
            (
                "dimension.discover-diameter",
                {"sketch_id": "s-ab12cd"},
                True,
                "d-ab12cd",
                0,
                None,
            ),
        )
        self.assertEqual(
            _typed_operation(
                parser.parse_args(["dimension", "discover-diameter", "s-ab12cd"])
            ),
            (
                "dimension.discover-diameter",
                {"sketch_id": "s-ab12cd"},
                False,
                None,
                None,
                None,
            ),
        )
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(
                [
                    "dimension",
                    "discover-diameter",
                    "s-ab12cd",
                    "--lease",
                    "l-ab12cd34ef56",
                ]
            )

    def test_sketch_list_maps_read_context_and_limit_without_write_options(self):
        parser = build_parser()
        args = parser.parse_args(
            [
                "--session",
                "reader",
                "sketch",
                "list",
                "--max-sketches",
                "12",
                "--document",
                "d-ab12cd",
                "--if-update-stamp",
                "0",
                "--json",
            ]
        )
        self.assertEqual(args.session, "reader")
        self.assertEqual(
            _typed_operation(args),
            (
                "sketch.list",
                {"max_sketches": 12},
                True,
                "d-ab12cd",
                0,
                None,
            ),
        )
        default = parser.parse_args(["sketch", "list"])
        self.assertEqual(
            _typed_operation(default),
            ("sketch.list", {"max_sketches": 1000}, False, None, None, None),
        )
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(["sketch", "list", "--lease", "l-ab12cd34ef56"])

    def test_driving_diameter_maps_the_sketch_and_write_guards(self):
        args = build_parser().parse_args(
            [
                "--session",
                "modeler",
                "sketch",
                "dimension-diameter",
                "s-ab12cd",
                "--diameter-mm",
                "16",
                "--document",
                "d-ab12cd",
                "--lease",
                "l-ab12cd34ef56",
                "--if-update-stamp",
                "0",
                "--json",
            ]
        )
        self.assertEqual(args.session, "modeler")
        self.assertEqual(
            _typed_operation(args),
            (
                "sketch.dimension-diameter",
                {"sketch_id": "s-ab12cd", "diameter_mm": 16},
                True,
                "d-ab12cd",
                0,
                "l-ab12cd34ef56",
            ),
        )

    def test_dimension_read_and_write_commands_map_distinct_guards(self):
        parser = build_parser()
        inspect = parser.parse_args(
            [
                "dimension",
                "inspect",
                "m-ab12cd",
                "--document",
                "active",
                "--if-update-stamp",
                "0",
                "--json",
            ]
        )
        self.assertEqual(
            _typed_operation(inspect),
            (
                "dimension.inspect",
                {"dimension_id": "m-ab12cd"},
                True,
                "active",
                0,
                None,
            ),
        )
        update = parser.parse_args(
            [
                "dimension",
                "set",
                "m-ab12cd",
                "--value-mm",
                "20",
                "--document",
                "d-ab12cd",
                "--lease",
                "l-ab12cd34ef56",
                "--if-update-stamp",
                "7",
                "--json",
            ]
        )
        self.assertEqual(
            _typed_operation(update),
            (
                "dimension.set",
                {"dimension_id": "m-ab12cd", "value_mm": 20},
                True,
                "d-ab12cd",
                7,
                "l-ab12cd34ef56",
            ),
        )
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(
                ["dimension", "inspect", "m-ab12cd", "--lease", "l-ab12cd34ef56"]
            )

    def test_sketch_inspect_is_read_only_and_maps_target_stamp_and_limit(self):
        args = build_parser().parse_args(
            [
                "sketch",
                "inspect",
                "s-ab12cd",
                "--document",
                "d-ab12cd",
                "--max-segments",
                "12",
                "--if-update-stamp",
                "0",
                "--json",
            ]
        )
        self.assertEqual(
            _typed_operation(args),
            (
                "sketch.inspect",
                {"sketch_id": "s-ab12cd", "max_segments": 12},
                True,
                "d-ab12cd",
                0,
                None,
            ),
        )

    def test_circle_maps_local_dimensions_and_document_guards(self):
        args = build_parser().parse_args(
            [
                "sketch",
                "circle",
                "--document",
                "d-ab12cd",
                "--plane",
                "right",
                "--radius-mm",
                "8",
                "--center-x-mm",
                "10",
                "--center-y-mm",
                "20",
                "--lease",
                "l-ab12cd34ef56",
                "--if-update-stamp",
                "0",
                "--json",
            ]
        )
        self.assertEqual(
            _typed_operation(args),
            (
                "sketch.circle",
                {
                    "plane": "right",
                    "radius_mm": 8,
                    "center_x_mm": 10,
                    "center_y_mm": 20,
                },
                True,
                "d-ab12cd",
                0,
                "l-ab12cd34ef56",
            ),
        )
        defaults = build_parser().parse_args(
            ["sketch", "circle", "--plane", "front", "--radius-mm", "8"]
        )
        self.assertEqual(_typed_operation(defaults)[1]["center_x_mm"], 0)

    def test_measure_maps_explicit_target_and_stamp_without_write_lease(self):
        args = build_parser().parse_args(
            [
                "document",
                "measure",
                "--document",
                "d-ab12cd",
                "--max-bodies",
                "12",
                "--if-update-stamp",
                "0",
                "--json",
            ]
        )
        self.assertEqual(
            _typed_operation(args),
            (
                "document.measure",
                {"max_bodies": 12},
                True,
                "d-ab12cd",
                0,
                None,
            ),
        )

    def test_through_all_cli_has_no_depth_and_keeps_write_context(self):
        parser = build_parser()
        args = parser.parse_args([
            "feature", "cut-extrude", "s-ab12cd", "--through-all", "--reverse",
            "--document", "d-ab12cd", "--if-update-stamp", "0",
            "--lease", "l-ab12cd34ef56", "--json",
        ])
        self.assertEqual(_typed_operation(args), (
            "feature.cut-extrude", {"sketch_id": "s-ab12cd", "end_condition": "through-all", "reverse": True},
            True, "d-ab12cd", 0, "l-ab12cd34ef56"))
        for options in ([], ["--through-all", "--depth-mm", "10"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parser.parse_args(["feature", "cut-extrude", "s-ab12cd", *options])

    def test_cut_extrude_maps_explicit_sketch_and_write_guards(self):
        args = build_parser().parse_args(
            [
                "feature",
                "cut-extrude",
                "s-ab12cd",
                "--depth-mm",
                "20",
                "--reverse",
                "--document",
                "d-ab12cd",
                "--lease",
                "l-ab12cd34ef56",
                "--if-update-stamp",
                "0",
                "--json",
            ]
        )
        self.assertEqual(
            _typed_operation(args),
            (
                "feature.cut-extrude",
                {"sketch_id": "s-ab12cd", "depth_mm": 20, "reverse": True},
                True,
                "d-ab12cd",
                0,
                "l-ab12cd34ef56",
            ),
        )

    def test_local_version_flags_and_update_target(self):
        with mock.patch("swcli.cli.call_daemon") as remote:
            text = io.StringIO()
            with contextlib.redirect_stdout(text):
                self.assertEqual(main(["version"]), 0)
            for flag in ("-v", "--version"):
                with self.subTest(flag=flag), contextlib.redirect_stdout(io.StringIO()) as out:
                    with self.assertRaises(SystemExit) as exit_:
                        main([flag])
                    self.assertEqual(exit_.exception.code, 0)
                    self.assertEqual(out.getvalue(), text.getvalue())
            with mock.patch("swcli.updater.run", return_value=0) as update:
                self.assertEqual(main(["update", "--version", "2.0.0", "--check"]), 0)
                self.assertEqual(update.call_args.args[0].version, "2.0.0")
            remote.assert_not_called()

    def test_version_json(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exit_code = main(["version", "--json"])
        self.assertEqual(exit_code, 0)
        payload = json.loads(output.getvalue())
        self.assertEqual(payload["name"], "SWCLI")
        self.assertEqual(payload["protocol_version"], "swcli/v1")

    def test_protocol_show(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exit_code = main(["protocol", "show", "request"])
        self.assertEqual(exit_code, 0)
        self.assertEqual(json.loads(output.getvalue())["title"], "SWCLI Request")

    def test_typed_payload_exposes_request_replay(self):
        payload = _typed_payload(
            "document.save",
            {
                "request_id": "save-42",
                "replayed": True,
                "success": True,
                "result": {"ok": True, "action": "document.save"},
            },
        )
        self.assertEqual(payload["request_id"], "save-42")
        self.assertTrue(payload["replayed"])

    def test_daemon_lifecycle_commands_share_the_main_parser(self):
        parser = build_parser()
        for command in ("serve", "start", "restart", "status", "stop"):
            with self.subTest(command=command):
                args = parser.parse_args(["daemon", command])
                self.assertEqual(args.command, "daemon")
                self.assertEqual(args.daemon_command, command)

    def test_daemon_attach_existing_is_explicit(self):
        parser = build_parser()

        default = parser.parse_args(["daemon", "start"])
        attached_start = parser.parse_args(
            ["daemon", "start", "--attach-existing"]
        )
        attached_restart = parser.parse_args(
            ["daemon", "restart", "--attach-existing"]
        )
        attached_serve = parser.parse_args(
            ["daemon", "serve", "--attach-existing"]
        )

        self.assertFalse(default.attach_existing)
        self.assertTrue(attached_start.attach_existing)
        self.assertTrue(attached_restart.attach_existing)
        self.assertTrue(attached_serve.attach_existing)

    @mock.patch("swcli.cli.call_daemon")
    def test_full_capabilities_json_matches_daemon_catalog(self, call_daemon):
        capabilities = {
            "server_version": "0.1.0.dev0",
            "protocol_versions": ["swcli/v1"],
            "operations": list(operation_schemas()),
            "operation_schemas": operation_schemas(),
            "operation_result_schemas": operation_result_schemas(),
            "export_formats": supported_export_formats(),
            "request_replay": {
                "supported": True,
                "max_entries": 1024,
                "max_bytes": 67108864,
                "scope": "daemon",
            },
            "worker_alive": True,
            "host_connected": True,
            "recovery_required": False,
            "recovery_error": None,
            "host": {
                "revision": "33.5.0",
                "solidworks_revision": "33.5.0",
                "language": "chinese-simplified",
                "process_id": 1234,
                "visible": False,
                "startup_wait_seconds": 5.5,
                "owned_by_daemon": True,
                "shared_interactive": False,
                "platform": "windows",
            },
        }
        call_daemon.return_value = {"success": True, "result": capabilities}
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            exit_code = main(["capabilities", "--full", "--json"])

        self.assertEqual(exit_code, 0)
        self.assertEqual(json.loads(output.getvalue()), capabilities)
        call_daemon.assert_called_once_with(
            "daemon.capabilities",
            {"include_schemas": True},
            endpoint="127.0.0.1:18495",
            timeout_seconds=10.0,
            connect_timeout_seconds=3.0,
        )

    @mock.patch(
        "swcli.cli.call_daemon",
        side_effect=ConnectionRefusedError("offline"),
    )
    def test_capabilities_does_not_start_solidworks(self, call_daemon):
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            exit_code = main(["capabilities", "--json"])

        self.assertEqual(exit_code, 1)
        self.assertEqual(
            json.loads(output.getvalue())["error"]["type"],
            "ConnectionRefusedError",
        )
        call_daemon.assert_called_once()

    def test_capabilities_rejects_schema_drift(self):
        self.assertIn(
            "missing=['export_formats', 'host_connected', 'operation_result_schemas', 'recovery_error', 'recovery_required', 'request_replay']",
            _capabilities_mismatch(
                {
                    "server_version": "old",
                    "protocol_versions": ["swcli/v1"],
                    "operations": [],
                    "operation_schemas": {},
                    "worker_alive": True,
                    "host": None,
                }
            ),
        )

    @mock.patch("swcli.cli.call_daemon")
    @mock.patch("swcli.cli.doctor_windows_host")
    def test_doctor_combines_host_and_daemon_diagnostics(
        self, doctor_windows_host, call_daemon
    ):
        doctor_windows_host.return_value = {
            "supported": True,
            "host": {"platform": "win32", "machine": "AMD64"},
            "registration": {},
            "com": {},
        }
        call_daemon.return_value = {
            "success": True,
            "result": {"worker_alive": True},
        }
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exit_code = main(["doctor", "--json"])
        self.assertEqual(exit_code, 0)
        payload = json.loads(output.getvalue())
        self.assertTrue(payload["daemon"]["reachable"])
        self.assertTrue(payload["daemon"]["health"]["worker_alive"])
        call_daemon.assert_called_once_with(
            "daemon.health",
            endpoint="127.0.0.1:18495",
            timeout_seconds=10.0,
            connect_timeout_seconds=3.0,
        )

    @mock.patch("swcli.cli.call_daemon", side_effect=ConnectionRefusedError("offline"))
    @mock.patch("swcli.cli.doctor_windows_host")
    def test_doctor_reports_unreachable_daemon_without_failing(
        self, doctor_windows_host, call_daemon
    ):
        doctor_windows_host.return_value = {
            "supported": False,
            "host": {"platform": "linux", "machine": "x86_64"},
            "registration": None,
            "com": None,
        }
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exit_code = main(["doctor", "--json"])
        self.assertEqual(exit_code, 0)
        payload = json.loads(output.getvalue())
        self.assertFalse(payload["daemon"]["reachable"])
        self.assertEqual(payload["daemon"]["error"]["type"], "ConnectionRefusedError")

    def test_all_typed_commands_map_to_daemon_operations(self):
        cases = (
            (
                [
                    "sketch",
                    "rectangle",
                    "--plane",
                    "top",
                    "--width-mm",
                    "100",
                    "--height-mm",
                    "50",
                    "--center-x-mm",
                    "10",
                    "--json",
                ],
                "sketch.rectangle",
                {
                    "plane": "top",
                    "width_mm": 100.0,
                    "height_mm": 50.0,
                    "center_x_mm": 10.0,
                    "center_y_mm": 0.0,
                },
                None,
            ),
            (
                ["document", "create", "--template", "Part.prtdot", "--json"],
                "document.create",
                {"type": "part", "template": "Part.prtdot"},
                None,
            ),
            (
                ["document", "open", "part.SLDPRT", "--read-only", "--json"],
                "document.open",
                {"path": "part.SLDPRT", "read_only": True, "configuration": ""},
                None,
            ),
            (
                ["document", "list", "--json"],
                "document.list",
                {},
                None,
            ),
            (
                ["document", "use", "d-k7m2q9", "--json"],
                "document.use",
                {},
                "d-k7m2q9",
            ),
            (
                ["document", "inspect", "--detail", "structure", "--json"],
                "document.inspect",
                {"detail": "structure", "max_features": 500},
                None,
            ),
            (
                ["document", "close", "--discard", "--json"],
                "document.close",
                {"discard": True},
                None,
            ),
            (
                ["document", "save", "--json"],
                "document.save",
                {},
                None,
            ),
            (
                ["document", "diagnose", "--max-features", "25", "--json"],
                "document.diagnose",
                {"max_features": 25},
                None,
            ),
            (
                ["document", "rebuild", "--force", "--top-only", "--json"],
                "document.rebuild",
                {"force": True, "top_only": True, "max_features": 500},
                None,
            ),
            (
                [
                    "document", "render", "view.bmp", "--width", "800",
                    "--height", "600", "--view", "isometric", "--no-fit",
                    "--overwrite", "--json",
                ],
                "document.render",
                {
                    "output": "view.bmp", "width": 800, "height": 600,
                    "view": "isometric", "fit": False, "overwrite": True,
                },
                None,
            ),
            (
                [
                    "document", "export", "part.STEP", "--overwrite", "--allow-part-rebuild-1",
                    "--strict", "--json",
                ],
                "document.export",
                {
                    "output": "part.STEP",
                    "allow_part_rebuild_1": True,
                    "overwrite": True,
                    "strict": True,
                },
                None,
            ),
            (
                [
                    "part", "create-box", "box.SLDPRT", "--width-mm", "100",
                    "--height-mm", "50", "--depth-mm", "20",
                    "--template", "Part.prtdot", "--json",
                ],
                "part.create-box",
                {
                    "output": "box.SLDPRT", "width_mm": 100.0,
                    "height_mm": 50.0, "depth_mm": 20.0,
                    "template": "Part.prtdot", "overwrite": False,
                },
                None,
            ),
        )
        parser = build_parser()
        for arguments, operation, parameters, document_id in cases:
            with self.subTest(operation=operation):
                self.assertEqual(
                    _typed_operation(parser.parse_args(arguments)),
                    (operation, parameters, True, document_id, None, None),
                )

    def test_document_selector_and_session_are_mapped_separately(self):
        parser = build_parser()
        args = parser.parse_args(
            [
                "--session",
                "agent-a",
                "document",
                "inspect",
                "--document",
                "active",
                "--json",
            ]
        )

        self.assertEqual(args.session, "agent-a")
        self.assertEqual(
            _typed_operation(args),
            (
                "document.inspect",
                {"detail": "summary", "max_features": 500},
                True,
                "active",
                None,
                None,
            ),
        )

    def test_rectangle_maps_document_and_concurrency_context(self):
        args = build_parser().parse_args(
            [
                "--session",
                "modeler",
                "sketch",
                "rectangle",
                "--plane",
                "right",
                "--width-mm",
                "80",
                "--height-mm",
                "40",
                "--document",
                "d-ab12cd",
                "--if-update-stamp",
                "0",
                "--lease",
                "l-ab12cd34ef56",
                "--json",
            ]
        )
        self.assertEqual(args.session, "modeler")
        self.assertEqual(
            _typed_operation(args),
            (
                "sketch.rectangle",
                {
                    "plane": "right",
                    "width_mm": 80.0,
                    "height_mm": 40.0,
                    "center_x_mm": 0.0,
                    "center_y_mm": 0.0,
                },
                True,
                "d-ab12cd",
                0,
                "l-ab12cd34ef56",
            ),
        )

    def test_extrude_maps_sketch_selector_and_explicit_options(self):
        args = build_parser().parse_args(
            [
                "feature",
                "extrude",
                "s-ab12cd",
                "--depth-mm",
                "20",
                "--reverse",
                "--no-merge",
                "--document",
                "d-ab12cd",
                "--lease",
                "l-ab12cd34ef56",
                "--if-update-stamp",
                "0",
                "--json",
            ]
        )
        self.assertEqual(
            _typed_operation(args),
            (
                "feature.extrude",
                {
                    "sketch_id": "s-ab12cd",
                    "depth_mm": 20.0,
                    "reverse": True,
                    "merge": False,
                },
                True,
                "d-ab12cd",
                0,
                "l-ab12cd34ef56",
            ),
        )
        defaults = build_parser().parse_args(
            ["feature", "extrude", "s-ab12cd", "--depth-mm", "20"]
        )
        self.assertEqual(_typed_operation(defaults)[1]["merge"], True)
        self.assertEqual(_typed_operation(defaults)[1]["reverse"], False)

    def test_save_as_maps_output_and_document_guards(self):
        args = build_parser().parse_args(
            [
                "document",
                "save-as",
                "new.SLDPRT",
                "--document",
                "d-ab12cd",
                "--lease",
                "l-ab12cd34ef56",
                "--if-update-stamp",
                "0",
                "--json",
            ]
        )
        self.assertEqual(
            _typed_operation(args),
            (
                "document.save-as",
                {"output": "new.SLDPRT"},
                True,
                "d-ab12cd",
                0,
                "l-ab12cd34ef56",
            ),
        )

    def test_create_box_without_template_matches_published_schema(self):
        args = build_parser().parse_args(
            [
                "part",
                "create-box",
                "box.SLDPRT",
                "--width-mm",
                "100",
                "--height-mm",
                "50",
                "--depth-mm",
                "20",
            ]
        )

        operation, parameters, _, document_id, update_stamp, lease_id = (
            _typed_operation(args)
        )

        self.assertNotIn("template", parameters)
        validate_operation_request(
            operation,
            parameters,
            document_id=document_id,
            expected_update_stamp=update_stamp,
            lease_id=lease_id,
        )

    def test_document_update_stamp_precondition_is_mapped_separately(self):
        args = build_parser().parse_args(
            [
                "document",
                "save",
                "--document",
                "d-k7m2q9",
                "--if-update-stamp",
                "106",
                "--json",
            ]
        )

        self.assertEqual(
            _typed_operation(args),
            ("document.save", {}, True, "d-k7m2q9", 106, None),
        )

    def test_document_lease_commands_and_guard_token_are_mapped(self):
        parser = build_parser()
        self.assertEqual(
            _typed_operation(
                parser.parse_args(
                    ["document", "lease", "acquire", "--ttl-seconds", "90", "--json"]
                )
            ),
            ("document.lease.acquire", {"ttl_seconds": 90}, True, None, None, None),
        )
        self.assertEqual(
            _typed_operation(
                parser.parse_args(
                    [
                        "document",
                        "rebuild",
                        "--lease",
                        "l-23456789abcd",
                        "--json",
                    ]
                )
            ),
            (
                "document.rebuild",
                {"force": False, "top_only": False, "max_features": 500},
                True,
                None,
                None,
                "l-23456789abcd",
            ),
        )

    @mock.patch("swcli.cli.call_daemon")
    def test_typed_command_uses_default_daemon_endpoint(self, call_daemon):
        call_daemon.return_value = {
            "success": True,
            "result": {
                "ok": True,
                "action": "document.open",
                "document": {"title": "sample.SLDPRT"},
            },
        }
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exit_code = main(
                [
                    "--request-id",
                    "request-open-1",
                    "document",
                    "open",
                    "sample.SLDPRT",
                    "--read-only",
                    "--json",
                ]
            )
        self.assertEqual(exit_code, 0)
        call_daemon.assert_called_once_with(
            "document.open",
            {"path": "sample.SLDPRT", "read_only": True, "configuration": ""},
            endpoint="127.0.0.1:18495",
            timeout_seconds=600.0,
            connect_timeout_seconds=3.0,
            request_id="request-open-1",
            session_id=None,
            document_id=None,
            expected_update_stamp=None,
            lease_id=None,
        )

    @mock.patch("swcli.cli.call_daemon")
    def test_typed_commands_require_explicit_local_daemon_on_all_platforms(
        self, call_daemon
    ):
        for platform, command in (
            ("win32", ["document", "list", "--json"]),
            (
                "darwin",
                [
                    "part", "create-box", "box.SLDPRT",
                    "--width-mm", "1", "--height-mm", "2", "--depth-mm", "3",
                    "--json",
                ],
            ),
        ):
            with self.subTest(platform=platform, command=command):
                call_daemon.reset_mock()
                call_daemon.side_effect = ConnectionRefusedError("offline")
                output = io.StringIO()
                with mock.patch("swcli.cli.sys.platform", platform), contextlib.redirect_stdout(output):
                    exit_code = main(command)
                payload = json.loads(output.getvalue())
                self.assertEqual(exit_code, 1)
                self.assertEqual(payload["error"]["type"], "DaemonUnavailable")
                self.assertIn("swcli daemon start", payload["error"]["message"])
                self.assertIn("--attach-existing", payload["error"]["message"])
                call_daemon.assert_called_once()

    @mock.patch("swcli.cli.call_daemon", side_effect=TimeoutError("timed out"))
    def test_native_windows_connect_timeout_does_not_start_or_retry(self, call_daemon):
        output = io.StringIO()
        with mock.patch("swcli.cli.sys.platform", "win32"), contextlib.redirect_stdout(output):
            exit_code = main(["document", "inspect", "--json"])
        self.assertEqual(exit_code, 1)
        self.assertEqual(json.loads(output.getvalue())["error"]["type"], "DaemonUnavailable")
        call_daemon.assert_called_once()

    @mock.patch("swcli.cli.call_daemon", side_effect=ConnectionRefusedError("offline"))
    def test_native_windows_remote_endpoint_does_not_suggest_local_start(
        self, call_daemon
    ):
        output = io.StringIO()
        with mock.patch("swcli.cli.sys.platform", "win32"), contextlib.redirect_stdout(
            output
        ):
            exit_code = main(
                [
                    "--endpoint",
                    "192.0.2.10:18495",
                    "document",
                    "inspect",
                    "--json",
                ]
            )

        self.assertEqual(exit_code, 1)
        call_daemon.assert_called_once()
        self.assertEqual(
            json.loads(output.getvalue())["error"]["type"],
            "ConnectionRefusedError",
        )


class PathTranslationTests(unittest.TestCase):
    def test_unicode_paths_are_single_literal_arguments(self):
        value = "/workspace/中文 路径/垫片 导出.STEP"
        parameters = {"output": value}
        with mock.patch.dict(os.environ, {"SWCLI_PATH_TRANSLATE_CMD": "to-win"}), \
                mock.patch("swcli.cli.subprocess.check_output",
                           return_value="Z:\\workspace\\中文 路径\\垫片 导出.STEP\n") as translate:
            translate_parameter_paths(parameters)
        translate.assert_called_once_with(["to-win", value], text=True)
        self.assertEqual(parameters["output"], "Z:\\workspace\\中文 路径\\垫片 导出.STEP")

    def test_no_op_without_translator_command(self):
        parameters = {"path": "/workspace/model.SLDPRT"}
        with mock.patch.dict(os.environ, {}, clear=True):
            translate_parameter_paths(parameters)
        self.assertEqual(parameters["path"], "/workspace/model.SLDPRT")

    def test_translates_only_known_path_fields(self):
        parameters = {
            "path": "/in.SLDPRT",
            "output": "/out.STEP",
            "template": "/tpl.PRTDOT",
            "configuration": "Active",
            "max_features": 500,
            "read_only": False,
        }
        with mock.patch.dict(
            os.environ, {"SWCLI_PATH_TRANSLATE_CMD": "to-win"}
        ), mock.patch(
            "swcli.cli.subprocess.check_output",
            side_effect=lambda cmd, text: "W:" + cmd[1] + "\n",
        ) as check_output:
            translate_parameter_paths(parameters)

        self.assertEqual(parameters["path"], "W:/in.SLDPRT")
        self.assertEqual(parameters["output"], "W:/out.STEP")
        self.assertEqual(parameters["template"], "W:/tpl.PRTDOT")
        self.assertEqual(parameters["configuration"], "Active")
        self.assertEqual(parameters["max_features"], 500)
        self.assertEqual(parameters["read_only"], False)
        self.assertEqual(
            [call.args[0] for call in check_output.call_args_list],
            [["to-win", "/in.SLDPRT"], ["to-win", "/out.STEP"], ["to-win", "/tpl.PRTDOT"]],
        )

    def test_skips_empty_and_missing_path_fields(self):
        parameters = {"path": "", "configuration": "x"}
        with mock.patch.dict(
            os.environ, {"SWCLI_PATH_TRANSLATE_CMD": "to-win"}
        ), mock.patch("swcli.cli.subprocess.check_output") as check_output:
            translate_parameter_paths(parameters)
        check_output.assert_not_called()
        self.assertEqual(parameters["path"], "")

    def test_typed_request_sends_translated_paths_to_daemon(self):
        parameters = {"output": "/workspace/out.STEP", "overwrite": False}
        with mock.patch.dict(
            os.environ,
            {
                "SWCLI_ENDPOINT": "127.0.0.1:18495",
                "SWCLI_PATH_TRANSLATE_CMD": "to-win",
            },
        ), mock.patch(
            "swcli.cli.subprocess.check_output",
            return_value="Z:\\workspace\\out.STEP\n",
        ), mock.patch(
            "swcli.cli.call_daemon",
            return_value={
                "api_version": "swcli/v1",
                "request_id": "r",
                "success": True,
                "result": {"ok": True, "action": "document.export"},
            },
        ) as call_daemon:
            exit_code = main(["document", "export", "/workspace/out.STEP"])

        self.assertEqual(exit_code, 0)
        sent = call_daemon.call_args.args[1]
        self.assertEqual(sent["output"], "Z:\\workspace\\out.STEP")


if __name__ == "__main__":
    unittest.main()

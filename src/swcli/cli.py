"""Command-line entry point for SWCLI."""

from __future__ import annotations

import argparse
import json
from math import isfinite
import os
import subprocess
import sys
import uuid
from typing import Any, Dict, Optional, Sequence, Tuple

from .circular_pattern import CIRCULAR_PATTERN_DESCRIPTION
from .weldment_contract import PATH_LENGTH_MM, PROFILE_CONFIGURATION, WELDMENT_OPERATION
from . import move_face
from . import PROTOCOL_VERSION, __version__, assembly_pose, drawing_dimension, drawing_view, drawing_sheet_edits
from .reply_contracts import for_reply
from .scan_preflight import MAX_FACES as SCAN_INPUT_FACE_LIMIT
from .hosts import (
    RENDER_VIEWS,
    doctor_windows_host,
)
from .protocol import SCHEMA_NAMES, load_schema
from .hosts.windows_sketches import STANDARD_PLANES
from .hosts.windows_custom_properties import WRITABLE_PROPERTY_TYPES
from .hosts.windows_document_summary import EDITABLE_SUMMARY_FIELDS
from .document_dimension_format import DIMENSION_FORMAT_FIELDS
from .hosts.windows_document_units import LENGTH_UNITS
from .document_tolerances import TOLERANCE_FIELDS
from .document_font_scopes import FONT_WRITE_SCOPES
from .font_snapshot import FONT_WRITABLE_FIELDS
from .document_line_font import LINE_FONT_FIELDS
from .document_image_quality import IMAGE_QUALITY_FIELDS, validate_quality, validate_value
from .document_unit_profile import FIELDS as UNIT_PROFILE_FIELDS
from .document_annotations import ANNOTATION_FIELDS
from .document_detailing import DETAILING_FIELDS
from .document_open_modes import ASSEMBLY_OPEN_OPTIONS, OPEN_MODES
from .document_detailing_lines import DETAILING_LINE_FIELDS
from .document_detailing_assembly import ASSEMBLY_CENTER_MARK_FIELDS
from .document_detailing_part_slot import PART_SLOT_FIELD
from .document_annotation_fonts import ANNOTATION_FONT_WRITABLE_FIELDS
from .document_display_options import DISPLAY_FIELDS
from .document_drafting_standard import NAMED_DRAFTING_STANDARDS
from .document_preferences_schemas import validate_document_preference_request
from .document_tables import HOLE_TABLE_FIELDS, TABLE_FIELDS
from .daemon.client import (
    DEFAULT_ENDPOINT, InvalidActionReply, call_checked_daemon as call_daemon,
    check_action_status, validate_selectors,
)
from .daemon.main import (
    configure_parser as configure_daemon_parser,
    is_local_daemon_unreachable_error,
    is_local_endpoint,
    run as run_daemon_command,
)


def _lease_seconds(text: str) -> float:
    seconds = float(text)
    if not isfinite(seconds) or not 1 <= seconds <= 3600:
        raise argparse.ArgumentTypeError("lease duration must be between 1 and 3600 seconds")
    return int(seconds) if seconds.is_integer() else seconds


def _polygon_vertices(text):
    from .polygon_geometry import validate_polygon
    try:
        pairs = json.loads(text)
        if not isinstance(pairs, list) or any(
            not isinstance(p, list) or len(p) != 2 for p in pairs
        ):
            raise ValueError("expected an array of [x, y] numeric pairs")
        vertices = [dict(x=p[0], y=p[1]) for p in pairs]
        validate_polygon(vertices)
        return vertices
    except (ValueError, TypeError, OverflowError) as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _combo_json(text):
    value = _strict_json(text)
    if not isinstance(value, dict):
        raise ValueError("expected a combo object")
    return value


def _strict_json(text):
    """Parse JSON without duplicate keys or non-finite values."""
    def object_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key: " + repr(key))
            result[key] = value
        return result

    def reject_constant(value):
        raise ValueError("non-finite JSON value: " + value)

    def check_finite(value):
        if type(value) is float and not isfinite(value):
            raise ValueError("JSON numbers must be finite")
        if type(value) is dict:
            for child in value.values():
                check_finite(child)
        elif type(value) is list:
            for child in value:
                check_finite(child)

    result = json.loads(text, object_pairs_hook=object_pairs, parse_constant=reject_constant)
    check_finite(result)
    return result


def _feature_references(text):
    value = _strict_json(text)
    if type(value) is not dict:
        raise argparse.ArgumentTypeError("expected a JSON object of original feature references")
    return value


def _cut_end_references(text):
    refs = _feature_references(text)
    from .cut_end import decode_references
    try:
        decode_references(refs)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc
    return refs


def _cut_end_offset(text):
    from decimal import Decimal, InvalidOperation
    from .cut_end import check_offset
    try:
        value = float(text)
        if value == 0 and not Decimal(text).is_zero():
            raise ValueError("nonzero offset underflowed to zero")
        return check_offset(value)
    except (ValueError, InvalidOperation) as exc:
        raise argparse.ArgumentTypeError("expected zero or a finite offset greater than 0.00001 mm") from exc


def _scan_json(text):
    value = _strict_json(text)
    if value is None:
        raise argparse.ArgumentTypeError("null is not a motion parameter")
    return value


def _document_preference_json(text):
    try:
        result = _strict_json(text)
        if type(result) is not dict:
            raise ValueError("expected a complete JSON object observation")
        return result
    except (ValueError, TypeError, OverflowError, RecursionError) as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _document_preference_scalar(text, kind):
    if kind == "Toggle":
        if text not in ("true", "false"):
            raise ValueError("document preference boolean must be true or false")
        return text == "true"
    if kind == "Double":
        return float(text)
    if kind == "Integer":
        return int(text)
    return text


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="swcli",
        description="Cross-platform SOLIDWORKS automation client",
    )
    parser.add_argument(
        "-v", "--version", action="version",
        version=f"SWCLI {__version__} (protocol {PROTOCOL_VERSION})",
        help="show the local client and protocol versions and exit",
    )
    parser.add_argument(
        "--endpoint",
        default=os.environ.get("SWCLI_ENDPOINT", DEFAULT_ENDPOINT),
        help="daemon HOST:PORT endpoint for all typed operations",
    )
    parser.add_argument(
        "--request-timeout",
        type=float,
        default=600.0,
        help="daemon request timeout in seconds",
    )
    parser.add_argument(
        "--connect-timeout",
        type=float,
        default=3.0,
        help="daemon TCP connection timeout in seconds",
    )
    parser.add_argument(
        "--session",
        default=os.environ.get("SWCLI_SESSION_ID") or None,
        help="daemon-side current-document session (default: shared default session)",
    )
    parser.add_argument(
        "--daemon-utils", dest="host_launcher", help="absolute host-owned daemon utilities script (Wine/Python adapter)",
    )
    parser.add_argument(
        "--request-id",
        help="stable idempotency key for one typed request (default: random UUID)",
    )
    parser.add_argument("--client-workspace", default=os.environ.get("SWCLI_CLIENT_WORKSPACE"),
                        help="existing local directory for file transfers")
    subcommands = parser.add_subparsers(dest="command", required=True)
    from .file_transfer import configure_parser as configure_transfer_parser
    configure_transfer_parser(subcommands)

    from .mcp import configure_parser as configure_mcp_parser
    configure_mcp_parser(subcommands)

    update = subcommands.add_parser("update", allow_abbrev=False,
                                    help="check for a stable GitHub release or install it with --yes")
    mode = update.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="check only (default)")
    mode.add_argument("--yes", action="store_true", help="install a verified newer wheel in this Python environment")
    mode.add_argument("--download-dir", metavar="DIR", help="prepare an offline update in a new directory")
    update.add_argument("--from-version", metavar="X.Y.Z",
                        help="installed version on the offline machine (with --download-dir, default: this client)")
    update.add_argument("--offline", metavar="DIR", help="use only prepared local release files")
    update.add_argument("--sums-sha256", nargs=2, metavar=("INSTALLED", "TARGET"),
                        help="trusted GitHub SHA-256 digests of both SHA256SUMS files (required with --offline)")
    update.add_argument("--version", metavar="X.Y.Z", help="target a stable version (required with --offline)")
    update.add_argument("--json", action="store_true", dest="as_json")

    version_parser = subcommands.add_parser("version", help="show client versions")
    version_parser.add_argument("--json", action="store_true", dest="as_json")

    protocol_parser = subcommands.add_parser(
        "protocol", help="inspect the versioned SWCLI protocol"
    )
    protocol_commands = protocol_parser.add_subparsers(
        dest="protocol_command", required=True
    )
    show_parser = protocol_commands.add_parser("show", help="print a JSON Schema")
    show_parser.add_argument("schema", choices=SCHEMA_NAMES)

    daemon_parser = subcommands.add_parser(
        "daemon", help="manage the resident SOLIDWORKS service"
    )
    configure_daemon_parser(daemon_parser)

    doctor_parser = subcommands.add_parser(
        "doctor", help="inspect the local host and daemon without changing either"
    )
    doctor_parser.add_argument("--json", action="store_true", dest="as_json")

    capabilities_parser = subcommands.add_parser(
        "capabilities", help="query the capabilities of a running daemon"
    )
    capabilities_parser.add_argument(
        "--json", action="store_true", dest="as_json"
    )
    discovery = capabilities_parser.add_mutually_exclusive_group()
    discovery.add_argument(
        "--full", action="store_true", help="include all request/result schemas in JSON output"
    )
    discovery.add_argument(
        "--operation", help="select one operation; use --json for its request/result schemas"
    )

    document_parser = subcommands.add_parser(
        "document", help="open and inspect SOLIDWORKS documents"
    )
    document_commands = document_parser.add_subparsers(
        dest="document_command", required=True
    )
    create_parser = document_commands.add_parser(
        "create", help="create an unsaved part or assembly from a real SOLIDWORKS template"
    )
    create_parser.add_argument("--type", choices=("part", "assembly", "drawing"), default="part")
    create_parser.add_argument("--template", help="explicit .PRTDOT, .ASMDOT or .DRWDOT template path")
    create_parser.add_argument("--projection", choices=("first-angle", "third-angle"))
    create_parser.add_argument("--json", action="store_true", dest="as_json")
    open_parser = document_commands.add_parser(
        "open", help="open a SOLIDWORKS document silently"
    )
    open_parser.add_argument("path")
    open_parser.add_argument("--read-only", action="store_true")
    open_parser.add_argument("--configuration", default="")
    open_parser.add_argument("--explain-load", action="store_true",
                             help="decode file load error and warning bits, without checking referenced files")
    open_parser.add_argument("--mode", choices=OPEN_MODES, help="explicit native document opening mode")
    for name in ASSEMBLY_OPEN_OPTIONS:
        open_parser.add_argument(
            "--" + name.replace("_", "-"), action=argparse.BooleanOptionalAction,
            help="assembly only, requires resolved or lightweight mode",
        )
    open_parser.add_argument("--json", action="store_true", dest="as_json")
    list_parser = document_commands.add_parser(
        "list", help="list open documents and their short-lived IDs"
    )
    list_parser.add_argument("--json", action="store_true", dest="as_json")
    use_parser = document_commands.add_parser(
        "use", help="set the current document for this CLI session"
    )
    use_parser.add_argument("document_id")
    use_parser.add_argument("--json", action="store_true", dest="as_json")

    def add_document_target(command_parser: argparse.ArgumentParser, *, required=False) -> None:
        command_parser.add_argument(
            "--document",
            dest="document_id",
            required=required,
            help=("target an explicit d-... document ID" if required
                  else "target a d-... document ID, or 'active' for this command only"),
        )

    def add_document_selector(command_parser: argparse.ArgumentParser, *, require_stamp=False, require_id=False) -> None:
        add_document_target(command_parser, required=require_id)
        command_parser.add_argument(
            "--if-update-stamp",
            type=int,
            dest="expected_update_stamp",
            required=require_stamp,
            help="run only if GetUpdateStamp still equals this value",
        )

    def add_lease_token(command_parser: argparse.ArgumentParser, *, required=False) -> None:
        command_parser.add_argument(
            "--lease",
            dest="lease_id",
            required=required,
            help="active l-... lease token for this document operation",
        )

    batch_check = subcommands.add_parser(
        "batch-check", help="check a front or selected-profile extrusion or text property plan offline, without sending requests",
        description="Check a front rectangle, polygon, capsule or mixed contour extrusion, selected-profile or text property plan offline. "
                    "No execution, document lookup, lease or live state check.",
    )
    batch_check.add_argument("plan", help="local UTF-8 JSON file or - for standard input")
    batch_check.add_argument("--include-types", action="store_true", help="describe finite reference value types")
    batch_check.add_argument("--json", action="store_true", dest="as_json")

    batch = subcommands.add_parser(
        "batch", help="run a batch under one document lease, stopping on first error",
        description="Run a JSON array of {operation, parameters?, expected_update_stamp?} "
                    "in order under one existing lease. Use $ref for an earlier property.evaluated_value "
                    "or a front rectangle, polygon, capsule or mixed contour's sketch.sketch_id in the next extrusion. Only a rectangle "
                    "plan may bind feature.feature_id to feature.inspect. A sketch inspection may bind material_profiles by point_mm to feature.extrude-profile, optionally editing linked holes and inspecting again. No retries or rollback.",
    )
    batch.add_argument("plan", help="local UTF-8 JSON file or - for standard input")
    batch.add_argument("--reader-endpoint", metavar="HOST:PORT",
                       help="independent empty local daemon for a final batch.verify-reopen after profile save")
    batch.add_argument("--reader-pid", type=int, help="pin the empty reader's SOLIDWORKS PID, required for attach")
    add_document_selector(batch, require_id=True, require_stamp=True)
    add_lease_token(batch, required=True)
    batch.add_argument("--progress", action="store_true",
                       help="write one JSON line to stderr after each dispatched step")
    batch.add_argument("--cancel-file", metavar="PATH",
                       help="stop before the next step if this local path exists. Does not interrupt a running step")
    batch.add_argument("--json", action="store_true", dest="as_json", help="include full per-step receipts")

    drawing_parser = subcommands.add_parser("drawing", help="work with drawing views and table instances")
    drawing_commands = drawing_parser.add_subparsers(dest="drawing_command", required=True)
    projected_actions = drawing_commands.add_parser("projected-view", help="candidate: existing front to aligned top; native acceptance pending").add_subparsers(
        dest="projected_action", required=True)
    for action in ("inspect", "create"):
        projected_parser = projected_actions.add_parser(action)
        projected_parser.add_argument("source_document_id", help="explicit read-only source part document ID")
        if action == "create":
            for field in ("sheet", "parent-view", "snapshot-id"):
                projected_parser.add_argument("--" + field, required=True)
        add_document_selector(projected_parser, require_stamp=True, require_id=True)
        add_lease_token(projected_parser, required=True)
        projected_parser.add_argument("--json", action="store_true", dest="as_json")

    dimension_actions = drawing_commands.add_parser(
        "dimension", help="Horizontal dimension on a verified Front model edge").add_subparsers(
            dest="drawing_dimension_action", required=True)
    for action in ("preflight", "create"):
        command = dimension_actions.add_parser(action, help=(
            "observe native context only; not association proof" if action == "preflight"
            else "dimension one visible horizontal Front edge at a sheet point in mm without saving"))
        command.add_argument("source_document_id")
        for field in ("entity-id", "configuration", "sheet", "view"):
            command.add_argument("--" + field, required=True)
        command.add_argument("--source-update-stamp", type=int, required=True)
        command.add_argument("--x-mm", type=float, required=True)
        command.add_argument("--y-mm", type=float, required=True)
        add_document_selector(command, require_stamp=True, require_id=True)
        add_lease_token(command, required=True)
        command.add_argument("--json", action="store_true", dest="as_json")
    view_actions = drawing_commands.add_parser("view", help="one generated plate right view").add_subparsers(
        dest="view_action", required=True)
    for action in ("insert", "position", "move", "scale"):
        view_parser = view_actions.add_parser(
            action, help={"insert": "insert a right view", "position": "read position and scale",
                          "move": "shift the right view +1 mm in sheet X",
                          "scale": "change the generated right view from sheet 2:1 to independent 1:1"}[action])
        view_parser.add_argument("source_document_id", help="read-only source part document ID")
        if action in ("move", "scale"):
            view_parser.add_argument("--sheet", required=True)
            view_parser.add_argument("--view", required=True)
            view_parser.add_argument("--snapshot-id", required=True)
        add_document_selector(view_parser, require_stamp=True, require_id=True)
        add_lease_token(view_parser, required=True)
        view_parser.add_argument("--json", action="store_true", dest="as_json")
    views_parser = drawing_commands.add_parser("standard-views", help="insert verified standard views of a saved model")
    views_parser.add_argument("source_document_id", help="explicit source d-... document ID")
    views_parser.add_argument("--configuration", required=True)
    views_parser.add_argument("--json", action="store_true", dest="as_json")
    add_document_selector(views_parser)
    add_lease_token(views_parser)

    sheet_parser = drawing_commands.add_parser("sheet", help="inspect or navigate sheets and rename a verified blank template copy")
    sheet_actions = sheet_parser.add_subparsers(dest="sheet_command", required=True)
    for action in ("list", "current", "activate"):
        command = sheet_actions.add_parser(action)
        add_document_selector(command, require_stamp=True, require_id=True)
        command.add_argument("--json", action="store_true", dest="as_json")
        if action == "activate":
            command.add_argument("sheet", help="exact native sheet name")
            command.add_argument("--if-current-sheet", required=True, dest="expected_current_sheet")
            add_lease_token(command, required=True)

    for action in ("edit-inspect", "rename", "reorder"):
        command = sheet_actions.add_parser(action, help={
            "edit-inspect": "inspect sheet metadata",
            "rename": "rename the active sheet on a verified blank template copy only",
            "reorder": "reorder blank sheets on a verified work copy with --source-sha256",
        }[action])
        add_document_selector(command, require_stamp=True, require_id=True)
        command.add_argument("--json", action="store_true", dest="as_json")
        if action == "edit-inspect":
            command.add_argument("--allow-modified-read-only", action="store_true", default=None,
                                 help="also report tabs on an already modified read-only drawing")
        else:
            add_lease_token(command, required=True)
            command.add_argument("--expected-sheets", required=True, type=drawing_sheet_edits.parse_inventory,
                                 help='exact ordered JSON inventory [{"id":11,"name":"Sheet1"}, ...]')
            command.add_argument("--if-current-sheet-id", required=True, type=int, dest="expected_current_sheet_id")
            if action == "rename":
                command.add_argument("--sheet-id", required=True, type=int)
                command.add_argument("--expected-name", required=True)
                command.add_argument("--new-name", required=True)
            else:
                command.add_argument("--order", required=True, type=int, nargs="+", help="complete ordered sheet ID permutation")
                command.add_argument("--source-sha256", help="required for changes to <base>.reorder.copy.SLDDRW")
                command.add_argument("--rebuild-sheets", action="store_true", default=None,
                                     help="after changing order, activate and force rebuild each blank sheet")

    bom_parser = drawing_commands.add_parser("bom", help="inspect, insert or edit a parts-only BOM")
    bom_commands = bom_parser.add_subparsers(dest="bom_command", required=True)
    bom_list = bom_commands.add_parser("list", help="read BOM rows and column bindings")
    bom_insert = bom_commands.add_parser("insert", help="insert one BOM on an assembly view")
    bom_edit = bom_commands.add_parser("edit", help="change one unbound literal BOM data cell")
    for bom_action in (bom_list, bom_insert, bom_edit):
        bom_action.add_argument("--document", dest="document_id", required=True)
        bom_action.add_argument("--if-update-stamp", type=int, required=True, dest="expected_update_stamp")
        bom_action.add_argument("--json", action="store_true", dest="as_json")
    add_lease_token(bom_list)
    add_lease_token(bom_insert, required=True)
    add_lease_token(bom_edit, required=True)
    for field in ("table-name", "expected-text", "replacement"):
        bom_edit.add_argument("--" + field, required=True)
    for field in ("row", "column"):
        bom_edit.add_argument("--" + field, type=int, required=True)
    bom_insert.add_argument("source_document_id")
    bom_insert.add_argument("--view-name", required=True)
    bom_insert.add_argument("--configuration", required=True)
    bom_insert.add_argument("--template", required=True)
    bom_insert.add_argument("--x-mm", type=float, required=True)
    bom_insert.add_argument("--y-mm", type=float, required=True)

    for family, actions in (("hole-table", ("inspect", "insert")),
                            ("revision-table", ("inspect", "insert", "edit", "print-pdf"))):
        table = drawing_commands.add_parser(family, help=f"work with native {family} instances")
        table_actions = table.add_subparsers(dest="table_action", required=True)
        for action in actions:
            entry = table_actions.add_parser(action)
            entry.add_argument("--document", dest="document_id", required=True)
            entry.add_argument("--if-update-stamp", type=int, required=True, dest="expected_update_stamp")
            entry.add_argument("--sheet", required=True)
            entry.add_argument("--json", action="store_true", dest="as_json")
            add_lease_token(entry, required=action in ("insert", "edit"))
            if family == "hole-table":
                entry.add_argument("source_document_id", help="explicit referenced part d-... document ID")
                entry.add_argument("--parent-view", required=True)
                entry.add_argument("--configuration", required=True)
            elif action == "insert":
                entry.add_argument("--template", required=True, help="absolute native revision-table template path")
            elif action == "edit":
                entry.add_argument("--expected-text", required=True)
                entry.add_argument("--replacement", required=True)
            elif action == "print-pdf":
                entry.add_argument("--output", required=True, help="new absolute PDF path on the host")

    for command in ("detail", "detail-create", "detail-label-set", "section", "section-create"):
        detail_parser = drawing_commands.add_parser(command)
        for option in ("sheet", "parent-view", "source-path", "configuration", "label"):
            detail_parser.add_argument("--" + option, required=True)
        detail_parser.add_argument("--json", action="store_true", dest="as_json")
        add_document_selector(detail_parser, require_stamp=True)
        if command == "detail-label-set":
            add_lease_token(detail_parser, required=True)
            detail_parser.add_argument("--replacement", required=True)
        if command.endswith("-create"):
            add_lease_token(detail_parser, required=True)
            if command == "section-create":
                detail_parser.add_argument("--parent-sketch-line-y-mm", nargs=2, type=float, required=True,
                                           metavar=("START_Y", "END_Y"))
            else:
                detail_parser.add_argument("--parent-sketch-circle-mm", nargs=3, type=float, required=True,
                                           metavar=("X", "Y", "RADIUS"))
            detail_parser.add_argument("--position-mm", nargs=2, type=float, required=True, metavar=("X", "Y"))

    lease_parser = document_commands.add_parser(
        "lease", help="manage a short-lived exclusive document lease"
    )
    lease_commands = lease_parser.add_subparsers(
        dest="lease_command", required=True
    )
    lease_acquire_parser = lease_commands.add_parser(
        "acquire", help="acquire or renew this session's document lease"
    )
    add_document_target(lease_acquire_parser)
    lease_acquire_parser.add_argument("--ttl-seconds", type=_lease_seconds, default=60)
    lease_acquire_parser.add_argument("--json", action="store_true", dest="as_json")
    lease_status_parser = lease_commands.add_parser(
        "status", help="inspect the selected document lease"
    )
    add_document_target(lease_status_parser)
    lease_status_parser.add_argument("--json", action="store_true", dest="as_json")
    lease_renew_parser = lease_commands.add_parser(
        "renew", help="renew a lease owned by this session"
    )
    lease_renew_parser.add_argument("lease_id")
    lease_renew_parser.add_argument("--ttl-seconds", type=_lease_seconds, default=60)
    lease_renew_parser.add_argument("--json", action="store_true", dest="as_json")
    lease_release_parser = lease_commands.add_parser(
        "release", help="release a lease owned by this session"
    )
    lease_release_parser.add_argument("lease_id")
    lease_release_parser.add_argument("--json", action="store_true", dest="as_json")

    inspect_parser = document_commands.add_parser(
        "inspect", help="inspect the selected or current SOLIDWORKS document"
    )
    add_document_selector(inspect_parser)
    inspect_parser.add_argument(
        "--detail", choices=("summary", "structure"), default="summary"
    )
    inspect_parser.add_argument("--max-features", type=int, default=500)
    inspect_parser.add_argument("--json", action="store_true", dest="as_json")
    properties_parser = document_commands.add_parser(
        "properties", help="read document or configuration custom properties"
    )
    add_document_selector(properties_parser)
    properties_parser.add_argument("--name", help="look up one property by name")
    properties_parser.add_argument("--configuration", help="exact configuration name")
    properties_parser.add_argument("--json", action="store_true", dest="as_json")
    property_summary = document_commands.add_parser("property-summary", help="read custom properties across configurations")
    add_document_selector(property_summary)
    property_summary.add_argument("--name", help="look up one property across configurations")
    property_summary.add_argument("--json", action="store_true", dest="as_json")
    for action in ("add", "set", "delete"):
        editor = document_commands.add_parser(f"property-{action}", help=f"{action} a custom property")
        add_document_selector(editor)
        add_lease_token(editor)
        editor.add_argument("name")
        editor.add_argument("--configuration", help="exact configuration name")
        if action != "delete":
            editor.add_argument("value", help="native raw value or expression")
        if action == "add":
            editor.add_argument("--type", choices=tuple(WRITABLE_PROPERTY_TYPES), default="text")
        else:
            editor.add_argument("--if-value", dest="expected_value", help="require this raw value")
        if action == "set":
            editor.add_argument("--if-type", dest="expected_type", choices=("text",),
                                help="require resolved unlinked native text before writing; needs --if-value")
        editor.add_argument("--json", action="store_true", dest="as_json")
    tolerance_reader = document_commands.add_parser("tolerances", help="read document default linear tolerance type/precision")
    add_document_selector(tolerance_reader)
    tolerance_reader.add_argument("--json", action="store_true", dest="as_json")
    tolerance_editor = document_commands.add_parser("tolerance-set", help="edit one calibrated document tolerance default")
    add_document_selector(tolerance_editor)
    add_lease_token(tolerance_editor)
    tolerance_editor.add_argument("field", choices=tuple(TOLERANCE_FIELDS))
    tolerance_editor.add_argument("value", help="none/basic for linear.type; 0/3/8 for linear.precision")
    tolerance_editor.add_argument("--if-options", required=True, help="complete options JSON from document tolerances")
    tolerance_editor.add_argument("--json", action="store_true", dest="as_json")
    font_scopes = document_commands.add_parser("font-scopes", help="read complete document default fonts for four scopes")
    add_document_selector(font_scopes)
    font_scopes.add_argument("--include-linear", action="store_true",
                             help="include the separate Linear default on native Windows 33.5.0 drawings")
    font_scopes.add_argument("--include-general-table", action="store_true",
                             help="include the separate General table default on standard native Windows 33.5.0 drawings")
    font_scopes.add_argument("--json", action="store_true", dest="as_json")
    font_editor = document_commands.add_parser("font-scope-set", help="edit audited native Windows 33.5.0 Notes, General table and Linear defaults")
    add_document_selector(font_editor)
    add_lease_token(font_editor)
    font_editor.add_argument("scope", choices=FONT_WRITE_SCOPES)
    font_editor.add_argument("field", choices=FONT_WRITABLE_FIELDS)
    font_editor.add_argument("value", help="JSON scalar, e.g. true, 12, or a quoted font name")
    font_editor.add_argument("--if-fonts", required=True, dest="expected_fonts", help="complete four-scope JSON snapshot")
    font_editor.add_argument("--if-general-table", dest="expected_general_table",
                             help="complete General table JSON snapshot (required for general_table)")
    font_editor.add_argument("--if-linear", dest="expected_linear",
                             help="complete Linear JSON snapshot (required for linear)")
    font_editor.add_argument("--json", action="store_true", dest="as_json")
    line_reader = document_commands.add_parser("line-font", help="read four drawing Line Font defaults")
    add_document_selector(line_reader)
    line_reader.add_argument("--json", action="store_true", dest="as_json")
    line_writer = document_commands.add_parser("line-font-set", help="guarded Line Font write (native acceptance pending)")
    add_document_selector(line_writer)
    add_lease_token(line_writer)
    line_writer.add_argument("field", choices=tuple(LINE_FONT_FIELDS))
    line_writer.add_argument("value", type=int)
    line_writer.add_argument("--if-options", required=True, help="complete native integer snapshot as JSON")
    line_writer.add_argument("--json", action="store_true", dest="as_json")
    image_reader = document_commands.add_parser("image-quality", help="read bounded part image quality; independent of GLB export options")
    add_document_selector(image_reader)
    image_reader.add_argument("--json", action="store_true", dest="as_json")
    image_editor = document_commands.add_parser("image-quality-set", help="edit one part image quality field with a complete CAS snapshot")
    add_document_target(image_editor)
    image_editor.add_argument("--if-update-stamp", type=int, dest="expected_update_stamp", required=True)
    image_editor.add_argument("--lease", dest="lease_id", required=True)
    image_editor.add_argument("field", choices=tuple(IMAGE_QUALITY_FIELDS))
    image_editor.add_argument("value")
    image_editor.add_argument("--if-quality", required=True, dest="expected_quality", help="complete JSON quality snapshot from image-quality")
    image_editor.add_argument("--json", action="store_true", dest="as_json")
    table_reader = document_commands.add_parser("table-options", help="read bounded document table defaults")
    add_document_selector(table_reader)
    table_reader.add_argument("--json", action="store_true", dest="as_json")
    table_editor = document_commands.add_parser("table-option-set", help="edit one table default (native acceptance required)")
    add_document_selector(table_editor)
    add_lease_token(table_editor)
    table_editor.add_argument("field", choices=tuple(TABLE_FIELDS))
    table_editor.add_argument("value", help="true/false or thin/normal/thick")
    table_editor.add_argument("--if-options-json", required=True, help="complete options object from table-options")
    table_editor.add_argument("--json", action="store_true", dest="as_json")
    hole_reader = document_commands.add_parser("hole-table-options", help="read drawing hole-table defaults and their CAS snapshot")
    add_document_selector(hole_reader)
    hole_reader.add_argument("--json", action="store_true", dest="as_json")
    hole_editor = document_commands.add_parser("hole-table-option-set", help="edit one calibrated drawing hole-table border default")
    hole_editor.add_argument("--document", required=True, dest="document_id", help="exact d-... drawing ID")
    hole_editor.add_argument("--if-update-stamp", type=int, required=True, dest="expected_update_stamp")
    add_lease_token(hole_editor, required=True)
    hole_editor.add_argument("field", choices=tuple(HOLE_TABLE_FIELDS))
    hole_editor.add_argument("value", choices=("thin", "normal", "thick"))
    hole_editor.add_argument("--if-options-json", required=True, help="complete options object from hole-table-options")
    hole_editor.add_argument("--json", action="store_true", dest="as_json")
    annotations_parser = document_commands.add_parser("annotation-options", help="read seven document annotation scalar options")
    add_document_selector(annotations_parser)
    annotations_parser.add_argument("--json", action="store_true", dest="as_json")
    annotations_editor = document_commands.add_parser("annotation-option-set", help="edit one calibrated document annotation scalar")
    add_document_selector(annotations_editor)
    add_lease_token(annotations_editor)
    annotations_editor.add_argument("field", choices=tuple(ANNOTATION_FIELDS))
    annotations_editor.add_argument("value", help="enum name, true/false, or millimeters according to field")
    annotations_editor.add_argument("--if-value", dest="expected_value", required=True, help="require this previous scalar value")
    annotations_editor.add_argument("--json", action="store_true", dest="as_json")
    detailing_reader = document_commands.add_parser("detailing-options", help="read two drawing view-creation defaults")
    add_document_selector(detailing_reader)
    detailing_reader.add_argument("--json", action="store_true", dest="as_json")
    detailing_editor = document_commands.add_parser("detailing-option-set", help="set one protected drawing default")
    add_document_selector(detailing_editor)
    add_lease_token(detailing_editor)
    detailing_editor.add_argument("field", choices=tuple(DETAILING_FIELDS))
    detailing_editor.add_argument("value", choices=("true", "false"))
    detailing_editor.add_argument("--if-options", required=True, help="complete observed options JSON object")
    detailing_editor.add_argument("--json", action="store_true", dest="as_json")
    diameter_reader = document_commands.add_parser("diameter-precision", help="read the part Diameter primary precision default")
    add_document_selector(diameter_reader)
    diameter_reader.add_argument("--json", action="store_true", dest="as_json")
    diameter_profile = document_commands.add_parser("diameter-precision-profile", help="read the complete Diameter CAS profile")
    add_document_selector(diameter_profile)
    diameter_profile.add_argument("--json", action="store_true", dest="as_json")
    diameter_editor = document_commands.add_parser("diameter-precision-set", help="apply a calibrated Diameter precision edit")
    add_document_selector(diameter_editor, require_stamp=True)
    add_lease_token(diameter_editor, required=True)
    diameter_editor.add_argument("value", type=int)
    diameter_editor.add_argument("--if-profile", required=True, dest="expected_profile", type=_document_preference_json,
                                 help="complete profile JSON from diameter-precision-profile")
    diameter_editor.add_argument("--json", action="store_true", dest="as_json")
    format_reader = document_commands.add_parser("dimension-format", help="read bounded native dimension display settings")
    add_document_selector(format_reader)
    format_reader.add_argument("--json", action="store_true", dest="as_json")
    format_editor = document_commands.add_parser("dimension-format-set", help="guarded dimension display edit (native writes await acceptance)")
    add_document_selector(format_editor)
    add_lease_token(format_editor)
    format_editor.add_argument("field", choices=tuple(DIMENSION_FORMAT_FIELDS))
    format_editor.add_argument("value", help="true/false, or right/top/left/bottom")
    format_editor.add_argument("--if-format", required=True, dest="expected_format", help="complete native format JSON from dimension-format")
    format_editor.add_argument("--json", action="store_true", dest="as_json")
    for name, help_text in (
        ("annotation-font", "read the complete document annotation font"),
        ("display-options", "read bounded document display options"),
        ("drafting-standard", "read the document drafting standard and observed defaults"),
        ("drafting-standard-identity", "read the raw native drafting standard identity"),
    ):
        reader = document_commands.add_parser(name, help=help_text)
        add_document_selector(reader)
        reader.add_argument("--json", action="store_true", dest="as_json")

    font_editor = document_commands.add_parser("annotation-font-set", help="edit one document annotation font field")
    add_document_selector(font_editor, require_stamp=True)
    add_lease_token(font_editor, required=True)
    font_editor.add_argument("field", choices=ANNOTATION_FONT_WRITABLE_FIELDS)
    font_editor.add_argument("value", help="font name, millimeters, integer points, or true/false according to field")
    font_editor.add_argument("--if-font", dest="expected_font", required=True, type=_document_preference_json,
                             help="complete 17-field previous font JSON object")
    font_editor.add_argument("--json", action="store_true", dest="as_json")

    display_editor = document_commands.add_parser("display-option-set", help="edit one bounded document display option")
    add_document_selector(display_editor, require_stamp=True)
    add_lease_token(display_editor, required=True)
    display_editor.add_argument("field", choices=tuple(DISPLAY_FIELDS))
    display_editor.add_argument("value", help="true/false, millimeters, enum name, or integer according to field")
    display_editor.add_argument("--if-value", dest="expected_value", required=True, help="previous typed scalar value")
    display_editor.add_argument("--json", action="store_true", dest="as_json")

    standard_editor = document_commands.add_parser("drafting-standard-set", help="set the document drafting standard")
    add_document_selector(standard_editor, require_stamp=True)
    add_lease_token(standard_editor, required=True)
    standard_editor.add_argument("value", choices=NAMED_DRAFTING_STANDARDS)
    standard_editor.add_argument("--if-snapshot", dest="expected_snapshot", required=True, type=_document_preference_json,
                                 help="complete previous fixed-profile drafting snapshot JSON object")
    standard_editor.add_argument("--json", action="store_true", dest="as_json")
    unit_profile_parser = document_commands.add_parser("unit-profile", help="read nine document unit preferences and finite linkage observations")
    add_document_selector(unit_profile_parser)
    unit_profile_parser.add_argument("--json", action="store_true", dest="as_json")
    unit_profile_editor = document_commands.add_parser("unit-profile-set", help="set one unit preference only in an independently calibrated write domain")
    add_document_selector(unit_profile_editor)
    add_lease_token(unit_profile_editor)
    unit_profile_editor.add_argument("field", choices=tuple(UNIT_PROFILE_FIELDS))
    unit_profile_editor.add_argument("value", help="named unit or integer precision")
    unit_profile_editor.add_argument("--if-snapshot", dest="expected_snapshot", required=True, help="complete unit_profile JSON from a fresh read")
    unit_profile_editor.add_argument("--json", action="store_true", dest="as_json")
    line_defaults_reader = document_commands.add_parser("detailing-line-options", help="read candidate line defaults and legacy center-mark guards")
    add_document_selector(line_defaults_reader)
    line_defaults_reader.add_argument("--json", action="store_true", dest="as_json")
    line_defaults_editor = document_commands.add_parser("detailing-line-option-set", help="candidate line default writer; disabled until native calibration")
    add_document_selector(line_defaults_editor)
    add_lease_token(line_defaults_editor)
    line_defaults_editor.add_argument("field", choices=tuple(DETAILING_LINE_FIELDS))
    line_defaults_editor.add_argument("value", choices=("true", "false"))
    line_defaults_editor.add_argument("--if-options", required=True, help="complete four-boolean observed options JSON")
    line_defaults_editor.add_argument("--json", action="store_true", dest="as_json")
    part_slot_reader = document_commands.add_parser("detailing-part-slot-options", help="read the eight part-slot drawing defaults")
    add_document_selector(part_slot_reader)
    part_slot_reader.add_argument("--json", action="store_true", dest="as_json")
    part_slot_writer = document_commands.add_parser("detailing-part-slot-option-set", help="edit the calibrated part-slot drawing default")
    part_slot_writer.add_argument("--document", dest="document_id", required=True, help="exact d- document ID")
    part_slot_writer.add_argument("--if-update-stamp", dest="expected_update_stamp", required=True, type=int)
    add_lease_token(part_slot_writer, required=True)
    part_slot_writer.add_argument("field", choices=(PART_SLOT_FIELD,))
    part_slot_writer.add_argument("value", choices=("true", "false"))
    part_slot_writer.add_argument("--if-options", required=True, type=_document_preference_json,
                                  help="complete eight-boolean observed options JSON")
    part_slot_writer.add_argument("--json", action="store_true", dest="as_json")
    assembly_detailing_writer = document_commands.add_parser(
        "detailing-assembly-option-set", help="edit a calibrated assembly center-mark drawing default")
    assembly_detailing_writer.add_argument("--document", dest="document_id", required=True, help="exact d- document ID")
    assembly_detailing_writer.add_argument("--if-update-stamp", dest="expected_update_stamp", required=True, type=int)
    add_lease_token(assembly_detailing_writer, required=True)
    assembly_detailing_writer.add_argument("field", choices=ASSEMBLY_CENTER_MARK_FIELDS)
    assembly_detailing_writer.add_argument("value", choices=("true", "false"))
    assembly_detailing_writer.add_argument("--if-options", required=True, type=_document_preference_json,
                                           help="complete eight-boolean observed options JSON")
    assembly_detailing_writer.add_argument("--json", action="store_true", dest="as_json")
    units_parser = document_commands.add_parser("units", help="read document length display units")
    add_document_selector(units_parser)
    units_parser.add_argument("--json", action="store_true", dest="as_json")
    units_editor = document_commands.add_parser("units-set", help="set document length display units and decimal places")
    add_document_selector(units_editor)
    add_lease_token(units_editor)
    units_editor.add_argument("--length-unit", choices=tuple(LENGTH_UNITS))
    units_editor.add_argument("--decimal-places", type=int)
    units_editor.add_argument("--if-length-unit", dest="expected_length_unit", choices=tuple(LENGTH_UNITS))
    units_editor.add_argument("--if-decimal-places", dest="expected_decimal_places", type=int)
    units_editor.add_argument("--json", action="store_true", dest="as_json")
    summary_parser = document_commands.add_parser("summary", help="read native file summary information")
    add_document_selector(summary_parser)
    summary_parser.add_argument("--json", action="store_true", dest="as_json")
    summary_editor = document_commands.add_parser("summary-set", help="edit one file summary field")
    add_document_selector(summary_editor)
    add_lease_token(summary_editor)
    summary_editor.add_argument("field", choices=tuple(EDITABLE_SUMMARY_FIELDS))
    summary_editor.add_argument("value")
    summary_editor.add_argument("--if-value", dest="expected_value", help="require this previous value")
    summary_editor.add_argument("--json", action="store_true", dest="as_json")
    flatness_parser = document_commands.add_parser(
        "dimxpert-flatness", help="read a single verified millimeter DimXpert flatness tolerance"
    )
    add_document_selector(flatness_parser)
    flatness_parser.add_argument("--json", action="store_true", dest="as_json")
    dimxpert_parser = document_commands.add_parser(
        "dimxpert-features", help="read existing DimXpert feature types in the selected part"
    )
    add_document_selector(dimxpert_parser)
    dimxpert_parser.add_argument("--json", action="store_true", dest="as_json")
    measure_parser = document_commands.add_parser(
        "measure", help="measure all solid bodies in the selected part"
    )
    add_document_selector(measure_parser)
    measure_parser.add_argument("--max-bodies", type=int, default=1000)
    measure_parser.add_argument("--json", action="store_true", dest="as_json")
    close_parser = document_commands.add_parser(
        "close", help="close the selected or current SOLIDWORKS document"
    )
    add_document_selector(close_parser)
    add_lease_token(close_parser)
    close_parser.add_argument(
        "--discard",
        action="store_true",
        help="discard modifications instead of refusing to close",
    )
    close_parser.add_argument("--json", action="store_true", dest="as_json")
    save_parser = document_commands.add_parser(
        "save", help="save the selected or current SOLIDWORKS document in place"
    )
    add_document_selector(save_parser)
    add_lease_token(save_parser)
    save_parser.add_argument("--json", action="store_true", dest="as_json")
    save_as_parser = document_commands.add_parser(
        "save-as", help="save the selected native document to a new filename"
    )
    save_as_parser.add_argument("output")
    add_document_selector(save_as_parser)
    add_lease_token(save_as_parser)
    save_as_parser.add_argument("--json", action="store_true", dest="as_json")
    diagnose_parser = document_commands.add_parser(
        "diagnose", help="report rebuild state and feature issues without checking assembly interference",
        description="Report rebuild state separately from feature health. A healthy scan found no "
                    "errors or warnings among the features scanned. Assembly interference is not checked.",
    )
    add_document_selector(diagnose_parser)
    diagnose_parser.add_argument("--max-features", type=int, default=500,
                                 help="stop after this many features (default %(default)s) and report "
                                      "an incomplete scan if more remain")
    diagnose_mode = diagnose_parser.add_mutually_exclusive_group()
    diagnose_mode.add_argument("--parametric", action="store_true",
                               help="include part equations, rollback state and 3D equation curves")
    diagnose_mode.add_argument("--assembly-references", action="store_true",
                               help="inspect up to 1024 instance references in the active assembly configuration")
    diagnose_parser.add_argument("--reference-pair", nargs=2, metavar=("FIRST", "SECOND"),
                                 help="also report reference coverage for two exact instance names "
                                      "(implies --assembly-references)")
    diagnose_parser.add_argument("--check-reference-files", action="store_true",
                                 help="check the first KiB of local same-directory part and assembly files "
                                      "for placeholder hints (implies --assembly-references)")
    diagnose_parser.add_argument("--json", action="store_true", dest="as_json")
    for action, help_text in (
        ("equations", "list equations of the active part or assembly configuration with a lease"),
        ("set-equation", "replace one global variable equation, rebuild and verify its value without saving"),
    ):
        command = document_commands.add_parser(action, help=help_text, description=help_text)
        add_document_selector(command, require_stamp=True, require_id=True)
        add_lease_token(command, required=True)
        if action == "set-equation":
            command.add_argument("--configuration", required=True)
            command.add_argument("--name", required=True, help="global variable name without quotes")
            command.add_argument("--expected", required=True, help="exact original equation including quoted name")
            command.add_argument("--expression", required=True, help="complete replacement including quoted name")
            command.add_argument("--expected-value", required=True, type=float, help="target value after rebuild")
        command.add_argument("--json", action="store_true", dest="as_json")
    for action in ("preview-experiment", "apply-experiment", "preview-variables", "apply-variables", "set-variables", "set-curve", "check-rollback", "verify-loft-scope", "edit-loft"):
        help_text = ("check loft cut scope with a lease, changes stamp without rebuilding or saving"
                     if action == "verify-loft-scope" else "leased part operation with forced rebuild, no save")
        if action == "edit-loft":
            help_text = "check or replace ordered profiles or guides. Supply all_configurations=[active, peer] in the plan for same-count profile replacement or ordered guide insertion or removal on both configurations. Scope repair requires repair-explicit. repair-auto is disabled. Lease required. No save."
        elif action == "preview-experiment":
            help_text = ("snapshot the live writable part to a disposable file, trial a driving length, feature suppression "
                         "or variables and compare active solids. Keep the optional preview_id private.")
        elif action == "apply-experiment":
            help_text = "consume preview_id on the same live part and lease with the exact plan. No save."
        elif action == "preview-variables":
            help_text = "rebuild a disposable copy of the only read-only part in a hidden instance. "
            help_text += "Set prepare_apply to true for a private, single-use preview ID. Keep output private."
        elif action == "apply-variables":
            help_text = "apply the exact plan with preview_id to the reopened writable part, no save"
        edit_parser = document_commands.add_parser(action, help=help_text, description=help_text)
        add_document_selector(edit_parser, require_stamp=True, require_id=True)
        add_lease_token(edit_parser, required=True)
        edit_parser.add_argument("--plan", required=True, type=_strict_json, help="operation parameters as a JSON object")
        edit_parser.add_argument("--json", action="store_true", dest="as_json")
    rebuild_parser = document_commands.add_parser(
        "rebuild", help="rebuild the active SOLIDWORKS document"
    )
    add_document_selector(rebuild_parser)
    add_lease_token(rebuild_parser)
    rebuild_parser.add_argument("--force", action="store_true")
    rebuild_parser.add_argument(
        "--top-only",
        action="store_true",
        help="with --force, rebuild only top-level assembly features",
    )
    rebuild_parser.add_argument("--max-features", type=int, default=500)
    rebuild_parser.add_argument("--json", action="store_true", dest="as_json")
    render_parser = document_commands.add_parser(
        "render", help="render the selected or current document to a BMP image"
    )
    add_document_selector(render_parser)
    add_lease_token(render_parser)
    render_parser.add_argument("output")
    render_parser.add_argument("--width", type=int, default=1024)
    render_parser.add_argument("--height", type=int, default=768)
    render_parser.add_argument(
        "--view",
        choices=RENDER_VIEWS,
        default="current",
        help="use the current orientation or a locale-independent standard view",
    )
    render_parser.add_argument(
        "--no-fit", action="store_false", dest="fit", help="preserve the current zoom"
    )
    render_parser.add_argument("--overwrite", action="store_true")
    render_parser.add_argument("--json", action="store_true", dest="as_json")
    export_parser = document_commands.add_parser(
        "export", help="export the selected or current document"
    )
    add_document_selector(export_parser)
    add_lease_token(export_parser)
    export_parser.add_argument("output")
    export_parser.add_argument("--step-protocol", choices=("ap203", "ap214"),
                               help="STEP protocol; requires a calibrated owned hidden host and writable part")
    export_parser.add_argument("--step-geometry", choices=("solid-surface", "wireframe", "wireframe-sketches"),
                               help="STEP geometry; specify together with --step-protocol, lease and update stamp")
    export_parser.add_argument("--step-split-periodic-faces", action=argparse.BooleanOptionalAction, default=None,
                               help="periodic-face splitting for AP203/AP214 solid-surface on an owned English native Windows SOLIDWORKS 2025 SP5 host")
    export_parser.add_argument("--step-normalize-ids", choices=("lossy-default-ids",),
                               help="replace two known malformed STEP IDs with defaults, retaining the native original and edit manifest")
    export_parser.add_argument("--glb-mode", choices=("gltf-repack",),
                               help="pack native glTF and BIN into GLB for a saved part")
    export_parser.add_argument("--overwrite", action="store_true")
    export_parser.add_argument("--allow-part-rebuild-1", action="store_true",
                               help="accept only NeedsRebuild2=1 for unmodified saved parts with --strict plain STEP")
    export_parser.add_argument(
        "--strict",
        action="store_true",
        help="require a saved, rebuilt source and preserve its identity and rebuild state",
    )
    export_parser.add_argument("--stl-encoding", choices=("binary", "ascii"))
    export_parser.add_argument("--stl-unit", choices=("mm", "cm", "m", "inch", "foot"))
    export_parser.add_argument("--stl-deviation-mm", type=float)
    export_parser.add_argument("--stl-angle-degrees", type=float)
    export_parser.add_argument("--json", action="store_true", dest="as_json")

    sketch_parser = subcommands.add_parser(
        "sketch", help="create or inspect explicit part sketches"
    )
    sketch_commands = sketch_parser.add_subparsers(dest="sketch_command", required=True)
    from .reference_planes import configure_parser as configure_planes
    configure_planes(subcommands, sketch_commands, add_document_selector, add_lease_token)
    sketch_list_parser = sketch_commands.add_parser(
        "list", help="discover live part sketches without activating or editing"
    )
    sketch_list_parser.add_argument("--max-sketches", type=int, default=1000)
    add_document_selector(sketch_list_parser)
    sketch_list_parser.add_argument("--json", action="store_true", dest="as_json")
    perpendicular = sketch_commands.add_parser(
        "perpendicular-lines", help="G19 candidate: create two fixed lines with one binary perpendicular relation")
    add_document_selector(perpendicular, require_stamp=True, require_id=True)
    add_lease_token(perpendicular, required=True)
    perpendicular.add_argument("--plane", choices=("front",), required=True)
    perpendicular.add_argument("--json", action="store_true", dest="as_json")
    perpendicular_read = sketch_commands.add_parser(
        "perpendicular-lines-inspect", help="read-only G19 binary relation and solved geometry inspection")
    perpendicular_read.add_argument("sketch_id")
    add_document_selector(perpendicular_read, require_id=True)
    perpendicular_read.add_argument("--json", action="store_true", dest="as_json")
    constrained = sketch_commands.add_parser(
        "line-constraints", help="create the fixed front two-line sketch with horizontal and vertical relations")
    add_document_selector(constrained, require_stamp=True, require_id=True)
    add_lease_token(constrained, required=True)
    constrained.add_argument("--plane", choices=("front",), required=True)
    constrained.add_argument("--json", action="store_true", dest="as_json")
    directions = sketch_commands.add_parser(
        "line-constraints-inspect", help="check the fixed two-line profile and read its solved endpoints")
    directions.add_argument("sketch_id")
    add_document_selector(directions, require_id=True)
    directions.add_argument("--json", action="store_true", dest="as_json")
    length = sketch_commands.add_parser(
        "line-length", help="drive the generated two-line sketch to 11 mm once with dimension prompts off")
    length.add_argument("sketch_id")
    add_document_selector(length, require_stamp=True, require_id=True)
    add_lease_token(length, required=True)
    length.add_argument("--json", action="store_true", dest="as_json")
    inspect_length = sketch_commands.add_parser(
        "line-length-inspect", help="check the 11 mm driving dimension and solved two-line geometry")
    inspect_length.add_argument("sketch_id")
    add_document_selector(inspect_length, require_id=True)
    inspect_length.add_argument("--json", action="store_true", dest="as_json")
    sketch_inspect_parser = sketch_commands.add_parser(
        "inspect", help="read a registered sketch without editing it"
    )
    sketch_inspect_parser.add_argument("sketch_id")
    sketch_inspect_parser.add_argument("--max-segments", type=int, default=1000)
    sketch_inspect_parser.add_argument("--references", action="store_true",
                                       help="include read-only IDs for closed line/arc profiles")
    sketch_inspect_parser.add_argument("--circle-relations", action="store_true",
                                       help="include references, equal-radius pairs and diameter dimensions")
    sketch_inspect_parser.add_argument("--segment-references", action="store_true",
                                       help="include segment and point IDs for open and construction geometry")
    sketch_inspect_parser.add_argument("--material-profiles", action="store_true",
                                       help="include references and group closed line/arc outlines with their round holes")
    sketch_inspect_parser.add_argument("--element-id", help="resolve a sketch element at the original update stamp")
    add_document_selector(sketch_inspect_parser)
    sketch_inspect_parser.add_argument("--json", action="store_true", dest="as_json")
    rectangle_parser = sketch_commands.add_parser(
        "rectangle", help="create and close a new rectangle sketch"
    )
    add_document_selector(rectangle_parser)
    add_lease_token(rectangle_parser)
    rectangle_parser.add_argument(
        "--plane", choices=tuple(STANDARD_PLANES), required=True
    )
    rectangle_parser.add_argument("--width-mm", type=float, required=True)
    rectangle_parser.add_argument("--height-mm", type=float, required=True)
    rectangle_parser.add_argument("--center-x-mm", type=float, default=0.0)
    rectangle_parser.add_argument("--center-y-mm", type=float, default=0.0)
    rectangle_parser.add_argument("--json", action="store_true", dest="as_json")

    contour_parser = sketch_commands.add_parser(
        "contour", help="create a front capsule or an ordered mixed line/arc loop"
    )
    add_document_selector(contour_parser, require_stamp=True, require_id=True)
    add_lease_token(contour_parser, required=True)
    contour_parser.add_argument("--plane", choices=tuple(STANDARD_PLANES), required=True)
    contour_parser.add_argument("--profile", choices=("mixed",), help="standard plane loop of lines and arcs (arc3 uses through_mm)")
    contour_parser.add_argument("--holes", type=_strict_json, default=argparse.SUPPRESS,
                                help="mixed only: JSON array of 1-16 interior circles with center_mm and radius_mm")
    contour_parser.add_argument("--start-mm", type=_strict_json, required=True,
                                help='sketch-local start point in mm as JSON {"x":-10,"y":-5}')
    contour_parser.add_argument("--segments", type=_strict_json, required=True,
                                help="JSON segments ending at start-mm. Default: line, ccw semicircle, line, ccw semicircle")
    contour_parser.add_argument("--json", action="store_true", dest="as_json")
    loops_parser = sketch_commands.add_parser(
        "loops", help="create disjoint, closed line or mixed line/arc loops in one sketch"
    )
    add_document_selector(loops_parser, require_stamp=True, require_id=True)
    add_lease_token(loops_parser, required=True)
    loops_parser.add_argument("--plane", choices=(*STANDARD_PLANES, "face", "reference"), required=True)
    loops_parser.add_argument("--support-id", help="planar face entity ID or reference plane feature ID")
    loops_parser.add_argument("--loops", type=_strict_json, required=True,
                              help="JSON array of 1-16 outer loops with start_mm, segments and optional holes")
    loops_parser.add_argument("--json", action="store_true", dest="as_json")

    polygon_parser = sketch_commands.add_parser(
        "polygon", help="create a simple closed polygon from ordered sketch-local vertices"
    )
    add_document_selector(polygon_parser)
    add_lease_token(polygon_parser)
    polygon_parser.add_argument("--plane", choices=tuple(STANDARD_PLANES), required=True)
    polygon_parser.add_argument("--vertices-mm", type=_polygon_vertices, required=True,
                                help="JSON array of 3–64 [x, y] pairs; closure is implicit")
    polygon_parser.add_argument("--json", action="store_true", dest="as_json")

    face_circle = sketch_commands.add_parser("circle-on-face", help="create a concentric circle on a disk or annulus")
    add_document_selector(face_circle, require_id=True, require_stamp=True)
    add_lease_token(face_circle, required=True)
    face_circle.add_argument("entity_id", help="registered face ID")
    face_circle.add_argument("--center-mm", nargs=3, type=float, required=True, help="part-model XYZ in mm")
    face_circle.add_argument("--radius-mm", type=float, required=True)
    face_circle.add_argument("--json", action="store_true", dest="as_json")

    circle_parser = sketch_commands.add_parser(
        "circle", help="create and close a new full-circle sketch"
    )
    add_document_selector(circle_parser)
    add_lease_token(circle_parser)
    circle_parser.add_argument("--plane", choices=tuple(STANDARD_PLANES), required=True)
    circle_parser.add_argument("--radius-mm", type=float, required=True)
    circle_parser.add_argument("--center-x-mm", type=float, default=0.0)
    circle_parser.add_argument("--center-y-mm", type=float, default=0.0)
    circle_parser.add_argument("--json", action="store_true", dest="as_json")

    center_fix_parser = sketch_commands.add_parser(
        "fix-center",
        help="explicitly fix an exact unabsorbed center-rectangle's current center",
    )
    center_fix_parser.add_argument("sketch_id")
    add_document_selector(center_fix_parser)
    add_lease_token(center_fix_parser)
    center_fix_parser.add_argument("--json", action="store_true", dest="as_json")

    from . import sketch_constraints
    constraint = sketch_commands.add_parser("constrain", help="add, remove or verify a sketch constraint",
                                            description=sketch_constraints.DESCRIPTION)
    constraint.add_argument("sketch_id")
    constraint.add_argument("--mode", choices=sketch_constraints.MODES, required=True)
    constraint.add_argument("--relation", choices=tuple(sketch_constraints.CODES), required=True)
    constraint.add_argument("--element-ids", type=_strict_json, required=True, help="ordered JSON array")
    constraint.add_argument("--guide-sketch-id")
    constraint.add_argument("--distance-mm", type=float)
    constraint.add_argument("--bind-driver", action="store_true", default=None,
                            help="register a single two-center driver for dimension set")
    constraint.add_argument("--segment-references", action="store_true", help="use open segment reference scope")
    add_document_selector(constraint, require_stamp=True, require_id=True)
    add_lease_token(constraint, required=True)
    constraint.add_argument("--json", action="store_true", dest="as_json")
    for command, help_text in (
        ("set-grid", "edit pitch and diameter, restoring center after each axis; partial writes possible"),
        ("set-pitch", "edit anchored four-hole pitch X then Y without saving"),
        ("dimension-pitch", "add four-hole dimensions at the current spacing in a hidden owned instance"),
    ):
        pitch = sketch_commands.add_parser(command, help=help_text)
        pitch.add_argument("sketch_id")
        pitch.add_argument("--anchor-id", required=True, help="lower-left circle center reference")
        if command == "set-grid":
            pitch.add_argument("--from-diameter-mm", type=float, required=True)
            pitch.add_argument("--diameter-mm", type=float, required=True)
        if command in ("set-pitch", "set-grid"):
            pitch.add_argument("--from-x-mm", type=float, required=True)
            pitch.add_argument("--from-y-mm", type=float, required=True)
        pitch.add_argument("--pitch-x-mm", type=float, required=True)
        pitch.add_argument("--pitch-y-mm", type=float, required=True)
        add_document_selector(pitch, require_stamp=True, require_id=True)
        add_lease_token(pitch, required=True)
        pitch.add_argument("--json", action="store_true", dest="as_json")
    from .segment_edit import ACTIONS
    segment = sketch_commands.add_parser("edit-segment", help="edit one free sketch segment in local millimeters")
    segment.add_argument("sketch_id")
    segment.add_argument("--mode", choices=ACTIONS, required=True)
    segment.add_argument("--segment-id", help="segment ID from sketch inspect --segment-references")
    for point in ("start", "end", "center"):
        segment.add_argument("--" + point + "-mm", nargs=2, type=float, metavar=("X", "Y"))
    segment.add_argument("--radius-mm", type=float)
    segment.add_argument("--rotation", type=int, choices=(-1, 1), help="arc sense, 1 counterclockwise")
    segment.add_argument("--construction", action=argparse.BooleanOptionalAction, default=None)
    add_document_selector(segment, require_stamp=True, require_id=True)
    add_lease_token(segment, required=True)
    segment.add_argument("--json", action="store_true", dest="as_json")
    link = sketch_commands.add_parser("link-diameter", help="link equal circles or update their driving diameter")
    link.add_argument("sketch_id")
    link.add_argument("--mode", choices=("create", "set"), required=True,
                      help="create temporarily suppresses and restores dimension input")
    link.add_argument("--profile-id", help="only holes of this sketch inspect --material-profiles region")
    link.add_argument("--segment-ids", type=_strict_json, required=True,
                      help="all circle IDs in the sketch or chosen profile as a JSON array, driver first")
    link.add_argument("--from-mm", type=float, required=True)
    link.add_argument("--diameter-mm", type=float, required=True)
    add_document_selector(link, require_stamp=True, require_id=True)
    add_lease_token(link, required=True)
    link.add_argument("--json", action="store_true", dest="as_json")
    diameter_parser = sketch_commands.add_parser(
        "dimension-diameter",
        help="add a driving diameter to a registered circle sketch",
    )
    diameter_parser.add_argument("sketch_id")
    diameter_parser.add_argument("--diameter-mm", type=float, required=True)
    add_document_selector(diameter_parser)
    add_lease_token(diameter_parser)
    diameter_parser.add_argument("--json", action="store_true", dest="as_json")

    circle_position = sketch_commands.add_parser(
        "dimension-circle-position", help="add driving X/Y dimensions to a Ø6 circle at (4,5) on a 40×30×10 plate"
    )
    circle_position.add_argument("sketch_id")
    circle_position.add_argument("--diameter-id", required=True)
    add_document_selector(circle_position, require_stamp=True, require_id=True)
    add_lease_token(circle_position)
    circle_position.add_argument("--json", action="store_true", dest="as_json")

    rectangle_dimension_parser = sketch_commands.add_parser(
        "dimension-rectangle",
        help="add verified driving width/height without implicitly fixing the center",
    )
    rectangle_dimension_parser.add_argument("sketch_id")
    rectangle_dimension_parser.add_argument("--width-mm", type=float, required=True)
    rectangle_dimension_parser.add_argument("--height-mm", type=float, required=True)
    add_document_selector(rectangle_dimension_parser)
    add_lease_token(rectangle_dimension_parser)
    rectangle_dimension_parser.add_argument(
        "--json", action="store_true", dest="as_json"
    )

    dimension_parser = subcommands.add_parser(
        "dimension", help="discover or inspect/modify verified native dimensions"
    )
    dimension_commands = dimension_parser.add_subparsers(
        dest="dimension_command", required=True
    )
    for command, help_text in (
        ("discover-circle-position", "read Ø6 through-hole offsets on a reopened read-only plate"),
        ("set-circle-position", "set one positive through-hole offset and verify the rebuilt plate"),
    ):
        position = dimension_commands.add_parser(command, help=help_text)
        position.add_argument("sketch_id")
        add_document_selector(position, require_stamp=True, require_id=True)
        if command == "set-circle-position":
            position.add_argument("--axis", choices=("x", "y"), required=True)
            position.add_argument("--value-mm", type=float, required=True)
            add_lease_token(position)
        position.add_argument("--json", action="store_true", dest="as_json")
    dimension_discover_parser = dimension_commands.add_parser(
        "discover-diameter",
        help="recover an observable diameter from an exact circle sketch without editing",
    )
    dimension_discover_parser.add_argument("sketch_id")
    add_document_selector(dimension_discover_parser)
    dimension_discover_parser.add_argument(
        "--json", action="store_true", dest="as_json"
    )
    rectangle_discover_parser = dimension_commands.add_parser(
        "discover-rectangle",
        help="recover an observable width/height pair from an exact rectangle without editing",
    )
    rectangle_discover_parser.add_argument("sketch_id")
    rectangle_discover_parser.add_argument("--width-only", action="store_true",
                                           help="recover a single width without requiring a height")
    for role in ("width", "height"):
        rectangle_discover_parser.add_argument(
            f"--target-{role}-mm", type=float,
            help="check both proposed dimensions before editing (supply both targets)",
        )
    add_document_selector(rectangle_discover_parser)
    rectangle_discover_parser.add_argument(
        "--json", action="store_true", dest="as_json"
    )
    dimension_inspect_parser = dimension_commands.add_parser(
        "inspect", help="read a registered dimension in the current configuration"
    )
    dimension_inspect_parser.add_argument("dimension_id")
    add_document_selector(dimension_inspect_parser)
    dimension_inspect_parser.add_argument("--json", action="store_true", dest="as_json")
    dimension_set_parser = dimension_commands.add_parser(
        "set", help="set a driving diameter, rectangle width/height or bound hole spacing"
    )
    dimension_set_parser.add_argument("dimension_id")
    dimension_set_parser.add_argument("--value-mm", type=float, required=True)
    anchors = dimension_set_parser.add_mutually_exclusive_group()
    anchors.add_argument("--from-distance-mm", type=float, help="expected existing bound hole spacing")
    anchors.add_argument("--height-anchor", choices=("center", "bottom", "top"),
                         help="verify the height anchor after solving, without adding constraints")
    anchors.add_argument("--width-anchor", choices=("center", "left", "right"),
                                       help="verify the width anchor after solving, without adding constraints")
    add_document_selector(dimension_set_parser)
    add_lease_token(dimension_set_parser)
    dimension_set_parser.add_argument("--json", action="store_true", dest="as_json")

    entity_parser = subcommands.add_parser(
        "entity", help="observe bounded part geometry and topology references"
    )
    entity_commands = entity_parser.add_subparsers(dest="entity_command", required=True)
    volume_diff = entity_commands.add_parser(
        "volume-diff", help="measure intersection and material added/removed on temporary solid copies",
        description="Compare two parts with 1-4 solids including hidden bodies, no sheets and at most 2048 faces per part.")
    add_document_selector(volume_diff, require_id=True, require_stamp=True)
    volume_diff.add_argument("--other-document", dest="other_document_id", required=True)
    volume_diff.add_argument("--other-update-stamp", type=int, required=True)
    volume_diff.add_argument("--translation-mm", type=_strict_json, required=True, help="XYZ shift of second part")
    volume_diff.add_argument("--rotation-axis", type=_strict_json, help="right-handed unit axis [x,y,z]")
    volume_diff.add_argument("--pivot-mm", type=_strict_json, help="rotation center [x,y,z] before translation")
    volume_diff.add_argument("--angle-deg", type=float, help="rotation angle in degrees")
    volume_diff.add_argument("--max-order-delta-mm3", type=float,
                             help="check both native operand orders against an absolute volume limit per pair and total")
    volume_diff.add_argument("--json", action="store_true", dest="as_json")
    compare_samples = entity_commands.add_parser(
        "compare-samples", help="compare sampled face regions of two aligned parts in both directions")
    add_document_selector(compare_samples, require_id=True, require_stamp=True)
    compare_samples.add_argument("--other-document", dest="other_document_id", required=True)
    compare_samples.add_argument("--other-update-stamp", type=int, required=True)
    for prefix in ("", "other-"):
        compare_samples.add_argument("--" + prefix + "face-id", action="append",
                                     dest=prefix.replace("-", "_") + "face_ids", required=True)
        compare_samples.add_argument("--" + prefix + "points-mm", type=_strict_json, required=True)
    compare_samples.add_argument("--tolerance-mm", type=float, required=True)
    compare_samples.add_argument("--match-limit-mm", type=float, required=True)
    matching = compare_samples.add_mutually_exclusive_group()
    matching.add_argument("--analyze-coverage", action="store_true",
                          help="report reciprocal sampled face links and unmatched faces")
    matching.add_argument("--pair-by-index", action="store_true",
                                 help="pair the two face ID lists by position instead of searching all targets")
    compare_samples.add_argument("--report-pairs", action="store_true",
                                 help="show per-face deviations with --pair-by-index")
    compare_samples.add_argument("--json", action="store_true", dest="as_json")
    closest = entity_commands.add_parser(
        "closest-points", help="nearest solid face points for part-model coordinates")
    closest.add_argument("--points-mm", type=_strict_json, required=True, help="JSON array of XYZ triples in mm")
    closest.add_argument("--face-id", action="append", dest="face_ids", help="repeat for live single-solid face IDs")
    closest.add_argument("--tie-details", action="store_true", help="list all nearest faces within 1e-7 mm of the minimum")
    closest.add_argument("--normals", action="store_true", help="include outward normals and signed projections")
    trace = entity_commands.add_parser("face-trace", help="trace faces at model-space witness points")
    trace.add_argument("--witness-mm", type=float, nargs=3, metavar=("X", "Y", "Z"), action="append",
                       required=True, help="model coordinates in mm on a 0.001 mm grid, specify twice for two distinct points")
    trace.add_argument("--bridge-mm", type=float, nargs=3, metavar=("X", "Y", "Z"),
                       help="sample curved faces using a third point on the region removed or restored")
    trace.add_argument("--require-double-curvature", action="store_true",
                       help="require two nonzero native principal curvatures at each retained witness, with --bridge-mm")
    trace.add_argument("--allow-deformation", action="store_true",
                       help="rebind one double-curvature face by native reference and bounded local samples only")
    trace.add_argument("--projection-limit-mm", type=float,
                       help="with --allow-deformation, reproject all three points within this limit (>0.00001 to 0.001 mm)")
    trace_reference = trace.add_mutually_exclusive_group()
    trace_reference.add_argument("--reference", help="captured face trace reference")
    trace_reference.add_argument("--reference-file", help="client JSON containing a captured reference")
    add_document_selector(trace, require_id=True, require_stamp=True)
    trace.add_argument("--json", action="store_true", dest="as_json")
    edge_page = entity_commands.add_parser(
        "edge-page", help="measure trimmed lengths and adjacent face areas, with optional thresholds")
    edge_page.add_argument("--page-size", type=int, help="edges per page (1-64, default 32)")
    edge_page.add_argument("--cursor", help="next_cursor from the same part and session")
    edge_page.add_argument("--face-id", help="limit to a registered face boundary")
    edge_page.add_argument("--short-edge-mm", type=float, help="flag lengths at or below this value")
    edge_page.add_argument("--small-face-mm2", type=float, help="flag adjacent face areas at or below this value")
    add_document_selector(edge_page, require_id=True, require_stamp=True)
    edge_page.add_argument("--json", action="store_true", dest="as_json")
    from .surface_page import KINDS
    page = entity_commands.add_parser(
        "surface-page", help="read one bounded page of native faces without edit handles")
    page.add_argument("--page-size", type=int, help="faces visited before filtering (1-64, default 32)")
    page.add_argument("--small-face-mm2", type=float,
                      help="repeat each page to flag matching faces at or below this area, requires descriptors")
    page.add_argument("--region-mm", type=_strict_json, default=argparse.SUPPRESS,
                      help='repeat {"center_mm":[x,y,z],"radius_mm":r} on each page to select whole '
                           'faces by native distance to the center, in part-model mm')
    page.add_argument("--surface-kind", choices=KINDS, help="return only matching faces on this page")
    page.add_argument("--points-mm", type=_strict_json, default=argparse.SUPPRESS,
                      help="repeat the same 1-32 part-model XYZ triples as JSON on each page for "
                           "nearest points on matching faces of this page only")
    page.add_argument("--tessellation", action="store_true",
                      help="repeat on every page for display triangles in part-model mm, max 8192 per page; "
                           "check omitted_face_count; cannot combine with --points-mm")
    page.add_argument("--samples-only", action="store_true",
                      help="repeat with --points-mm to return page-relative match offsets instead of faces")
    page.add_argument("--cursor", help="next_cursor from the previous page in this session and document")
    add_document_selector(page, require_id=True, require_stamp=True)
    page.add_argument("--json", action="store_true", dest="as_json")
    entity_counts = entity_commands.add_parser(
        "counts", help="count faces and edges per solid without fetching geometry (1-4 solids, no sheets)")
    entity_surfaces = entity_commands.add_parser(
        "surfaces", help="read face areas and analytic surfaces grouped by solid in the current configuration")
    entity_list_parser = entity_commands.add_parser(
        "list", help="discover a complete entity kind without activation or model changes"
    )
    entity_limits = entity_list_parser.add_mutually_exclusive_group()
    entity_limits.add_argument("--max-faces", type=int,
                               help="complete face count limit (1-64), not a page size. Larger parts are rejected")
    entity_limits.add_argument("--max-edges", type=int,
                               help="complete edge count limit (1-64), not a page size. Larger parts are rejected")
    entity_inspect_parser = entity_commands.add_parser(
        "inspect", help="read an exact live entity; changed scope requires rediscovery"
    )
    entity_inspect_parser.add_argument("entity_id")
    entity_reference_create = entity_commands.add_parser(
        "reference-create", help="capture a saved-path/configuration scoped topology reference")
    entity_reference_create.add_argument("entity_id")
    entity_reference_resolve = entity_commands.add_parser(
        "reference-resolve", help="resolve only with an exact complete topology bijection")
    for command in (entity_reference_create, entity_reference_resolve):
        command.add_argument("--include-face-map", action="store_true",
                             help="return all live face IDs in capture order (requires document and stamp)")
        command.add_argument("--include-edge-map", action="store_true",
                             help="return all live edge IDs in capture order (requires document and stamp)")
    entity_reference_compare = entity_commands.add_parser(
        "reference-compare", help="compare a complete multi-solid part reference snapshot")
    entity_reference_compare.add_argument(
        "--allow-added-members", action="store_true",
        help="report extra faces and edges while requiring every old identity (requires --large-topology)")
    entity_reference_snapshot = entity_commands.add_parser(
        "reference-snapshot", help="capture a complete multi-solid part reference snapshot")
    for command in (entity_reference_resolve, entity_reference_compare):
        reference_input = command.add_mutually_exclusive_group(required=True)
        reference_input.add_argument("--reference")
        reference_input.add_argument("--reference-file", help="client JSON containing a captured reference")
    for command in (entity_reference_snapshot, entity_reference_compare):
        command.add_argument("--large-topology", action="store_true",
                             help="read-only complete census of 1-4 solids, up to 2048 faces and 6144 edges total; requires document and stamp")
    for command in (entity_reference_resolve, entity_reference_compare, entity_reference_snapshot,
                    entity_counts, entity_surfaces, closest):
        add_document_selector(command)
        command.add_argument("--json", action="store_true", dest="as_json")
    for entity_subparser in (entity_list_parser, entity_inspect_parser, entity_reference_create):
        entity_subparser.add_argument("--kind", choices=("face", "edge"), default="face")
        add_document_selector(entity_subparser)
        entity_subparser.add_argument("--json", action="store_true", dest="as_json")

    feature_parser = subcommands.add_parser(
        "feature", help="create and observe explicit part features"
    )
    feature_commands = feature_parser.add_subparsers(
        dest="feature_command", required=True
    )
    feature_list_parser = feature_commands.add_parser(
        "list", help="discover exact part feature handles without changing the model"
    )
    feature_family = feature_list_parser.add_mutually_exclusive_group()
    feature_family.add_argument("--revolves", action="store_true", help="list native revolve handles")
    feature_family.add_argument("--reference-axes", action="store_true", help="list reference axis handles")
    feature_family.add_argument("--loft-cuts", action="store_true", help="list exact BlendCut handles only")
    feature_family.add_argument("--simple-holes", action="store_true", help="list exact SketchHole handles only")
    feature_family.add_argument("--circular-patterns", action="store_true", help="list circular pattern handles")
    feature_family.add_argument("--fillets", action="store_true", help="list native fillet handles")
    feature_family.add_argument("--chamfers", action="store_true", help="list native chamfer handles")
    feature_list_parser.add_argument("--max-features", type=int, default=1000)
    add_document_selector(feature_list_parser)
    feature_list_parser.add_argument("--json", action="store_true", dest="as_json")
    chamfer_width_parser = feature_commands.add_parser(
        "set-chamfer-width", help="resize the supported single-edge 2 mm chamfer to 3 mm"
    )
    chamfer_width_parser.add_argument("feature_id")
    chamfer_width_parser.add_argument("--distance-mm", type=float, required=True)
    add_document_selector(chamfer_width_parser)
    add_lease_token(chamfer_width_parser)
    chamfer_width_parser.add_argument("--json", action="store_true", dest="as_json")
    for name, description in (
        ("set-cut-end", "change a single circular through cut to end at or before the +Z back face"),
        ("verify-cut-end", "verify the cut end against the original cut and face references; changes stamp"),
    ):
        cut_end = feature_commands.add_parser(name, help=description, description=description)
        cut_end.add_argument("feature_id")
        cut_end.add_argument("--face-id", required=True, help="current +Z back face ID")
        cut_end.add_argument("--end-condition", choices=("offset-from-face", "up-to-face"),
                             help="default offset-from-face; up-to-face requires a zero offset")
        if name == "set-cut-end":
            cut_end.add_argument("--expected-offset-mm", type=_cut_end_offset,
                                 help="old distance when editing a saved offset with --references")
            cut_end.add_argument("--references", type=_cut_end_references, help="original cut and face for re-edit")
            cut_end.add_argument("--offset-mm", type=_cut_end_offset, required=True,
                                 help="0 ends on the face; positive values offset inward from the +Z back face")
        else:
            cut_end.add_argument("--expected-offset-mm", type=_cut_end_offset, required=True)
            cut_end.add_argument("--references", type=_cut_end_references, required=True,
                                 help="original cut and face references as a JSON object")
        add_document_selector(cut_end, require_id=True, require_stamp=True)
        add_lease_token(cut_end, required=True)
        cut_end.add_argument("--json", action="store_true", dest="as_json")
    fillet_edges = feature_commands.add_parser("fillet-edges", help="create, inspect or edit uniform fillet edges")
    fillet_edges.add_argument("mode", choices=("create", "inspect", "edit"))
    fillet_edges.add_argument("--feature-id")
    fillet_edges.add_argument("--expected", type=_feature_references, help="previous after object as JSON")
    fillet_edges.add_argument("--add-edge", action="append", dest="add_entity_ids", help="live edge ID, repeatable")
    fillet_edges.add_argument("--remove-reference", action="append", dest="remove_references", help="original edge token")
    fillet_edges.add_argument("--radius-mm", type=float)
    fillet_edges.add_argument("--tangent-propagation", action=argparse.BooleanOptionalAction)
    add_document_selector(fillet_edges, require_id=True, require_stamp=True)
    add_lease_token(fillet_edges, required=True)
    fillet_edges.add_argument("--json", action="store_true", dest="as_json")
    for op in move_face.OPERATIONS:
        desc = move_face.DESCRIPTIONS[op]
        mover = feature_commands.add_parser(op.split(".")[1], help=desc, description=desc)
        mover.add_argument("--move-type", choices=move_face.MODES, required=True)
        mover.add_argument("--amount", type=float, required=True, help="mm or degrees for rotation")
        mover.add_argument("--reverse", action="store_true", help="reverse native direction")
        if op == move_face.CREATE:
            mover.add_argument("--face-id", required=True)
            mover.add_argument("--direction-id", help="linear edge for translate or rotate")
        else:
            mover.add_argument("--references", type=_feature_references, required=True)
        if op == move_face.EDIT:
            mover.add_argument("--expected-amount", type=float, required=True)
        add_document_selector(mover, require_id=True, require_stamp=True)
        add_lease_token(mover, required=True)
        mover.add_argument("--json", action="store_true", dest="as_json")
    fillet_radius_parser = feature_commands.add_parser(
        "set-fillet-radius", help="edit a generated single-edge fillet to 0.1–0.3, 1.5, 2.5 or 3 mm"
    )
    fillet_radius_parser.add_argument("feature_id")
    fillet_radius_parser.add_argument("--radius-mm", type=float, required=True)
    fillet_radius_parser.add_argument("--expected-radius-mm", type=float,
                                      help="required after explicit save of a previous radius edit")
    fillet_radius_parser.add_argument("--references", type=_feature_references, help="four original fillet references")
    fillet_radius_parser.add_argument("--reopen-sha256", help="exact saved part digest for one reopened edit")
    add_document_selector(fillet_radius_parser)
    add_lease_token(fillet_radius_parser)
    fillet_radius_parser.add_argument("--json", action="store_true", dest="as_json")
    feature_inspect_parser = feature_commands.add_parser(
        "inspect", help="read an exact extrusion definition without selection access"
    )
    feature_inspect_parser.add_argument("feature_id")
    add_document_selector(feature_inspect_parser)
    feature_inspect_parser.add_argument("--json", action="store_true", dest="as_json")
    depth_parser = feature_commands.add_parser(
        "set-depth",
        help="change an exact supported single-direction blind extrusion depth",
    )
    depth_parser.add_argument("feature_id")
    depth_parser.add_argument("--depth-mm", type=float, required=True)
    add_document_selector(depth_parser)
    add_lease_token(depth_parser)
    depth_parser.add_argument("--json", action="store_true", dest="as_json")
    angle_parser = feature_commands.add_parser(
        "set-revolve-angle", help="edit the supported 120° offset revolve to 90°"
    )
    angle_parser.add_argument("feature_id")
    angle_parser.add_argument("--angle-deg", type=float, required=True)
    add_document_selector(angle_parser)
    add_lease_token(angle_parser)
    angle_parser.add_argument("--json", action="store_true", dest="as_json")
    fillet_parser = feature_commands.add_parser(
        "fillet", help="create a constant-radius circular fillet on one edge or an opposite pair"
    )
    fillet_parser.add_argument("entity_id")
    fillet_parser.add_argument("--radius-mm", type=float, required=True)
    fillet_parser.add_argument("--second-entity-id", help="another distinct vertical edge of the supported box (2 mm, --include-references)")
    fillet_parser.add_argument("--include-references", action="store_true", help="capture 2 mm fillet references with explicit document, stamp and lease")
    add_document_selector(fillet_parser)
    add_lease_token(fillet_parser)
    fillet_parser.add_argument("--json", action="store_true", dest="as_json")
    axis = feature_commands.add_parser("linear-pattern-verify-axis",
        help="verify original LPattern axis or prepare one edit on a writable part; changes stamp")
    axis.add_argument("--references", type=_feature_references, required=True, help="original pattern/seed/direction JSON")
    axis.add_argument("--prepare-edit-sha256", help="explicitly prepare one edit of a clean writable saved part")
    add_document_selector(axis, require_stamp=True, require_id=True)
    add_lease_token(axis, required=True)
    axis.add_argument("--json", action="store_true", dest="as_json")
    for name in ("linear-pattern-set-pitch", "linear-pattern-inspect"):
        candidate = feature_commands.add_parser(name, help="edit generated pattern pitch to 6, 10 or 12 mm or inspect native state")
        candidate.add_argument("feature_id", **({"nargs": "?"} if name.endswith("inspect") else {}))
        if name.endswith("set-pitch"):
            candidate.add_argument("--pitch-mm", type=float, required=True)
            candidate.add_argument("--expected-pitch-mm", type=float,
                                   help="required after a previous edit or explicit reopen preparation")
            add_document_selector(candidate, require_stamp=True)
            add_lease_token(candidate, required=True)
        else:
            candidate.add_argument("--references", type=_feature_references, help="original pattern/seed/direction references as a JSON object")
            add_document_target(candidate, required=True)
            candidate.set_defaults(expected_update_stamp=None)
        candidate.add_argument("--json", action="store_true", dest="as_json")
    pattern_parser = feature_commands.add_parser(
        "linear-pattern", help="pattern the verified blind cut at 6, 8, 10 or 12 mm pitch along +X (3 total)")
    pattern_parser.add_argument("feature_id")
    pattern_parser.add_argument("entity_id")
    pattern_parser.add_argument("--pitch-mm", type=float, required=True)
    pattern_parser.add_argument("--total-instances", type=int, required=True)
    pattern_parser.add_argument("--include-references", action="store_true",
                                help="return references for linear-pattern-verify-axis after reopening")
    add_document_selector(pattern_parser)
    add_lease_token(pattern_parser)
    pattern_parser.add_argument("--json", action="store_true", dest="as_json")
    pattern_parser = feature_commands.add_parser(
        "circular-pattern", help=CIRCULAR_PATTERN_DESCRIPTION, description=CIRCULAR_PATTERN_DESCRIPTION)
    pattern_parser.add_argument("feature_id")
    pattern_parser.add_argument("entity_id")
    pattern_parser.add_argument("--pitch-deg", type=float, required=True, help="30/3, 45/2 or candidate 25/3; fixed pitch")
    pattern_parser.add_argument("--total-instances", type=int, required=True, help="total count including the seed")
    add_document_selector(pattern_parser)
    add_lease_token(pattern_parser)
    pattern_parser.add_argument("--json", action="store_true", dest="as_json")
    from . import feature_lifecycle as lifecycle
    leaf = feature_commands.add_parser("lifecycle", help=lifecycle.DESCRIPTION, description=lifecycle.DESCRIPTION)
    leaf.add_argument("feature_id")
    leaf.add_argument("--change", choices=lifecycle.ACTIONS, required=True)
    leaf.add_argument("--expected-name", required=True)
    leaf.add_argument("--expected-type", choices=lifecycle.TYPES, required=True)
    leaf.add_argument("--confirm-delete", action="store_true")
    add_document_selector(leaf, require_stamp=True, require_id=True)
    add_lease_token(leaf, required=True)
    leaf.add_argument("--json", action="store_true", dest="as_json")
    from .circle_count import DESCRIPTION as count_description
    change = feature_commands.add_parser("set-circle-count", help=count_description, description=count_description)
    change.add_argument("feature_id", help="registered full-circle pattern")
    change.add_argument("--reopen-sha256", help="SHA-256 of the saved part for one edit after reopening")
    change.add_argument("--expected-instances", required=True, type=int)
    change.add_argument("--total-instances", required=True, type=int)
    add_document_selector(change, require_stamp=True, require_id=True)
    add_lease_token(change, required=True)
    change.add_argument("--json", action="store_true", dest="as_json")
    from . import radial_pattern
    for name, description in radial_pattern.DESCRIPTIONS.items():
        radial = feature_commands.add_parser(name.split(".")[1], help=description, description=description)
        if name == radial_pattern.VERIFY:
            radial.add_argument("feature_id", help="registered circular pattern")
        else:
            radial.add_argument("--simple-hole-id", help="explicitly identify the one SketchHole among --seed-id values")
        radial.add_argument("--fillet-id", help="dependent constant-radius upper-rim fillet")
        radial.add_argument("--fillet-cut-id", help="identify the filleted Cut among --seed-id values")
        radial.add_argument("--chamfer-id", help="dependent upper-rim chamfer for one Cut seed")
        radial.add_argument("--chamfer-cut-id", help="identify the chamfered Cut among --seed-id values")
        radial.add_argument("--combo", type=_combo_json, help="JSON wall and opening witnesses for a loft cut and through cut")
        radial.add_argument("--axis-id", required=True, help="RefAxis feature, outer cylinder face or outer-cylinder with --combo")
        radial.add_argument("--seed-id", action="append", dest="seed_ids", required=True)
        radial.add_argument("--stationary-id", action="append", dest="stationary_ids",
                            help="registered through-all Cut to leave fixed; repeat for each non-seed Cut")
        radial.add_argument("--total-instances", type=int, required=True)
        radial.add_argument("--geometry-pattern", choices=("on", "off"), required=True)
        add_document_selector(radial, require_stamp=True, require_id=True)
        add_lease_token(radial, required=True)
        radial.add_argument("--json", action="store_true", dest="as_json")
    from .full_circle import DESCRIPTION as full_description
    ring = feature_commands.add_parser("full-circle-pattern", help=full_description, description=full_description)
    ring.add_argument("feature_id", help="seed through-all cut")
    ring.add_argument("entity_id", help="outer cylindrical face")
    ring.add_argument("--total-instances", type=int, required=True, help="2-60 including the seed")
    for command in (ring, change):
        command.add_argument("--principal-axis", choices=("x", "y"),
                             help="disk axis (omit for Z). X uses YZ and Y uses ZX coordinates")
    add_document_selector(ring, require_stamp=True, require_id=True)
    add_lease_token(ring, required=True)
    ring.add_argument("--json", action="store_true", dest="as_json")
    mirror_depth_parser = feature_commands.add_parser(
        "set-mirror-seed-depth", help="candidate: verify seed-only Right mirror propagation, 4 to 6 or 6 to 4 mm")
    mirror_depth_parser.add_argument("feature_id")
    mirror_depth_parser.add_argument("--mirror", dest="mirror_id", required=True)
    mirror_depth_parser.add_argument("--depth-mm", type=float, choices=(4, 6), required=True)
    add_document_selector(mirror_depth_parser, require_stamp=True, require_id=True)
    add_lease_token(mirror_depth_parser, required=True)
    mirror_depth_parser.add_argument("--json", action="store_true", dest="as_json")
    mirror_parser = feature_commands.add_parser(
        "mirror", help="mirror the verified blind cut across the standard right plane"
    )
    mirror_parser.add_argument("feature_id")
    mirror_parser.add_argument("--plane", choices=("right",), required=True)
    add_document_selector(mirror_parser)
    add_lease_token(mirror_parser)
    mirror_parser.add_argument("--json", action="store_true", dest="as_json")
    chamfer_parser = feature_commands.add_parser(
        "chamfer", help="chamfer the verified box edge or an outer rim of a plain cylinder, tube or supported hub (2 mm only)"
    )
    chamfer_parser.add_argument("entity_id")
    chamfer_parser.add_argument("--distance-mm", type=float, required=True)
    add_document_selector(chamfer_parser)
    add_lease_token(chamfer_parser)
    chamfer_parser.add_argument("--json", action="store_true", dest="as_json")

    from .boolean_subtract import add_cli_parsers as add_subtract_parsers
    add_subtract_parsers(feature_commands, add_document_selector, add_lease_token)


    shell_edit_parser = feature_commands.add_parser(
        "set-shell-thickness", help="candidate: one generated Shell edit from 2 to 3 mm"
    )
    shell_edit_parser.add_argument("feature_id")
    shell_edit_parser.add_argument("--thickness-mm", type=float, required=True)
    add_document_selector(shell_edit_parser, require_stamp=True)
    add_lease_token(shell_edit_parser, required=True)
    shell_edit_parser.add_argument("--json", action="store_true", dest="as_json")
    for name, help_text in (
        ("inspect-shell", "passive check refuses before rollback; see verify-shell-opening"),
        ("verify-shell-opening", "temporarily roll back a read-only Shell and verify the opening; "
                                 "advances the stamp twice and invalidates entity IDs"),
    ):
        shell_read_parser = feature_commands.add_parser(name, help=help_text, description=help_text)
        shell_read_parser.add_argument("readback_reference")
        add_document_selector(shell_read_parser, require_stamp=True)
        add_lease_token(shell_read_parser, required=True)
        shell_read_parser.add_argument("--json", action="store_true", dest="as_json")
    shell_parser = feature_commands.add_parser(
        "shell", help="create a 2 mm inward shell through the fixed box's +Z face"
    )
    shell_parser.add_argument("entity_id")
    shell_parser.add_argument("--thickness-mm", type=float, required=True)
    add_document_selector(shell_parser, require_stamp=True)
    add_lease_token(shell_parser, required=True)
    shell_parser.add_argument("--json", action="store_true", dest="as_json")

    weldment_parser = feature_commands.add_parser(
        "weldment", help="create one verified 200 mm structural member in a new part",
    )
    weldment_parser.add_argument("--configuration", required=True, choices=(PROFILE_CONFIGURATION,))
    weldment_parser.add_argument("--length-mm", required=True, type=int, choices=(PATH_LENGTH_MM,))
    add_document_selector(weldment_parser, require_stamp=True)
    add_lease_token(weldment_parser, required=True)
    weldment_parser.add_argument("--json", action="store_true", dest="as_json")

    from .guided_loft import DESCRIPTION as guided_help
    guided = feature_commands.add_parser("guided-loft", help=guided_help, description=guided_help)
    guided.add_argument("--plan", required=True, type=_strict_json, help="ordered guided loft plan as JSON")
    add_document_selector(guided, require_id=True, require_stamp=True)
    add_lease_token(guided, required=True)
    guided.add_argument("--json", action="store_true", dest="as_json")
    loft_parser = feature_commands.add_parser(
        "loft", help="loft two ordered coaxial 10 mm circles at model Y = 0 and +30 mm"
    )
    loft_parser.add_argument("sketch_id")
    loft_parser.add_argument("end_sketch_id")
    add_document_selector(loft_parser, require_stamp=True)
    add_lease_token(loft_parser, required=True)
    loft_parser.add_argument("--json", action="store_true", dest="as_json")

    sweep_cut_parser = feature_commands.add_parser(
        "sweep-cut", help="candidate two-segment tangent swept cut; native calibration gate currently closed")
    sweep_cut_parser.add_argument("sketch_id")
    sweep_cut_parser.add_argument("path_sketch_id")
    add_document_selector(sweep_cut_parser, require_stamp=True, require_id=True)
    add_lease_token(sweep_cut_parser, required=True)
    sweep_cut_parser.add_argument("--json", action="store_true", dest="as_json")

    sweep_parser = feature_commands.add_parser(
        "sweep", help="sweep a 10 mm top-frame circle along a bounded front-frame line or quarter arc"
    )
    sweep_parser.add_argument("sketch_id")
    sweep_parser.add_argument("path_sketch_id")
    add_document_selector(sweep_parser, require_stamp=True)
    add_lease_token(sweep_parser)
    sweep_parser.add_argument("--json", action="store_true", dest="as_json")

    base_flange_parser = feature_commands.add_parser(
        "sheet-metal-base-flange", help="create the fixed native 80 × 40 × 1.5 mm Base Flange/Tab")
    base_flange_parser.add_argument("sketch_id")
    add_document_selector(base_flange_parser, require_stamp=True, require_id=True)
    add_lease_token(base_flange_parser, required=True)
    base_flange_parser.add_argument("--json", action="store_true", dest="as_json")

    revolve_parser = feature_commands.add_parser(
        "revolve", help="revolve a center rectangle about its left edge or the fixed front construction axis (native Windows SW 33.5.0)"
    )
    revolve_parser.add_argument("sketch_id")
    revolve_parser.add_argument("--expected-profile-mm", type=float, nargs=4, required=True,
                                metavar=("MIN_X", "MIN_Y", "MAX_X", "MAX_Y"))
    revolve_parser.add_argument("--axis-mm", type=float, nargs=4, required=True,
                                metavar=("X1", "Y1", "X2", "Y2"))
    revolve_parser.add_argument("--angle-deg", type=float, required=True,
                               help="360; 45/90/180/270 or standard-plane 120 for bounds [0, -5, 10, 15] mm; front 120 also supports [2, -5, 12, 15] mm")
    add_document_selector(revolve_parser)
    add_lease_token(revolve_parser)
    revolve_parser.add_argument("--json", action="store_true", dest="as_json")

    from . import three_hole_plate
    k20 = feature_commands.add_parser("three-hole-plate", help=three_hole_plate.DESCRIPTION)
    add_document_selector(k20, require_stamp=True, require_id=True)
    add_lease_token(k20, required=True)
    k20.add_argument("--plane", choices=("front",), required=True)
    for key in ("lower-left-mm", "upper-right-mm", "holes"):
        k20.add_argument("--" + key, type=_strict_json, required=True)
    k20.add_argument("--depth-mm", type=float, required=True, help="K20 fixed 10 mm blind depth")
    k20.add_argument("--json", action="store_true", dest="as_json")
    k20_read = feature_commands.add_parser("three-hole-plate-inspect", help="read-only K20 candidate topology check")
    k20_read.add_argument("feature_id")
    add_document_selector(k20_read, require_id=True)
    k20_read.add_argument("--json", action="store_true", dest="as_json")

    revcut_parser = feature_commands.add_parser(
        "revolve-cut", help="Create a fixed 90-degree cut in a saved single-cylinder part on native x64 SOLIDWORKS 2025 SP5")
    revcut_parser.add_argument("sketch_id")
    revcut_parser.add_argument("--expected-profile-mm", type=float, nargs=4, required=True)
    revcut_parser.add_argument("--axis-mm", type=float, nargs=4, required=True)
    revcut_parser.add_argument("--angle-deg", type=float, choices=(90,), required=True)
    add_document_selector(revcut_parser, require_stamp=True, require_id=True)
    add_lease_token(revcut_parser, required=True)
    revcut_parser.add_argument("--json", action="store_true", dest="as_json")

    plate = feature_commands.add_parser(
        "two-hole-plate", help="create a centered front two-hole plate, sides 10 to 200 mm, depth 1 to 50 mm")
    add_document_selector(plate, require_stamp=True, require_id=True)
    add_lease_token(plate, required=True)
    plate.add_argument("--plane", choices=("front",), required=True)
    plate.add_argument("--lower-left-mm", type=_strict_json, required=True, help='{"x":-10,"y":-5}')
    plate.add_argument("--upper-right-mm", type=_strict_json, required=True, help='{"x":10,"y":5}')
    plate.add_argument("--holes", type=_strict_json, required=True,
                       help="two center_mm and radius_mm entries, descending X then Y, radii 1 to 25, minimum gap 1 mm")
    plate.add_argument("--depth-mm", type=float, required=True, help="blind depth from 1 through 50 mm")
    plate.add_argument("--json", action="store_true", dest="as_json")

    extrude_parser = feature_commands.add_parser(
        "extrude", help="extrude a registered 2D sketch"
    )
    extrude_parser.add_argument("sketch_id")
    extrude_parser.add_argument("--depth-mm", type=float, required=True)
    extrude_parser.add_argument("--reverse", action="store_true")
    extrude_parser.add_argument("--no-merge", action="store_false", dest="merge")
    add_document_selector(extrude_parser)
    add_lease_token(extrude_parser)
    extrude_parser.add_argument("--json", action="store_true", dest="as_json")

    profile_boss = feature_commands.add_parser(
        "extrude-profile", help="extrude an inspected profile as first boss, added material or cut"
    )
    profile_boss.add_argument("sketch_id")
    profile_boss.add_argument("--profile-id", required=True, help="sp-... from sketch inspect --material-profiles")
    profile_boss.add_argument("--depth-mm", type=float, required=True)
    profile_boss.add_argument("--reverse", action="store_true")
    profile_boss.add_argument("--material", choices=("add", "cut"), help="change a single existing solid")
    profile_boss.add_argument("--support-distance-mm", type=float,
                              help="sketch-to-support distance in the extrusion direction, included in depth")
    add_document_selector(profile_boss, require_stamp=True, require_id=True)
    add_lease_token(profile_boss, required=True)
    profile_boss.add_argument("--json", action="store_true", dest="as_json")

    from .simple_hole import DESCRIPTION as SIMPLE_HOLE_DESCRIPTION
    hole = feature_commands.add_parser("simple-hole", help=SIMPLE_HOLE_DESCRIPTION)
    hole.add_argument("entity_id")
    hole.add_argument("--diameter-mm", type=float, required=True)
    hole.add_argument("--center-mm", type=float, nargs=3, required=True, metavar=("X", "Y", "Z"))
    hole.add_argument("--end-condition", choices=("through-all",), required=True)
    add_document_selector(hole, require_stamp=True, require_id=True)
    add_lease_token(hole, required=True)
    hole.add_argument("--json", action="store_true", dest="as_json")
    scope = feature_commands.add_parser("simple-hole-verify-scope",
        help="verify scoped body on a saved read-only part via rollback; advances the update stamp")
    add_document_selector(scope, require_stamp=True, require_id=True)
    add_lease_token(scope, required=True)
    scope.add_argument("--json", action="store_true", dest="as_json")
    hole_read = feature_commands.add_parser("simple-hole-inspect", help="observe/discover the H8 SketchHole without selection access; candidate")
    hole_read.add_argument("feature_id", nargs="?")
    add_document_selector(hole_read, require_stamp=True, require_id=True)
    hole_read.add_argument("--json", action="store_true", dest="as_json")

    cut_parser = feature_commands.add_parser(
        "cut-extrude", help="remove material using a blind depth or one-direction through-all"
    )
    cut_parser.add_argument("sketch_id")
    cut_termination = cut_parser.add_mutually_exclusive_group(required=True)
    cut_termination.add_argument("--depth-mm", type=float)
    cut_termination.add_argument("--through-all", action="store_true")
    cut_parser.add_argument("--reverse", action="store_true")
    add_document_selector(cut_parser)
    add_lease_token(cut_parser)
    cut_parser.add_argument("--json", action="store_true", dest="as_json")

    assembly_parser = subcommands.add_parser("assembly", help="insert saved parts into assemblies")
    assembly_commands = assembly_parser.add_subparsers(dest="assembly_command", required=True)
    scan_preflight = assembly_commands.add_parser(
        "scan-preflight", help="report active assembly state and source and component face counts without scanning",
        description=f"Check the scan-solids input limit of {SCAN_INPUT_FACE_LIMIT} faces per source and per "
                    "component instance. Counts alone do not establish scan eligibility.")
    add_document_selector(scan_preflight, require_id=True, require_stamp=True)
    scan_preflight.add_argument("--json", action="store_true", dest="as_json")
    component_parser = assembly_commands.add_parser(
        "add-component", help="insert an already-open saved PRT; does not save or mate it"
    )
    component_parser.add_argument("path")
    component_parser.add_argument("--configuration", default="")
    for axis in ("x", "y", "z"):
        component_parser.add_argument(
            f"--{axis}-mm", type=float, default=0.0,
            help="approximate native component-center coordinate in millimeters, not origin transform",
        )
    add_document_selector(component_parser)
    add_lease_token(component_parser)
    component_parser.add_argument("--json", action="store_true", dest="as_json")

    for command, help_text in (
        ("scan-cylinders", "sample virtual overlap for the read-only X24 cylinder pair"),
        ("scan-solids", "sample virtual overlap for two distinct read-only single-solid parts"),
    ):
        solids = command == "scan-solids"
        scan = assembly_commands.add_parser(
            command, help=help_text,
            description=(f"Up to {SCAN_INPUT_FACE_LIMIT} input faces per source and per component instance. "
                         "Use assembly scan-preflight to check counts.") if solids else None,
        )
        add_document_selector(scan, require_id=True, require_stamp=True)
        scan.add_argument("--part-document", dest="part_document_id", required=True)
        scan.add_argument("--part-update-stamp", type=int, required=True)
        scan.add_argument("--moving-part-document", required=solids, dest="moving_part_document_id",
                          help="separate moving source, requires both names and --moving-part-update-stamp")
        scan.add_argument("--moving-part-update-stamp", required=solids, type=int)
        scan.add_argument("--angles-deg", type=_scan_json, required=True, help="JSON angles, repeats and reversals require a schedule" if solids else "monotonic JSON list of scan angles")
        scan.add_argument("--fixed-component", required=solids, help="exact fixed instance name, requires --moving-component")
        scan.add_argument("--moving-component", required=solids, help="exact floating instance name, requires --fixed-component")
        if solids:
            scope = scan.add_mutually_exclusive_group()
            scope.add_argument("--peer-component",
                               help="third instance of the moving source to verify but exclude from this pair scan")
            scope.add_argument("--selected-pair-only", action="store_true", default=None,
                               help="check and scan only the named pair among 2 to 64 top-level instances "
                                    "(unmated unless --snapshot-pose is set)")
            scan.add_argument("--snapshot-pose", action="store_true", default=None,
                              help="with --selected-pair-only, scan temporary copies from current poses, "
                                   "allowing mates and clean writable documents without activating, "
                                   "rebuilding or solving mates. Preserves up to 32 unmarked component or face selections. "
                                   "Each part may have up to 256 configurations. Its active configuration must "
                                   "match the instance reference unless --instance-configurations is set")
            scan.add_argument("--instance-body-info", type=_scan_json,
                              help="with --snapshot-pose, pin fixed and moving component_body_info as a JSON "
                                   "array (0 for user body, 1 for normal). Default requires two normal bodies")
            scan.add_argument("--instance-configurations", type=_scan_json,
                              help="with --snapshot-pose, pin the fixed and moving configuration names as a JSON "
                                   "array and scan resolved instance bodies without switching source configurations")
        scan.add_argument("--follower-axis", type=_scan_json, help="unit axis for the fixed copy in assembly coordinates")
        scan.add_argument("--follower-pivot-mm", type=_scan_json, help="point on follower axis in assembly mm")
        scan.add_argument("--follower-ratio", type=float, help="signed multiplier of input angle, e.g. -0.6666666666666666")
        scan.add_argument("--follower-phase-deg", type=float, help="follower phase added after multiplication")
        scan.add_argument("--rotation-axis", type=_scan_json, help="assembly unit vector" if solids else "assembly unit vector, default [1,0,0]")
        scan.add_argument("--pivot-mm", type=_scan_json, help="point on axis (mm)" if solids else "point on axis, default [0,2,17] mm")
        scan.add_argument("--phase-deg", type=float, help="initial rotation added to every sample, default 0")
        scan.add_argument("--transition-divisions", type=int, help="1..32 divisions per observed transition")
        if solids:
            scan.add_argument("--follower-schedule-deg", type=_scan_json,
                              help="one absolute follower rotation per input angle, without ratio, follower phase or refinement")
            scan.add_argument("--trace-interference-faces", action="store_true", default=None,
                              help="with --interference-faces and --interference-details, trace unique source witnesses "
                                   "and their first native owner, reporting ambiguous or unavailable matches")
            scan.add_argument("--interference-faces", action="store_true", default=None,
                              help="with --interference-details include temporary face areas and assembly/part points "
                                   "(up to 128 faces per side per sample, 4096 total)")
            scan.add_argument("--interference-details", action="store_true", default=None,
                              help="include native face counts and each intersection volume and centroid")
            scan.add_argument("--observe-distance", action="store_true", default=None,
                              help="request native distance witnesses in assembly mm, not a clearance guarantee")
            scan.add_argument("--moving-translation-schedule-mm", type=_scan_json,
                              help="one XYZ assembly shift in mm after rotation per angle, without refinement")
            scan.add_argument("--moving-translation-mm", type=_scan_json,
                              help="XYZ assembly mm applied to the moving copy after rotation, without local gears")
            scan.add_argument("--adaptive-depth", type=int, help="probe empty pairs then bisect "
                              "transitions for 1..12 rounds (requires --transition-divisions 1)")
            scan.add_argument("--follower-offset-mm", type=float, help="coupled motion: signed axial shift "
                              "of the follower copy in mm")
            for role, part in (("driver", "moving"), ("follower", "fixed")):
                scan.add_argument(f"--{role}-gear", type=_scan_json,
                                  help=f"{part} part JSON with teeth, local axis, pivot_mm and phase_deg. "
                                       "Supply both gears instead of assembly axes, phases and ratio.")
        else:
            scan.add_argument("--measure-gap", action="store_true", default=None, help="measure sampled minimum solid gap in mm")
        scan.add_argument("--json", action="store_true", dest="as_json")

    assembly_reference_snapshot = assembly_commands.add_parser(
        "reference-snapshot", help="capture a complete read-only same-source assembly reference")
    assembly_reference_snapshot.add_argument(
        "--nested", action="store_true", help="capture two part instances under one external subassembly")
    assembly_reference_compare = assembly_commands.add_parser(
        "reference-compare", help="compare exact instances and their faces and edges")
    reference_input = assembly_reference_compare.add_mutually_exclusive_group(required=True)
    reference_input.add_argument("--reference")
    reference_input.add_argument("--reference-file", help="client JSON containing a captured reference")
    for reference_parser in (assembly_reference_snapshot, assembly_reference_compare):
        add_document_selector(reference_parser)
        reference_parser.add_argument("--json", action="store_true", dest="as_json")

    targets_parser = assembly_commands.add_parser(
        "targets", help="read or compare complete targets of an already-active clean READONLY assembly"
    )
    targets_commands = targets_parser.add_subparsers(dest="targets_command", required=True)
    targets_list = targets_commands.add_parser("list", help="issue session-local typed assembly-face handles")
    targets_list.add_argument("components", nargs=2, help="exact fixed then floating component instance names")
    targets_validate = targets_commands.add_parser("validate", help="compare a complete readonly snapshot; grants no write authority")
    targets_validate.add_argument("snapshot_id")
    targets_validate.add_argument("target_ids", nargs="+")
    for target_parser in (targets_list, targets_validate):
        add_document_selector(target_parser, require_stamp=True)
        add_lease_token(target_parser, required=target_parser is targets_validate)
        target_parser.add_argument("--json", action="store_true", dest="as_json")

    poses = assembly_commands.add_parser("pose", help="preview or move the newly generated cylinder pair")
    pose_commands = poses.add_subparsers(dest="pose_command", required=True)
    preview = pose_commands.add_parser("preview", help="preview a bounded motion profile",
        description="Preview a bounded motion. Keep the snapshot ID private and pass it to move --snapshot-id.")
    move = pose_commands.add_parser("move", help="apply one preview without saving")
    move.add_argument("--snapshot-id", required=True)
    for pose_parser in (preview, move):
        pose_parser.add_argument("--target", required=True)
        pose_parser.add_argument("--profile", choices=assembly_pose.profiles.NAMES,
                                 help="fixed motion profile; default axial-z-v1; must match preview")
    mates = assembly_commands.add_parser("mates", help="list, create, edit or delete mates in an already-active assembly")
    mates_commands = mates.add_subparsers(dest="mates_command", required=True)
    mates_list = mates_commands.add_parser("list", help="read the complete supported MateGroup")
    mates_list.add_argument("--concentric-reference", type=_feature_references,
                            help="verify JSON witness from anti-aligned concentric creation")
    mates_configurations = mates_commands.add_parser("configurations", help="read a parallel mate’s suppression by configuration")
    suppression_targets = mates_commands.add_parser("suppression-targets", help="observe writable peer suppression targets")
    mates_suppress = mates_commands.add_parser("suppress", help="suppress one parallel mate in a named peer configuration")
    mates_suppress.add_argument("--configuration-name", required=True)
    mates_suppress.add_argument("--configuration-id", type=int, required=True)
    mates_targets = mates_commands.add_parser("targets", help="read writable fixed/floating face targets")
    mates_create = mates_commands.add_parser("create", help="create one standard mate without saving")
    mates_create.add_argument("kind", choices=("coincident", "concentric", "distance", "angle", "parallel"))
    mates_create.add_argument("--alignment", choices=("aligned", "anti-aligned"),
                              help="concentric only, default aligned")
    mates_create.add_argument("--distance-mm", type=float, help="fixed distance in mm, required for distance mates")
    mates_create.add_argument("--angle-deg", type=float, help="positive fixed angle in degrees")
    mates_create.add_argument("--reference-face-index", type=int, help="distinct planar direction face on the fixed instance")
    mates_edit = mates_commands.add_parser("edit", help="replace endpoints or solve one native distance step without saving")
    mates_edit.add_argument("--distance-mm", type=float, help="new distance (mm), no face indices")
    mates_edit.add_argument("--expected-distance-mm", type=float, help="current distance (both 0.1–100 mm). Omit only for 7.5 to 10 mm")
    mates_edit.add_argument("--guide-mate-id", help="additional unlocked concentric guide in the same snapshot. Requires --expected-distance-mm")
    mates_delete = mates_commands.add_parser("delete", help="delete the exact native mate without saving")
    for command in (mates_create, mates_edit, mates_delete, mates_suppress):
        command.add_argument("--snapshot-id", required=True)
    for command in (mates_edit, mates_delete, mates_suppress):
        command.add_argument("mate_id")
    for command in (mates_create, mates_edit):
        command.add_argument("--fixed-face-index", required=command is mates_create, type=int)
        command.add_argument("--floating-face-index", required=command is mates_create, type=int)
    for mate_parser in (preview, move, mates_list, mates_configurations, mates_targets, mates_create, mates_edit, mates_delete,
                        suppression_targets, mates_suppress):
        mate_parser.add_argument("--document", dest="document_id", required=True, help="exact d-... assembly document ID")
        mate_parser.add_argument("--if-update-stamp", type=int, dest="expected_update_stamp", required=True)
        add_lease_token(mate_parser, required=mate_parser not in (mates_list, mates_configurations))
        mate_parser.add_argument("--json", action="store_true", dest="as_json")

    part_parser = subcommands.add_parser("part", help="create and modify part models")
    part_commands = part_parser.add_subparsers(dest="part_command", required=True)
    box_parser = part_commands.add_parser(
        "create-box", help="create a centered rectangular extrusion"
    )
    box_parser.add_argument("output")
    box_parser.add_argument("--width-mm", type=float, required=True)
    box_parser.add_argument("--height-mm", type=float, required=True)
    box_parser.add_argument("--depth-mm", type=float, required=True)
    box_parser.add_argument(
        "--template",
        help="existing .PRTDOT file; otherwise resolve the configured or installed default",
    )
    box_parser.add_argument("--overwrite", action="store_true")
    box_parser.add_argument("--json", action="store_true", dest="as_json")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    _configure_output()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        validate_selectors(args.session, getattr(args, "document_id", None))
    except ValueError as exc:
        parser.error(str(exc))

    if args.command == "update":
        from .updater import run
        if args.from_version is not None and args.download_dir is None:
            parser.error("--from-version requires --download-dir")
        if args.offline is not None:
            if args.download_dir is not None or args.version is None or not args.sums_sha256:
                parser.error("--offline requires --version and --sums-sha256 INSTALLED TARGET, without --download-dir")
        elif args.sums_sha256 is not None:
            parser.error("--sums-sha256 requires --offline")
        return run(args)

    if args.command == "version":
        payload = {
            "name": "SWCLI",
            "client_version": __version__,
            "protocol_version": PROTOCOL_VERSION,
        }
        if args.as_json:
            print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
        else:
            print(
                f"SWCLI {payload['client_version']} "
                f"(protocol {payload['protocol_version']})"
            )
        return 0

    if args.command == "protocol" and args.protocol_command == "show":
        print(json.dumps(load_schema(args.schema), ensure_ascii=False, indent=2))
        return 0

    if args.command == "batch-check":
        return _check_batch(args)

    if args.command == "batch":
        return _run_batch(args)

    if args.command == "transfer":
        from .file_transfer import run as run_transfer
        return run_transfer(args)

    if args.command == "mcp":
        from .mcp import run as run_mcp
        return run_mcp(args)

    if args.command == "doctor" or (args.command == "daemon" and args.daemon_command in ("serve", "restart")):
        from .daemon_manager import DaemonManager
        try:
            forwarded = DaemonManager(endpoint=args.endpoint, host_launcher=args.host_launcher).forward_host_command(args)
        except (OSError, ValueError) as exc:
            if getattr(args, "as_json", False):
                print(json.dumps({"success": False, "error": {"code": type(exc).__name__, "message": str(exc)}}))
            else:
                print(str(exc), file=sys.stderr)
            return 1
        if forwarded is not None:
            return forwarded

    if args.command == "daemon":
        return run_daemon_command(args)

    if args.command == "capabilities":
        return _run_capabilities(args)

    try:
        typed = _typed_operation(args)
    except ValueError as exc:
        parser.error(str(exc))
    if typed is not None:
        (
            operation,
            parameters,
            as_json,
            document_id,
            expected_update_stamp,
            lease_id,
        ) = typed
        request_id = args.request_id or str(uuid.uuid4())
        try:
            translate_parameter_paths(parameters)
            response = call_daemon(
                operation,
                parameters,
                endpoint=args.endpoint,
                timeout_seconds=args.request_timeout,
                connect_timeout_seconds=args.connect_timeout,
                request_id=request_id,
                session_id=args.session,
                document_id=document_id,
                expected_update_stamp=expected_update_stamp,
                lease_id=lease_id,
            )
        except InvalidActionReply as exc:
            payload = _invalid_reply(operation, request_id, exc)
        except Exception as exc:
            error_type = type(exc).__name__
            error_message = str(exc)
            if is_local_endpoint(args.endpoint) and is_local_daemon_unreachable_error(exc):
                error_type = "DaemonUnavailable"
                error_message = (
                    f"SWCLI daemon is unavailable at {args.endpoint}; start it explicitly "
                    "with 'swcli daemon start', or use "
                    "'swcli daemon start --attach-existing' when SOLIDWORKS is already running"
                )
            payload = {
                "ok": False,
                "action": operation,
                "error": {"type": error_type, "message": error_message},
            }
            phase = getattr(exc, "_swcli_transport_phase", None)
            if phase == "connect":
                payload["recovery"] = "Connection failed before submission. Retry after restoring connectivity."
            elif phase not in ("configuration", "authenticate", "tls"):
                payload["outcome_unknown"] = True
        else:
            contract = for_reply(operation, parameters, response)
            if contract is not None:
                from .daemon.documents import DEFAULT_SESSION_ID
                try:
                    contract.validate_reply(operation, response, dict(
                        request_id=request_id, parameters=parameters, session_id=args.session or DEFAULT_SESSION_ID,
                        document_id=document_id, expected_update_stamp=expected_update_stamp))
                except Exception as exc:
                    _print_action_result(dict(ok=False, action=operation, request_id=request_id,
                        outcome_unknown=True, error=dict(type="ProtocolError", message=str(exc))), as_json)
                    return 1
            payload = _typed_payload(operation, response)
        _print_action_result(payload, as_json)
        return 0 if payload.get("ok") else 1

    if args.command == "doctor":
        payload = doctor_windows_host()
        try:
            response = call_daemon(
                "daemon.health",
                endpoint=args.endpoint,
                timeout_seconds=min(args.request_timeout, 10.0),
                connect_timeout_seconds=args.connect_timeout,
            )
        except Exception as exc:
            payload["daemon"] = {
                "reachable": False,
                "error": {"type": type(exc).__name__, "message": str(exc)},
            }
        else:
            payload["daemon"] = {
                "reachable": bool(response.get("success")),
                "health": response.get("result"),
            }
            if not response.get("success"):
                error = response.get("error") or {}
                payload["daemon"]["error"] = {
                    "type": error.get("code", "DaemonError"),
                    "message": error.get("message", "daemon health check failed"),
                }
        if args.as_json:
            print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            registration = payload.get("registration") or {}
            com = payload.get("com") or {}
            daemon = payload["daemon"]
            print(f"Platform: {payload['host']['platform']} ({payload['host']['machine']})")
            print(f"Supported: {'yes' if payload['supported'] else 'no'}")
            print(f"SOLIDWORKS registration: {registration.get('current_version') or 'not found'}")
            print(f"SOLIDWORKS executable: {registration.get('local_server') or 'not found'}")
            print(f"Active COM server: {'attached' if com.get('attached') else 'not attached'}")
            if com.get("revision"):
                print(f"SOLIDWORKS revision: {com['revision']}")
            print(f"daemon: {'reachable' if daemon['reachable'] else 'unreachable'}")
        return 0

    return 2


def _read_batch(args: argparse.Namespace):
    from .sdk.batch_check import MAX_BATCH_BYTES, parse_batch_json

    if args.request_id is not None:
        raise ValueError("--request-id is for a single request. Batch steps get independent IDs")
    if args.plan == "-":
        raw = sys.stdin.buffer.read(MAX_BATCH_BYTES + 1)
    else:
        with open(args.plan, "rb") as stream:
            raw = stream.read(MAX_BATCH_BYTES + 1)
    steps = parse_batch_json(raw)
    if args.command == "batch":
        if steps[0].expected_update_stamp not in (None, args.expected_update_stamp):
            raise ValueError("step 1: expected_update_stamp conflicts with --if-update-stamp")
        for step in steps:
            translate_parameter_paths(step.parameters)
    return steps


def _check_batch(args: argparse.Namespace) -> int:
    from .sdk import check_batch

    try:
        summary = check_batch(_read_batch(args), include_types=args.include_types)
    except (ValueError, TypeError, OverflowError, RecursionError, OSError) as exc:
        _print_action_result(dict(action="batch.check", ok=False, offline=True, executed=False,
                                  live_state_checked=False, error=dict(type="InvalidBatch", message=str(exc))),
                             args.as_json)
        return 2
    if args.as_json:
        print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print("Offline batch check passed. No requests sent or live state checked.")
        for step in summary["steps"]:
            print(f"{step['step']}. {step['operation']} (stamp: {step['stamp_source']})")
            for binding in step["bindings"]:
                kind = f" ({binding['value_type']})" if "value_type" in binding else ""
                print(f"   {binding['parameter']} <- step {binding['step']} {binding['field']}{kind}")
    return 0


def _run_batch(args: argparse.Namespace) -> int:
    from jsonschema import ValidationError
    from .daemon.documents import DEFAULT_SESSION_ID
    from .sdk import BatchProgress, Client

    def show_progress(event: BatchProgress) -> None:
        print(json.dumps(event.to_dict(), separators=(",", ":")), file=sys.stderr, flush=True)

    def cancellation_requested() -> bool:
        # Treat even a dangling link as a stop signal. Never open, create or remove it.
        try:
            os.lstat(args.cancel_file)
        except FileNotFoundError:
            return False
        return True

    try:
        batch_options: Dict[str, Any] = {}
        if args.progress:
            batch_options["progress"] = show_progress
        if args.cancel_file is not None:
            if not args.cancel_file:
                raise ValueError("--cancel-file requires a nonempty local path")
            batch_options["cancelled"] = cancellation_requested
        client = Client(endpoint=args.endpoint, session_id=args.session or DEFAULT_SESSION_ID,
                        timeout_seconds=args.request_timeout, connect_timeout_seconds=args.connect_timeout)
        if args.reader_pid is not None and args.reader_endpoint is None:
            raise ValueError("--reader-pid requires --reader-endpoint")
        if args.reader_endpoint is not None:
            reader = Client(endpoint=args.reader_endpoint, session_id=client.session_id,
                            timeout_seconds=args.request_timeout, connect_timeout_seconds=args.connect_timeout)
            batch_options.update(reader=reader, reader_pid=args.reader_pid)
        receipts = client.execute_batch(_read_batch(args), document_id=args.document_id,
                                        lease_id=args.lease_id, expected_update_stamp=args.expected_update_stamp,
                                        **batch_options)
    except (ValueError, TypeError, OverflowError, RecursionError, OSError,
            subprocess.SubprocessError, ValidationError) as exc:
        # Schema exceptions can include the entire request, including the lease.
        if isinstance(exc, ValidationError) and list(exc.path) == ["lease_id"]:
            message = "invalid lease ID"
        else:
            message = exc.message if isinstance(exc, ValidationError) else str(exc)
        _print_action_result({"action": "batch", "ok": False, "receipts": [],
                              "error": {"type": "InvalidBatch", "message": message}}, args.as_json)
        return 2

    items = []
    failure = None
    for number, receipt in enumerate(receipts, 1):
        item: Dict[str, Any] = {
            "operation": receipt.operation, "request_id": receipt.request_id, "status": receipt.status,
        }
        if receipt.response is not None:
            item["response"] = receipt.response.raw
        if receipt.verification is not None:
            item["verification"] = receipt.verification
        if receipt.error is not None:
            item["error"] = {"type": type(receipt.error).__name__, "message": str(receipt.error)}
        if receipt.status != "succeeded" and failure is None:
            remote = receipt.response.error if receipt.response is not None else None
            failure = {"step": number, "type": "BatchStopped", "message": receipt.status}
            if "error" in item:
                # A rejected receipt can contain its own unverified error.
                failure.update(item["error"])
            elif remote is not None:
                failure.update(type=remote.code, message=remote.message)
        if receipt.progress_error is not None:
            item["progress_error"] = {"type": type(receipt.progress_error).__name__,
                                      "message": str(receipt.progress_error)}
            if failure is None:
                failure = {"step": number, **item["progress_error"]}
        items.append(item)
        if not args.as_json:
            print(f"{number}. {receipt.operation}: {receipt.status} ({receipt.request_id})")
    payload = {"action": "batch", "ok": failure is None, "receipts": items}
    if failure is not None:
        payload["error"] = failure
    _print_action_result(payload, args.as_json)
    return 0 if failure is None else 1


def _run_capabilities(args: argparse.Namespace) -> int:
    """Query a running daemon without implicitly starting a local host."""

    try:
        parameters = {"include_schemas": args.full}
        if args.operation is not None:
            parameters["operation"] = args.operation
        response = call_daemon(
            "daemon.capabilities",
            parameters,
            endpoint=args.endpoint,
            timeout_seconds=min(args.request_timeout, 10.0),
            connect_timeout_seconds=args.connect_timeout,
        )
    except Exception as exc:
        payload: Dict[str, Any] = {
            "ok": False,
            "action": "capabilities",
            "error": {"type": type(exc).__name__, "message": str(exc)},
        }
    else:
        if not response.get("success"):
            error = response.get("error") or {}
            payload = {
                "ok": False,
                "action": "capabilities",
                "error": {
                    "type": error.get("code", "DaemonError"),
                    "message": error.get(
                        "message", "daemon capability query failed"
                    ),
                },
            }
        else:
            capabilities = response.get("result")
            mismatch = _capabilities_mismatch(
                capabilities, include_schemas=args.full or args.operation is not None
            )
            if mismatch is None and args.operation is not None:
                if capabilities["operations"] != [args.operation]:
                    mismatch = "daemon returned schemas for a different operation"
            if mismatch is None:
                payload = capabilities
            else:
                payload = {
                    "ok": False,
                    "action": "capabilities",
                    "error": {
                        "type": "CapabilitiesMismatch",
                        "message": mismatch,
                    },
                }

    if args.as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    elif payload.get("ok") is False:
        _print_action_result(payload, False)
    else:
        host = payload["host"]
        print(f"Server: {payload['server_version']}")
        print(f"Protocols: {', '.join(payload['protocol_versions'])}")
        print(f"Worker: {'ready' if payload['worker_alive'] else 'unavailable'}")
        print(f"Host connected: {'yes' if payload['host_connected'] else 'no'}")
        if host is None:
            print("Host: unavailable")
        else:
            print(
                "Host: "
                f"{host['platform']} / SOLIDWORKS {host['solidworks_revision']}"
            )
        print(f"Operations: {', '.join(payload['operations'])}")
        for kind, extensions in payload["export_formats"].items():
            print(f"Export {kind}: {', '.join(extensions)}")
        if payload["recovery_required"]:
            print(
                "Recovery required: "
                f"{payload['recovery_error']['code']}"
            )
    return 1 if payload.get("ok") is False else 0


def _capabilities_mismatch(payload: Any, *, include_schemas: bool = True) -> Optional[str]:
    """Validate summary or explicit detailed discovery without hiding drift."""

    if not isinstance(payload, dict):
        return "daemon returned a non-object capabilities payload"
    schema = load_schema("capabilities")
    expected = set(schema["properties"])
    if not include_schemas:
        expected -= {"operation_schemas", "operation_result_schemas"}
    actual = set(payload)
    optional = {"transport", "workspace"}
    if actual - expected or expected - actual - optional:
        missing = sorted(expected - actual - optional)
        unknown = sorted(actual - expected)
        return f"capabilities fields differ; missing={missing}, unknown={unknown}"
    if not isinstance(payload["server_version"], str):
        return "server_version must be a string"
    if not (
        isinstance(payload["protocol_versions"], list)
        and payload["protocol_versions"]
        and all(isinstance(value, str) for value in payload["protocol_versions"])
        and len(payload["protocol_versions"])
        == len(set(payload["protocol_versions"]))
    ):
        return "protocol_versions must be a non-empty unique string array"
    if not (
        isinstance(payload["operations"], list)
        and all(isinstance(value, str) for value in payload["operations"])
        and len(payload["operations"]) == len(set(payload["operations"]))
    ):
        return "operations must be a unique string array"
    operation_schemas = payload.get("operation_schemas", {})
    if include_schemas and (
        not isinstance(operation_schemas, dict)
        or set(operation_schemas) != set(payload["operations"])
    ):
        return "operation_schemas must describe every advertised operation"
    operation_schema_fields = {
        "$schema",
        "$id",
        "title",
        "type",
        "additionalProperties",
        "properties",
        "required",
        "x-swcli-context",
    }
    context_fields = {"document_id", "expected_update_stamp", "lease_id"}
    context_modes = {"forbidden", "optional", "required"}
    for operation, operation_schema in operation_schemas.items():
        if (
            not isinstance(operation_schema, dict)
            or not operation_schema_fields.issubset(operation_schema)
            or set(operation_schema) - operation_schema_fields - {"allOf", "description"}
                - ({"x-swcli-font-write-profiles"} if operation == "document.font-scope-set" else set())
            or ("description" in operation_schema and not isinstance(operation_schema["description"], str))
        ):
            return f"operation schema fields are invalid for {operation}"
        if (
            operation_schema.get("$schema")
            != "https://json-schema.org/draft/2020-12/schema"
            or operation_schema.get("type") != "object"
            or operation_schema.get("additionalProperties") is not False
            or not isinstance(operation_schema.get("properties"), dict)
            or not isinstance(operation_schema.get("required"), list)
            or not set(operation_schema["required"]).issubset(
                operation_schema["properties"]
            )
        ):
            return f"operation parameter schema is invalid for {operation}"
        context = operation_schema.get("x-swcli-context")
        if (
            not isinstance(context, dict)
            or set(context) != context_fields
            or not all(value in context_modes for value in context.values())
        ):
            return f"operation context schema is invalid for {operation}"
    result_schemas = payload.get("operation_result_schemas", {})
    if include_schemas and (
        not isinstance(result_schemas, dict)
        or set(result_schemas) != set(payload["operations"])
    ):
        return "operation_result_schemas must describe every advertised operation"
    from jsonschema import Draft202012Validator
    from jsonschema.exceptions import SchemaError
    mismatch = next(Draft202012Validator(schema).iter_errors(payload), None)
    if mismatch is not None:
        return f"capabilities schema mismatch: {mismatch.message}"
    for operation, parameter_schema in operation_schemas.items():
        try:
            Draft202012Validator.check_schema(parameter_schema)
        except SchemaError:
            return f"operation parameter schema is invalid for {operation}"
    for operation, result_schema in result_schemas.items():
        if not isinstance(result_schema, dict):
            return f"operation result schema is invalid for {operation}"
        try:
            Draft202012Validator.check_schema(result_schema)
        except SchemaError:
            return f"operation result schema is invalid for {operation}"
        if (result_schema.get("$schema") != "https://json-schema.org/draft/2020-12/schema"
                or result_schema.get("type") != "object"
                or result_schema.get("additionalProperties") is not False
                or not isinstance(result_schema.get("$id"), str)
                or not result_schema["$id"]):
            return f"operation result schema is invalid for {operation}"
    request_replay = payload["request_replay"]
    if (
        not isinstance(request_replay, dict)
        or set(request_replay)
        != {"supported", "max_entries", "max_bytes", "scope"}
        or request_replay.get("supported") is not True
        or not isinstance(request_replay.get("max_entries"), int)
        or isinstance(request_replay.get("max_entries"), bool)
        or request_replay["max_entries"] < 1
        or not isinstance(request_replay.get("max_bytes"), int)
        or isinstance(request_replay.get("max_bytes"), bool)
        or request_replay["max_bytes"] < 1
        or request_replay.get("scope") != "daemon"
    ):
        return "request_replay does not match the capabilities schema"
    if not isinstance(payload["worker_alive"], bool):
        return "worker_alive must be a boolean"
    if not isinstance(payload["host_connected"], bool):
        return "host_connected must be a boolean"
    if not isinstance(payload["recovery_required"], bool):
        return "recovery_required must be a boolean"

    recovery_error = payload["recovery_error"]
    if recovery_error is not None and (
        not isinstance(recovery_error, dict)
        or set(recovery_error) != {"code", "message"}
        or not all(
            isinstance(recovery_error.get(name), str)
            for name in ("code", "message")
        )
        or not recovery_error.get("code")
    ):
        return "recovery_error must be null or contain string code and message"
    if payload["recovery_required"] != (recovery_error is not None):
        return "recovery_required and recovery_error disagree"
    if payload["host_connected"] != (
        payload["worker_alive"]
        and payload["host"] is not None
        and not payload["recovery_required"]
    ):
        return "host_connected disagrees with worker, host, or recovery state"

    host = payload["host"]
    if host is not None:
        host_schema = schema["properties"]["host"]["oneOf"][0]
        if not isinstance(host, dict) or set(host) != set(
            host_schema["properties"]
        ):
            return "host fields do not match the capabilities schema"
        if not all(
            isinstance(host.get(name), str)
            for name in ("revision", "solidworks_revision", "language")
        ):
            return "host revisions and language must be strings"
        if (
            not isinstance(host.get("process_id"), int)
            or isinstance(host.get("process_id"), bool)
            or host["process_id"] < 1
        ):
            return "host process_id must be a positive integer"
        if not all(
            isinstance(host.get(name), bool)
            for name in ("visible", "owned_by_daemon", "shared_interactive")
        ):
            return "host state flags must be booleans"
        startup_wait = host.get("startup_wait_seconds")
        if (
            not isinstance(startup_wait, (int, float))
            or isinstance(startup_wait, bool)
            or startup_wait < 0
        ):
            return "host startup_wait_seconds must be a non-negative number"
        if host.get("platform") not in {"windows", "macos-wine", "linux-wine"}:
            return "host platform is unsupported"
    return None


def _invalid_reply(operation, request_id, exc):
    return dict(ok=False, action=operation, request_id=request_id, outcome_unknown=True,
                error=dict(type="ProtocolError", message=str(exc)), **exc.details)


def _typed_payload(operation: str, response: Dict[str, Any]) -> Dict[str, Any]:
    try:
        check_action_status(operation, response)
    except InvalidActionReply as exc:
        return _invalid_reply(operation, response.get("request_id"), exc)
    result = response.get("result")
    if isinstance(result, dict) and type(result.get("ok")) is bool:
        payload = dict(result)
        payload.setdefault("action", operation)
    elif (operation.startswith(("daemon.", "workspace.")) and response.get("success") is True
          and isinstance(result, dict) and "ok" not in result):
        # Control replies have their own schemas. Keep the observations without
        # inventing a modeling action or a successful write acknowledgment.
        payload = dict(result)
    else:
        payload = {"ok": False, "action": operation}
    if payload.get("ok") is False and not payload.get("error"):
        error = response.get("error") or {}
        payload["error"] = dict(type=error.get("code", "DaemonError"),
                                message=error.get("message", "daemon request failed"))
    if response.get("request_id"):
        payload["request_id"] = response["request_id"]
    if response.get("replayed") is True:
        payload["replayed"] = True
    return payload


def _reference_argument(args):
    reference = args.reference
    if args.reference_file:
        from .topology_references import MAX_TOKEN_CHARS
        from .multibody_reference_contracts import LARGE_TOKEN_CHARS
        limit = LARGE_TOKEN_CHARS * 2 if getattr(args, "large_topology", False) else MAX_TOKEN_CHARS * 2
        with open(args.reference_file, "rb") as stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("reference JSON file exceeds the client size limit")
        saved = json.loads(raw)
        if isinstance(saved, dict) and isinstance(saved.get("result"), dict):
            saved = saved["result"]
        reference = saved.get("reference") if isinstance(saved, dict) else saved
    return reference


def _typed_operation(
    args: argparse.Namespace,
) -> Optional[
    Tuple[
        str,
        Dict[str, Any],
        bool,
        Optional[str],
        Optional[int],
        Optional[str],
    ]
]:
    """Map public typed CLI arguments to the daemon-only protocol surface."""
    if getattr(args, "p7_operation", None):
        from .reference_planes import typed_operation
        return typed_operation(args)
    if args.command == "sketch" and args.sketch_command == "list":
        return (
            "sketch.list",
            {"max_sketches": args.max_sketches},
            args.as_json,
            args.document_id,
            args.expected_update_stamp,
            None,
        )
    if args.command == "sketch" and args.sketch_command == "dimension-circle-position":
        return (
            "sketch.dimension-circle-position",
            {"sketch_id": args.sketch_id, "diameter_id": args.diameter_id},
            args.as_json, args.document_id, args.expected_update_stamp, args.lease_id,
        )
    if args.command == "sketch" and args.sketch_command == "constrain":
        from .operation_schemas import validate_operation_request
        from . import sketch_constraints
        params = {k: getattr(args, k) for k in sketch_constraints.PARAMS if getattr(args, k) is not None}
        if not args.segment_references:
            params.pop("segment_references")
        validate_operation_request(sketch_constraints.OP, params, document_id=args.document_id,
                                   expected_update_stamp=args.expected_update_stamp, lease_id=args.lease_id)
        return (sketch_constraints.OP, params, args.as_json, args.document_id,
                args.expected_update_stamp, args.lease_id)
    if args.command == "sketch" and args.sketch_command in ("set-pitch", "dimension-pitch", "set-grid"):
        from .operation_schemas import validate_operation_request
        operation = "sketch." + args.sketch_command
        params = dict(sketch_id=args.sketch_id, anchor_id=args.anchor_id,
                      pitch_x_mm=args.pitch_x_mm, pitch_y_mm=args.pitch_y_mm)
        if args.sketch_command == "set-grid":
            params.update(from_diameter_mm=args.from_diameter_mm, diameter_mm=args.diameter_mm)
        if args.sketch_command in ("set-pitch", "set-grid"):
            params.update(from_x_mm=args.from_x_mm, from_y_mm=args.from_y_mm)
        validate_operation_request(operation, params, document_id=args.document_id,
                                   expected_update_stamp=args.expected_update_stamp, lease_id=args.lease_id)
        return (operation, params, args.as_json, args.document_id, args.expected_update_stamp, args.lease_id)
    if args.command == "sketch" and args.sketch_command == "edit-segment":
        from .operation_schemas import validate_operation_request
        from .segment_edit import OP, PARAMETERS
        params = {key: getattr(args, key) for key in PARAMETERS if getattr(args, key) is not None}
        validate_operation_request(OP, params, document_id=args.document_id,
                                   expected_update_stamp=args.expected_update_stamp, lease_id=args.lease_id)
        return (OP, params, args.as_json, args.document_id, args.expected_update_stamp, args.lease_id)
    if args.command == "sketch" and args.sketch_command == "link-diameter":
        from .operation_schemas import validate_operation_request
        params = dict(sketch_id=args.sketch_id, mode=args.mode, segment_ids=args.segment_ids,
                      from_mm=args.from_mm, diameter_mm=args.diameter_mm)
        if args.profile_id is not None:
            params["profile_id"] = args.profile_id
        validate_operation_request("sketch.link-diameter", params, document_id=args.document_id,
                                   expected_update_stamp=args.expected_update_stamp, lease_id=args.lease_id)
        return ("sketch.link-diameter", params, args.as_json, args.document_id,
                args.expected_update_stamp, args.lease_id)
    if args.command == "sketch" and args.sketch_command == "dimension-diameter":
        return (
            "sketch.dimension-diameter",
            {"sketch_id": args.sketch_id, "diameter_mm": args.diameter_mm},
            args.as_json,
            args.document_id,
            args.expected_update_stamp,
            args.lease_id,
        )
    if args.command == "sketch" and args.sketch_command == "fix-center":
        return (
            "sketch.fix-center",
            {"sketch_id": args.sketch_id},
            args.as_json,
            args.document_id,
            args.expected_update_stamp,
            args.lease_id,
        )
    if args.command == "sketch" and args.sketch_command == "dimension-rectangle":
        return (
            "sketch.dimension-rectangle",
            {
                "sketch_id": args.sketch_id,
                "width_mm": args.width_mm,
                "height_mm": args.height_mm,
            },
            args.as_json,
            args.document_id,
            args.expected_update_stamp,
            args.lease_id,
        )
    if args.command == "dimension":
        parameters = (
            {"sketch_id": args.sketch_id}
            if args.dimension_command in ("discover-diameter", "discover-rectangle",
                                          "discover-circle-position", "set-circle-position")
            else {"dimension_id": args.dimension_id}
        )
        if args.dimension_command == "set-circle-position":
            parameters.update(axis=args.axis, value_mm=args.value_mm)
        if args.dimension_command == "discover-rectangle":
            if args.width_only:
                parameters["width_only"] = True
            for key in ("target_width_mm", "target_height_mm"):
                if getattr(args, key) is not None:
                    parameters[key] = getattr(args, key)
        if args.dimension_command == "set":
            parameters["value_mm"] = args.value_mm
            if args.from_distance_mm is not None:
                from .point_distance import validate_request
                parameters["from_distance_mm"] = args.from_distance_mm
                validate_request(parameters, args.document_id, args.expected_update_stamp, args.lease_id)
            if args.height_anchor is not None:
                parameters["height_anchor"] = args.height_anchor
            if args.width_anchor is not None:
                parameters["width_anchor"] = args.width_anchor
        return (
            f"dimension.{args.dimension_command}",
            parameters,
            args.as_json,
            args.document_id,
            args.expected_update_stamp,
            getattr(args, "lease_id", None),
        )
    if args.command == "sketch" and args.sketch_command in (
            "line-constraints", "line-constraints-inspect", "line-length", "line-length-inspect",
            "perpendicular-lines", "perpendicular-lines-inspect"):
        from .operation_schemas import validate_operation_request

        operation = "sketch." + args.sketch_command
        params = (dict(plane=args.plane) if args.sketch_command in ("line-constraints", "perpendicular-lines")
                  else dict(sketch_id=args.sketch_id))
        lease = getattr(args, "lease_id", None)
        validate_operation_request(operation, params, document_id=args.document_id,
                                   expected_update_stamp=args.expected_update_stamp, lease_id=lease)
        return operation, params, args.as_json, args.document_id, args.expected_update_stamp, lease
    if args.command == "sketch" and args.sketch_command == "inspect":
        return (
            "sketch.inspect",
            {"sketch_id": args.sketch_id, "max_segments": args.max_segments,
             **({"references": True} if args.references else {}),
             **({"circle_relations": True} if args.circle_relations else {}),
             **({"material_profiles": True} if args.material_profiles else {}),
             **({"segment_references": True} if args.segment_references else {}),
             **({"element_id": args.element_id} if args.element_id is not None else {})},
            args.as_json,
            args.document_id,
            args.expected_update_stamp,
            None,
        )
    if args.command == "entity":
        if args.entity_command == "face-trace":
            from .face_trace import OP
            from .operation_schemas import validate_operation_request
            parameters = {"witness_mm": args.witness_mm}
            if args.projection_limit_mm is not None:
                parameters["projection_limit_mm"] = args.projection_limit_mm
            if args.allow_deformation:
                parameters["allow_deformation"] = True
            if args.require_double_curvature:
                parameters["require_double_curvature"] = True
            if args.bridge_mm is not None:
                parameters["bridge_mm"] = args.bridge_mm
            if args.reference is not None or args.reference_file is not None:
                try:
                    reference = _reference_argument(args)
                except OSError as exc:
                    raise ValueError("cannot read face trace reference file") from exc
                if not isinstance(reference, str) or not reference:
                    raise ValueError("expected a nonempty face trace reference")
                parameters["reference"] = reference
            validate_operation_request(OP, parameters, document_id=args.document_id,
                                       expected_update_stamp=args.expected_update_stamp)
            return OP, parameters, args.as_json, args.document_id, args.expected_update_stamp, None
        if args.entity_command == "edge-page":
            from .edge_page import OP, PARAMETERS
            parameters = {key: getattr(args, key) for key in PARAMETERS if getattr(args, key) is not None}
            return OP, parameters, args.as_json, args.document_id, args.expected_update_stamp, None
        if args.entity_command == "surface-page":
            parameters = {k: getattr(args, k) for k in ("cursor", "surface_kind", "page_size", "small_face_mm2")
                          if getattr(args, k) is not None}
            if hasattr(args, "points_mm"):
                parameters["points_mm"] = args.points_mm
            if hasattr(args, "region_mm"):
                parameters["region_mm"] = args.region_mm
            if args.tessellation:
                parameters["tessellation"] = True
            if args.samples_only:
                parameters["samples_only"] = True
            return "entity.surface-page", parameters, args.as_json, args.document_id, args.expected_update_stamp, None
        if args.entity_command == "volume-diff":
            from .volume_diff import OP, PARAMETERS, ROTATION, ORDER
            params = {k: getattr(args, k) for k in PARAMETERS}
            params.update({k: getattr(args, k) for k in (*ROTATION, *ORDER) if getattr(args, k) is not None})
            return (OP, params, args.as_json,
                    args.document_id, args.expected_update_stamp, None)
        if args.entity_command == "compare-samples":
            from .sample_comparison import OP, PARAMETERS
            values = {key: getattr(args, key) for key in PARAMETERS}
            if args.analyze_coverage:
                values["analyze_coverage"] = True
            if args.pair_by_index:
                values["pair_by_index"] = True
            if args.report_pairs:
                values["report_pairs"] = True
            return (OP, values, args.as_json,
                    args.document_id, args.expected_update_stamp, None)
        if args.entity_command == "closest-points":
            parameters = {"points_mm": args.points_mm}
            if args.face_ids:
                parameters["face_ids"] = args.face_ids
            if args.tie_details:
                parameters["tie_details"] = True
            if args.normals:
                parameters["normals"] = True
            return ("entity.closest-points", parameters, args.as_json,
                    args.document_id, args.expected_update_stamp, None)
        if args.entity_command in ("reference-snapshot", "counts", "surfaces"):
            options = {"large_topology": True} if getattr(args, "large_topology", False) else {}
            return (f"entity.{args.entity_command}", options, args.as_json,
                    args.document_id, args.expected_update_stamp, None)
        if args.entity_command in ("reference-resolve", "reference-compare"):
            reference = _reference_argument(args)
            parameters = {"reference": reference}
            if args.entity_command == "reference-compare" and args.large_topology:
                parameters["large_topology"] = True
            if args.entity_command == "reference-compare" and args.allow_added_members:
                parameters["allow_added_members"] = True
            if args.entity_command == "reference-resolve" and args.include_face_map:
                parameters["include_face_map"] = True
            if args.entity_command == "reference-resolve" and args.include_edge_map:
                parameters["include_edge_map"] = True
            return (f"entity.{args.entity_command}", parameters, args.as_json,
                    args.document_id, args.expected_update_stamp, None)
        parameters = (
            {key: getattr(args, key) for key in ("max_faces", "max_edges")
             if getattr(args, key) is not None}
            if args.entity_command == "list" else {"entity_id": args.entity_id}
        )
        if args.entity_command == "reference-create" and args.include_face_map:
            parameters["include_face_map"] = True
        if args.entity_command == "reference-create" and args.include_edge_map:
            parameters["include_edge_map"] = True
        if args.kind != "face":
            parameters["kind"] = args.kind
        if (
            args.entity_command == "list"
            and not any(key.startswith("max_") for key in parameters)
        ):
            parameters[f"max_{args.kind}s"] = 64
        return (
            f"entity.{args.entity_command}",
            parameters,
            args.as_json,
            args.document_id,
            args.expected_update_stamp,
            None,
        )
    if args.command == "feature" and "feature." + str(args.feature_command) in move_face.OPERATIONS:
        op = "feature." + args.feature_command
        params = {k: getattr(args, k) for k in move_face.spec(op)["properties"] if getattr(args, k, None) is not None}
        move_face.validate_parameters(op, params)
        return (op, params, args.as_json, args.document_id, args.expected_update_stamp, args.lease_id)
    if args.command == "feature" and args.feature_command in ("set-cut-end", "verify-cut-end"):
        parameters = {"feature_id": args.feature_id, "face_id": args.face_id}
        if args.end_condition is not None:
            parameters["end_condition"] = args.end_condition
        if args.feature_command == "set-cut-end":
            parameters["offset_mm"] = args.offset_mm
            for key in ("expected_offset_mm", "references"):
                if getattr(args, key) is not None:
                    parameters[key] = getattr(args, key)
        else:
            parameters.update(expected_offset_mm=args.expected_offset_mm, references=args.references)
        return ("feature." + args.feature_command, parameters, args.as_json,
                args.document_id, args.expected_update_stamp, args.lease_id)
    if args.command == "feature" and args.feature_command == "fillet-edges":
        from .fillet_edges import FIELDS, OP
        parameters = {key: getattr(args, key) for key in FIELDS if getattr(args, key) is not None}
        return OP, parameters, args.as_json, args.document_id, args.expected_update_stamp, args.lease_id
    if args.command == "feature" and args.feature_command == "set-fillet-radius":
        parameters = {"feature_id": args.feature_id, "radius_mm": args.radius_mm}
        if args.expected_radius_mm is not None:
            parameters["expected_radius_mm"] = args.expected_radius_mm
        if args.references is not None:
            parameters["references"] = args.references
        if args.reopen_sha256 is not None:
            parameters["reopen_sha256"] = args.reopen_sha256
        return ("feature.set-fillet-radius", parameters,
                args.as_json, args.document_id, args.expected_update_stamp, args.lease_id)
    if args.command == "feature" and args.feature_command == "set-chamfer-width":
        return ("feature.set-chamfer-width", {"feature_id": args.feature_id, "distance_mm": args.distance_mm},
                args.as_json, args.document_id, args.expected_update_stamp, args.lease_id)
    if args.command == "feature" and args.feature_command == "set-revolve-angle":
        return ("feature.set-revolve-angle", {"feature_id": args.feature_id, "angle_deg": args.angle_deg},
                args.as_json, args.document_id, args.expected_update_stamp, args.lease_id)
    if args.command == "feature" and args.feature_command == "set-depth":
        return (
            "feature.set-depth",
            {"feature_id": args.feature_id, "depth_mm": args.depth_mm},
            args.as_json,
            args.document_id,
            args.expected_update_stamp,
            args.lease_id,
        )
    if args.command == "feature" and args.feature_command in ("list", "inspect"):
        return (
            f"feature.{args.feature_command}",
            (
                {"max_features": args.max_features,
                 **{family: True for family in ("revolves", "chamfers", "fillets", "circular_patterns", "reference_axes", "simple_holes", "loft_cuts") if getattr(args, family)}}
                if args.feature_command == "list"
                else {"feature_id": args.feature_id}
            ),
            args.as_json,
            args.document_id,
            args.expected_update_stamp,
            None,
        )
    if args.command == "feature" and args.feature_command in ("simple-hole", "simple-hole-inspect", "simple-hole-verify-scope"):
        from .operation_schemas import validate_operation_request
        operation = "feature." + args.feature_command
        write = args.feature_command == "simple-hole"
        verify = args.feature_command == "simple-hole-verify-scope"
        params = (dict(entity_id=args.entity_id, diameter_mm=args.diameter_mm, center_mm=args.center_mm,
                       end_condition=args.end_condition) if write else {} if verify else
                  ({"feature_id": args.feature_id} if args.feature_id else {}))
        lease = args.lease_id if write or verify else None
        validate_operation_request(operation, params, document_id=args.document_id,
                                   expected_update_stamp=args.expected_update_stamp, lease_id=lease)
        return operation, params, args.as_json, args.document_id, args.expected_update_stamp, lease
    if args.command == "feature" and args.feature_command == "cut-extrude":
        return (
            "feature.cut-extrude",
            {
                "sketch_id": args.sketch_id,
                **({"end_condition": "through-all"} if args.through_all
                   else {"depth_mm": args.depth_mm}),
                "reverse": args.reverse,
            },
            args.as_json,
            args.document_id,
            args.expected_update_stamp,
            args.lease_id,
        )
    if args.command == "feature" and args.feature_command == "fillet":
        return (
            "feature.fillet",
            {"entity_id": args.entity_id, "radius_mm": args.radius_mm,
             **({"second_entity_id": args.second_entity_id} if args.second_entity_id is not None else {}),
             **({"include_references": True} if args.include_references else {})},
            args.as_json,
            args.document_id,
            args.expected_update_stamp,
            args.lease_id,
        )
    if args.command == "feature" and args.feature_command == "weldment":
        return (
            WELDMENT_OPERATION, {"configuration": args.configuration, "length_mm": args.length_mm},
            args.as_json, args.document_id, args.expected_update_stamp, args.lease_id,
        )
    if args.command == "feature" and args.feature_command == "guided-loft":
        if not isinstance(args.plan, dict):
            raise ValueError("--plan requires a JSON object")
        return ("feature.guided-loft", args.plan, args.as_json, args.document_id,
                args.expected_update_stamp, args.lease_id)
    if args.command == "feature" and args.feature_command == "loft":
        return (
            "feature.loft", {"sketch_id": args.sketch_id, "end_sketch_id": args.end_sketch_id},
            args.as_json, args.document_id, args.expected_update_stamp, args.lease_id,
        )
    if args.command == "feature" and args.feature_command in ("sweep", "sweep-cut"):
        return (
            "feature." + args.feature_command,
            {"sketch_id": args.sketch_id, "path_sketch_id": args.path_sketch_id},
            args.as_json, args.document_id, args.expected_update_stamp, args.lease_id,
        )
    if args.command == "feature" and args.feature_command == "linear-pattern-verify-axis":
        parameters = {"references": args.references}
        if args.prepare_edit_sha256 is not None:
            parameters["prepare_edit_sha256"] = args.prepare_edit_sha256
        return ("feature." + args.feature_command, parameters, args.as_json,
                args.document_id, args.expected_update_stamp, args.lease_id)
    if args.command == "feature" and args.feature_command in ("linear-pattern-set-pitch", "linear-pattern-inspect"):
        parameters = {} if args.feature_id is None else {"feature_id": args.feature_id}
        if args.feature_command.endswith("set-pitch"):
            parameters["pitch_mm"] = args.pitch_mm
            if args.expected_pitch_mm is not None:
                parameters["expected_pitch_mm"] = args.expected_pitch_mm
        elif args.references is not None:
            parameters["references"] = args.references
        return ("feature." + args.feature_command, parameters, args.as_json, args.document_id,
                args.expected_update_stamp, getattr(args, "lease_id", None))
    if args.command == "feature" and args.feature_command == "linear-pattern":
        return (
            "feature.linear-pattern",
            {"feature_id": args.feature_id, "entity_id": args.entity_id,
             "pitch_mm": args.pitch_mm, "total_instances": args.total_instances,
             **({"include_references": True} if args.include_references else {})},
            args.as_json, args.document_id, args.expected_update_stamp, args.lease_id,
        )
    if args.command == "feature" and args.feature_command == "lifecycle":
        return ("feature.lifecycle", dict(feature_id=args.feature_id, change=args.change,
                expected_name=args.expected_name, expected_type=args.expected_type,
                **({"confirm_delete": True} if args.confirm_delete else {})),
                args.as_json, args.document_id, args.expected_update_stamp, args.lease_id)
    if args.command == "feature" and args.feature_command == "set-circle-count":
        return ("feature.set-circle-count", dict(feature_id=args.feature_id,
                expected_instances=args.expected_instances, total_instances=args.total_instances,
                **({"principal_axis": args.principal_axis} if args.principal_axis else {}),
                **({"reopen_sha256": args.reopen_sha256} if args.reopen_sha256 is not None else {})),
                args.as_json, args.document_id, args.expected_update_stamp, args.lease_id)
    if args.command == "feature" and args.feature_command in ("radial-pattern", "verify-radial-pattern"):
        from .radial_pattern import OPTIONS
        params = dict(axis_id=args.axis_id, seed_ids=args.seed_ids, total_instances=args.total_instances,
                      geometry_pattern=args.geometry_pattern == "on")
        params.update({key: getattr(args, key) for key in OPTIONS if getattr(args, key) is not None})
        if args.feature_command == "verify-radial-pattern":
            params["feature_id"] = args.feature_id
        elif args.simple_hole_id is not None:
            params["simple_hole_id"] = args.simple_hole_id
        return ("feature." + args.feature_command, params, args.as_json,
                args.document_id, args.expected_update_stamp, args.lease_id)
    if args.command == "feature" and args.feature_command == "full-circle-pattern":
        return (
            "feature.full-circle-pattern",
            {"feature_id": args.feature_id, "entity_id": args.entity_id, "total_instances": args.total_instances,
             **({"principal_axis": args.principal_axis} if args.principal_axis else {})},
            args.as_json, args.document_id, args.expected_update_stamp, args.lease_id,
        )
    if args.command == "feature" and args.feature_command == "circular-pattern":
        return (
            "feature.circular-pattern",
            {"feature_id": args.feature_id, "entity_id": args.entity_id,
             "pitch_deg": args.pitch_deg, "total_instances": args.total_instances},
            args.as_json, args.document_id, args.expected_update_stamp, args.lease_id,
        )
    if args.command == "feature" and args.feature_command == "set-mirror-seed-depth":
        return (
            "feature.set-mirror-seed-depth",
            {"feature_id": args.feature_id, "mirror_id": args.mirror_id, "depth_mm": args.depth_mm},
            args.as_json, args.document_id, args.expected_update_stamp, args.lease_id,
        )
    if args.command == "feature" and args.feature_command == "mirror":
        return (
            "feature.mirror", {"feature_id": args.feature_id, "plane": args.plane},
            args.as_json, args.document_id, args.expected_update_stamp, args.lease_id,
        )
    if args.command == "feature" and args.feature_command in ("subtract-prepare", "subtract"):
        from .boolean_subtract import cli_request
        return cli_request(args)

    if args.command == "feature" and args.feature_command == "set-shell-thickness":
        return (
            "feature.set-shell-thickness", {"feature_id": args.feature_id, "thickness_mm": args.thickness_mm},
            args.as_json, args.document_id, args.expected_update_stamp, args.lease_id,
        )
    if args.command == "feature" and args.feature_command in ("inspect-shell", "verify-shell-opening"):
        return (
            "feature." + args.feature_command, {"readback_reference": args.readback_reference},
            args.as_json, args.document_id, args.expected_update_stamp, args.lease_id,
        )
    if args.command == "feature" and args.feature_command == "shell":
        return (
            "feature.shell",
            {"entity_id": args.entity_id, "thickness_mm": args.thickness_mm},
            args.as_json, args.document_id, args.expected_update_stamp, args.lease_id,
        )
    if args.command == "feature" and args.feature_command == "chamfer":
        return (
            "feature.chamfer",
            {"entity_id": args.entity_id, "distance_mm": args.distance_mm},
            args.as_json,
            args.document_id,
            args.expected_update_stamp,
            args.lease_id,
        )
    if args.command == "feature" and args.feature_command == "sheet-metal-base-flange":
        return (
            "feature.sheet-metal-base-flange", {"sketch_id": args.sketch_id},
            args.as_json, args.document_id, args.expected_update_stamp, args.lease_id,
        )
    if args.command == "feature" and args.feature_command in ("revolve", "revolve-cut"):
        return (
            "feature." + args.feature_command,
            {"sketch_id": args.sketch_id, "expected_profile_mm": args.expected_profile_mm,
             "axis_mm": args.axis_mm, "angle_deg": args.angle_deg},
            args.as_json, args.document_id, args.expected_update_stamp, args.lease_id,
        )
    if args.command == "feature" and args.feature_command == "three-hole-plate-inspect":
        from .operation_schemas import validate_operation_request
        params = {"feature_id": args.feature_id}
        validate_operation_request("feature.three-hole-plate-inspect", params, document_id=args.document_id,
                                   expected_update_stamp=args.expected_update_stamp)
        return ("feature.three-hole-plate-inspect", params, args.as_json, args.document_id,
                args.expected_update_stamp, None)
    if args.command == "feature" and args.feature_command in ("two-hole-plate", "three-hole-plate"):
        from .operation_schemas import validate_operation_request

        params = dict(plane=args.plane, lower_left_mm=args.lower_left_mm, upper_right_mm=args.upper_right_mm,
                      holes=args.holes, depth_mm=args.depth_mm)
        operation = "feature." + args.feature_command
        validate_operation_request(operation, params, document_id=args.document_id,
                                   expected_update_stamp=args.expected_update_stamp, lease_id=args.lease_id)
        return (operation, params, args.as_json, args.document_id,
                args.expected_update_stamp, args.lease_id)
    if args.command == "feature" and args.feature_command == "extrude-profile":
        from .operation_schemas import validate_operation_request

        parameters = dict(sketch_id=args.sketch_id, profile_id=args.profile_id,
                          depth_mm=args.depth_mm, reverse=args.reverse)
        if args.material is not None:
            parameters["material"] = args.material
        if args.support_distance_mm is not None:
            parameters["support_distance_mm"] = args.support_distance_mm
        validate_operation_request("feature.extrude-profile", parameters, document_id=args.document_id,
                                   expected_update_stamp=args.expected_update_stamp, lease_id=args.lease_id)
        return ("feature.extrude-profile", parameters, args.as_json, args.document_id,
                args.expected_update_stamp, args.lease_id)
    if args.command == "feature" and args.feature_command == "extrude":
        return (
            "feature.extrude",
            {
                "sketch_id": args.sketch_id,
                "depth_mm": args.depth_mm,
                "reverse": args.reverse,
                "merge": args.merge,
            },
            args.as_json,
            args.document_id,
            args.expected_update_stamp,
            args.lease_id,
        )
    if args.command == "sketch" and args.sketch_command == "loops":
        from .operation_schemas import validate_operation_request

        parameters = dict(plane=args.plane, loops=args.loops)
        if args.support_id is not None:
            parameters["support_id"] = args.support_id
        validate_operation_request("sketch.loops", parameters, document_id=args.document_id,
                                   expected_update_stamp=args.expected_update_stamp, lease_id=args.lease_id)
        return ("sketch.loops", parameters, args.as_json, args.document_id,
                args.expected_update_stamp, args.lease_id)
    if args.command == "sketch" and args.sketch_command == "contour":
        from .operation_schemas import validate_operation_request

        parameters = dict(plane=args.plane, start_mm=args.start_mm, segments=args.segments)
        if args.profile is not None:
            parameters["profile"] = args.profile
        if hasattr(args, "holes"):
            parameters["holes"] = args.holes
        validate_operation_request("sketch.contour", parameters, document_id=args.document_id,
                                   expected_update_stamp=args.expected_update_stamp, lease_id=args.lease_id)
        return ("sketch.contour", parameters, args.as_json, args.document_id,
                args.expected_update_stamp, args.lease_id)
    if args.command == "sketch" and args.sketch_command == "polygon":
        return (
            "sketch.polygon", {"plane": args.plane, "vertices_mm": args.vertices_mm},
            args.as_json, args.document_id, args.expected_update_stamp, args.lease_id,
        )
    if args.command == "sketch" and args.sketch_command == "circle-on-face":
        return ("sketch.circle-on-face", dict(entity_id=args.entity_id, center_mm=args.center_mm,
                radius_mm=args.radius_mm), args.as_json, args.document_id, args.expected_update_stamp, args.lease_id)
    if args.command == "sketch" and args.sketch_command == "circle":
        return (
            "sketch.circle",
            {
                "plane": args.plane,
                "radius_mm": args.radius_mm,
                "center_x_mm": args.center_x_mm,
                "center_y_mm": args.center_y_mm,
            },
            args.as_json,
            args.document_id,
            args.expected_update_stamp,
            args.lease_id,
        )
    if args.command == "sketch" and args.sketch_command == "rectangle":
        return (
            "sketch.rectangle",
            {
                "plane": args.plane,
                "width_mm": args.width_mm,
                "height_mm": args.height_mm,
                "center_x_mm": args.center_x_mm,
                "center_y_mm": args.center_y_mm,
            },
            args.as_json,
            args.document_id,
            args.expected_update_stamp,
            args.lease_id,
        )
    if args.command == "assembly":
        if args.assembly_command == "scan-preflight":
            return "assembly.scan-preflight", {}, args.as_json, args.document_id, args.expected_update_stamp, None
        if args.assembly_command in ("scan-cylinders", "scan-solids"):
            from .assembly_motion_contract import OPTIONS, PARAMETERS, SOLID_OPTIONS
            options = SOLID_OPTIONS if args.assembly_command == "scan-solids" else OPTIONS
            parameters = {key: getattr(args, key) for key in (*PARAMETERS, *options) if getattr(args, key) is not None}
            operation = "assembly." + args.assembly_command
            if args.assembly_command == "scan-solids":
                from .operation_schemas import validate_operation_request
                validate_operation_request(operation, parameters, document_id=args.document_id,
                                           expected_update_stamp=args.expected_update_stamp)
            return operation, parameters, args.as_json, args.document_id, args.expected_update_stamp, None
        if args.assembly_command in ("reference-snapshot", "reference-compare"):
            parameters = {}
            if args.assembly_command == "reference-compare":
                parameters["reference"] = _reference_argument(args)
            elif args.nested:
                parameters["nested"] = True
            return (f"assembly.{args.assembly_command}", parameters, args.as_json,
                    args.document_id, args.expected_update_stamp, None)
        if args.assembly_command == "pose":
            parameters = {"target": args.target}
            if args.profile is not None:
                parameters["profile"] = args.profile
            if args.pose_command == "move":
                parameters["snapshot_id"] = args.snapshot_id
            return (f"assembly.pose.{args.pose_command}", parameters, args.as_json,
                    args.document_id, args.expected_update_stamp, args.lease_id)
        if args.assembly_command == "mates":
            parameters = {}
            if args.mates_command == "list" and args.concentric_reference is not None:
                parameters["concentric_reference"] = args.concentric_reference
            if args.mates_command in ("create", "edit", "delete", "suppress"):
                parameters["snapshot_id"] = args.snapshot_id
            if args.mates_command in ("edit", "delete", "suppress"):
                parameters["mate_id"] = args.mate_id
            if args.mates_command in ("create", "edit"):
                for field in ("fixed_face_index", "floating_face_index"):
                    value = getattr(args, field)
                    if value is not None:
                        parameters[field] = value
            if args.mates_command == "edit":
                for field in ("distance_mm", "expected_distance_mm", "guide_mate_id"):
                    if getattr(args, field) is not None:
                        parameters[field] = getattr(args, field)
            if args.mates_command == "suppress":
                parameters.update(configuration_name=args.configuration_name, configuration_id=args.configuration_id)
            if args.mates_command == "create":
                parameters["kind"] = args.kind
                for field in ("distance_mm", "angle_deg", "reference_face_index", "alignment"):
                    value = getattr(args, field)
                    if value is not None:
                        parameters[field] = value
            return (f"assembly.mates.{args.mates_command}", parameters, args.as_json,
                    args.document_id, args.expected_update_stamp, args.lease_id)
        if args.assembly_command == "targets":
            parameters = ({"components": args.components} if args.targets_command == "list"
                          else {"snapshot_id": args.snapshot_id, "target_ids": args.target_ids})
            return (f"assembly.targets.{args.targets_command}", parameters, args.as_json,
                    args.document_id, args.expected_update_stamp, args.lease_id)
        return (
            "assembly.add-component",
            {
                "path": args.path, "configuration": args.configuration,
                "x_mm": args.x_mm, "y_mm": args.y_mm, "z_mm": args.z_mm,
            },
            args.as_json, args.document_id, args.expected_update_stamp, args.lease_id,
        )
    if args.command == "drawing":
        if args.drawing_command == "dimension":
            parameters = {key: getattr(args, key) for key in drawing_dimension.parameters()}
            return (f"drawing.dimension.{args.drawing_dimension_action}", parameters, args.as_json,
                    args.document_id, args.expected_update_stamp, args.lease_id)
        if args.drawing_command == "projected-view":
            parameters = dict(source_document_id=args.source_document_id)
            if args.projected_action == "create":
                parameters.update(sheet=args.sheet, parent_view=args.parent_view, snapshot_id=args.snapshot_id)
            return (f"drawing.projected-view.{args.projected_action}", parameters, args.as_json,
                    args.document_id, args.expected_update_stamp, args.lease_id)
        if args.drawing_command == "view":
            parameters = dict(source_document_id=args.source_document_id)
            if args.view_action in ("move", "scale"):
                parameters.update(sheet=args.sheet, view=args.view, snapshot_id=args.snapshot_id)
            return (f"drawing.view.{args.view_action}", parameters, args.as_json,
                    args.document_id, args.expected_update_stamp, args.lease_id)
        if args.drawing_command == "sheet":
            parameters = ({"sheet": args.sheet, "expected_current_sheet": args.expected_current_sheet}
                          if args.sheet_command == "activate" else {})
            if args.sheet_command in ("rename", "reorder", "edit-inspect"):
                operation = f"drawing.sheet.{args.sheet_command}"
                parameters = {key: getattr(args, key) for key in drawing_sheet_edits.parameters(operation)
                              if getattr(args, key) is not None}
            return (f"drawing.sheet.{args.sheet_command}", parameters, args.as_json,
                    args.document_id, args.expected_update_stamp, getattr(args, "lease_id", None))
        if args.drawing_command in ("hole-table", "revision-table"):
            fields = ("sheet",)
            if args.drawing_command == "hole-table":
                fields += ("source_document_id", "parent_view", "configuration")
            else:
                fields += {"inspect": (), "insert": ("template",),
                           "edit": ("expected_text", "replacement"), "print-pdf": ("output",)}[args.table_action]
            parameters = {key: getattr(args, key) for key in fields}
            return (f"drawing.{args.drawing_command}.{args.table_action}", parameters, args.as_json,
                    args.document_id, args.expected_update_stamp, args.lease_id)
        if args.drawing_command == "bom":
            fields = {
                "list": (),
                "insert": ("source_document_id", "view_name", "configuration", "template", "x_mm", "y_mm"),
                "edit": ("table_name", "row", "column", "expected_text", "replacement"),
            }[args.bom_command]
            parameters = {name: getattr(args, name) for name in fields}
            return (f"drawing.bom.{args.bom_command}", parameters, args.as_json,
                    args.document_id, args.expected_update_stamp, args.lease_id)

        if args.drawing_command in ("detail", "detail-create", "detail-label-set", "section", "section-create"):
            parameters = {key: getattr(args, key) for key in
                          ("sheet", "parent_view", "source_path", "configuration", "label")}
            if args.drawing_command == "detail-label-set":
                parameters["replacement"] = args.replacement
            if args.drawing_command == "detail-create":
                parameters.update(parent_sketch_circle_mm=args.parent_sketch_circle_mm,
                                  position_mm=args.position_mm)
            if args.drawing_command == "section-create":
                parameters.update(parent_sketch_line_y_mm=args.parent_sketch_line_y_mm,
                                  position_mm=args.position_mm)
            return (f"drawing.{args.drawing_command}", parameters, args.as_json,
                    args.document_id, args.expected_update_stamp, getattr(args, "lease_id", None))
        return ("drawing.standard-views",
                {"source_document_id": args.source_document_id, "configuration": args.configuration},
                args.as_json, args.document_id, args.expected_update_stamp, args.lease_id)
    if args.command == "document":
        command = args.document_command
        if command == "create":
            parameters = {"type": args.type}
            if args.template is not None:
                parameters["template"] = args.template
            if args.projection is not None:
                parameters["projection"] = args.projection
            return "document.create", parameters, args.as_json, None, None, None
        if command == "open":
            return (
                "document.open",
                {
                    "path": args.path,
                    "read_only": args.read_only,
                    "configuration": args.configuration,
                    **({"explain_load": True} if args.explain_load else {}),
                    **{name: getattr(args, name) for name in ("mode", *ASSEMBLY_OPEN_OPTIONS)
                       if getattr(args, name) is not None},
                },
                args.as_json,
                None,
                None,
                None,
            )
        if command == "list":
            return "document.list", {}, args.as_json, None, None, None
        if command == "use":
            return "document.use", {}, args.as_json, args.document_id, None, None
        if command == "lease":
            lease_command = args.lease_command
            if lease_command == "acquire":
                return (
                    "document.lease.acquire",
                    {"ttl_seconds": args.ttl_seconds},
                    args.as_json,
                    args.document_id,
                    None,
                    None,
                )
            if lease_command == "status":
                return (
                    "document.lease.status",
                    {},
                    args.as_json,
                    args.document_id,
                    None,
                    None,
                )
            if lease_command == "renew":
                return (
                    "document.lease.renew",
                    {"ttl_seconds": args.ttl_seconds},
                    args.as_json,
                    None,
                    None,
                    args.lease_id,
                )
            if lease_command == "release":
                return (
                    "document.lease.release",
                    {},
                    args.as_json,
                    None,
                    None,
                    args.lease_id,
                )
        if command == "inspect":
            return (
                "document.inspect",
                {"detail": args.detail, "max_features": args.max_features},
                args.as_json,
                args.document_id,
                args.expected_update_stamp,
                None,
            )
        if command == "properties":
            return (
                "document.properties",
                {key: value for key, value in (("name", args.name), ("configuration", args.configuration))
                 if value is not None},
                args.as_json,
                args.document_id,
                args.expected_update_stamp,
                None,
            )
        if command == "tolerances":
            return ("document.tolerances", {}, args.as_json, args.document_id, args.expected_update_stamp, None)
        if command == "tolerance-set":
            return ("document.tolerance-set", {"field": args.field, "value": args.value,
                    "expected_options": json.loads(args.if_options)}, args.as_json, args.document_id,
                    args.expected_update_stamp, args.lease_id)
        if command == "font-scopes":
            parameters = {name: True for name in ("include_linear", "include_general_table") if getattr(args, name)}
            return ("document.font-scopes", parameters, args.as_json, args.document_id,
                    args.expected_update_stamp, None)
        if command == "font-scope-set":
            parameters = {"scope": args.scope, "field": args.field, "value": json.loads(args.value),
                          "expected_fonts": json.loads(args.expected_fonts)}
            for key in ("expected_general_table", "expected_linear"):
                snapshot = getattr(args, key)
                if snapshot is not None:
                    parameters[key] = json.loads(snapshot)
            return ("document.font-scope-set", parameters, args.as_json, args.document_id,
                    args.expected_update_stamp, args.lease_id)
        if command == "line-font":
            return ("document.line-font", {}, args.as_json, args.document_id, args.expected_update_stamp, None)
        if command == "line-font-set":
            return ("document.line-font-set", {"field": args.field, "value": args.value,
                    "expected_options": json.loads(args.if_options)}, args.as_json, args.document_id,
                    args.expected_update_stamp, args.lease_id)
        if command == "image-quality":
            return ("document.image-quality", {}, args.as_json, args.document_id, args.expected_update_stamp, None)
        if command == "image-quality-set":
            def unique_members(pairs):
                result = {}
                for key, item in pairs:
                    if key in result:
                        raise ValueError("duplicate image quality JSON member: " + key)
                    result[key] = item
                return result
            def invalid_constant(token):
                raise ValueError("image quality JSON numbers must be finite: " + token)
            expected = json.loads(args.expected_quality, object_pairs_hook=unique_members, parse_constant=invalid_constant)
            validate_quality(expected)
            if args.field == "optimize_edge_length":
                if args.value not in ("true", "false"):
                    raise ValueError("image quality boolean must be true or false")
                value = args.value == "true"
            else:
                value = float(args.value) if args.field == "shaded_deviation_mm" else args.value
            validate_value(args.field, value)
            return ("document.image-quality-set", {"field": args.field, "value": value, "expected_quality": expected},
                    args.as_json, args.document_id, args.expected_update_stamp, args.lease_id)
        if command in ("table-options", "hole-table-options"):
            return ("document." + command, {}, args.as_json, args.document_id, args.expected_update_stamp, None)
        if command in ("table-option-set", "hole-table-option-set"):
            value = args.value
            if command == "table-option-set" and TABLE_FIELDS[args.field]["kind"] == "Toggle":
                if value not in ("true", "false"):
                    raise ValueError("table boolean value must be true or false")
                value = value == "true"
            return ("document." + command, {"field": args.field, "value": value,
                    "expected_options": json.loads(args.if_options_json)}, args.as_json,
                    args.document_id, args.expected_update_stamp, args.lease_id)
        if command == "annotation-options":
            return ("document.annotation-options", {}, args.as_json, args.document_id,
                    args.expected_update_stamp, None)
        if command in ("annotation-font", "display-options", "drafting-standard", "drafting-standard-identity"):
            return ("document." + command, {}, args.as_json, args.document_id,
                    args.expected_update_stamp, None)
        if command in ("annotation-font-set", "display-option-set", "drafting-standard-set"):
            if type(args.expected_update_stamp) is not int:
                raise ValueError("document preference writes require --if-update-stamp")
            if type(args.lease_id) is not str or not args.lease_id or args.lease_id.strip() != args.lease_id:
                raise ValueError("document preference writes require a non-empty --lease token")
            if command == "annotation-font-set":
                kind = ("Double" if args.field == "height_mm" else "Integer" if args.field == "height_points"
                        else "String" if args.field == "typeface" else "Toggle")
                values = {"field": args.field, "value": _document_preference_scalar(args.value, kind),
                          "expected_font": args.expected_font}
            elif command == "display-option-set":
                spec = DISPLAY_FIELDS[args.field]
                kind = "String" if "values" in spec else spec["kind"]
                values = {"field": args.field, "value": _document_preference_scalar(args.value, kind),
                          "expected_value": _document_preference_scalar(args.expected_value, kind)}
            else:
                values = {"value": args.value, "expected_snapshot": args.expected_snapshot}
            operation = "document." + command
            validate_document_preference_request(operation, values)
            return (operation, values, args.as_json, args.document_id, args.expected_update_stamp, args.lease_id)
        if command == "annotation-option-set":
            def scalar(text):
                kind = ANNOTATION_FIELDS[args.field]["kind"]
                if kind == "Toggle":
                    if text not in ("true", "false"):
                        raise ValueError("annotation boolean value must be true or false")
                    return text == "true"
                if kind == "Double":
                    return float(text)
                return text
            return ("document.annotation-option-set", {"field": args.field, "value": scalar(args.value),
                    "expected_value": scalar(args.expected_value)}, args.as_json, args.document_id,
                    args.expected_update_stamp, args.lease_id)
        if command == "detailing-options":
            return ("document.detailing-options", {}, args.as_json, args.document_id,
                    args.expected_update_stamp, None)
        if command == "detailing-option-set":
            return ("document.detailing-option-set", {"field": args.field, "value": args.value == "true",
                    "expected_options": json.loads(args.if_options)}, args.as_json, args.document_id,
                    args.expected_update_stamp, args.lease_id)
        if command == "diameter-precision":
            if args.document_id is None:
                raise ValueError("diameter-precision requires --document")
            return ("document.diameter-precision", {}, args.as_json, args.document_id,
                    args.expected_update_stamp, None)
        if command == "diameter-precision-profile":
            return ("document.diameter-precision-profile", {}, args.as_json, args.document_id,
                    args.expected_update_stamp, None)
        if command == "diameter-precision-set":
            return ("document.diameter-precision-set", {"value": args.value, "expected_profile": args.expected_profile},
                    args.as_json, args.document_id, args.expected_update_stamp, args.lease_id)
        if command == "dimension-format":
            return ("document.dimension-format", {}, args.as_json, args.document_id,
                    args.expected_update_stamp, None)
        if command == "dimension-format-set":
            value = args.value
            if args.field != "dual_position":
                if value not in ("true", "false"):
                    raise ValueError("dimension display boolean must be true or false")
                value = value == "true"
            return ("document.dimension-format-set", {"field": args.field, "value": value,
                    "expected_format": json.loads(args.expected_format)}, args.as_json,
                    args.document_id, args.expected_update_stamp, args.lease_id)
        if command == "unit-profile":
            return ("document.unit-profile", {}, args.as_json, args.document_id,
                    args.expected_update_stamp, None)
        if command == "unit-profile-set":
            value = args.value if "enum" in UNIT_PROFILE_FIELDS[args.field] else int(args.value)
            return ("document.unit-profile-set", {"field": args.field, "value": value,
                    "expected_snapshot": json.loads(args.expected_snapshot)}, args.as_json,
                    args.document_id, args.expected_update_stamp, args.lease_id)
        if command == "detailing-line-options":
            return ("document.detailing-line-options", {}, args.as_json, args.document_id,
                    args.expected_update_stamp, None)
        if command == "detailing-line-option-set":
            return ("document.detailing-line-option-set", {"field": args.field, "value": args.value == "true",
                    "expected_options": json.loads(args.if_options)}, args.as_json, args.document_id,
                    args.expected_update_stamp, args.lease_id)
        if command == "detailing-part-slot-options":
            return ("document.detailing-part-slot-options", {}, args.as_json, args.document_id,
                    args.expected_update_stamp, None)
        if command in ("detailing-part-slot-option-set", "detailing-assembly-option-set"):
            return ("document." + command, {"field": args.field, "value": args.value == "true",
                    "expected_options": args.if_options}, args.as_json, args.document_id,
                    args.expected_update_stamp, args.lease_id)
        if command == "units":
            return ("document.units", {}, args.as_json, args.document_id,
                    args.expected_update_stamp, None)
        if command == "units-set":
            values = {key: value for key in ("length_unit", "decimal_places", "expected_length_unit", "expected_decimal_places")
                      if (value := getattr(args, key)) is not None}
            return ("document.units-set", values, args.as_json, args.document_id,
                    args.expected_update_stamp, args.lease_id)
        if command == "summary":
            return ("document.summary", {}, args.as_json, args.document_id,
                    args.expected_update_stamp, None)
        if command == "property-summary":
            return ("document.property-summary", {"name": args.name} if args.name is not None else {},
                    args.as_json, args.document_id, args.expected_update_stamp, None)
        if command in ("property-add", "property-set", "property-delete", "summary-set"):
            values = {key: value for key in ("name", "configuration", "type", "field", "value", "expected_value", "expected_type")
                      if (value := getattr(args, key, None)) is not None}
            return (f"document.{command}", values, args.as_json, args.document_id,
                    args.expected_update_stamp, args.lease_id)
        if command == "close":
            return (
                "document.close",
                {"discard": args.discard},
                args.as_json,
                args.document_id,
                args.expected_update_stamp,
                args.lease_id,
            )
        if command == "dimxpert-flatness":
            return (
                "document.dimxpert-flatness", {}, args.as_json, args.document_id,
                args.expected_update_stamp, None,
            )
        if command == "dimxpert-features":
            return (
                "document.dimxpert-features", {}, args.as_json, args.document_id,
                args.expected_update_stamp, None,
            )
        if command == "measure":
            return (
                "document.measure",
                {"max_bodies": args.max_bodies},
                args.as_json,
                args.document_id,
                args.expected_update_stamp,
                None,
            )
        if command == "save-as":
            return (
                "document.save-as",
                {"output": args.output},
                args.as_json,
                args.document_id,
                args.expected_update_stamp,
                args.lease_id,
            )
        if command == "save":
            return (
                "document.save",
                {},
                args.as_json,
                args.document_id,
                args.expected_update_stamp,
                args.lease_id,
            )
        if command == "diagnose":
            return (
                "document.diagnose",
                {"max_features": args.max_features, **({"parametric": True} if args.parametric else {}),
                 **({"assembly_references": True} if args.assembly_references or args.reference_pair
                    or args.check_reference_files else {}),
                 **({"reference_pair": args.reference_pair} if args.reference_pair else {}),
                 **({"check_reference_files": True} if args.check_reference_files else {})},
                args.as_json,
                args.document_id,
                args.expected_update_stamp,
                None,
            )
        if command in ("equations", "set-equation"):
            from . import equation_edit
            from .operation_schemas import validate_operation_request
            operation = "document." + command
            params = {k: getattr(args, k) for k in equation_edit.PARAMETERS} if command == "set-equation" else {}
            validate_operation_request(operation, params, document_id=args.document_id,
                                       expected_update_stamp=args.expected_update_stamp, lease_id=args.lease_id)
            return operation, params, args.as_json, args.document_id, args.expected_update_stamp, args.lease_id
        if command in ("preview-experiment", "apply-experiment", "preview-variables", "apply-variables", "set-variables", "set-curve", "check-rollback", "verify-loft-scope", "edit-loft"):
            if not isinstance(args.plan, dict):
                raise ValueError("--plan requires a JSON object")
            return ("document." + command, args.plan, args.as_json, args.document_id,
                    args.expected_update_stamp, args.lease_id)
        if command == "rebuild":
            return (
                "document.rebuild",
                {
                    "force": args.force,
                    "top_only": args.top_only,
                    "max_features": args.max_features,
                },
                args.as_json,
                args.document_id,
                args.expected_update_stamp,
                args.lease_id,
            )
        if command == "render":
            return (
                "document.render",
                {
                    "output": args.output,
                    "width": args.width,
                    "height": args.height,
                    "view": args.view,
                    "fit": args.fit,
                    "overwrite": args.overwrite,
                },
                args.as_json,
                args.document_id,
                args.expected_update_stamp,
                args.lease_id,
            )
        if command == "export":
            return (
                "document.export",
                {
                    "output": args.output,
                    "overwrite": args.overwrite,
                    "strict": args.strict,
                    **({"allow_part_rebuild_1": True} if args.allow_part_rebuild_1 else {}),
                    **({"glb_mode": args.glb_mode} if args.glb_mode is not None else {}),
                    **({"stl_options": {key: getattr(args, "stl_" + key)
                                        for key in ("encoding", "unit", "deviation_mm", "angle_degrees")
                                        if getattr(args, "stl_" + key) is not None}}
                       if any(getattr(args, "stl_" + key) is not None
                              for key in ("encoding", "unit", "deviation_mm", "angle_degrees")) else {}),
                    **({"step_protocol": args.step_protocol} if args.step_protocol is not None else {}),
                    **({"step_geometry": args.step_geometry} if args.step_geometry is not None else {}),
                    **({"step_split_periodic_faces": args.step_split_periodic_faces} if args.step_split_periodic_faces is not None else {}),
                    **({"step_normalize_ids": args.step_normalize_ids} if args.step_normalize_ids is not None else {}),
                },
                args.as_json,
                args.document_id,
                args.expected_update_stamp,
                args.lease_id,
            )
    if args.command == "part" and args.part_command == "create-box":
        parameters = {
            "output": args.output,
            "width_mm": args.width_mm,
            "height_mm": args.height_mm,
            "depth_mm": args.depth_mm,
            "overwrite": args.overwrite,
        }
        if args.template is not None:
            parameters["template"] = args.template
        return (
            "part.create-box",
            parameters,
            args.as_json,
            None,
            None,
            None,
        )
    return None


def _configure_output() -> None:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8")


PATH_PARAMETER_NAMES = ("path", "output", "template")


def translate_parameter_paths(parameters: Dict[str, Any]) -> None:
    """Translate known path parameters in place using the host helper command.

    Hosts that mix POSIX and Windows filesystems (for example Wine containers)
    export SWCLI_PATH_TRANSLATE_CMD pointing at a helper that maps a single
    path argument to the host's native form. The client knows which parameters
    are paths, so it applies the helper to exactly those fields instead of
    leaving a shell wrapper to guess from argument positions.
    """

    command = os.environ.get("SWCLI_PATH_TRANSLATE_CMD")
    if not command:
        return
    for name in PATH_PARAMETER_NAMES:
        value = parameters.get(name)
        if isinstance(value, str) and value:
            parameters[name] = subprocess.check_output(
                [command, value], text=True
            ).strip()


def _print_action_result(payload: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        return
    state = "ok" if payload["ok"] else "failed"
    print(f"SWCLI {payload['action']}: {state}")
    if payload["ok"] and payload["action"] in ("document.equations", "document.set-equation"):
        print("Configuration:", payload["configuration"], "update stamp:", payload["document"]["update_stamp"])
        for row in payload["equations"]:
            print(row["index"], row["expression"], "=>", row["value"], "global:", row["global_variable"],
                  "configuration option:", row["configuration_option"])
    if payload["ok"] and payload["action"] == "sketch.circle-on-face":
        print("Sketch:", payload["sketch_id"], "radius (mm):", payload["radius_mm"],
              "update stamp:", payload["update_stamp"])
    if payload["action"] == "document.preview-experiment" and "activation" in payload:
        activation = payload["activation"]
        print("Snapshot activation", activation["verified_by"], "raw status", activation["status"],
              "status returned", activation["status_returned"])
    if payload["ok"] and payload["action"] in ("document.preview-variables", "document.preview-experiment"):
        print("Volume (mm^3):", "added", payload["added_mm3"], "removed", payload["removed_mm3"],
              "net", payload["net_mm3"], "intersection", payload["intersection_mm3"])
        if "preview_id" in payload:
            print("Preview ID (private, single use):", payload["preview_id"])
    if payload["ok"] and payload["action"] in ("document.apply-variables", "document.apply-experiment"):
        print("Applied in memory. Verify the result before saving.")
    if payload["ok"] and payload["action"] in ("assembly.scan-cylinders", "assembly.scan-solids"):
        if "placements" in payload:
            print("Fixed:", payload["fixed_component"], "moving:", payload["moving_component"])
        if "peer_placement" in payload:
            print("Unmeasured peer:", payload["peer_placement"]["name"])
        if "driver_gear" in payload:
            print("Driver/follower teeth:", payload["driver_gear"]["teeth"], payload["follower_gear"]["teeth"])
            print("Follower assembly axis:", payload["follower_axis"], "pivot (mm):", payload["follower_pivot_mm"])
        if payload.get("observe_distance"):
            for row in payload["distance_observations"]:
                print("Distance witness (deg, state, mm, XYZ mm):", row["angle_deg"], row["state"],
                      row["distance_mm"], row["points_mm"], row.get("stage", ""), row.get("error", ""))
        if "moving_translation_schedule_mm" in payload:
            print("Moving shifts XYZ per angle (assembly mm):", payload["moving_translation_schedule_mm"])
        if "moving_translation_mm" in payload:
            print("Moving translation XYZ (assembly mm):", payload["moving_translation_mm"])
        if "follower_offset_mm" in payload:
            print("Follower axial offset (mm):", payload["follower_offset_mm"])
        if "adaptive_depth" in payload:
            print("Adaptive depth:", payload["adaptive_depth"], "midpoint probes:", payload["midpoint_probe_count"])
        if "follower_schedule_deg" in payload:
            print("Explicit follower angles (deg):", payload["follower_angles_deg"])
        if "follower_ratio" in payload:
            print("Virtual follower ratio:", payload["follower_ratio"], "phase (deg):", payload["follower_phase_deg"])
        if "rotation_axis" in payload:
            print("Assembly axis:", payload["rotation_axis"], "pivot (mm):", payload["pivot_mm"],
                  "phase added to scan angles (deg):", payload["phase_deg"])
        print("Virtual samples:", len(payload["samples"]), "added:", payload["added_sample_count"])
        if payload.get("measure_gap"):
            gap = payload["gaps"][payload["min_gap_index"]]
            print("Minimum sampled solid gap (mm):", gap["gap_mm"], "at (deg):", gap["angle_deg"])
        print("Discrete samples only. Zero volume does not prove clearance.")
        if payload.get("interference_details"):
            for i, sample in enumerate(payload["samples"]):
                if sample["piece_count"]:
                    detail = sample["interference"]
                    print("Sample", i, "fixed/moving face counts:", detail["fixed_face_count"], detail["moving_face_count"])
                    for side in ("fixed", "moving"):
                        for face in detail.get(side + "_faces", []):
                            print(side, "face (mm^2):", face["area_mm2"], "assembly (mm):", face["assembly_point_mm"],
                                  "part (mm):", face["part_point_mm"])
                            if "source_trace" in face:
                                print("Source witness:", face["source_trace"])
                    for piece in detail["pieces"]:
                        print("Intersection (mm^3):", piece["volume_mm3"], "centroid (mm):", piece["centroid_mm"])
        for run in payload["hit_runs"]:
            peak = payload["samples"][run["peak_index"]]
            if "sample_index" in peak:
                print("Hit indices (first/last/peak):", run["first_index"], run["last_index"], run["peak_index"])
            print("Entry/exit brackets (deg):", run["entry_deg"], run["exit_deg"],
                  "peak (mm^3):", peak["overlap_mm3"], "at (deg):", peak["angle_deg"])
    if payload["ok"] and payload["action"] in assembly_pose.OPERATIONS:
        print("Component:", payload["target"], "update stamp:", payload["update_stamp"])
        print("Transform (translation in m):", json.dumps(payload["transform"]))
        if payload["action"] == assembly_pose.PREVIEW:
            print("Snapshot ID (private, single use):", payload["snapshot_id"])
        else:
            print("Moved in memory. Verify the result before saving.")
    if payload["ok"] and payload["action"] == "feature.fillet-edges":
        print("Fillet ID:", payload["feature_id"], "update stamp:", payload["document"]["update_stamp"])
        print("Definition for --expected:", json.dumps(payload["after"], separators=(",", ":"), sort_keys=True))
        print("Refresh edge IDs before further changes.")
    if payload["ok"] and payload["action"] in move_face.OPERATIONS:
        print("Move Face:", payload["feature_name"], payload["measured_amount"], payload["unit"])
        print("Update stamp:", payload["final_update_stamp"])
        print("References:", json.dumps(payload["references"], separators=(",", ":"), sort_keys=True))
    if payload["ok"] and payload["action"] in ("feature.set-cut-end", "feature.verify-cut-end"):
        print("Update stamp:", payload["document"]["update_stamp"])
        if "end_condition" in payload:
            print("End condition:", payload["end_condition"])
        print("Offset (mm):", payload["offset_mm"])
        print("Depth (mm):", payload["geometry"]["depth_mm"])
        print("References:", json.dumps(payload["references"], separators=(",", ":"), sort_keys=True))
        print("The previous face ID is stale. List faces again before reusing the cut.")
    if payload["ok"] and payload["action"] in ("feature.linear-pattern", "feature.fillet") and payload.get("references"):
        label = "Pattern ID:" if payload["action"] == "feature.linear-pattern" else "Fillet ID:"
        print(label, payload["feature"]["feature_id"])
        print("References:", json.dumps(payload["references"], separators=(",", ":"), sort_keys=True))
    if payload["ok"] and payload["action"] == "feature.list" and payload.get("scope") in ("part-fillets", "part-circular-patterns", "part-reference-axes", "part-simple-holes", "part-loft-cuts"):
        labels = {"part-fillets": "Fillets:", "part-circular-patterns": "Circular patterns:",
                  "part-reference-axes": "Reference axes:", "part-simple-holes": "Simple holes:",
                  "part-loft-cuts": "Loft cuts:"}
        print(labels[payload["scope"]], len(payload["features"]))
        for feature in payload["features"]:
            print(feature["feature_id"], json.dumps(feature["name"], ensure_ascii=False))
    if payload["ok"] and payload["action"] == "feature.linear-pattern-verify-axis" and payload.get("prepared_edit_sha256"):
        snapshot = payload["snapshot"]
        print("Pattern ID:", payload["feature_id"])
        print("Pitch (mm):", snapshot["pitch_mm"])
        print("Update stamp:", snapshot["update_stamp"])
        print("Prepared for one edit (SHA-256):", payload["prepared_edit_sha256"])
    if payload["action"] == "document.verify-loft-scope" and "loft_scope" in payload:
        print("Loft scope", json.dumps(payload["loft_scope"], ensure_ascii=False))
    if payload["action"] in ("document.diagnose", "document.verify-loft-scope") and payload.get("diagnostics"):
        diagnostics = payload["diagnostics"]
        health = "incomplete" if diagnostics["truncated"] else ("healthy" if diagnostics["healthy"] else "issues")
        print("Feature scan", health, "scanned", diagnostics["scanned_feature_count"],
              "issues", diagnostics["issue_count"], "needs_rebuild", payload.get("needs_rebuild"))
        if payload["action"] == "document.diagnose" and payload.get("document", {}).get("type") == 2:
            print("Assembly interference was not checked. Use 'assembly scan-preflight' to check "
                  "inputs before 'assembly scan-solids'.")
        for issue in diagnostics["issues"]:
            print(issue["severity"], issue["index"], json.dumps(issue["name"], ensure_ascii=False),
                  issue["type"], issue["code"], issue.get("code_name", ""))
    if payload["ok"] and payload["action"] == "document.diagnose" and "assembly_references" in payload:
        info = payload["assembly_references"]
        print("Reference coverage", info["coverage"], "instances", info["count"],
              "selected", info["selection_count"], "read-only", info["read_only"])
        if info["pair"] is not None:
            print("Reference pair", json.dumps(info["pair"], ensure_ascii=False))
        for row in info["components"]:
            print(json.dumps(row["name"], ensure_ascii=False), row["status"], row["file_observation"],
                  json.dumps(row["reported_path"], ensure_ascii=False))
            if row["sibling_candidate"]:
                print("  Unverified sibling", json.dumps(row["sibling_candidate"], ensure_ascii=False))
    if payload["ok"] and payload["action"] == "document.diagnose" and "parametric" in payload:
        frame = payload["parametric"]
        print("Configuration", frame["configuration"], "scope", frame["scope"],
              "stamp", frame["update_stamp"])
        for row in frame["equations"]:
            print("Equation", row["index"], json.dumps(row["expression"], ensure_ascii=False),
                  "value", row["value"])
        for feature in frame["features"]:
            if feature["rolled_back"] or feature["suppressed"] or "equation_curves" in feature:
                print(json.dumps(feature, ensure_ascii=False))
    if payload["ok"] and payload["action"] == drawing_dimension.PREFLIGHT:
        observation = payload["observation"]
        print(f"{observation['sheet']} / {observation['view']} / {observation['entity_id']}")
        print("Projected edge endpoints (m):", observation["target_view_points_m"])
        print("Dimension input prompt:", "on" if observation["dimension_input_prompt_enabled"] else "off")
        print("Read-only check. Preflight does not create a dimension; association is unverified.")
    if payload["ok"] and payload["action"] in drawing_view.OPERATIONS:
        print(f"{payload['sheet']} / {payload['view']} (m): {payload['position_m']}")
        if payload["action"] in (drawing_view.SCALE, drawing_view.POSITION):
            numerator, denominator = payload["scale_ratio"]
            print(f"Scale: {numerator:g}:{denominator:g}")
        if payload.get("snapshot_id") and payload["action"] == drawing_view.POSITION:
            print("Snapshot:", payload["snapshot_id"])
    if payload["ok"] and payload["action"] in drawing_sheet_edits.OPERATIONS:
        for row in payload["sheets"]:
            print(("* " if row["id"] == payload["current_sheet_id"] else "  ") + f"{row['id']}: {row['name']}")
        if payload.get("changed"):
            message = "Sheets reordered" if payload["action"] == drawing_sheet_edits.REORDER else "Active sheet renamed"
            print(message + " in memory. Save separately to persist the change.")
        elif payload["action"] in drawing_sheet_edits.WRITES:
            print("Sheet metadata unchanged.")
        elif payload.get("document", {}).get("modified"):
            print("Read-only drawing is modified in memory. Persistence is unverified.")
    if payload["ok"] and payload["action"] in ("drawing.sheet.list", "drawing.sheet.current", "drawing.sheet.activate"):
        if payload["action"] == "drawing.sheet.list":
            for name in payload["sheet_names"]:
                print(("* " if name == payload["current_sheet"] else "  ") + name)
        else:
            print("Current sheet: " + payload["current_sheet"])
    if payload.get("action") == "document.open" and "load_diagnostics" in payload:
        from .document_load import format_masks
        for line in format_masks(payload["api_errors"], payload["api_warnings"]):
            print(line)
        if (payload.get("document") or {}).get("type") == 2:
            print("References were not checked. Use 'document diagnose --assembly-references' on the active assembly.")
    if payload.get("open_mode"):
        mode = payload["open_mode"]
        print(f"Open mode: {mode['actual']} (requested: {mode['requested']})")
    if payload.get("error"):
        print(f"{payload['error']['type']}: {payload['error']['message']}")
        from .recovery import advice
        guidance = advice(payload) or payload.get("recovery")
        if guidance:
            print(guidance)
        if payload["action"] == "feature.subtract" and (
                payload.get("mutation", {}).get("may_have_changed") or payload.get("outcome_unknown")):
            print("SOLIDWORKS may have modified the open part.")
        if payload["action"] in (*drawing_view.WRITES, *drawing_sheet_edits.WRITES) and (
                payload.get("mutation", {}).get("may_have_changed") or payload.get("outcome_unknown")):
            print("SOLIDWORKS may have modified the open drawing.")
        if (payload["action"] in ("assembly.pose.move", "assembly.mates.create", "assembly.mates.edit", "assembly.mates.delete", "assembly.mates.suppress")
                and (payload.get("mutation", {}).get("may_have_changed") or payload.get("outcome_unknown"))):
            print("SOLIDWORKS may have modified the open assembly.")

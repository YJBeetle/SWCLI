"""Local swclid supervisor with a replaceable single-threaded COM worker."""

from __future__ import annotations

import json
import multiprocessing
import queue
import re
import socketserver
import ssl
import subprocess as subprocess  # Kept for callers instrumenting subprocess launches.
import threading
import time
from collections import OrderedDict
from copy import deepcopy
from typing import Any, Callable, Dict, Optional

from ..weldment_contract import WELDMENT_OPERATION
from ..document_tables import TABLE_WRITE_OPERATIONS
from .. import assembly_pose, experiments, parametric_edits
from .assembly_pose_operations import pose_host
from .drawing_dimension_operations import dimension_host
from . import pose_generation, view_generation
from .. import drawing_dimension, drawing_view, drawing_sheet_edits, projected_view
from .. import PROTOCOL_VERSION, __version__, circle_position
from ..secure_transport import ServerSecurity, HANDSHAKE_SECONDS
from ..hosts.windows import PROG_ID, _com_value, wait_windows_host_ready
from ..hosts.native_trace import trace_native_request
from ..drawing_table_instances import REVISION_PRINT, WRITE_OPERATIONS as DRAWING_INSTANCE_WRITES
from ..hosts.native_sequence import NativeCommandRestoreFailed, native_api_sequence
from ..hosts.com_errors import (
    TRANSIENT_COM_HRESULTS,
    DISCONNECTED_COM_HRESULTS,
    com_hresult as _com_hresult,
)
from ..assembly_mate_contracts import (
    CREATE as ASSEMBLY_MATE_CREATE, MUTATIONS as ASSEMBLY_MATE_MUTATIONS, OPERATIONS as ASSEMBLY_MATE_OPERATIONS,
)
from ..operation_schemas import OPERATION_CATALOG, validate_operation_request
from ..result_schemas import validate_operation_result
from ..hosts.windows_documents import supported_export_formats
from ..hosts.windows_step_export import step_host_scope
from ..hosts.windows_open_modes import open_modes_host_scope
from .documents import DEFAULT_SESSION_ID, DocumentRegistry
from .operations import (
    LEASE_TOKEN_OPERATIONS,
    OPERATIONS,
    UPDATE_STAMP_OPERATIONS,
    execute_operation,
    preserve_image_quality_finalization_failure,
    preserve_save_finalization_failure,
)
from .timeouts import validate_timeout


MAX_REQUEST_BYTES = 16 * 1024 * 1024
REQUEST_REPLAY_MAX_ENTRIES = 1024
REQUEST_REPLAY_MAX_BYTES = 64 * 1024 * 1024
HOST_PROBE_INTERVAL_SECONDS = 1.0
HOST_PROBE_FAILURE_LIMIT = 3
DOCUMENT_ID_PATTERN = re.compile(r"^d-[0-9a-hjkmnp-tv-z]{6}$")
LEASE_ID_PATTERN = re.compile(r"^l-[0-9a-hjkmnp-tv-z]{12}$")


class ExistingHostRequiresAttach(RuntimeError):
    """Raised when exclusive startup finds a user-controlled SOLIDWORKS host."""


class ExistingHostNotFound(RuntimeError):
    """Raised when explicit attach was requested but no active host exists."""


class WorkerStartupError(RuntimeError):
    """Preserve a worker startup error code across the process boundary."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _safe_error_text(value: Any) -> str:
    """Keep valid native text and visibly escape unpaired UTF-16 surrogates."""
    return str(value).encode("utf-8", errors="backslashreplace").decode("utf-8")


def _error_response(
    request_id: str, code: str, message: str, *, duration_ms: float = 0.0
) -> Dict[str, Any]:
    return {
        "api_version": PROTOCOL_VERSION,
        "request_id": request_id,
        "success": False,
        "duration_ms": duration_ms,
        "error": {"code": _safe_error_text(code), "message": _safe_error_text(message)},
    }


def _preserve_tolerance_receipt(response, operation, result, error):
    if (operation != "document.tolerance-set" or not isinstance(result, dict)
            or not isinstance(result.get("mutation"), dict)):
        return response
    partial = dict(result)
    partial["ok"] = False
    worker_error = {"type": type(error).__name__, "message": str(error)}
    previous = partial.get("error")
    partial["error"] = (dict(previous, worker_error=worker_error) if isinstance(previous, dict)
                        else dict(worker_error, worker_error=worker_error))
    response["result"] = partial
    return response


def _preserve_option_receipt(response, operation, result, error):
    """Keep known line/dimension mutations if worker restoration/validation fails."""
    if (operation not in ("document.line-font-set", "document.dimension-format-set", "document.diameter-precision-set")
            or not isinstance(result, dict)):
        return response
    mutation = result.get("mutation")
    if (not isinstance(mutation, dict) or set(mutation) != {"attempted", "may_have_changed"}
            or any(type(value) is not bool for value in mutation.values())):
        return response
    partial = dict(result)
    partial["ok"] = False
    worker_error = {"type": type(error).__name__, "message": str(error)}
    previous = partial.get("error")
    if isinstance(previous, dict) and isinstance(previous.get("type"), str) and isinstance(previous.get("message"), str):
        partial["error"] = dict(previous, worker_error=worker_error)
    else:
        partial["error"] = worker_error
    try:
        validate_operation_result(operation, partial)
    except Exception:
        # Invalid postflight fields cannot erase the trusted two-boolean boundary.
        partial = {"ok": False, "action": operation, "mutation": dict(mutation), "error": partial["error"]}
    response["result"] = partial
    return response


def _preserve_preference_receipt(response, operation, result, error):
    """Keep only this request's trusted two-boolean preference mutation boundary."""
    if (operation not in (
            'document.annotation-font-set', 'document.display-option-set', 'document.drafting-standard-set',
            'document.detailing-line-option-set', 'document.detailing-part-slot-option-set',
            'document.detailing-assembly-option-set',
    )
            or not isinstance(result, dict) or result.get('action') != operation):
        return response
    mutation = result.get('mutation')
    if (not isinstance(mutation, dict) or set(mutation) != {'attempted','may_have_changed'}
            or any(type(value) is not bool for value in mutation.values())):
        return response
    partial = dict(result, ok=False, mutation=dict(mutation))
    detail = {'type': type(error).__name__, 'message': str(error)}
    previous = partial.get('error')
    if isinstance(previous, dict) and isinstance(previous.get('type'), str) and isinstance(previous.get('message'), str):
        partial['error'] = dict(previous, worker_error=detail)
    else:
        partial['error'] = detail
    try:
        validate_operation_result(operation, partial)
    except Exception:
        partial = {'ok':False, 'action':operation, 'mutation':dict(mutation), 'error':partial['error']}
    response['result'] = partial
    return response


def _preserve_table_or_detail_receipt(response, operation, result, error):
    """Retain this request's trusted table or drawing mutation after a worker late fault."""
    if (operation == REVISION_PRINT and isinstance(result, dict) and result.get("action") == operation
            and type(result.get("print_attempted")) is bool):
        partial = dict(result, ok=False)
        partial.setdefault("error", {"type": type(error).__name__, "message": _safe_error_text(error)})
        try:
            validate_operation_result(operation, partial)
        except Exception:
            partial = {"ok": False, "action": operation, "print_attempted": result["print_attempted"],
                       "error": partial["error"]}
        response["result"] = partial
        return response
    if operation in drawing_sheet_edits.WRITES:
        partial = drawing_sheet_edits.preserve_failure(operation, result, error)
        if partial is not None:
            validate_operation_result(operation, partial)
            response["result"] = partial
        return response
    if (operation not in (*TABLE_WRITE_OPERATIONS, *DRAWING_INSTANCE_WRITES, "drawing.bom.insert", "drawing.bom.edit",
                          "drawing.detail-create", "drawing.section-create", "drawing.detail-label-set",
                          "drawing.sheet.activate")
            or not isinstance(result, dict)
            or type(result.get("action")) is not str or result["action"] != operation):
        return response
    mutation = result.get("mutation")
    keys = {"attempted", "may_have_changed"}
    if operation == "drawing.bom.insert":
        keys.add("annotation_returned")
    if (not isinstance(mutation, dict) or set(mutation) != keys
            or any(type(value) is not bool for value in mutation.values())):
        return response
    if operation == "drawing.sheet.activate" and mutation["attempted"] != mutation["may_have_changed"]:
        return response
    partial = dict(result)
    partial["ok"] = False
    partial["mutation"] = dict(mutation)
    if operation in ("drawing.detail-create", "drawing.section-create", "drawing.detail-label-set"):
        partial["verified"] = False
    worker_error = {"type": type(error).__name__, "message": _safe_error_text(error)}
    previous = result.get("error")
    if (result.get("ok") is False and isinstance(previous, dict)
            and isinstance(previous.get("type"), str) and isinstance(previous.get("message"), str)):
        partial["error"] = {"type": _safe_error_text(previous["type"]),
                            "message": _safe_error_text(previous["message"]), "worker_error": worker_error}
    else:
        partial["error"] = worker_error
    try:
        validate_operation_result(operation, partial)
    except Exception:
        partial = {"ok": False, "action": operation, "mutation": dict(mutation), "error": partial["error"]}
    response["result"] = partial
    return response


def _preserve_link_receipt(response, result, error):
    if not isinstance(result, dict) or result.get("action") != "sketch.link-diameter":
        return
    detail = dict(type=type(error).__name__, message=_safe_error_text(error))
    partial = dict(result, ok=False, error=result.get("error") or detail)
    cleanup = result.get("cleanup_errors")
    warnings = [s for s in cleanup if isinstance(s, str)] if isinstance(cleanup, list) else []
    partial["cleanup_errors"] = warnings + ["worker: " + detail["message"]]
    try:
        validate_operation_result("sketch.link-diameter", partial)
    except Exception:
        pairs = result.get("added_pairs")
        partial = dict(ok=False, action="sketch.link-diameter", error=detail, attempted=True,
                       may_have_changed=True, setter_attempted=result.get("setter_attempted") is not False,
                       added_pairs=pairs if type(pairs) is int and 0 <= pairs <= 15 else 0,
                       cleanup_errors=warnings + ["worker: incomplete mutation evidence"])
    response["result"] = partial


def _preserve_circle_worker_receipt(response, request, result, error, documents):
    """Postflight cannot undo an attempted dimension write or grant edit authority."""
    operation = request["operation"]
    if (operation not in (circle_position.CREATE, circle_position.MOVE)
            or not isinstance(result, dict) or result.get("action") != operation
            or result.get("modification_may_have_happened") is not True):
        return
    sketch_id = request["parameters"]["sketch_id"]
    documents.revoke_circle_position(request["document_id"], sketch_id)
    detail = {"type": type(error).__name__, "message": _safe_error_text(error)}
    previous = result.get("error")
    if (isinstance(previous, dict) and isinstance(previous.get("type"), str)
            and isinstance(previous.get("message"), str)):
        detail = {"type": _safe_error_text(previous["type"]),
                  "message": _safe_error_text(previous["message"]), "worker_error": detail}
    partial = dict(result, ok=False, error=detail)
    try:
        validate_operation_result(operation, partial)
    except Exception:
        # A malformed descriptor must not erase the mutation boundary.
        partial = dict(ok=False, action=operation, sketch_id=sketch_id,
                       modification_may_have_happened=True, error=detail)
        for key in ("created", "cleanup_errors", "native_status"):
            if key in result:
                candidate = dict(partial, **{key: result[key]})
                try:
                    validate_operation_result(operation, candidate)
                except Exception:
                    continue
                partial = candidate
    response["result"] = partial


def _preserve_profile_feature_worker_receipt(response, request, result, error):
    """Retain the profile-feature mutation boundary after a worker postflight fault."""
    operation = request["operation"]
    profile_features = {
        "feature.sweep": ("SweepFinalizationFailed", "path_sketch_id"),
        "feature.sweep-cut": ("SweepCutFinalizationFailed", "path_sketch_id"),
        "feature.loft": ("LoftFinalizationFailed", "end_sketch_id"),
        "feature.sheet-metal-base-flange": ("SheetMetalFinalizationFailed", None),
        WELDMENT_OPERATION: ("WeldmentFinalizationFailed", None),
    }
    if (operation not in profile_features or not isinstance(result, dict)
            or type(result.get("action")) is not str or result["action"] != operation):
        return
    mutation = result.get("mutation")
    if (not isinstance(mutation, dict)
            or set(mutation) != {"attempted", "creation_returned", "may_have_changed"}
            or any(type(value) is not bool for value in mutation.values())):
        return

    error_type, second_sketch = profile_features[operation]
    detail = {"type": error_type, "message": _safe_error_text(error)}
    previous = result.get("error")
    if (result.get("ok") is False and isinstance(previous, dict)
            and isinstance(previous.get("type"), str) and isinstance(previous.get("message"), str)):
        detail = {key: _safe_error_text(previous[key]) for key in ("type", "message", "stage")
                  if isinstance(previous.get(key), str)}
    cleanup = {"stage": "worker-postflight", "error": _safe_error_text(error)}

    # Source IDs are required on profile-feature failures. Use the original request's
    # validated IDs if optional observation data cannot be carried to the wire.
    parameters = request["parameters"]
    minimum = {"ok": False, "action": operation, "mutation": dict(mutation), "error": detail,
               "cleanup_errors": [cleanup]}
    if operation != WELDMENT_OPERATION:
        minimum["sketch_id"] = parameters.get("sketch_id")
    if second_sketch is not None:
        minimum[second_sketch] = parameters.get(second_sketch)
    partial = dict(result, ok=False, mutation=dict(mutation), error=detail)
    try:
        partial["cleanup_errors"] = [*result["cleanup_errors"], cleanup]
        # Result validation also enforces finite, UTF-8 encodable JSON.
        validate_operation_result(operation, partial)
    except Exception:
        partial = minimum
    response["result"] = partial


def _preserve_mate_mutation_receipt(response, operation, result, error):
    from .assembly_mate_operations import new_mutation

    mutation = new_mutation(operation)
    success_field = "creation_returned" if operation == ASSEMBLY_MATE_CREATE else "native_succeeded"
    first = None
    if isinstance(result, dict):
        recorded = result.get("mutation")
        if (isinstance(recorded, dict) and set(recorded) == set(mutation)
                and all(type(value) is bool for value in recorded.values())
                and recorded["attempted"] is recorded["may_have_changed"]
                and (not recorded[success_field] or recorded["attempted"])):
            mutation = dict(recorded)
        else:
            # A returned result with a malformed boundary cannot prove no edit.
            mutation.update(attempted=True, may_have_changed=True)
        recorded_error = result.get("error")
        if (isinstance(recorded_error, dict) and isinstance(recorded_error.get("type"), str)
                and isinstance(recorded_error.get("message"), str)):
            first = {key: _safe_error_text(recorded_error[key]) for key in ("type", "message")}
    late = {"type": response["error"]["code"], "message": _safe_error_text(error)}
    detail = dict(first, worker_error=late) if first is not None else late
    partial = dict(ok=False, action=operation, mutation=mutation, error=detail)
    if operation != ASSEMBLY_MATE_CREATE:
        cleanup = result.get("cleanup_errors") if isinstance(result, dict) else None
        partial["cleanup_errors"] = [
            {key: _safe_error_text(row[key]) for key in ("type", "message")}
            for row in cleanup if isinstance(row, dict)
            and all(isinstance(row.get(key), str) for key in ("type", "message"))
        ] if isinstance(cleanup, list) else []
    response["result"] = partial


# Operations without a dedicated worker failure receipt. Keep the
# fields required on refusal plus explicit correlation and mutation evidence.
_RESTORE_FIELDS = {
    **dict.fromkeys(("feature.move-face", "feature.set-move-face", "feature.verify-move-face"),
                    ("selection_released", "rebuilt", "final_update_stamp")),
    **dict.fromkeys(("feature.set-cut-end", "feature.verify-cut-end"),
                    ("feature_id", "face_id", "initial_update_stamp", "offset_mm", "session_id",
                     "end_condition", "rebuilt", "final_update_stamp")),
    "feature.fillet-edges": ("feature_id", "rebuilt"),
    "feature.radial-pattern": ("rebuilt",),
    "feature.verify-radial-pattern": ("feature_id",),
    "feature.guided-loft": ("session_id", "target_body_index", "target_reference_sha256"),
    "document.edit-loft": ("session_id",),
    "document.set-equation": ("session_id",),
    "document.set-curve": ("session_id", "restored"),
    "dimension.set": ("value_mm", "point_distance", "rebuilt", "native_status"),
    "document.preview-experiment": ("session_id", "request_sha256", "completed", "cleanup_errors",
                                    "activation", "save_attempted", "api_saved", "save_errors", "save_warnings",
                                    "copy_attempted", "discarded", "source_unchanged"),
    "document.apply-experiment": ("session_id", "request_sha256", "completed", "cleanup_errors",
                                  "ticket_consumed", "attempted", "may_have_changed"),
}


def _restore_text(text):
    # COM exceptions can include a local snapshot path or a preview token.
    text = _safe_error_text(text)
    if re.search(r"[/\\]|xp-[0-9a-f]{32}|l-[a-z0-9]{12}", text):
        return "private diagnostic omitted"
    return text


def _preserve_document_restore_receipt(response, request, result):
    """Keep only verified native write evidence when the owned host must retire."""
    op = request["operation"]
    if op not in ("document.property-add", "document.property-set", "document.property-delete",
                  "document.units-set", "document.summary-set", "document.save"):
        return
    late = response["error"]
    late["message"] = "could not restore SOLIDWORKS CommandInProgress; explicit daemon restart is required"
    if not isinstance(result, dict) or result.get("session_id") != (request.get("session_id") or DEFAULT_SESSION_ID):
        return
    try:
        validate_operation_result(op, result)
        target = request.get("document_id")
        observed = result.get("document", {}).get("document_id")
        if target not in (None, "active") and observed is not None and observed != target:
            return
        error = dict(type=late["code"], message=late["message"])
        if "error" in result:
            first = result["error"]
            error = dict(type=_restore_text(first["type"]), message=_restore_text(first["message"]),
                         worker_error=error)
        partial = dict(action=op, ok=False, session_id=result["session_id"], error=error)
        if op == "document.save":
            if result["ok"] and (not result["api_saved"] or result["save_errors"]):
                return
            for key in ("api_saved", "save_errors", "save_error_names", "save_warnings", "save_warning_names"):
                if key in result:
                    partial[key] = result[key]
            if "api_saved" in result or result.get("error", {}).get("save_attempted") is True:
                error.update(save_attempted=True, may_have_changed=True)
        else:
            mutation = result["mutation"]
            if (mutation["attempted"] != mutation["may_have_changed"]
                    or ("changed" in result and result["changed"] != mutation["attempted"])):
                return
            for key in ("mutation", "changed", "name", "scope", "configuration", "field"):
                if key in result:
                    partial[key] = result[key]
        if result.get("warnings"):
            partial["warnings"] = [dict(code=row["code"], message=_restore_text(row["message"]))
                                   for row in result["warnings"]]
        validate_operation_result(op, partial)
        json.dumps(partial, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except Exception:
        # Never interrupt retirement or manufacture a zero-write result.
        return
    response["result"] = partial


def _preserve_restore_receipt(response, request, result):
    """Preserve the native boundary without publishing new handles or a trial ticket."""
    from ..reply_contracts import CONTRACTS
    from ..result_schemas import operation_result_schema

    op = request["operation"]
    if op not in _RESTORE_FIELDS or (op == "dimension.set" and "from_distance_mm" not in request["parameters"]):
        return
    late = response["error"]
    late["message"] = "could not restore SOLIDWORKS CommandInProgress; explicit daemon restart is required"
    if not isinstance(result, dict) or result.get("action") != op or type(result.get("ok")) is not bool:
        return
    try:
        if ("document" in result and result["document"]["document_id"] != request["document_id"]
                or "session_id" in result and result["session_id"] != request["session_id"]):
            return
        if result.get("ok") is True:
            # A forged success with all write flags false must not turn into
            # a credible no-write refusal when we change its status.
            CONTRACTS[op].validate_reply(op, _success_response(request["request_id"], result), request)
        keys = (*operation_result_schema(op)["required"], *_RESTORE_FIELDS[op])
        partial = {key: result[key] for key in keys if key in result}
        if op == "feature.fillet-edges" and "feature_id" not in request["parameters"]:
            partial.pop("feature_id", None)
        if "completed" in partial:
            partial["completed"] = [_restore_text(step) for step in partial["completed"]]
        error = dict(type=late["code"], message=late["message"])
        if "error" in result:
            first = result["error"]
            error = dict(type=_restore_text(first["type"]), message=_restore_text(first["message"]),
                         worker_error=error)
        partial.update(ok=False, error=error)
        if "cleanup_errors" in partial:
            partial["cleanup_errors"] = [
                {key: _restore_text(value) for key, value in row.items()}
                if isinstance(row, dict) else _restore_text(row) for row in partial["cleanup_errors"]
            ]
        candidate = dict(response, result=partial)
        json.dumps(candidate, ensure_ascii=False, allow_nan=False).encode("utf-8")
        CONTRACTS[op].validate_reply(op, candidate, request)
    except Exception:
        # Invalid evidence must not obstruct worker retirement or manufacture a no-write claim.
        return
    response["result"] = partial


def _success_response(
    request_id: str, result: Any, *, duration_ms: float = 0.0
) -> Dict[str, Any]:
    return {
        "api_version": PROTOCOL_VERSION,
        "request_id": request_id,
        "success": True,
        "duration_ms": duration_ms,
        "result": result,
    }


def validate_request(request: Any) -> Dict[str, Any]:
    if not isinstance(request, dict):
        raise ValueError("request must be a JSON object")
    try:
        json.dumps(request, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, RecursionError, UnicodeError) as exc:
        raise ValueError("request must be finite UTF-8 JSON") from exc
    if request.get("api_version") != PROTOCOL_VERSION:
        raise ValueError("unsupported api_version")
    allowed_fields = {
        "api_version",
        "request_id",
        "session_id",
        "document_id",
        "expected_update_stamp",
        "lease_id",
        "operation",
        "parameters",
        "timeout_ms",
    }
    unexpected = sorted(set(request) - allowed_fields)
    if unexpected:
        raise ValueError(f"unsupported request fields: {', '.join(unexpected)}")
    for name in ("request_id", "operation"):
        if not isinstance(request.get(name), str) or not request[name]:
            raise ValueError(f"{name} must be a non-empty string")
    if len(request["request_id"]) > 128:
        raise ValueError("request_id must not exceed 128 characters")
    if not isinstance(request.get("parameters"), dict):
        raise ValueError("parameters must be an object")
    session_id = request.get("session_id")
    if session_id is not None and (
        not isinstance(session_id, str) or not session_id
    ):
        raise ValueError("session_id must be a non-empty string when provided")
    document_id = request.get("document_id")
    if document_id is not None and (
        not isinstance(document_id, str)
        or (
            document_id != "active"
            and DOCUMENT_ID_PATTERN.fullmatch(document_id) is None
        )
    ):
        raise ValueError("document_id must be a d-... ID or 'active'")
    expected_update_stamp = request.get("expected_update_stamp")
    if expected_update_stamp is not None and (
        not isinstance(expected_update_stamp, int)
        or isinstance(expected_update_stamp, bool)
    ):
        raise ValueError("expected_update_stamp must be an integer when provided")
    if (
        expected_update_stamp is not None
        and request["operation"] not in UPDATE_STAMP_OPERATIONS
    ):
        raise ValueError(
            "expected_update_stamp is not supported for "
            f"{request['operation']}"
        )
    lease_id = request.get("lease_id")
    if lease_id is not None and (
        not isinstance(lease_id, str) or LEASE_ID_PATTERN.fullmatch(lease_id) is None
    ):
        raise ValueError("lease_id must be an l-... lease token")
    if lease_id is not None and request["operation"] not in LEASE_TOKEN_OPERATIONS:
        raise ValueError(f"lease_id is not supported for {request['operation']}")
    timeout_ms = request.get("timeout_ms", 600000)
    if (
        not isinstance(timeout_ms, int)
        or isinstance(timeout_ms, bool)
        or not 1 <= timeout_ms <= threading.TIMEOUT_MAX * 1000
    ):
        raise ValueError(
            "timeout_ms must be a positive integer within platform timer limits"
        )
    request["timeout_ms"] = timeout_ms
    validate_operation_request(
        request["operation"],
        request["parameters"],
        document_id=document_id,
        expected_update_stamp=expected_update_stamp,
        lease_id=lease_id,
    )
    return request


def _describe_app(
    app: Any, startup_wait_seconds: float, *, owned_by_daemon: bool
) -> Dict[str, Any]:
    revision = str(_com_value(app, "RevisionNumber"))
    return {
        "revision": revision,
        "solidworks_revision": revision,
        "language": str(_com_value(app, "GetCurrentLanguage")),
        "process_id": int(_com_value(app, "GetProcessID")),
        "visible": bool(_com_value(app, "Visible")),
        "startup_wait_seconds": startup_wait_seconds,
        "owned_by_daemon": owned_by_daemon,
        "shared_interactive": not owned_by_daemon,
    }


def configure_resident_app(app: Any, *, visible: bool) -> None:
    """Select the official foreground or background resident lifetime mode."""

    if visible:
        app.UserControl = True
        app.Visible = True
    else:
        app.UserControlBackground = True
        app.Visible = False


def _selected_app(client, pid):
    """Resolve only the confirmed process, without activating a COM class."""
    import pythoncom

    table = pythoncom.GetRunningObjectTable()
    context = pythoncom.CreateBindCtx(0)
    entries = table.EnumRunning()
    matches = []
    for _ in range(4096):
        batch = entries.Next(1)
        if not batch:
            break
        if batch[0].GetDisplayName(context, None) == f"SolidWorks_PID_{pid}":
            matches.append(batch[0])
    else:
        raise ExistingHostNotFound("Incomplete running object enumeration")
    if len(matches) != 1:
        raise ExistingHostNotFound("Selected SOLIDWORKS PID is unavailable or ambiguous")
    dispatch = table.GetObject(matches[0]).QueryInterface(pythoncom.IID_IDispatch)
    app = client.Dispatch(dispatch)
    if _com_value(app, "GetProcessID") != pid:
        raise ExistingHostNotFound("Selected SOLIDWORKS PID changed")
    return app


def acquire_resident_app(
    com_client: Any,
    *,
    visible: bool,
    attach_existing: bool = False,
    target_pid=None,
) -> tuple[Any, bool]:
    """Create an owned instance, or explicitly attach to a user instance."""

    if target_pid is not None:
        if not attach_existing or type(target_pid) is not int or target_pid <= 0:
            raise ValueError("Invalid interactive target")
        try:
            active = com_client.GetActiveObject(PROG_ID)
            if _com_value(active, "GetProcessID") == target_pid:
                return active, False
        except Exception:
            pass
        return _selected_app(com_client, target_pid), False

    try:
        app = com_client.GetActiveObject(PROG_ID)
    except Exception:
        if attach_existing:
            raise ExistingHostNotFound(
                "--attach-existing requires an already running SOLIDWORKS instance"
            )
        # The host runtime must keep this single activation alive while its
        # class factory registers. A failed activation cannot reliably be
        # recovered via ROT in Wine, and retrying can launch a second host.
        app = com_client.DispatchEx(PROG_ID)
        configure_resident_app(app, visible=visible)
        return app, True
    if not attach_existing:
        raise ExistingHostRequiresAttach(
            "SOLIDWORKS is already running; close it or restart with "
            "'swcli daemon start --attach-existing'"
        )
    return app, False


def _host_disconnected_error(exc: BaseException) -> Dict[str, str]:
    return {
        "code": "HostDisconnected",
        "message": _safe_error_text(
            f"SOLIDWORKS COM host is no longer available: {exc}"
        ),
    }


def _wait_for_worker_request(
    request_queue: Any,
    lifecycle_queue: Any,
    app: Any,
    *,
    probe_interval_seconds: float = HOST_PROBE_INTERVAL_SECONDS,
    failure_limit: int = HOST_PROBE_FAILURE_LIMIT,
) -> Any:
    """Wait for work while probing COM from the worker's owning STA thread."""

    consecutive_failures = 0
    while True:
        try:
            return request_queue.get(timeout=probe_interval_seconds)
        except queue.Empty:
            try:
                _com_value(app, "RevisionNumber")
            except Exception as exc:
                hresult = _com_hresult(exc)
                if hresult in TRANSIENT_COM_HRESULTS:
                    consecutive_failures = 0
                    continue
                consecutive_failures += 1
                if (
                    hresult not in DISCONNECTED_COM_HRESULTS
                    and consecutive_failures < failure_limit
                ):
                    continue
                lifecycle_queue.put(
                    {
                        "event": "host-disconnected",
                        "error": _host_disconnected_error(exc),
                    }
                )
                return None
            else:
                consecutive_failures = 0


def _preserve_step_receipt(response, request, result, exc):
    """Keep trusted mutation/first-error evidence after worker postflight fails."""
    if (request["operation"] != "document.export" or not request["parameters"].get("step_protocol")
            or not isinstance(result, dict) or not isinstance(result.get("mutation"), dict)
            or set(result["mutation"]) != {"attempted", "may_have_changed"}
            or any(type(value) is not bool for value in result["mutation"].values())):
        return False
    receipt = deepcopy(result)
    receipt["ok"] = False
    error = receipt.get("error")
    if not isinstance(error, dict) or not isinstance(error.get("type"), str) or not isinstance(error.get("message"), str):
        receipt["error"] = {"type": type(exc).__name__, "message": str(exc)}
    warning = {"code": "step-worker-postflight-failed", "message": type(exc).__name__ + ": " + str(exc)}
    receipt["warnings"] = (receipt.get("warnings") if isinstance(receipt.get("warnings"), list) else []) + [warning]
    try:
        validate_operation_result("document.export", receipt)
    except Exception:
        # An invalid result cannot erase the trusted mutation boundary or first
        # native error. Retain each additional field only if its schema permits.
        minimum = {"ok": False, "action": "document.export", "mutation": receipt["mutation"],
                   "error": receipt["error"], "warnings": [warning]}
        for field in ("output", "api_saved", "save_attempted", "save_errors", "save_warnings", "finalization_error",
                      "step_preferences", "preference_restore_errors", "step_output", "step_normalization", "document", "artifact"):
            if field in receipt:
                candidate = {**minimum, field: receipt[field]}
                try:
                    validate_operation_result("document.export", candidate)
                except Exception:
                    continue
                minimum = candidate
        receipt = minimum
    response["result"] = receipt
    return True


def _process_created(handle: Any) -> int:
    """Use the unrounded Windows FILETIME, not a datetime or a PID alone."""
    import ctypes as c
    from ctypes import wintypes as w

    times = c.WinDLL("kernel32", use_last_error=True).GetProcessTimes
    times.argtypes = [w.HANDLE] + [c.POINTER(w.FILETIME)] * 4
    times.restype = w.BOOL
    records = [w.FILETIME() for _ in range(4)]
    if not times(int(handle), *(c.byref(record) for record in records)):
        raise c.WinError(c.get_last_error())
    return (records[0].dwHighDateTime << 32) | records[0].dwLowDateTime


def _owned_creation_time(app: Any, pid: int) -> Optional[int]:
    """Confirm the COM server is still bound while sampling its process."""
    try:
        if not hasattr(app, "_oleobj_"):
            return None
        import win32api
        import win32con

        handle = win32api.OpenProcess(win32con.PROCESS_QUERY_INFORMATION, False, pid)
        try:
            created = _process_created(handle)
            observed = _com_value(app, "GetProcessID")
            if type(observed) is int and observed == pid:
                return created
        finally:
            handle.Close()
    except Exception:
        # Missing native facilities or permissions disable forced cleanup only.
        return None
    return None


def _retain_owned_process(pid: int, created: Optional[int]) -> Any:
    if type(created) is not int or created <= 0 or type(pid) is not int or pid <= 0:
        return None
    try:
        import win32api
        import win32con

        access = win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_TERMINATE | win32con.SYNCHRONIZE
        handle = win32api.OpenProcess(access, False, pid)
        try:
            if _process_created(handle) == created:
                return pid, handle
        except Exception:
            handle.Close()
            raise
        handle.Close()
    except Exception:
        return None
    return None


def _end_owned_process(binding: Any, pid: int) -> None:
    if binding is None or type(pid) is not int or binding[0] != pid:
        raise RuntimeError("no verified process handle")
    import win32api
    import win32event

    handle = binding[1]
    status = win32event.WaitForSingleObject(handle, 0)
    if status == win32event.WAIT_TIMEOUT:
        # Terminate only this process, never a new occupant of the PID.
        win32api.TerminateProcess(handle, 1)
        status = win32event.WaitForSingleObject(handle, 5000)
    if status != win32event.WAIT_OBJECT_0:
        raise RuntimeError("owned process exit was not confirmed")


def _host_documents_empty(app: Any) -> bool:
    """A hidden document can remain open without an active window."""
    if _com_value(app, "ActiveDoc") is not None:
        return False
    count = _com_value(app, "GetDocumentCount")
    if type(count) is not int or count != 0:
        return False
    documents = _com_value(app, "GetDocuments")
    return documents is None or (type(documents) in (tuple, list) and not documents)


_TRIAL_OPERATIONS = (*experiments.OPERATIONS, parametric_edits.PREVIEW, parametric_edits.APPLY)


def _worker_reply(response, *, command_failed: bool, trial_failed: bool):
    """Retirement must travel with the reply, ahead of the separate status event."""
    if not (command_failed or trial_failed):
        return response
    if not trial_failed and (response.get("error") or {}).get("code") == "NativeCommandRestoreFailed":
        # This public error is already a synchronous terminal signal. Preserve
        # its existing owned/attached recovery policy and operation contract.
        return response
    if response["success"]:
        # Some adapters have a separate restore flag and no primary error.
        response = dict(response, success=False, error={
            "code": "WorkerRetired",
            "message": "The original host state could not be confirmed. Inspect SOLIDWORKS.",
        })
    return dict(response, _worker_retirement="experiment" if trial_failed else "command")


def _worker_main(
    request_queue: Any,
    response_queue: Any,
    lifecycle_queue: Any,
    visible: bool,
    startup_timeout_seconds: float,
    attach_existing: bool,
    target_pid=None,
) -> None:
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    app = None
    owned_by_daemon = False
    documents = None
    try:
        app, owned_by_daemon = acquire_resident_app(
            win32com.client,
            visible=visible,
            attach_existing=attach_existing, target_pid=target_pid,
        )
        acquired_pid = int(_com_value(app, "GetProcessID"))
        lifecycle_queue.put(
            {
                "ok": True,
                "phase": "host-acquired",
                "owned_created": _owned_creation_time(app, acquired_pid) if owned_by_daemon else None,
                "host": {
                    "process_id": acquired_pid,
                    "owned_by_daemon": owned_by_daemon,
                },
            }
        )
        waited = wait_windows_host_ready(
            app, timeout_seconds=startup_timeout_seconds
        )
        from ..hosts.windows_stl_options import configure_calibration_host
        configure_calibration_host(app, owned=owned_by_daemon)
        documents = DocumentRegistry(app)
        if owned_by_daemon is True and visible is False and not attach_existing:
            documents.subtract_owner = app
            documents.experiment_owner = (app, acquired_pid)
        lifecycle_queue.put(
            {
                "ok": True,
                "phase": "ready",
                "host": _describe_app(app, waited, owned_by_daemon=owned_by_daemon),
            }
        )

        while True:
            request = _wait_for_worker_request(request_queue, lifecycle_queue, app)
            if request is None:
                break
            started_at = time.monotonic()
            request_id = str(request["request_id"])
            command_state_failed = False
            result = None  # Never reuse a previous request's mutation receipt.
            try:
                try:
                    _com_value(app, "RevisionNumber")
                except Exception as exc:
                    if _com_hresult(exc) in TRANSIENT_COM_HRESULTS:
                        response_queue.put(
                            _error_response(
                                request_id,
                                "HostBusy",
                                f"SOLIDWORKS temporarily rejected the host probe; the operation was not dispatched: {exc}",
                            )
                        )
                        continue
                    error = _host_disconnected_error(exc)
                    response_queue.put(
                        _error_response(
                            request_id,
                            error["code"],
                            error["message"],
                        )
                    )
                    lifecycle_queue.put(
                        {"event": "host-disconnected", "error": error}
                    )
                    break
                if request["operation"] == "__daemon.shutdown__":
                    # Only an owned host will exit with the worker. Shared
                    # user documents must neither block detaching nor be closed.
                    if owned_by_daemon and not _host_documents_empty(app):
                        response_queue.put(
                            _error_response(
                                request_id,
                                "ActiveDocument",
                                "refusing to stop swclid while documents may still be open",
                            )
                        )
                        continue
                    response_queue.put(
                        _success_response(request_id, {"stopping": True})
                    )
                    break
                with trace_native_request(request_id, str(request["operation"])):
                    point_edit = request["operation"] == "dimension.set" and "from_distance_mm" in request["parameters"]
                    if (request["operation"] == "sketch.constrain" or point_edit) and (not owned_by_daemon or visible):
                        raise ValueError("sketch constraints require a daemon-owned hidden worker")
                    creates_dimensions = (request["operation"] == "sketch.dimension-pitch" or (
                        request["operation"] == "sketch.link-diameter" and request["parameters"].get("mode") == "create"))
                    if creates_dimensions and (not owned_by_daemon or visible):
                        raise ValueError("creating linked dimensions requires a daemon-owned hidden worker")
                    if request["operation"] == "feature.sweep-cut" and (not owned_by_daemon or visible):
                        raise ValueError("sweep cut requires a daemon-owned hidden worker")
                    if request["operation"] in circle_position.OPERATIONS:
                        from ..hosts.windows_positioned_hole import require_position_host
                        require_position_host(app, owned=owned_by_daemon, visible=visible)
                    if request["operation"] in ("assembly.targets.list", "assembly.targets.validate"):
                        from .assembly_target_operations import prepare_request
                        prepare_request(app, str(request["operation"]), dict(request["parameters"]),
                            documents=documents, session_id=str(request.get("session_id") or DEFAULT_SESSION_ID),
                            document_id=request.get("document_id"), expected_update_stamp=request.get("expected_update_stamp"),
                            lease_id=request.get("lease_id"))
                    if request["operation"] in (*ASSEMBLY_MATE_OPERATIONS, *assembly_pose.OPERATIONS):
                        from .assembly_mate_operations import prepare_request as prepare_mate_request
                        prepare_mate_request(app, dict(request["parameters"]), documents=documents,
                            session_id=str(request.get("session_id") or DEFAULT_SESSION_ID),
                            document_id=request.get("document_id"), expected_update_stamp=request.get("expected_update_stamp"),
                            lease_id=request.get("lease_id"), operation=request["operation"])
                    if request["operation"] in (*drawing_view.OPERATIONS, *projected_view.OPERATIONS, *drawing_dimension.OPERATIONS):
                        from ..hosts.windows_document_preferences_guard import require_native_windows
                        require_native_windows()
                        if not owned_by_daemon or visible:
                            raise ValueError("drawing views require a daemon-owned hidden worker")
                    track_view = owned_by_daemon and not visible and request["operation"] not in (
                        drawing_view.POSITION, *drawing_view.EDITS, drawing_dimension.PREFLIGHT)
                    if track_view:
                        view_state = view_generation.pending(getattr(documents, "view_generation", None), request)
                        if request["operation"] != drawing_view.INSERT:
                            documents.view_generation = None
                    track_pose = owned_by_daemon and not visible and request["operation"] not in (*assembly_pose.OPERATIONS, drawing_dimension.PREFLIGHT)
                    if track_pose:
                        generation = pose_generation.pending(getattr(documents, "pose_generation", None), request)
                        documents.pose_generation = None
                    with native_api_sequence(app, enabled=owned_by_daemon and request["operation"] not in drawing_dimension.OPERATIONS), \
                            dimension_host(app, isolated=owned_by_daemon and not visible), \
                            pose_host(app, isolated=owned_by_daemon and not visible), \
                            step_host_scope(app, isolated=owned_by_daemon and not visible), \
                            open_modes_host_scope(owned_by_daemon):
                        result = execute_operation(
                            app,
                            str(request["operation"]),
                            dict(request["parameters"]),
                            documents=documents,
                            session_id=str(
                                request.get("session_id") or DEFAULT_SESSION_ID
                            ),
                            document_id=request.get("document_id"),
                            expected_update_stamp=request.get("expected_update_stamp"),
                            lease_id=request.get("lease_id"),
                        )
                        if request["operation"] in ("sketch.constrain", "sketch.edit-segment", "sketch.link-diameter", "sketch.set-pitch", "sketch.dimension-pitch", "sketch.set-grid"):
                            command_state_failed = bool(result["cleanup_errors"])
                        if request["operation"] == drawing_dimension.CREATE:
                            command_state_failed = any(e.startswith("restore-prompt:") for e in result["cleanup_errors"])
                        if request["operation"] == circle_position.CREATE:
                            command_state_failed = any(
                                item.get("stage") == "restore-prompt"
                                for item in result.get("cleanup_errors", ())
                            )
                command_state_failed = command_state_failed or bool(result.get("preference_restore_errors"))
                validate_operation_result(str(request["operation"]), result)
                if track_view:
                    documents.view_generation = view_generation.advance(view_state, request, result)
                if track_pose:
                    documents.pose_generation = pose_generation.advance(generation, request, result)
                preference_state = result.get("stl_preferences", {})
                if preference_state.get("mutation_attempted") and not preference_state.get("restored"):
                    # Preserve the first operation response, then retire this
                    # worker. Unknown global preferences cannot serve more CAD.
                    command_state_failed = True
                duration_ms = (time.monotonic() - started_at) * 1000.0
                if isinstance(result, dict) and not result.get("ok", True):
                    error = result.get("error") or {}
                    response = _error_response(
                        request_id,
                        str(error.get("type", "OperationFailed")),
                        str(error.get("message", "operation failed")),
                        duration_ms=duration_ms,
                    )
                    response["result"] = result
                else:
                    response = _success_response(
                        request_id, result, duration_ms=duration_ms
                    )
            except Exception as exc:
                command_state_failed = command_state_failed or isinstance(exc, NativeCommandRestoreFailed)
                code = type(exc).__name__
                if request["operation"] in ("assembly.targets.list", "assembly.targets.validate", *ASSEMBLY_MATE_OPERATIONS, *assembly_pose.OPERATIONS):
                    from .assembly_target_operations import error_code
                    code = error_code(exc)
                response = _error_response(
                    request_id,
                    code,
                    str(exc),
                    duration_ms=(time.monotonic() - started_at) * 1000.0,
                )
                from ..boolean_subtract import preserve_worker_receipt as preserve_subtract_receipt
                preserve_subtract_receipt(response, str(request["operation"]), result, exc)
                response = _preserve_tolerance_receipt(response, str(request["operation"]), result, exc)
                response = _preserve_option_receipt(response, str(request["operation"]), result, exc)
                response = _preserve_preference_receipt(response, str(request["operation"]), result, exc)
                response = _preserve_table_or_detail_receipt(response, str(request["operation"]), result, exc)
                if request["operation"] in projected_view.WRITES:
                    _preserve_mate_mutation_receipt(response, request["operation"], result, exc)
                    selection = result.get("selection_attempted") if isinstance(result, dict) else False
                    response["result"]["selection_attempted"] = (
                        selection if type(selection) is bool else True) or response["result"]["mutation"]["attempted"]
                if request["operation"] in drawing_view.WRITES:
                    documents.view_generation = None
                    _preserve_mate_mutation_receipt(response, request["operation"], result, exc)
                if request["operation"] in (*ASSEMBLY_MATE_MUTATIONS, assembly_pose.MOVE):
                    _preserve_mate_mutation_receipt(response, request["operation"], result, exc)
                if (request["operation"] == "document.font-scope-set"
                        and isinstance(result, dict)
                        and isinstance(result.get("mutation"), dict)
                        and set(result["mutation"]) == {"attempted", "may_have_changed"}
                        and all(type(value) is bool for value in result["mutation"].values())):
                    # Context restoration/validation can fail after native
                    # writes completed. Keep the first business error and the
                    # receipt; the transport error still signals host recovery.
                    result["ok"] = False
                    if "error" in result:
                        result.setdefault("warnings", []).append({
                            "code": "font-worker-postflight-failed", "message": str(exc)})
                    else:
                        result["error"] = {"type": type(exc).__name__, "message": str(exc)}
                    try:
                        validate_operation_result("document.font-scope-set", result)
                    except Exception:
                        # Even an invalid postflight payload cannot erase a
                        # trusted two-boolean mutation boundary.
                        result = {"ok": False, "action": "document.font-scope-set",
                                  "mutation": result["mutation"], "error": result["error"],
                                  "warnings": result.get("warnings", [])}
                    response["result"] = result
                if request["operation"] in ("document.image-quality", "document.image-quality-set") and isinstance(result, dict):
                    response["result"] = preserve_image_quality_finalization_failure(
                        str(request["operation"]), result, exc,
                        session_id=str(request.get("session_id") or DEFAULT_SESSION_ID))
                if request["operation"] == "sketch.edit-segment" and isinstance(result, dict):
                    from ..segment_edit import ALWAYS
                    keys = ALWAYS + ("ordinary_update_stamp", "force_rebuild_attempted", "force_rebuilt")
                    partial = {k: result[k] for k in keys if k in result}
                    partial.update(ok=False, action="sketch.edit-segment", error=result.get("error") or
                                   dict(type=type(exc).__name__, message=_safe_error_text(exc)))
                    partial["cleanup_errors"] = [*result.get("cleanup_errors", []), "finalize: " + _safe_error_text(exc)]
                    response["result"] = partial
                if request["operation"] == "sketch.link-diameter":
                    _preserve_link_receipt(response, result, exc)
                if request["operation"] in ("sketch.constrain", "sketch.set-pitch", "sketch.dimension-pitch", "sketch.set-grid") and isinstance(result, dict):
                    detail = dict(type=type(exc).__name__, message=_safe_error_text(exc))
                    response["result"] = dict(result, ok=False, error=result.get("error") or detail,
                                              cleanup_errors=[*result.get("cleanup_errors", []),
                                                              "worker: " + detail["message"]])
                if request["operation"] == "feature.lifecycle" and isinstance(result, dict):
                    from .feature_lifecycle import preserve_worker_error
                    preserve_worker_error(response, request, result, exc)
                if isinstance(exc, NativeCommandRestoreFailed):
                    _preserve_document_restore_receipt(response, request, result)
                    _preserve_restore_receipt(response, request, result)
                _preserve_circle_worker_receipt(response, request, result, exc, documents)
                _preserve_profile_feature_worker_receipt(response, request, result, exc)
                from ..reference_planes import OPERATIONS as plane_operations
                if request["operation"] in plane_operations:
                    from .reference_plane_operations import preserve_failure
                    response["result"] = preserve_failure(request["operation"], result, exc)
                if _preserve_step_receipt(response, request, result, exc):
                    command_state_failed = True
                elif request["operation"] in ("document.save-as", "document.export", "part.create-box") and isinstance(result, dict):
                    response["result"] = preserve_save_finalization_failure(
                        str(request["operation"]), result, exc,
                        session_id=str(request.get("session_id") or DEFAULT_SESSION_ID))
            response = _worker_reply(
                response, command_failed=command_state_failed,
                trial_failed=documents.experiment_restore_failed is True,
            )
            response_queue.put(response)
            if command_state_failed or documents.experiment_restore_failed is True:
                lifecycle_queue.put(
                    {"event": "host-disconnected", "error": response["error"]}
                )
                break
    except Exception as exc:
        lifecycle_queue.put(
            {"ok": False, "error": {"type": type(exc).__name__, "message": str(exc)}}
        )
    finally:
        if app is not None:
            try:
                if (owned_by_daemon and getattr(documents, "experiment_restore_failed", False) is not True
                        and _host_documents_empty(app)):
                    _com_value(app, "ExitApp")
            except Exception:
                pass
        pythoncom.CoUninitialize()


class WorkerManager:
    """Own one worker process and serialize all COM-bound requests through it."""

    def __init__(
        self,
        *,
        visible: bool = False,
        startup_timeout_seconds: float = 120.0,
        host_platform: str = "windows",
        attach_existing: bool = False,
        startup_reporter: Optional[Callable[[Dict[str, Any]], None]] = None,
        confirmed_target=None,
    ) -> None:
        self.visible = visible
        self.startup_timeout_seconds = validate_timeout(
            startup_timeout_seconds, name="startup timeout", margin=15
        )
        self.host_platform = host_platform
        self.attach_existing = attach_existing
        self.startup_reporter = startup_reporter
        self._context = multiprocessing.get_context("spawn")
        self._lock = threading.Lock()
        self._process: Optional[Any] = None
        self._owned_process = None
        self._request_queue: Optional[Any] = None
        self._response_queue: Optional[Any] = None
        self._lifecycle_queue: Optional[Any] = None
        self._request_cache: OrderedDict[
            str, tuple[str, Dict[str, Any], int]
        ] = OrderedDict()
        self._request_cache_bytes = 0
        self._recovery_required: Optional[Dict[str, str]] = None
        self._pending_shutdown_id: Optional[str] = None
        self._overdue_experiment: Optional[tuple[Optional[str], str]] = None
        self.host: Dict[str, Any] = {}
        self._stopping = False
        self._generation = 0
        if confirmed_target is None:
            self._start_worker()
        else:
            self._start_confirmed(*confirmed_target)

    def _start_confirmed(self, pid, verify):
        verify()
        self.attach_existing = True
        self._explicit_instance = True
        try:
            self._start_worker(target_pid=pid)
            if (self.host.get("process_id") != pid or self.host.get("owned_by_daemon") is not False
                    or self.host.get("shared_interactive") is not True or not self._process.is_alive()):
                raise WorkerStartupError("HostChanged", "SOLIDWORKS 实例与确认目标不符。")
            verify()
        except Exception:
            # An interactive target is never ours to terminate.
            self.host = {}
            self._terminate_worker()
            raise

    def reconnect_existing(self, pid, verify):
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("服务正忙，请稍后重新确认。")
        try:
            self._refresh_worker_state_locked()
            if (self._stopping or self._process is not None or self.host_platform != "windows"
                    or (self._recovery_required or {}).get("code") != "HostDisconnected"):
                raise RuntimeError("当前状态不允许重连，请查看服务状态。")
            self.startup_reporter = None
            self._start_confirmed(pid, verify)
            self._generation += 1
            self._recovery_required = None
        finally:
            self._lock.release()

    def _start_worker(self, *, target_pid=None) -> None:
        self._pending_shutdown_id = None
        self._overdue_experiment = None
        self._release_owned_process()
        self._request_queue = self._context.Queue()
        self._response_queue = self._context.Queue()
        self._lifecycle_queue = self._context.Queue()
        self._process = self._context.Process(
            target=_worker_main,
            args=(
                self._request_queue,
                self._response_queue,
                self._lifecycle_queue,
                self.visible,
                self.startup_timeout_seconds,
                self.attach_existing,
                target_pid,
            ),
            name="swclid-com-worker",
        )
        self._process.start()
        deadline = time.monotonic() + self.startup_timeout_seconds + 5.0
        while True:
            try:
                ready = self._lifecycle_queue.get(
                    timeout=max(0.0, deadline - time.monotonic())
                )
            except queue.Empty as exc:
                self._terminate_worker()
                raise TimeoutError("SOLIDWORKS worker startup timed out") from exc
            if not ready.get("ok"):
                self._terminate_worker()
                error = ready.get("error") or {}
                raise WorkerStartupError(
                    str(error.get("type", "WorkerStartupError")),
                    str(error.get("message", "SOLIDWORKS worker failed to start")),
                )
            self.host = dict(ready["host"])
            self.host["platform"] = self.host_platform
            if ready.get("phase") == "host-acquired":
                if self.host.get("owned_by_daemon") is True and not self.attach_existing:
                    self._owned_process = _retain_owned_process(self.host["process_id"], ready.get("owned_created"))
                if self.startup_reporter is not None:
                    try:
                        self.startup_reporter(dict(self.host))
                    except Exception:
                        self._release_owned_process()
                        raise
                continue
            if ready.get("phase") == "ready":
                return
            self._terminate_worker()
            raise WorkerStartupError(
                "InvalidStartupEvent",
                "SOLIDWORKS worker returned an unknown startup phase",
            )

    @staticmethod
    def _correlated(response: Any, request_id: str, *, shutdown: bool = False) -> bool:
        if (not isinstance(response, dict) or response.get("request_id") != request_id
                or type(response.get("success")) is not bool):
            return False
        if not response["success"]:
            error = response.get("error")
            return isinstance(error, dict) and isinstance(error.get("code"), str)
        result = response.get("result")
        if not isinstance(result, dict):
            return False
        if shutdown:
            return result.get("stopping") is True
        return "stopping" not in result

    def _uncorrelated_reply(self, request_id: str) -> Dict[str, Any]:
        # Neither associate the reply with this request nor let a later call
        # reach this queue. There may be uncommitted work in the original CAD.
        response = _error_response(
            request_id, "WorkerResponseMismatch",
            "Uncorrelated worker reply. Operation outcome unknown. Inspect SOLIDWORKS before restarting. Do not retry.",
        )
        self._recovery_required = dict(response["error"])
        self._terminate_worker(preserve_owned_host=True)
        return response

    def _settle_shutdown_locked(self) -> None:
        pending = getattr(self, "_pending_shutdown_id", None)
        if pending is None:
            return
        if self._process is None:
            self._pending_shutdown_id = None
            return
        try:
            late = self._response_queue.get_nowait()
        except queue.Empty:
            return
        self._pending_shutdown_id = None
        if not self._correlated(late, pending, shutdown=True):
            self._uncorrelated_reply(pending)
        elif late["success"]:
            self._stopping = True
        elif late["error"]["code"] == "HostDisconnected":
            self._recovery_required = dict(late["error"])
        # A confirmed refusal (e.g. ActiveDocument) leaves the worker usable.

    def _refresh_worker_state_locked(self) -> None:
        self._settle_shutdown_locked()
        if (self._recovery_required or {}).get("code") in {
            "OwnedHostRecoveryRequired", "ExperimentHostUncertain", "WorkerRetired", "WorkerResponseMismatch",
        }:
            # A late disconnect proves neither cleanup nor the retained CAD's exit.
            if self._process is not None and not self._process.is_alive():
                self._process.join(timeout=0.0)
                self._process = None
            return
        latest_disconnect: Optional[Dict[str, str]] = None
        lifecycle_queue = getattr(self, "_lifecycle_queue", None)
        if lifecycle_queue is not None:
            while True:
                try:
                    event = lifecycle_queue.get_nowait()
                except queue.Empty:
                    break
                if event.get("event") == "host-disconnected":
                    error = event.get("error") or {}
                    latest_disconnect = {
                        "code": str(error.get("code", "HostDisconnected")),
                        "message": str(
                            error.get(
                                "message", "SOLIDWORKS COM host disconnected"
                            )
                        ),
                    }
        if latest_disconnect is not None:
            self._recovery_required = latest_disconnect
            self.host = {}
            self._release_owned_process()

        if self._process is not None and not self._process.is_alive():
            self._process.join(timeout=0.0)
            self._process = None
            self.host = {}
            self._release_owned_process()
            if (self._recovery_required or {}).get("code") == "ExperimentRecoveryRequired":
                self._overdue_experiment = None
                self._recovery_required = {
                    "code": "ExperimentHostUncertain",
                    "message": "Worker exited during experiment recovery. Inspect SOLIDWORKS. Do not retry.",
                }
            if self._recovery_required is None:
                self._recovery_required = {
                    "code": "WorkerExited",
                    "message": (
                        "SOLIDWORKS COM worker exited unexpectedly; restart swclid "
                        "before issuing more commands"
                    ),
                }

    def _valid_experiment_inventory(self, response: Dict[str, Any]) -> bool:
        pending = self._overdue_experiment
        inventory = response.get("result")
        if pending is None or not isinstance(inventory, dict) or inventory.get("ok") is not True:
            return False
        try:
            validate_operation_result("document.list", inventory)
        except Exception:
            return False
        return inventory["session_id"] == pending[1] and inventory["count"] == len(inventory["documents"])

    def _resume_experiment_inspection(self, request: Dict[str, Any]) -> bool:
        """Called under the dispatch lock. Never give a late trial reply to the next RPC."""
        pending = getattr(self, "_overdue_experiment", None)
        if (pending is None or request.get("operation") != "document.list"
                or self._process is None or not self._process.is_alive()
                or (self._recovery_required or {}).get("code") != "ExperimentRecoveryRequired"):
            return False
        previous_id, session = pending
        if (request.get("session_id") or DEFAULT_SESSION_ID) != session:
            return False
        if previous_id is None:  # Already drained. A previous inspection failed.
            return True
        try:
            late = self._response_queue.get_nowait()
        except queue.Empty:
            return False
        # Discard the body (including any preview credential). Never replace
        # the original timeout in the replay cache with this private reply.
        if (not isinstance(late, dict) or late.get("request_id") != previous_id
                or type(late.get("success")) is not bool
                or not isinstance(late.get("error", {}), dict)
                or not isinstance(late.get("result", {}), dict)
                or "_worker_retirement" in late
                or late.get("error", {}).get("code") in {
                    "HostDisconnected", "NativeCommandRestoreFailed", "ExperimentCleanupFailed", "PreviewCleanupFailed",
                }
                or late.get("result", {}).get("cleanup_errors")):
            self._recovery_required = {
                "code": "ExperimentHostUncertain",
                "message": "Cannot confirm experiment cleanup. Inspect the original SOLIDWORKS process. Do not retry.",
            }
            self._terminate_worker(preserve_owned_host=True)
            return False
        self._overdue_experiment = (None, session)
        return True

    def _release_owned_process(self) -> None:
        binding = getattr(self, "_owned_process", None)
        self._owned_process = None
        if binding is not None:
            try:
                binding[1].Close()
            except Exception as exc:
                message = f"Could not verify process handle release ({type(exc).__name__})."
                previous = getattr(self, "_recovery_required", None)
                if previous:
                    message = previous["message"] + " " + message
                self._recovery_required = {"code": "OwnedHostRecoveryRequired", "message": message}

    def _terminate_worker(self, *, force_owned_host: bool = False, preserve_owned_host: bool = False) -> None:
        forced = force_owned_host
        stage = "worker termination"
        try:
            if self._process is not None and self._process.is_alive():
                self._process.terminate()
                self._process.join(timeout=5.0)
                forced = True
                if self._process.is_alive():
                    self._process.kill()
                    self._process.join(timeout=5.0)
                    if self._process.is_alive():
                        raise RuntimeError("worker still running")
            self._process = None
            owned = self.host.get("owned_by_daemon")
            if forced and not preserve_owned_host and getattr(self, "_overdue_experiment", None) is None:
                if owned is True and not self.host.get("shared_interactive"):
                    stage = "owned SOLIDWORKS process exit"
                    _end_owned_process(getattr(self, "_owned_process", None), self.host.get("process_id"))
                elif force_owned_host and owned is not False:
                    stage = "host ownership"
                    raise RuntimeError("unknown ownership")
        except Exception as exc:
            self._recovery_required = {
                "code": "OwnedHostRecoveryRequired",
                "message": (f"Could not verify {stage} ({type(exc).__name__}). "
                            "Inspect SOLIDWORKS and restart swclid before issuing more commands."),
            }
            return
        finally:
            self._release_owned_process()
        if (getattr(self, "_recovery_required", None) or {}).get("code") != "OwnedHostRecoveryRequired":
            self.host = {}

    def _retire_after_reply(self, request: Dict[str, Any], response: Dict[str, Any]) -> bool:
        marker = response.pop("_worker_retirement", None)
        is_trial = request.get("operation") in _TRIAL_OPERATIONS
        # Preserve a first business error even if cleanup was a separate error.
        result = response.get("result")
        cleanup_failed = is_trial and (
            (response.get("error") or {}).get("code") in {"ExperimentCleanupFailed", "PreviewCleanupFailed"}
            or (isinstance(result, dict) and bool(result.get("cleanup_errors")))
        )
        if marker is None and not cleanup_failed:
            return False
        self._recovery_required = {
            "code": "ExperimentHostUncertain" if is_trial or marker == "experiment" else "WorkerRetired",
            "message": "Could not verify host restoration. Inspect SOLIDWORKS before restarting. Do not retry.",
        }
        # The worker is leaving its STA. Let it uninitialize normally if
        # possible, but never force the original CAD host down on this path.
        self._process.join(timeout=5.0)
        self._terminate_worker(preserve_owned_host=True)
        return True

    def call(self, request: Dict[str, Any]) -> Dict[str, Any]:
        generation = getattr(self, "_generation", 0)
        with self._lock:
            if generation != getattr(self, "_generation", 0) or getattr(self, "_stopping", False):
                return _error_response(request["request_id"], "HostChanged", "Refresh host status before issuing commands")
            self._refresh_worker_state_locked()
            replay = self._replay_response(request)
            if replay is not None:
                return replay
            if getattr(self, "_stopping", False) or getattr(self, "_pending_shutdown_id", None) is not None:
                return _error_response(request["request_id"], "ShutdownPending",
                                       "Awaiting worker shutdown. No operation was dispatched.")
            inspecting = self._resume_experiment_inspection(request)
            if self._recovery_required is not None and not inspecting:
                response = _error_response(
                    request["request_id"],
                    self._recovery_required["code"],
                    self._recovery_required["message"],
                )
                self._remember_response(request, response)
                return response
            if request.get("operation") in TABLE_WRITE_OPERATIONS and self.host_platform != "windows":
                message = "document table writes have no accepted native evidence for this Wine host platform"
                response = _error_response(request["request_id"], "DocumentTableCalibrationRequired", message)
                response["result"] = {
                    "ok": False, "action": request["operation"],
                    "error": {"type": "DocumentTableCalibrationRequired", "message": message},
                    "mutation": {"attempted": False, "may_have_changed": False},
                }
                self._remember_response(request, response)
                return response
            if self._process is not None and not self._process.is_alive():
                self._refresh_worker_state_locked()
                return _error_response(request["request_id"], "WorkerExited", "Check daemon status")
            if self._process is None:
                if getattr(self, "_explicit_instance", False):
                    # Never turn a confirmed PID into a default GetActiveObject attachment.
                    return _error_response(request["request_id"], "HostChanged", "Confirm the instance again")
                self._start_worker()
            assert self._request_queue is not None
            assert self._response_queue is not None
            protect_source = inspecting or (
                request.get("operation") in _TRIAL_OPERATIONS and self.host.get("owned_by_daemon") is True
            )
            self._request_queue.put(request)
            timeout_seconds = request["timeout_ms"] / 1000.0
            try:
                response = self._response_queue.get(timeout=timeout_seconds)
            except queue.Empty:
                if protect_source:
                    # A hidden, owned instance may hold the only copy of an
                    # unsaved part. Let the STA finish its finally blocks.
                    self._overdue_experiment = (
                        request["request_id"], request.get("session_id") or DEFAULT_SESSION_ID,
                    )
                    message = (
                        f"request exceeded {request['timeout_ms']}ms. The experiment may still be running "
                        "and the source state is unknown. Do not retry. Inspect with document.list "
                        "in the same session using a fresh request ID after the worker responds."
                    )
                    self._recovery_required = {"code": "ExperimentRecoveryRequired", "message": message}
                    response = _error_response(request["request_id"], "WorkerTimeout", message,
                                               duration_ms=float(request["timeout_ms"]))
                    self._remember_response(request, response)
                    return response
                shared_interactive = bool(self.host.get("shared_interactive")) or self.host.get("owned_by_daemon") is False
                if shared_interactive:
                    self._terminate_worker(preserve_owned_host=True)
                    message = (
                        f"operation exceeded {request['timeout_ms']}ms while using an "
                        "attached interactive SOLIDWORKS instance; its state is unknown. "
                        "Inspect SOLIDWORKS, then restart swclid before issuing more commands"
                    )
                    self._recovery_required = {
                        "code": "SharedHostRecoveryRequired",
                        "message": message,
                    }
                else:
                    self._terminate_worker(force_owned_host=True)
                    if (self._recovery_required or {}).get("code") == "OwnedHostRecoveryRequired":
                        message = f"operation exceeded {request['timeout_ms']}ms; " + self._recovery_required["message"]
                    else:
                        message = (f"operation exceeded {request['timeout_ms']}ms; "
                                   "worker and owned SOLIDWORKS host exit confirmed")
                response = _error_response(
                    request["request_id"],
                    "WorkerTimeout",
                    message,
                    duration_ms=float(request["timeout_ms"]),
                )
                self._remember_response(request, response)
                return response
            if not self._correlated(response, request["request_id"]):
                response = self._uncorrelated_reply(request["request_id"])
                self._remember_response(request, response)
                return response
            if self._retire_after_reply(request, response):
                self._remember_response(request, response)
                return response
            if inspecting:
                if response["success"] and not self._valid_experiment_inventory(response):
                    self._terminate_worker(preserve_owned_host=True)
                    response = _error_response(request["request_id"], "ExperimentHostUncertain",
                                               "Uncorrelated document inventory. Inspect SOLIDWORKS. Do not retry.")
                    self._recovery_required = dict(response["error"])
                elif response.get("success") is True:
                    self._overdue_experiment = None
                    self._recovery_required = None
            recovery_code = (response.get("error") or {}).get("code")
            if recovery_code in {"HostDisconnected", "NativeCommandRestoreFailed"}:
                error = response["error"]
                self._recovery_required = {
                    "code": str(error["code"]),
                    "message": str(error["message"]),
                }
                self._process.join(timeout=5.0)
                if self._process.is_alive() or recovery_code == "NativeCommandRestoreFailed":
                    if protect_source:
                        self._terminate_worker(preserve_owned_host=True)
                    elif recovery_code == "NativeCommandRestoreFailed":
                        self._terminate_worker(force_owned_host=True)
                    else:
                        self._terminate_worker()
                else:
                    self._process = None
                    self.host = {}
                    self._release_owned_process()
            self._remember_response(request, response)
            return response

    @staticmethod
    def _request_fingerprint(request: Dict[str, Any]) -> str:
        semantic_request = {
            key: value
            for key, value in request.items()
            if key not in {"request_id", "timeout_ms"}
        }
        return json.dumps(
            semantic_request,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )

    def _replay_response(
        self, request: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        cache = getattr(self, "_request_cache", None)
        if cache is None:
            cache = OrderedDict()
            self._request_cache = cache
        request_id = request["request_id"]
        cached = cache.get(request_id)
        if cached is None:
            return None
        fingerprint, response, _ = cached
        cache.move_to_end(request_id)
        if fingerprint != self._request_fingerprint(request):
            return _error_response(
                request_id,
                "RequestIdConflict",
                "request_id was already used for a different request",
            )
        replay = deepcopy(response)
        replay["replayed"] = True
        return replay

    def _remember_response(
        self, request: Dict[str, Any], response: Dict[str, Any]
    ) -> None:
        cache = getattr(self, "_request_cache", None)
        if cache is None:
            cache = OrderedDict()
            self._request_cache = cache
        request_id = request["request_id"]
        previous = cache.pop(request_id, None)
        if previous is not None:
            self._request_cache_bytes = max(
                0,
                getattr(self, "_request_cache_bytes", 0) - previous[2],
            )
        response_copy = deepcopy(response)
        response_size = len(
            json.dumps(
                response_copy,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        )
        if response_size > REQUEST_REPLAY_MAX_BYTES:
            return
        cache[request_id] = (
            self._request_fingerprint(request),
            response_copy,
            response_size,
        )
        self._request_cache_bytes = (
            getattr(self, "_request_cache_bytes", 0) + response_size
        )
        cache.move_to_end(request_id)
        while (
            len(cache) > REQUEST_REPLAY_MAX_ENTRIES
            or self._request_cache_bytes > REQUEST_REPLAY_MAX_BYTES
        ):
            _, (_, _, evicted_size) = cache.popitem(last=False)
            self._request_cache_bytes -= evicted_size

    def health(self) -> Dict[str, Any]:
        acquired = self._lock.acquire(blocking=False)
        try:
            if acquired:
                self._refresh_worker_state_locked()
            worker_alive = bool(
                self._process is not None and self._process.is_alive()
            )
            recovery_error = self._recovery_required
            if recovery_error is None and (getattr(self, "_pending_shutdown_id", None) is not None
                                           or getattr(self, "_stopping", False)):
                recovery_error = {"code": "ShutdownPending", "message": "Worker shutdown in progress."}
            host = dict(self.host) if self.host else None
        finally:
            if acquired:
                self._lock.release()

        host_connected = bool(
            worker_alive and host and recovery_error is None
        )
        return {
            "server_version": __version__,
            "protocol_versions": [PROTOCOL_VERSION],
            "worker_alive": worker_alive,
            "host_connected": host_connected,
            "recovery_required": recovery_error is not None,
            "recovery_error": recovery_error,
            "host": host,
        }

    def capabilities(
        self, *, include_schemas: bool = False, operation: Optional[str] = None
    ) -> Dict[str, Any]:
        """Describe support without dispatching COM or restarting a host."""
        if operation is not None and operation not in OPERATIONS:
            raise ValueError(f"unknown operation: {operation}")
        names = list(OPERATIONS) if operation is None else [operation]
        payload = {
            **self.health(),
            "operations": names,
            "export_formats": supported_export_formats(),
            "request_replay": {
                "supported": True, "max_entries": REQUEST_REPLAY_MAX_ENTRIES,
                "max_bytes": REQUEST_REPLAY_MAX_BYTES, "scope": "daemon",
            },
        }
        if include_schemas or operation is not None:
            payload["operation_schemas"] = {
                name: deepcopy(OPERATION_CATALOG[name].parameters) for name in names
            }
            payload["operation_result_schemas"] = {
                name: deepcopy(OPERATION_CATALOG[name].result) for name in names
            }
        return payload

    def _finish_shutdown_locked(self, response: Dict[str, Any]) -> Dict[str, Any]:
        # The acknowledgement precedes the worker's last document check and
        # ExitApp. Never treat it as an exit or force CAD down while waiting.
        self._stopping = True
        self._process.join(timeout=15.0)
        if self._process.is_alive():
            return _error_response(response["request_id"], "ShutdownTimeout",
                                   "Worker acknowledged shutdown but has not finished cleanup.")
        return response

    def shutdown(self, request: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            self._refresh_worker_state_locked()
            if self._process is None:
                self._stopping = True
                return _success_response(
                    request["request_id"],
                    {
                        "stopping": True,
                        "host_already_disconnected": self._recovery_required
                        is not None,
                    },
                )
            assert self._request_queue is not None
            assert self._response_queue is not None
            if getattr(self, "_stopping", False):
                return self._finish_shutdown_locked(_success_response(request["request_id"], {"stopping": True}))
            if getattr(self, "_pending_shutdown_id", None) is not None:
                return _error_response(request["request_id"], "ShutdownPending",
                                       "Awaiting the previous worker shutdown response.")
            if getattr(self, "_overdue_experiment", None) is not None:
                # Never consume an experiment's late response as shutdown acknowledgement.
                return _error_response(request["request_id"], "ExperimentRecoveryRequired",
                                       "Inspect the timed-out experiment with document.list before stopping.")
            control = dict(request)
            control["operation"] = "__daemon.shutdown__"
            self._request_queue.put(control)
            deadline = time.monotonic() + 15.0
            while True:
                try:
                    response = self._response_queue.get(
                        timeout=min(0.25, max(0.0, deadline - time.monotonic()))
                    )
                    break
                except queue.Empty:
                    self._refresh_worker_state_locked()
                    if self._process is None:
                        self._stopping = True
                        return _success_response(
                            request["request_id"],
                            {
                                "stopping": True,
                                "host_already_disconnected": True,
                            },
                        )
                    if time.monotonic() >= deadline:
                        self._pending_shutdown_id = request["request_id"]
                        return _error_response(
                            request["request_id"],
                            "ShutdownTimeout",
                            "COM worker did not stop within 15 seconds",
                        )
            if not self._correlated(response, request["request_id"], shutdown=True):
                return self._uncorrelated_reply(request["request_id"])
            if (response.get("error") or {}).get("code") == "HostDisconnected":
                self._recovery_required = dict(response["error"])
                self._process.join(timeout=5.0)
                if self._process.is_alive():
                    self._terminate_worker()
                else:
                    self._process = None
                    self.host = {}
                    self._release_owned_process()
                self._stopping = True
                return _success_response(
                    request["request_id"],
                    {"stopping": True, "host_already_disconnected": True},
                )
            if response["success"]:
                return self._finish_shutdown_locked(response)
            return response

    def close(self) -> None:
        with self._lock:
            was_stopping = getattr(self, "_stopping", False)
            self._stopping = True
            self._terminate_worker(preserve_owned_host=(
                was_stopping or getattr(self, "_pending_shutdown_id", None) is not None
                or (getattr(self, "_recovery_required", None) or {}).get("code") in {
                    "ExperimentHostUncertain", "WorkerRetired", "WorkerResponseMismatch", "OwnedHostRecoveryRequired",
                }
            ))


class SwclidServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address: Any, manager: Optional[WorkerManager] = None, *, security=None, workspace=None):
        self.manager = manager
        self.security = security or ServerSecurity()
        self.workspace = workspace
        self._connection_slots = threading.BoundedSemaphore(32)
        super().__init__(address, SwclidRequestHandler)

    def process_request(self, request, client_address):
        if not self._connection_slots.acquire(False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._connection_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            if self.security.context is not None:
                request.settimeout(HANDSHAKE_SECONDS)
                request = self.security.context.wrap_socket(request, server_side=True)
            request.settimeout(30)
            super().process_request_thread(request, client_address)
        except (ssl.SSLError, TimeoutError, ConnectionError, OSError):
            request.close()
        finally:
            self._connection_slots.release()

    def server_close(self):
        try:
            super().server_close()
        finally:
            if self.workspace is not None:
                self.workspace.close()

    def request_shutdown(self) -> None:
        threading.Thread(target=self.shutdown, daemon=True).start()


class SwclidRequestHandler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        if self.server.security.context is not None:
            self.connection.settimeout(HANDSHAKE_SECONDS)
        if not self.server.security.authenticate(self.rfile, self.wfile):
            return
        self.connection.settimeout(30)
        raw = self.rfile.readline(MAX_REQUEST_BYTES + 1)
        request_id = "invalid-request"
        try:
            if not raw:
                return
            if len(raw) > MAX_REQUEST_BYTES:
                raise ValueError("request exceeds the maximum supported size")
            payload = json.loads(raw.decode("utf-8"))
            if isinstance(payload, dict):
                candidate_request_id = payload.get("request_id")
                if (
                    isinstance(candidate_request_id, str)
                    and candidate_request_id
                    and len(candidate_request_id) <= 128
                ):
                    try:
                        candidate_request_id.encode("utf-8")
                    except UnicodeError:
                        pass
                    else:
                        request_id = candidate_request_id
            request = validate_request(payload)
            request_id = request["request_id"]
            if request["operation"].startswith("workspace."):
                if self.server.workspace is None:
                    response = _error_response(request_id, "WorkspaceUnavailable", "Daemon workspace is not configured")
                else:
                    result = self.server.workspace.execute(request)
                    validate_operation_result(request["operation"], result)
                    response = _success_response(request_id, result)
            elif self.server.manager is None:
                response = _error_response(
                    request_id,
                    "Starting",
                    "swclid has bound the endpoint but its COM worker is not ready",
                )
            elif request["operation"] == "daemon.health":
                response = _success_response(request_id, self.server.manager.health())
            elif request["operation"] == "daemon.runtime-status":
                from ..runtime_state import native_inventory, snapshot
                result = snapshot(self.server.manager.health(), inventory=native_inventory())
                validate_operation_result("daemon.runtime-status", result)
                response = _success_response(request_id, result)
            elif request["operation"] == "daemon.capabilities":
                result = self.server.manager.capabilities(**request["parameters"])
                result["workspace"] = self.server.workspace.describe() if self.server.workspace is not None else None
                result["transport"] = {"tls": self.server.security.context is not None,
                                       "authenticated": self.server.security.context is not None}
                response = _success_response(request_id, result)
            elif request["operation"] == "daemon.shutdown":
                response = self.server.manager.shutdown(request)
                if response.get("success"):
                    self.server.request_shutdown()
            else:
                response = self.server.manager.call(request)
        except Exception as exc:
            response = _error_response(request_id, type(exc).__name__, str(exc))
        try:
            encoded = json.dumps(
                response, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            ).encode("utf-8")
        except (TypeError, ValueError, RecursionError, UnicodeError) as exc:
            fallback = _error_response(
                request_id,
                "InvalidResponse",
                f"daemon response is not finite UTF-8 JSON: {exc}",
            )
            encoded = json.dumps(
                fallback, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            ).encode("utf-8")
        self.wfile.write(encoded + b"\n")

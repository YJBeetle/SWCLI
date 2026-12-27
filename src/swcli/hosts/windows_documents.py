"""SOLIDWORKS document operations for native Windows hosts."""

from __future__ import annotations

import sys
import os
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Optional
from uuid import uuid4

from ..feature_errors import FEATURE_ERROR_NAMES
from ..artifact_content import capture_content
from ..document_open_modes import validate_open_mode
from .windows_open_modes import OpenModeError, open_explicit_document
from .windows_close_identity import before_close, after_close
from .windows_save_as import save_as3
from .windows_configurations import active_configuration_name
from .native_trace import native_call
from .windows_stl_options import stl_preferences, StlOptionsError
from .export_validation import export_file_valid
from .gltf_repack import native_gltf_files, repack_gltf
import struct
from .windows_step_export import (StepExportError, step_preferences, validate_step_options, validate_step_normalization,
                                  verify_periodic_step_output, verify_step_output)
from .windows import PROG_ID, _com_value, _describe_document, _error


DOCUMENT_TYPES = {
    ".sldprt": 1,
    ".sldasm": 2,
    ".slddrw": 3,
}
_OPEN_SILENT = 1
_OPEN_READ_ONLY = 2
_ALL_BODIES = -1
_LENGTH_UNITS = {
    0: "millimeter",
    1: "centimeter",
    2: "meter",
    3: "inch",
    4: "foot",
    5: "foot-inch",
    6: "angstrom",
    7: "nanometer",
    8: "micron",
    9: "mil",
    10: "microinch",
}
_BODY_TYPES = {
    0: "solid",
    1: "sheet",
    2: "wire",
    3: "minimum",
    4: "general",
    5: "empty",
    6: "mesh",
    7: "graphics",
}
STANDARD_VIEW_IDS = {
    "front": 1,
    "back": 2,
    "left": 3,
    "right": 4,
    "top": 5,
    "bottom": 6,
    "isometric": 7,
    "trimetric": 8,
    "dimetric": 9,
}
RENDER_VIEWS = ("current", *STANDARD_VIEW_IDS)
_EXPORT_FORMATS = {
    1: {".step", ".stp", ".glb", ".stl", ".3mf", ".amf"},
    2: {".step", ".stp", ".glb", ".stl", ".3mf", ".amf"},
    3: {".pdf", ".dwg"},
}
# swUserPreferenceToggle_e.swSTLComponentsIntoOneFile, verified by reading
# the installed SOLIDWORKS SwConst type library (without activating SW).
_STL_COMPONENTS_INTO_ONE_FILE = 72


def supported_export_formats() -> Dict[str, list[str]]:
    """Advertise adapter extensions, not the presence of every host translator."""
    return {name: sorted(_EXPORT_FORMATS[kind])
            for kind, name in ((1, "part"), (2, "assembly"), (3, "drawing"))}


class _ExportPreferenceError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@contextmanager
def _stl_single_file(app: Any, required: bool):
    """Scope the assembly single-file preference to the native save call."""
    if not required:
        yield
        return
    try:
        original = app.GetUserPreferenceToggle(_STL_COMPONENTS_INTO_ONE_FILE)
    except Exception as exc:
        raise _ExportPreferenceError(
            "ExportPreferenceUnavailable", "cannot observe assembly STL single-file preference"
        ) from exc
    if not isinstance(original, bool):
        raise _ExportPreferenceError(
            "ExportPreferenceUnavailable", "assembly STL single-file preference is not boolean"
        )
    if original:
        yield
        return
    try:
        app.SetUserPreferenceToggle(_STL_COMPONENTS_INTO_ONE_FILE, True)
        if app.GetUserPreferenceToggle(_STL_COMPONENTS_INTO_ONE_FILE) is not True:
            raise _ExportPreferenceError(
                "ExportPreferenceUnavailable", "cannot enable assembly STL single-file export"
            )
        yield
    finally:
        try:
            app.SetUserPreferenceToggle(_STL_COMPONENTS_INTO_ONE_FILE, original)
            if app.GetUserPreferenceToggle(_STL_COMPONENTS_INTO_ONE_FILE) is not original:
                raise RuntimeError("native preference did not return to its original value")
        except Exception as exc:
            raise _ExportPreferenceError(
                "ExportPreferenceRestoreFailed",
                "assembly STL single-file preference could not be restored; output was not published",
            ) from exc


_SAVE_ERRORS = {
    1: "generic-save-error",
    2: "read-only-save-error",
    4: "file-name-empty",
    8: "file-name-contains-at-sign",
    16: "file-lock-error",
    32: "save-format-not-available",
    128: "do-not-overwrite",
    256: "invalid-file-extension",
    512: "no-selection",
    1024: "bad-edrawings-version",
    2048: "name-exceeds-max-path-length",
    4096: "save-as-not-supported",
    8192: "requires-saving-references",
    16384: "detached-drawings-not-supported",
}
_SAVE_WARNINGS = {
    1: "rebuild-error",
    2: "needs-rebuild",
    4: "views-need-update",
    8: "animator-needs-solve",
    16: "animator-feature-edits",
    32: "edrawings-bad-selection",
    64: "animator-light-edits",
    128: "animator-camera-views",
    256: "animator-section-views",
    512: "missing-ole-objects",
    1024: "opened-view-only",
    2048: "xml-invalid",
}


def _unsupported(action: str) -> Dict[str, Any]:
    return {
        "ok": False,
        "action": action,
        "error": {
            "type": "UnsupportedPlatform",
            "message": "native Windows document operations require Windows",
        },
    }


def _document_type(path: Path) -> Optional[int]:
    return DOCUMENT_TYPES.get(path.suffix.casefold())


def _validate_render_arguments(
    output: str, width: int, height: int, view: str
) -> Optional[Dict[str, Any]]:
    if Path(output).suffix.casefold() != ".bmp":
        return {
            "type": "InvalidArgument",
            "message": "render output path must use the .bmp extension",
        }
    if width <= 0 or height <= 0:
        return {
            "type": "InvalidArgument",
            "message": "render width and height must be positive pixel counts",
        }
    if view not in RENDER_VIEWS:
        return {
            "type": "InvalidArgument",
            "message": f"unsupported render view: {view}",
        }
    return None


def _parse_bmp_dimensions(header: bytes) -> Optional[Dict[str, int]]:
    if len(header) < 26 or header[:2] != b"BM":
        return None
    width = int.from_bytes(header[18:22], "little", signed=True)
    height = int.from_bytes(header[22:26], "little", signed=True)
    if width <= 0 or height == 0:
        return None
    return {"width": width, "height": abs(height)}


def _export_format(document_type: int, output: Path) -> Optional[str]:
    extension = output.suffix.casefold()
    if extension not in _EXPORT_FORMATS.get(document_type, set()):
        return None
    return extension.removeprefix(".").upper()


def _export_failure(receipt: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "type": "ExportFailed",
        "message": "SOLIDWORKS failed to export the active document",
        "save_errors": receipt["save_errors"],
        "save_warnings": receipt["save_warnings"],
    }


def _export_signature_valid(export_format: str, header: bytes) -> bool:
    if export_format == "PDF":
        return header.startswith(b"%PDF-")
    if export_format == "DWG":
        return header.startswith(b"AC10")
    if export_format in {"STEP", "STP"}:
        return b"ISO-10303-21;" in header
    if export_format == "GLB":
        return header.startswith(b"glTF\x02\x00\x00\x00")
    return False


def _bitmask_names(code: int, values: Dict[int, str]) -> list[str]:
    return [name for bit, name in values.items() if code & bit]


def _export_source_state(document: Any) -> Dict[str, Any]:
    extension = _com_value(document, "Extension")
    rebuild = _com_value(extension, "NeedsRebuild2")
    if type(rebuild) is not int:
        raise ValueError("unreadable NeedsRebuild2")
    return {"document": _describe_document(document), "needs_rebuild": rebuild}


def _export_source_warnings(state: Dict[str, Any]) -> list[Dict[str, Any]]:
    warnings = []
    if state["document"]["modified"]:
        warnings.append(
            {
                "code": "source-modified",
                "message": "source document has unsaved modifications",
            }
        )
    if state["needs_rebuild"] != 0:
        warnings.append(
            {
                "code": "source-needs-rebuild",
                "message": "source document requires rebuild",
                "needs_rebuild": state["needs_rebuild"],
            }
        )
    return warnings


def _export_source_change_warnings(
    before: Dict[str, Any], after: Dict[str, Any]
) -> list[Dict[str, Any]]:
    warnings = []
    before_document = before["document"]
    after_document = after["document"]
    changed_identity = [
        name
        for name in ("title", "path", "type")
        if before_document.get(name) != after_document.get(name)
    ]
    if changed_identity:
        warnings.append(
            {
                "code": "source-document-changed",
                "message": "export changed the active source document identity",
                "fields": changed_identity,
            }
        )
    if before["needs_rebuild"] != after["needs_rebuild"]:
        warnings.append(
            {
                "code": "source-rebuild-state-changed",
                "message": "export changed the source document rebuild state",
                "before": before["needs_rebuild"],
                "after": after["needs_rebuild"],
            }
        )
    return warnings


def _explain_incomplete_glb(error, shortfall, before, document):
    """Explain a measured BIN shortfall without retrying or masking the failed export."""
    error["glb_buffer"] = shortfall
    error["message"] += (
        f". GLB declares {shortfall['declared_bytes']} embedded bytes"
        f" but contains {shortfall['available_bytes']} BIN bytes."
    )
    source = before["document"]
    path = Path(source["path"])
    if (source["type"] != 1 or source["modified"] or before["needs_rebuild"] != 0
            or type(source.get("update_stamp")) is not int or not path.is_absolute()
            or path.suffix.lower() != ".sldprt"):
        return
    try:
        if path.is_file() and _export_source_state(document) == before:
            error["message"] += (
                " Consider a separate export to a new path with --glb-mode gltf-repack"
                " for supported part meshes. No automatic retry was made."
            )
    except Exception as exc:
        error["source_check_error"] = _error(exc)


def _opened_path_matches(requested: Path, reported: str) -> bool:
    if reported == str(requested):
        return True
    # Short names, mapped drives and hard links can identify the same file.
    # Case folding alone is unsafe in a case-sensitive Windows directory.
    actual = Path(reported)
    if not actual.is_absolute():
        return False
    try:
        expected = requested.stat()
        return expected.st_ino != 0 and os.path.samestat(expected, actual.stat())
    except (OSError, ValueError):
        return False


def open_windows_document_with_handle(
    path: str,
    *,
    read_only: bool = False,
    configuration: str = "",
    app: Any = None,
    mode: Optional[str] = None,
    load_hidden_components: Optional[bool] = None,
    use_speedpak: Optional[bool] = None,
    use_large_assembly_settings: Optional[bool] = None,
) -> tuple[Dict[str, Any], Optional[Any]]:
    """Open a native document and retain the exact COM object returned by SOLIDWORKS."""

    if sys.platform != "win32":
        return _unsupported("document.open"), None

    document_path = Path(path).expanduser().resolve()
    result: Dict[str, Any] = {
        "ok": False,
        "action": "document.open",
        "path": str(document_path),
        "read_only": read_only,
        "configuration": configuration or None,
    }
    if not document_path.is_file():
        result["error"] = {
            "type": "FileNotFound",
            "message": f"document does not exist: {document_path}",
        }
        return result, None

    document_type = _document_type(document_path)
    if document_type is None:
        result["error"] = {
            "type": "UnsupportedDocumentType",
            "message": f"unsupported SOLIDWORKS document extension: {document_path.suffix}",
        }
        return result, None

    open_options = {
        name: value for name, value in {
            "load_hidden_components": load_hidden_components,
            "use_speedpak": use_speedpak,
            "use_large_assembly_settings": use_large_assembly_settings,
        }.items() if value is not None
    }
    try:
        validate_open_mode(str(document_path), mode, open_options, configuration=configuration)
    except ValueError as exc:
        result["error"] = {"type": "UnsupportedOpenOptions", "message": str(exc)}
        return result, None

    import pythoncom
    import win32com.client

    owns_com = app is None
    if owns_com:
        pythoncom.CoInitialize()
    try:
        if app is None:
            try:
                app = win32com.client.GetActiveObject(PROG_ID)
            except Exception as exc:
                result["error"] = {
                    "type": "HostNotRunning",
                    "message": "SOLIDWORKS is not running; use 'swcli daemon start' first",
                    "cause": _error(exc),
                }
                return result, None

        if mode is not None:
            document = open_explicit_document(
                app, document_path, document_type, mode, open_options, read_only, configuration, result,
            )
        else:
            errors = win32com.client.VARIANT(
                pythoncom.VT_BYREF | pythoncom.VT_I4, 0
            )
            warnings = win32com.client.VARIANT(
                pythoncom.VT_BYREF | pythoncom.VT_I4, 0
            )
            options = _OPEN_SILENT | (_OPEN_READ_ONLY if read_only else 0)
            document = native_call(
                "document-open", "SldWorks.OpenDoc6",
                lambda: app.OpenDoc6(
                    str(document_path), document_type, options, configuration, errors, warnings,
                ),
            )
            result["api_errors"] = int(errors.value)
            result["api_warnings"] = int(warnings.value)
        if document is None:
            result["error"] = {
                "type": "OpenFailed",
                "message": f"SOLIDWORKS {'OpenDoc7' if mode is not None else 'OpenDoc6'} returned no document",
            }
            return result, None

        result["document"] = native_call(
            "document-open", "describeDocument", lambda: _describe_document(document),
        )
        if result.get("preference_restore_errors"):
            result["error"] = {
                "type": "OpenPreferenceRestoreFailed",
                "message": "large assembly settings could not be restored",
            }
            return result, None
        observed = result["document"]
        if observed["type"] != document_type or not _opened_path_matches(document_path, observed["path"]):
            # The object may be another user's already open document. Do not
            # close it or return a handle for session registration.
            result["error"] = {
                "type": "OpenDocumentMismatch",
                "message": "returned document path or type does not match the requested file",
            }
            return result, None
        result["ok"] = True
        return result, document
    except OpenModeError as exc:
        result["error"] = {"type": exc.code, "message": str(exc)}
        return result, None
    except Exception as exc:
        result["error"] = _error(exc)
        return result, None
    finally:
        if owns_com:
            pythoncom.CoUninitialize()


def open_windows_document(
    path: str,
    *,
    read_only: bool = False,
    configuration: str = "",
    app: Any = None,
    mode: Optional[str] = None,
    load_hidden_components: Optional[bool] = None,
    use_speedpak: Optional[bool] = None,
    use_large_assembly_settings: Optional[bool] = None,
) -> Dict[str, Any]:
    """Open a native SOLIDWORKS document silently and report API status codes."""

    result, _document = open_windows_document_with_handle(
        path,
        read_only=read_only,
        configuration=configuration,
        app=app,
        mode=mode,
        load_hidden_components=load_hidden_components,
        use_speedpak=use_speedpak,
        use_large_assembly_settings=use_large_assembly_settings,
    )
    return result


def _inspect_configurations(document: Any, document_type=None) -> Dict[str, Any]:
    if document_type is None:
        document_type = int(_com_value(document, "GetType"))
    names = list(_com_value(document, "GetConfigurationNames") or ())
    active = active_configuration_name(document, allow_absent=document_type == 3)
    return {
        "active": active,
        "names": [str(name) for name in names],
        "count": len(names),
    }


def _inspect_units(document: Any) -> Dict[str, Any]:
    values = list(_com_value(document, "GetUnits") or ())
    if len(values) < 5:
        return {"raw": values}
    length_unit = int(values[0])
    return {
        "length": {
            "code": length_unit,
            "name": _LENGTH_UNITS.get(length_unit, "unknown"),
        },
        "fraction_base": int(values[1]),
        "fraction_value": int(values[2]),
        "significant_digits": int(values[3]),
        "round_to_fraction": bool(values[4]),
    }


def _inspect_features(document: Any, max_features: int) -> Dict[str, Any]:
    features = []
    feature = _com_value(document, "FirstFeature")
    while feature is not None and len(features) < max_features:
        features.append(
            {
                "index": len(features),
                "name": str(_com_value(feature, "Name")),
                "type": str(_com_value(feature, "GetTypeName2")),
                "visibility": int(_com_value(feature, "Visible")),
            }
        )
        feature = _com_value(feature, "GetNextFeature")
    return {
        "order": "model-definition",
        "items": features,
        "count": len(features),
        "truncated": feature is not None,
        "limit": max_features,
    }


def _diagnose_features(document: Any, max_features: int, *, observations=None) -> Dict[str, Any]:
    import pythoncom
    import win32com.client

    issues = []
    scanned = 0
    feature = _com_value(document, "FirstFeature")
    while feature is not None and scanned < max_features:
        warning = win32com.client.VARIANT(
            pythoncom.VT_BYREF | pythoncom.VT_BOOL, False
        )
        # Keep the first native error pair before optional feature inspection.
        code = int(feature.GetErrorCode2(warning))
        is_warning = bool(warning.value)
        if observations is not None:
            from .windows_parametric import observe_feature
            observations.append(observe_feature(feature, scanned))
        if code != 0:
            issues.append(
                {
                    "index": scanned,
                    "name": str(_com_value(feature, "Name")),
                    "type": str(_com_value(feature, "GetTypeName2")),
                    "code": code,
                    **({"code_name": FEATURE_ERROR_NAMES[code]} if code in FEATURE_ERROR_NAMES else {}),
                    "severity": "warning" if is_warning else "error",
                }
            )
        scanned += 1
        feature = _com_value(feature, "GetNextFeature")
    return {
        "healthy": not issues,
        "issues": issues,
        "issue_count": len(issues),
        "scanned_feature_count": scanned,
        "truncated": feature is not None,
        "limit": max_features,
    }


def _inspect_bodies(document: Any, document_type=None) -> Dict[str, Any]:
    if document_type is None:
        document_type = int(_com_value(document, "GetType"))
    if document_type != 1:
        return {"applicable": False, "items": [], "count": 0}

    bodies = document.GetBodies2(_ALL_BODIES, False) or ()
    items = []
    for body in bodies:
        body_type = int(_com_value(body, "GetType"))
        raw_box = list(_com_value(body, "GetBodyBox") or ())
        approximate_bounding_box = None
        if len(raw_box) == 6:
            minimum = [float(value) for value in raw_box[:3]]
            maximum = [float(value) for value in raw_box[3:]]
            size_m = [upper - lower for lower, upper in zip(minimum, maximum)]
            approximate_bounding_box = {
                "coordinate_system": "model",
                "unit": "meter",
                "minimum": {"x": minimum[0], "y": minimum[1], "z": minimum[2]},
                "maximum": {"x": maximum[0], "y": maximum[1], "z": maximum[2]},
                "size_mm": {
                    "x": size_m[0] * 1000.0,
                    "y": size_m[1] * 1000.0,
                    "z": size_m[2] * 1000.0,
                },
                "accuracy": "approximate",
            }
        items.append(
            {
                "name": str(_com_value(body, "Name")),
                "type": {
                    "code": body_type,
                    "name": _BODY_TYPES.get(body_type, "unknown"),
                },
                "visible": bool(_com_value(body, "Visible")),
                "face_count": int(_com_value(body, "GetFaceCount")),
                "edge_count": int(_com_value(body, "GetEdgeCount")),
                "approximate_bounding_box": approximate_bounding_box,
            }
        )
    return {"applicable": True, "items": items, "count": len(items)}


def inspect_active_windows_document(
    *,
    detail: str = "summary",
    max_features: int = 500,
    app: Any = None,
    document: Any = None,
) -> Dict[str, Any]:
    """Describe a selected SOLIDWORKS document without modifying it."""

    if sys.platform != "win32":
        return _unsupported("document.inspect")

    import pythoncom
    import win32com.client

    result: Dict[str, Any] = {"ok": False, "action": "document.inspect"}
    owns_com = app is None
    if owns_com:
        pythoncom.CoInitialize()
    try:
        if app is None:
            try:
                app = win32com.client.GetActiveObject(PROG_ID)
            except Exception as exc:
                result["error"] = {
                    "type": "HostNotRunning",
                    "message": "SOLIDWORKS is not running; use 'swcli daemon start' first",
                    "cause": _error(exc),
                }
                return result

        if document is None:
            document = _com_value(app, "ActiveDoc")
        if document is None:
            result["error"] = {
                "type": "NoActiveDocument",
                "message": "SOLIDWORKS has no active document",
            }
            return result

        extension = _com_value(document, "Extension")
        result["document"] = _describe_document(document)
        result["needs_rebuild"] = int(
            _com_value(extension, "NeedsRebuild2")
        )
        if detail == "structure":
            result["structure"] = {
                "configurations": _inspect_configurations(document, result["document"]["type"]),
                "units": _inspect_units(document),
                "features": _inspect_features(document, max_features),
                "bodies": _inspect_bodies(document, result["document"]["type"]),
            }
        result["ok"] = True
        return result
    except Exception as exc:
        result["error"] = _error(exc)
        return result
    finally:
        if owns_com:
            pythoncom.CoUninitialize()


def _publish_artifact(staged: Path, target: Path, overwrite: bool) -> bool:
    """Publish atomically. Return whether the staging name was consumed."""
    if overwrite:
        staged.replace(target)
    elif os.name == "nt":
        # Windows rename, unlike replace, never replaces a competing file.
        staged.rename(target)
    else:
        # POSIX rename would clobber. Leave staging cleanup to the caller.
        os.link(staged, target)
        return False
    return True


def render_active_windows_document(
    output: str,
    *,
    width: int = 1024,
    height: int = 768,
    view: str = "current",
    fit: bool = True,
    overwrite: bool = False,
    app: Any = None,
    document: Any = None,
    include_content: bool = False,
) -> Dict[str, Any]:
    """Render a selected SOLIDWORKS view to a verified bitmap artifact."""

    invalid = _validate_render_arguments(output, width, height, view)
    if invalid is not None:
        return {"ok": False, "action": "document.render", "error": invalid}
    if sys.platform != "win32":
        return _unsupported("document.render")

    requested = Path(output).expanduser()
    output_path = requested.resolve() if overwrite else requested.parent.resolve() / requested.name
    result: Dict[str, Any] = {
        "ok": False,
        "action": "document.render",
        "output": str(output_path),
        "requested_size": {"width": width, "height": height, "unit": "pixel"},
        "view": {
            "name": view,
            "standard_id": STANDARD_VIEW_IDS.get(view),
        },
        "fit": fit,
    }
    if not output_path.parent.is_dir():
        result["error"] = {
            "type": "ParentDirectoryNotFound",
            "message": f"output directory does not exist: {output_path.parent}",
        }
        return result
    if not overwrite and os.path.lexists(output_path):
        result["error"] = {
            "type": "OutputExists",
            "message": "output already exists; use --overwrite to replace it",
        }
        return result

    import pythoncom
    import win32com.client

    owns_com = app is None
    temporary_output_path: Optional[Path] = None
    if owns_com:
        pythoncom.CoInitialize()
    try:
        if app is None:
            try:
                app = win32com.client.GetActiveObject(PROG_ID)
            except Exception as exc:
                result["error"] = {
                    "type": "HostNotRunning",
                    "message": "SOLIDWORKS is not running; use 'swcli daemon start' first",
                    "cause": _error(exc),
                }
                return result

        if document is None:
            document = _com_value(app, "ActiveDoc")
        if document is None:
            result["error"] = {
                "type": "NoActiveDocument",
                "message": "SOLIDWORKS has no active document",
            }
            return result

        result["document"] = _describe_document(document)
        standard_view_id = STANDARD_VIEW_IDS.get(view)
        if standard_view_id is not None:
            document.ShowNamedView2("", standard_view_id)
        if fit:
            _com_value(document, "ViewZoomtofit2")
        temporary_output_path = output_path.with_name(
            f".{output_path.stem}.{uuid4().hex}.swcli{output_path.suffix}"
        )
        render_path = temporary_output_path
        saved = bool(document.SaveBMP(str(render_path), width, height))
        result["api_saved"] = saved
        if not saved or not render_path.is_file():
            result["error"] = {
                "type": "RenderFailed",
                "message": "SOLIDWORKS failed to create the bitmap",
            }
            return result

        with render_path.open("rb") as bitmap:
            actual_size = _parse_bmp_dimensions(bitmap.read(26))
        result["actual_size"] = (
            {**actual_size, "unit": "pixel"} if actual_size is not None else None
        )
        if actual_size != {"width": width, "height": height}:
            result["error"] = {
                "type": "RenderVerificationFailed",
                "message": "bitmap dimensions did not match the requested size",
            }
            return result

        size_bytes = render_path.stat().st_size
        content = capture_content(render_path, size_bytes) if include_content else None
        try:
            if _publish_artifact(render_path, output_path, overwrite):
                temporary_output_path = None
        except FileExistsError:
            result["error"] = {"type": "OutputExists", "message": "output was created during render"}
            return result

        result["artifact"] = {
            "kind": "image",
            "media_type": "image/bmp",
            "path": str(output_path),
            "size_bytes": size_bytes,
        }
        if content is not None:
            result["artifact"]["content"] = content
        result["ok"] = True
        return result
    except Exception as exc:
        result["error"] = _error(exc)
        return result
    finally:
        if temporary_output_path is not None:
            try:
                temporary_output_path.unlink(missing_ok=True)
            except OSError as exc:
                result.setdefault("warnings", []).append(
                    {
                        "code": "temporary-output-cleanup-failed",
                        "message": "failed to remove temporary render artifact",
                        "path": str(temporary_output_path),
                        "error": str(exc),
                    }
                )
        if owns_com:
            pythoncom.CoUninitialize()


def export_active_windows_document(
    output: str,
    *,
    overwrite: bool = False,
    strict: bool = False,
    allow_part_rebuild_1: bool = False,
    app: Any = None,
    document: Any = None,
    include_content: bool = False,
    stl_options: Optional[Dict[str, Any]] = None,
    step_protocol: Optional[str] = None,
    step_geometry: Optional[str] = None,
    step_split_periodic_faces: Optional[bool] = None,
    step_normalize_ids: Optional[str] = None,
    glb_mode: Optional[str] = None,
) -> Dict[str, Any]:
    """Export a selected document to a verified neutral or drawing format."""

    if sys.platform != "win32":
        return _unsupported("document.export")

    requested_path = Path(output).expanduser()
    normalize = step_normalize_ids is not None
    output_path = (requested_path.parent.resolve() / requested_path.name
                   if normalize or not overwrite else requested_path.resolve())
    result: Dict[str, Any] = {
        "ok": False,
        "action": "document.export",
        "output": str(output_path),
    }
    repack = glb_mode is not None
    if repack and (glb_mode != "gltf-repack" or output_path.suffix.lower() != ".glb"):
        result["error"] = {"type": "UnsupportedGlbMode", "message": "gltf-repack requires .glb output"}
        return result
    try:
        if normalize:
            validate_step_normalization(step_normalize_ids, step_protocol, step_geometry, step_split_periodic_faces,
                                        overwrite=overwrite, include_content=include_content)
            if ":" in requested_path.name:
                raise StepExportError("InvalidStepOptions", "STEP output must be a regular file path")
        if validate_step_options(output, step_protocol, step_geometry, step_split_periodic_faces):
            result["mutation"] = {"attempted": False, "may_have_changed": False}
    except StepExportError as exc:
        result["error"] = {"type": exc.code, "message": str(exc)}
        return result
    if not output_path.parent.is_dir():
        result["error"] = {
            "type": "ParentDirectoryNotFound",
            "message": f"output directory does not exist: {output_path.parent}",
        }
        return result
    if not overwrite and os.path.lexists(output_path):
        result["error"] = {
            "type": "OutputExists",
            "message": ("output already exists; choose a new output name" if normalize
                        else "output already exists; use --overwrite to replace it"),
        }
        return result

    import pythoncom
    import win32com.client

    owns_com = app is None
    temporary_output_path: Optional[Path] = None
    repack_directory: Optional[Path] = None
    normalization = None
    if owns_com:
        pythoncom.CoInitialize()
    try:
        if app is None:
            try:
                app = win32com.client.GetActiveObject(PROG_ID)
            except Exception as exc:
                result["error"] = {
                    "type": "HostNotRunning",
                    "message": "SOLIDWORKS is not running; use 'swcli daemon start' first",
                    "cause": _error(exc),
                }
                return result

        if document is None:
            document = _com_value(app, "ActiveDoc")
        if document is None:
            result["error"] = {
                "type": "NoActiveDocument",
                "message": "SOLIDWORKS has no active document",
            }
            return result

        before = _export_source_state(document)
        export_format = _export_format(before["document"]["type"], output_path)
        if export_format is None:
            allowed = sorted(
                _EXPORT_FORMATS.get(before["document"]["type"], set())
            )
            result["error"] = {
                "type": "UnsupportedExportFormat",
                "message": (
                    "unsupported output extension for document type "
                    f"{before['document']['type']}; "
                    f"allowed: {', '.join(allowed) or 'none'}"
                ),
            }
            return result

        if repack and before["document"]["type"] != 1:
            result["error"] = {"type": "UnsupportedGlbMode", "message": "gltf-repack requires a part document"}
            return result

        if stl_options is not None:
            from ..operation_schemas import _validate_parameter
            from ..stl_options import STL_OPTIONS_SCHEMA
            _validate_parameter("stl_options", stl_options, STL_OPTIONS_SCHEMA)
            if export_format != "STL":
                raise StlOptionsError("StlFormatRequired", "stl_options apply only to .stl exports")
            readonly = _com_value(document, "IsOpenedReadOnly")
            viewonly = _com_value(document, "IsOpenedViewOnly")
            if type(readonly) is not bool or type(viewonly) is not bool:
                raise StlOptionsError("SourceStateUnavailable", "source read-only state is not observable")
            if readonly or viewonly:
                raise StlOptionsError("DocumentReadOnly", "STL options refuse read-only or view-only sources")
            option_state = (_com_value(document, "GetUpdateStamp"),
                            active_configuration_name(document))
            if type(option_state[0]) is not int or not isinstance(option_state[1], str) or not option_state[1]:
                raise StlOptionsError("SourceStateUnavailable", "source stamp/configuration is not observable")
            result["stl_source_state"] = {
                "before": {**before, "configuration": option_state[1], "update_stamp": option_state[0]},
                "unchanged": False,
            }
        if step_protocol is not None and not before["document"].get("path"):
            result["error"] = {"type": "SourceNotClean", "message": "STEP options require a saved native source"}
            return result

        warnings = _export_source_warnings(before)
        if allow_part_rebuild_1:
            source = before["document"]
            if (allow_part_rebuild_1 is not True or strict is not True
                    or source["type"] != 1 or not source["path"].lower().endswith(".sldprt")
                    or export_format not in {"STEP", "STP"} or step_protocol is not None):
                result["error"] = {"type": "InvalidExportOptions",
                                   "message": "allow_part_rebuild_1 requires strict plain STEP from a saved part"}
                return result
            result["needs_rebuild"] = before["needs_rebuild"]
            if before["needs_rebuild"] == 1 and source["modified"] is False:
                warnings = [item for item in warnings if item["code"] != "source-needs-rebuild"]
        if repack and not before["document"].get("path"):
            result["error"] = {"type": "SourceNotClean", "message": "gltf-repack requires a saved native part"}
            return result
        if (strict or step_protocol is not None or repack) and warnings:
            result["error"] = {
                "type": "SourceNotClean",
                "message": "source document is not ready for strict export",
                "violations": warnings,
            }
            return result

        plain_glb_calibration = (export_format == "GLB" and not repack
            and os.environ.get("SWCLI_GLB_PLAIN_STAGING_CALIBRATION") == "1")
        if normalize:
            from .step_normalization_artifacts import NormalizationArtifacts

            normalization = NormalizationArtifacts(output_path, result)
            export_path = normalization.original
        elif repack:
            repack_directory = Path(tempfile.mkdtemp(prefix="swcli-gltf-", dir=output_path.parent))
            export_path = repack_directory / "mesh.gltf"
        else:
            temporary_output_path = output_path.with_name(
                f"swcli-{uuid4().hex}.glb" if plain_glb_calibration else
                f".{output_path.stem}.{uuid4().hex}.swcli{output_path.suffix}"
            )
            export_path = temporary_output_path

        if stl_options is not None:
            result["stl_preferences"] = evidence = {}
            preference_scope = stl_preferences(app, stl_options, evidence, document_type=before["document"]["type"])
        else:
            preference_scope = _stl_single_file(
                app, export_format == "STL" and before["document"]["type"] == 2)
        with step_preferences(app, document, step_protocol, step_geometry, result,
                              **({"split_periodic_faces": step_split_periodic_faces}
                                 if step_split_periodic_faces is not None else {}),
                              **({"normalize_ids": step_normalize_ids} if normalize else {})), preference_scope:
            if normalization is not None and os.path.lexists(export_path):
                raise StepExportError("StepEvidenceExists", "native STEP staging path already exists")
            if step_protocol is not None:
                result["mutation"] = {"attempted": True, "may_have_changed": True}
            document.ClearSelection2(True)
            try:
                saved = save_as3(document, str(export_path), receipt=result, stage="document-export")
            except Exception as exc:
                result["error"] = _error(exc)
                raise
            save_error = result["save_errors"]
            if not saved or save_error != 0:
                result["error"] = _export_failure(result)
        if stl_options is not None and not evidence.get("restored"):
            result.setdefault("error", {"type": "ExportPreferenceRestoreFailed",
                                       "message": "STL preferences could not be restored; worker is closed to further option writes"})
            return result

        if not saved or save_error != 0:
            return result
        if not repack and not export_path.is_file():
            result["error"] = _export_failure(result)
            return result

        if repack_directory is not None:
            packed = repack_directory / "mesh.glb"
            try:
                gltf_path, bin_path = native_gltf_files(repack_directory)
                repack_gltf(gltf_path, bin_path, packed)
            except (OSError, ValueError) as exc:
                result["error"] = {"type": "ExportVerificationFailed", "message": str(exc)}
                return result
            export_path = packed

        size_bytes = export_path.stat().st_size
        shortfall = {}
        signature_valid = export_file_valid(export_format, export_path, glb_shortfall=shortfall)
        if size_bytes <= 0 or not signature_valid:
            result["error"] = {
                "type": "ExportVerificationFailed",
                "message": "exported file did not pass content verification",
                "verification": {
                    "non_empty": size_bytes > 0,
                    "signature_valid": signature_valid,
                },
            }
            if shortfall and not repack:
                _explain_incomplete_glb(result["error"], shortfall, before, document)
            if export_format == "GLB" and (plain_glb_calibration or
                    os.environ.get("SWCLI_PRESERVE_REJECTED_GLB") == "1"):
                # Internal owned-fixture diagnostics only. Preserve rejected
                # native bytes separately; never publish them as a valid export
                # or overwrite evidence. Recording errors cannot mask the cause.
                diagnostic = output_path.with_name(output_path.stem + ".invalid-native.glb")
                try:
                    with export_path.open("rb") as source, diagnostic.open("xb") as target:
                        shutil.copyfileobj(source, target)
                    result["error"]["diagnostic_file"] = str(diagnostic)
                except OSError as exc:
                    result["error"]["diagnostic_recording_error"] = str(exc)
            return result

        if stl_options is not None:
            with export_path.open("rb") as stream:
                header = stream.read(84)
            is_binary = len(header) == 84 and size_bytes == 84 + 50 * struct.unpack_from("<I", header, 80)[0]
            if is_binary != (stl_options["encoding"] == "binary"):
                raise StlOptionsError("ExportVerificationFailed", "actual STL encoding differs from requested encoding")
        if normalization is not None:
            if result["save_warnings"] != 0:
                raise StepExportError("StepNormalizationRefused", "native STEP save returned warnings")
            export_path = normalization.prepare(step_protocol, step_split_periodic_faces)
            size_bytes = export_path.stat().st_size
        if step_protocol is not None:
            verify = verify_step_output if step_split_periodic_faces is None else verify_periodic_step_output
            result["step_output"] = verify(export_path, step_protocol, step_geometry)

        after = _export_source_state(document)
        if stl_options is not None:
            observed_option_state = (_com_value(document, "GetUpdateStamp"),
                                     active_configuration_name(document))
            result["stl_source_state"]["after"] = {
                **after, "configuration": observed_option_state[1], "update_stamp": observed_option_state[0]}
            result["stl_source_state"]["unchanged"] = (
                result["stl_source_state"]["after"] == result["stl_source_state"]["before"])
            if not result["stl_source_state"]["unchanged"]:
                raise StlOptionsError("SourceStateChanged", "STL export changed source identity/state; no CAD rollback")
        changes = _export_source_change_warnings(before, after)
        if repack:
            changed = [name for name in ("modified", "update_stamp") if
                       after["document"].get(name) != before["document"].get(name)]
            if changed:
                changes.append({"code": "source-modified", "message": "glTF export changed the source document state",
                                "fields": changed})
        if (strict or stl_options is not None or step_protocol is not None or repack) and changes:
            result["error"] = {
                "type": "SourceStateChanged",
                "message": "export changed the source document state",
                "violations": changes,
            }
            return result
        warnings.extend(changes)

        content = capture_content(export_path, size_bytes) if include_content else None
        if normalization is not None:
            normalization.publish()
        else:
            try:
                if _publish_artifact(export_path, output_path, overwrite):
                    temporary_output_path = None
            except FileExistsError:
                result["error"] = {"type": "OutputExists", "message": "output was created during export"}
                return result

        result["artifact"] = {
            "kind": "cad-export",
            "format": export_format,
            "path": str(output_path),
            "size_bytes": size_bytes,
        }
        if warnings:
            result["warnings"] = warnings
        if content is not None:
            result["artifact"]["content"] = content
        result["ok"] = True
        return result
    except (StepExportError, StlOptionsError, _ExportPreferenceError) as exc:
        detail = {"type": exc.code, "message": str(exc)}
        if "error" in result:
            result["finalization_error"] = detail
        else:
            result["error"] = detail
        return result
    except Exception as exc:
        result.setdefault("error", _error(exc))
        return result
    finally:
        if normalization is not None:
            normalization.finish()
        if "stl_source_state" in result and "after" not in result["stl_source_state"]:
            try:
                state = {**_export_source_state(document),
                         "configuration": active_configuration_name(document),
                         "update_stamp": _com_value(document, "GetUpdateStamp")}
                result["stl_source_state"]["after"] = state
                result["stl_source_state"]["unchanged"] = state == result["stl_source_state"]["before"]
                if not result["stl_source_state"]["unchanged"]:
                    result["ok"] = False
                    result.setdefault("error", {"type": "SourceStateChanged", "message": "source may have changed; no CAD rollback"})
            except Exception as exc:
                result["stl_source_state"]["observation_error"] = _error(exc)
                result["ok"] = False
                result.setdefault("error", {"type": "SourceStateUnavailable", "message": "cannot observe source after export; no CAD rollback"})
        if repack_directory is not None:
            try:
                shutil.rmtree(repack_directory)
            except OSError as exc:
                result.setdefault("warnings", []).append({
                    "code": "temporary-output-cleanup-failed",
                    "message": "failed to remove temporary glTF export directory",
                    "path": str(repack_directory),
                    "error": str(exc),
                })
        if temporary_output_path is not None:
            try:
                temporary_output_path.unlink(missing_ok=True)
            except OSError as exc:
                result.setdefault("warnings", []).append(
                    {
                        "code": "temporary-output-cleanup-failed",
                        "message": "failed to remove temporary export artifact",
                        "path": str(temporary_output_path),
                        "error": str(exc),
                    }
                )
        if owns_com:
            pythoncom.CoUninitialize()


def save_active_windows_document(
    *, app: Any = None, document: Any = None
) -> Dict[str, Any]:
    """Save a selected native document in place and report SOLIDWORKS status."""

    if sys.platform != "win32":
        return _unsupported("document.save")

    result: Dict[str, Any] = {
        "ok": False,
        "action": "document.save",
    }

    import pythoncom
    import win32com.client

    owns_com = app is None
    if owns_com:
        pythoncom.CoInitialize()
    try:
        if app is None:
            try:
                app = win32com.client.GetActiveObject(PROG_ID)
            except Exception as exc:
                result["error"] = {
                    "type": "HostNotRunning",
                    "message": "SOLIDWORKS is not running; use 'swcli daemon start' first",
                    "cause": _error(exc),
                }
                return result

        if document is None:
            document = _com_value(app, "ActiveDoc")
        if document is None:
            result["error"] = {
                "type": "NoActiveDocument",
                "message": "SOLIDWORKS has no active document",
            }
            return result

        before = _describe_document(document)
        result["document"] = before
        errors = win32com.client.VARIANT(
            pythoncom.VT_BYREF | pythoncom.VT_I4, 0
        )
        warnings = win32com.client.VARIANT(
            pythoncom.VT_BYREF | pythoncom.VT_I4, 0
        )
        # Once Save3 starts, even an exception cannot prove that nothing was
        # persisted. Keep the first native failure if post-save reads also fail.
        try:
            returned = native_call("document-save", "ModelDoc2.Save3", lambda: document.Save3(1, errors, warnings))
            if type(returned) is not bool:
                raise RuntimeError("ModelDoc2.Save3 returned a non-boolean result")
            result["api_saved"] = returned
            error_code = int(errors.value)
            result["save_errors"] = error_code
            result["save_error_names"] = _bitmask_names(error_code, _SAVE_ERRORS)
            if not returned or error_code != 0:
                result["error"] = {
                    "type": "SaveFailed",
                    "message": "SOLIDWORKS failed to save the active document",
                }
            warning_code = int(warnings.value)
            result["save_warnings"] = warning_code
            result["save_warning_names"] = _bitmask_names(warning_code, _SAVE_WARNINGS)
            after = _describe_document(document)
            result["document_after"] = after
        except Exception as exc:
            if "error" in result:
                result["warnings"] = [{"code": "save-postcheck-failed",
                                       "message": f"{type(exc).__name__}: {exc}"}]
            else:
                result["error"] = _error(exc)
            result["error"].update(save_attempted=True, may_have_changed=True)
            return result
        if "error" in result:
            return result
        if after.get("modified"):
            result["error"] = {
                "type": "DocumentStillModified",
                "message": "SOLIDWORKS left the document modified after saving",
            }
            return result

        result["ok"] = True
        return result
    except Exception as exc:
        result["error"] = _error(exc)
        return result
    finally:
        if owns_com:
            pythoncom.CoUninitialize()


def close_active_windows_document(
    *, discard: bool = False, app: Any = None, document: Any = None
) -> Dict[str, Any]:
    """Close a selected document, refusing to discard modifications by default."""

    if sys.platform != "win32":
        return _unsupported("document.close")

    import pythoncom
    import win32com.client

    result: Dict[str, Any] = {
        "ok": False,
        "action": "document.close",
        "discard": discard,
        "closed": False,
    }
    owns_com = app is None
    if owns_com:
        pythoncom.CoInitialize()
    try:
        if app is None:
            try:
                app = win32com.client.GetActiveObject(PROG_ID)
            except Exception as exc:
                result["error"] = {
                    "type": "HostNotRunning",
                    "message": "SOLIDWORKS is not running; use 'swcli daemon start' first",
                    "cause": _error(exc),
                }
                return result

        if document is None:
            document = _com_value(app, "ActiveDoc")
        if document is None:
            result["error"] = {
                "type": "NoActiveDocument",
                "message": "SOLIDWORKS has no active document",
            }
            return result

        snapshot = _describe_document(document)
        result["document"] = snapshot
        if snapshot["modified"] and not discard:
            result["error"] = {
                "type": "ModifiedDocument",
                "message": "refusing to discard modifications; save the document or use --discard",
            }
            return result

        try:
            survivors = before_close(app, document, snapshot["title"])
            if (_com_value(document, "GetTitle") != snapshot["title"]
                    or _com_value(document, "GetSaveFlag") is not snapshot["modified"]):
                raise ValueError("title or modification state changed before close")
        except Exception as exc:
            result["error"] = {"type": "CloseTargetAmbiguous", "message": str(exc)}
            return result
        native_call(
            "document-close", "SldWorks.CloseDoc",
            lambda: app.CloseDoc(snapshot["title"]),
        )
        try:
            departed = after_close(app, snapshot["title"], survivors)
        except Exception as exc:
            result["error"] = {"type": "CloseUnverified", "message": str(exc)}
            return result
        if not departed:
            result["error"] = {"type": "CloseTargetStillOpen",
                               "message": "document title still present after CloseDoc"}
            return result
        result.update({"ok": True, "closed": True})
        return result
    except Exception as exc:
        result["error"] = _error(exc)
        return result
    finally:
        if owns_com:
            pythoncom.CoUninitialize()


def diagnose_active_windows_document(
    *, parametric: bool = False, max_features: int = 500, app: Any = None, document: Any = None,
    assembly_references: bool = False, reference_pair=None, check_reference_files: bool = False,
) -> Dict[str, Any]:
    """Report rebuild state and per-feature errors without modifying the model."""

    if sys.platform != "win32":
        return _unsupported("document.diagnose")

    import pythoncom
    import win32com.client

    result: Dict[str, Any] = {"ok": False, "action": "document.diagnose"}
    owns_com = app is None
    if owns_com:
        pythoncom.CoInitialize()
    try:
        if app is None:
            try:
                app = win32com.client.GetActiveObject(PROG_ID)
            except Exception as exc:
                result["error"] = {
                    "type": "HostNotRunning",
                    "message": "SOLIDWORKS is not running; use 'swcli daemon start' first",
                    "cause": _error(exc),
                }
                return result

        if document is None:
            document = _com_value(app, "ActiveDoc")
        if document is None:
            result["error"] = {
                "type": "NoActiveDocument",
                "message": "SOLIDWORKS has no active document",
            }
            return result

        extension = _com_value(document, "Extension")
        result["document"] = _describe_document(document)
        result["needs_rebuild"] = int(_com_value(extension, "NeedsRebuild2"))
        if assembly_references:
            from .windows_assembly_diagnostics import begin
            if parametric:
                raise ValueError("assembly and parametric diagnostics are mutually exclusive")
            finish = begin(app, document, result["document"], result["needs_rebuild"],
                           reference_pair, check_reference_files)
            diagnostics = _diagnose_features(document, max_features)
            result["assembly_references"] = finish()
            result["diagnostics"] = diagnostics
        elif parametric:
            from .windows_parametric import state, snapshot
            if _com_value(document, "GetType") != 1:
                raise ValueError("parametric diagnostics require a part")
            before = state(document)
            features = []
            diagnostics = _diagnose_features(document, max_features, observations=features)
            result["parametric"] = snapshot(document, before, features, diagnostics["truncated"])
            result["diagnostics"] = diagnostics
        else:
            result["diagnostics"] = _diagnose_features(document, max_features)
        result["ok"] = True
        return result
    except Exception as exc:
        result["error"] = _error(exc)
        return result
    finally:
        if owns_com:
            pythoncom.CoUninitialize()


def rebuild_active_windows_document(
    *,
    force: bool = False,
    top_only: bool = False,
    max_features: int = 500,
    app: Any = None,
    document: Any = None,
) -> Dict[str, Any]:
    """Rebuild the active configuration and return post-rebuild diagnostics."""

    if sys.platform != "win32":
        return _unsupported("document.rebuild")

    import pythoncom
    import win32com.client

    result: Dict[str, Any] = {
        "ok": False,
        "action": "document.rebuild",
        "force": force,
        "top_only": top_only,
    }
    owns_com = app is None
    if owns_com:
        pythoncom.CoInitialize()
    try:
        if app is None:
            try:
                app = win32com.client.GetActiveObject(PROG_ID)
            except Exception as exc:
                result["error"] = {
                    "type": "HostNotRunning",
                    "message": "SOLIDWORKS is not running; use 'swcli daemon start' first",
                    "cause": _error(exc),
                }
                return result

        if document is None:
            document = _com_value(app, "ActiveDoc")
        if document is None:
            result["error"] = {
                "type": "NoActiveDocument",
                "message": "SOLIDWORKS has no active document",
            }
            return result

        extension = _com_value(document, "Extension")
        result["needs_rebuild_before"] = int(
            _com_value(extension, "NeedsRebuild2")
        )
        if force:
            rebuilt = bool(document.ForceRebuild3(top_only))
        else:
            rebuilt = bool(_com_value(document, "EditRebuild3"))
        result["rebuilt"] = rebuilt
        result["needs_rebuild_after"] = int(
            _com_value(extension, "NeedsRebuild2")
        )
        result["document"] = _describe_document(document)
        result["diagnostics"] = _diagnose_features(document, max_features)
        if not rebuilt:
            result["error"] = {
                "type": "RebuildFailed",
                "message": "SOLIDWORKS reported rebuild errors",
            }
            return result

        result["ok"] = True
        return result
    except Exception as exc:
        result["error"] = _error(exc)
        return result
    finally:
        if owns_com:
            pythoncom.CoUninitialize()

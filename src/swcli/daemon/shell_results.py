"""Host boundary and public receipt for the fixed shell operation."""

import sys

from ..hosts.windows import _com_value
from ..windows_tray import is_wine


def require_supported_shell_host(app):
    if sys.platform != "win32" or is_wine() or _com_value(app, "RevisionNumber") != "33.5.0":
        raise RuntimeError("shell requires native Windows SOLIDWORKS 2025 SP5.0")


def shell_result(native):
    result = {key: native[key] for key in (
        "ok", "action", "mutation", "feature", "error", "before_volume_mm3", "diagnostics",
    ) if key in native}
    result["cleanup_errors"] = [
        {"stage": item["stage"], "error": item["error"]["message"]}
        for item in native["cleanup_errors"]
    ]
    if native["ok"]:
        definition, geometry = native["definition"], native["geometry"]
        result["verification"] = {
            "thickness_mm": definition["thickness_m"] * 1000,
            "direction": "inward" if definition["direction"] == 0 else "outward",
            "removed_faces": definition["removed_faces"],
            "multiple_thickness_faces": definition["multiple_thickness_faces"],
            "opening_face_verified": definition["opening_face_verified"],
            "rim_loop_count": geometry["rim_loop_count"],
            "solid_body_count": geometry["faces"]["body_count"],
        }
        result["after_volume_mm3"] = geometry["volume_mm3"]
    elif "error" not in result:
        result["error"] = {"type": "ShellRestorationFailed", "message": "shell cleanup failed"}
    return result

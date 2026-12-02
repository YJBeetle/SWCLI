"""Reject ambiguous native CI inputs before private runtime jobs can start."""
import json
import os

FEATURE_REFS = {
    "native_topology_targeted": "refs/heads/codex/swcli-topology-references",
    "image_quality_calibration": "refs/heads/codex/docprops-export-options",
    "image_quality_public_acceptance": "refs/heads/codex/docprops-export-options",
    "dimension_format_public": "refs/heads/codex/docprops-dimension-format",
    "dimension_format_calibration": "refs/heads/codex/docprops-dimension-format",
    "line_font_public": "refs/heads/codex/docprops-line-style",
    "line_font_calibration": "refs/heads/codex/docprops-line-style",
    "stl_options_public": "refs/heads/codex/swcli-stl-export-options",
    "stl_options_targeted": "refs/heads/codex/swcli-stl-export-options",
    "calibrate_font_scopes": "refs/heads/codex/docprops-font-scopes",
    "calibrate_tolerances": "refs/heads/codex/docprops-tolerances",
    "accept_tolerances": "refs/heads/codex/docprops-tolerances",
    "detailing_calibration": "refs/heads/codex/docprops-detailing",
    "detailing_public_gate": "refs/heads/codex/docprops-detailing",
    "native_revolve_calibration": "refs/heads/codex/swcli-revolve-feature",
    "native_revolve_public": "refs/heads/codex/swcli-revolve-feature",
}
FLAGS = ("native_full", *FEATURE_REFS)
DRAWING_EXIT_REF = "refs/heads/codex/drawing-exit-x64-20261202"
DRAWING_HOLE_TABLE_REF = "refs/heads/codex/drawing-hole-table-x64-20261202"
DETAILING_LINES_REF = "refs/heads/codex/docprops-detailing-next"
UNITS_FLAGS = ("units_calibration", "units_write_calibration", "units_public_acceptance")


def enabled(value):
    if type(value) is bool:
        return value
    if isinstance(value, str) and value in ("", "true", "false"):
        return value == "true"
    raise ValueError("native scope flags must be booleans")


def resolve(event, ref, inputs):
    if not isinstance(inputs, dict):
        raise ValueError("workflow inputs must be an object")
    font_profile = inputs.get("font_scopes_profile", "internal")
    if font_profile not in ("internal", "public-notes"):
        raise ValueError("unknown font profile")
    if font_profile != "internal" and not enabled(inputs.get("calibrate_font_scopes", False)):
        raise ValueError("font public profile requires font validation")
    selected = [key for key in FLAGS if enabled(inputs.get(key, False))]
    if event != "workflow_dispatch":
        if selected:
            raise ValueError("native scope flags require workflow_dispatch")
        return "full" if event == "push" and ref.startswith("refs/tags/v") else "portable"
    if len(selected) > 1:
        raise ValueError("choose one native scope; full and feature profiles are mutually exclusive")
    if not selected:
        return "portable"
    scope = selected[0]
    if scope == "detailing_public_gate" and ref == DETAILING_LINES_REF:
        if any(enabled(inputs.get(key, False)) for key in UNITS_FLAGS):
            raise ValueError("drawing line defaults public scope is exclusive")
        return "detailing-lines-public"
    # Explicit second branch of the bounded readonly topology selector. The
    # original part-topology branch/profile remains unchanged below.
    if scope == "native_topology_targeted" and ref == "refs/heads/codex/swcli-assembly-mates-active":
        if any(enabled(inputs.get(key, False)) for key in UNITS_FLAGS):
            raise ValueError("assembly readonly public scope is exclusive")
        return "assembly-targets-readonly-public"
    if scope == "native_topology_targeted" and ref in (DRAWING_EXIT_REF, DRAWING_HOLE_TABLE_REF):
        if any(enabled(inputs.get(key, False)) for key in UNITS_FLAGS):
            raise ValueError("x64 drawing diagnostic scope is exclusive")
        return ("native_drawing_exit_targeted" if ref == DRAWING_EXIT_REF
                else "native_drawing_hole_table_targeted")
    if scope in FEATURE_REFS and ref != FEATURE_REFS[scope]:
        raise ValueError("feature profile requires its exact development branch: " + scope)
    return {"native_full": "full", "calibrate_tolerances": "tolerances-calibration",
            "accept_tolerances": "tolerances-public"}.get(scope, scope)


def main():
    profile = resolve(os.environ["GITHUB_EVENT_NAME"], os.environ["GITHUB_REF"],
                      json.loads(os.environ.get("SWCLI_NATIVE_INPUTS", "{}")))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
            stream.write("profile=" + profile + "\n")
    print("Validated native scope: " + profile)


if __name__ == "__main__":
    main()

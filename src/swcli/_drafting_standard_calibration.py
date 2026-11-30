"""Private fixture controls for the owned drawing calibration, with no operation registration."""

import hashlib
import re
import stat
from pathlib import Path

from .hosts.windows_document_preferences_guard import capture_foreground, verify_foreground


MAX_FIXTURE_BYTES = 16 * 1024 * 1024
BUILTIN_NAMES = {"ansi", "iso", "din", "jis", "bsi", "gost", "gb"}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def file_info(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400,
            "expected a regular non-reparse .sldstd file")
    require(0 < info.st_size <= MAX_FIXTURE_BYTES, "empty or oversized .sldstd file")
    with path.open("rb") as stream:
        data = stream.read(MAX_FIXTURE_BYTES + 1)
    require(len(data) == info.st_size, ".sldstd length changed while reading")
    return {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}, data


def fixture_input(path, sha256, name, workspace):
    path = Path(path)
    require(path.is_absolute() and ".." not in path.parts and workspace in path.parents,
            "fixture must be an absolute local path beneath C:\\Workspace")
    ancestors = list(path.parents)
    for parent in ancestors[:ancestors.index(workspace) + 1]:
        info = parent.lstat()
        require(stat.S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400,
                "fixture directory cannot be a symlink or a reparse point")
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\.sldstd", path.name, re.IGNORECASE),
            "fixture needs a simple .sldstd filename")
    require(type(sha256) is str and re.fullmatch(r"[0-9a-f]{64}", sha256), "expected SHA256 is required")
    require(type(name) is str and 0 < len(name) <= 120 and name == name.strip()
            and name.isprintable() and name.casefold() not in BUILTIN_NAMES,
            "expected exact non-built-in native standard name is required")
    evidence, data = file_info(path)
    require(evidence["sha256"] == sha256, "fixture SHA256 differs")
    return evidence, data


def stage_fixture(calibration):
    args = calibration.args
    original = Path(args.custom_fixture)
    workspace = Path(r"C:\Workspace").resolve()
    evidence, data = fixture_input(original, args.custom_sha256, args.custom_name, workspace)
    calibration.source_file(original, "custom-external-source")
    require(file_info(original)[0] == evidence, "original .sldstd changed while staging")
    destination = calibration.output / "staged-input"
    destination.mkdir()
    staged = destination / original.name
    with staged.open("xb") as stream:
        stream.write(data)
    require(file_info(staged)[0] == evidence, "staged .sldstd bytes differ")
    calibration.source_file(staged, "custom-native-import-copy")
    return staged


def read_identity(calibration, document, label):
    extension = calibration.get(document, "Extension", label)
    preference = calibration.constants["swDetailingDimensionStandardName"]
    option = calibration.constants["swDetailingNoOptionSpecified"]
    name = calibration.call(label + ".GetUserPreferenceString", lambda: extension.GetUserPreferenceString(preference, option))
    names = calibration.get(extension, "GetDraftingStandardNames", label)
    require(type(name) is str and bool(name.strip()), "native drafting standard name is unreadable")
    require(type(names) in (tuple, list) and 0 < len(names) <= 64
            and all(type(item) is str and item.strip() for item in names),
            "native supplied drafting-standard list is unreadable")
    normalized = [item.strip().casefold() for item in names]
    require(len(set(normalized)) == len(normalized), "duplicate native supplied drafting-standard names")
    return {"name": name, "supplied_names": list(names)}


def custom_roundtrip(calibration, document, front, case):
    """Load once in a clean background drawing, export once, save and reopen RO."""
    case_number = len(calibration.report["cases"])
    first = case_number == 1
    label = "custom-input" if first else "custom-export-replay"
    expected_name = calibration.args.custom_name
    path = calibration.custom_input
    metadata = file_info(path)[0]
    fingerprint = calibration.args.custom_sha256 if first else calibration.report["cases"][0]["custom"]["export"]["sha256"]
    require(metadata["sha256"] == fingerprint, "import copy differs from its bound digest")
    row = case["custom"] = {"input": {"path": str(path), **metadata}, "name": expected_name,
                           "load_calls": 0, "export_calls": 0,
                           "mutation": {"attempted": False, "may_have_changed": False}}
    calibration.report_changed()
    state = list(calibration.call(label + ".state", lambda: calibration.native_state(document)))
    context = calibration.writable(document, label)
    peer = calibration.call(label + ".capture-peer", lambda: capture_foreground(calibration.app, document))

    def observe(doc, kind, foreground, known, edit, step, expected=None):
        # Save/RO reopen intentionally changes the target title/path or handle.
        # Keep the original foreground peer baseline for every read.
        def observed_guard():
            current = capture_foreground(calibration.app, doc)
            require(current[2] is not None, "expected a separate foreground peer")
            bound = (peer[0], current[1], peer[2])
            verify_foreground(calibration.app, doc, bound)
            return bound

        guard = calibration.call(step + ".capture-target", observed_guard)
        snapshot = calibration.standard_observe(doc, kind, foreground, known, edit, step)
        identity = read_identity(calibration, doc, step)
        row[step] = identity
        calibration.report_changed()
        calibration.persist()
        calibration.call(step + ".verify-edit", lambda: calibration.verify_context(calibration.app, doc, edit))
        require(list(calibration.call(step + ".verify-state", lambda: calibration.native_state(doc))) == list(known),
                "name getter changed drawing state")
        calibration.call(step + ".verify-peer", lambda: verify_foreground(calibration.app, doc, guard))
        if expected is not None:
            require(identity["name"] == expected, "loaded native name differs from expected custom name")
            require(set(identity["supplied_names"]) == set(row[label + ".before"]["supplied_names"]),
                    "supplied drafting-standard list changed")
        return snapshot

    def verify_peer(step):
        calibration.call(step + ".verify-peer", lambda: verify_foreground(calibration.app, document, peer))

    before = row["before"] = observe(document, "drawing", front, state, context, label + ".before")
    calibration.report_changed()
    builtin = {name.casefold() for name in row[label + ".before"]["supplied_names"]}
    require(state[0] == 3 and state[2] is False and before["standard"]["value"] in BUILTIN_NAMES
            and row[label + ".before"]["name"].casefold() in builtin and expected_name.casefold() not in builtin,
            "drawing baseline or intended custom identity is ambiguous")
    extension = calibration.get(document, "Extension", label)
    calibration.mutation_guard(document, front, state, context, label + ".before-load")
    verify_peer(label + ".before-load")
    row["load_calls"] = 1
    row["mutation"] = {"attempted": True, "may_have_changed": True}
    calibration.report_changed()
    row["load_return"] = calibration.call(label + ".LoadDraftingStandard.once", lambda: extension.LoadDraftingStandard(str(path)))
    calibration.report_changed()
    calibration.persist()
    require(row["load_return"] is True, "LoadDraftingStandard did not return strict True")
    require(file_info(path)[0] == metadata, "LoadDraftingStandard changed the input copy")
    verify_peer(label + ".after-load")
    changed_state = calibration.changed_context(document, front, state, context, label + ".after-load")
    after = row["after"] = observe(document, "drawing", front, changed_state, context, label + ".after", expected_name)
    row["diff"] = calibration.standard_diff(before, after)
    calibration.report_changed()
    require(after["standard"]["value"] in BUILTIN_NAMES | {"custom"}, "unsupported native overall code after load")
    require(any(diff["path"].startswith("/observed_defaults/") for diff in row["diff"]),
            "fixture changed the name but showed no difference in the fixed linked settings")
    if not first:
        require(calibration.standard_key(after) == calibration.standard_key(calibration.report["cases"][0]["custom"]["after"]),
                "export replay changed the observed drafting defaults")

    verify_peer(label + ".before-dirty")
    final, final_state = calibration.standard_mark_dirty(document, "drawing", front, after, changed_state, context, label,
                                                        before_dirty=lambda: verify_peer(label + ".at-dirty"))
    row["final"] = final
    calibration.report_changed()
    if first:
        folder = calibration.output / "exported-standard"
        folder.mkdir()
        destination = folder / path.name
        calibration.mutation_guard(document, front, final_state, context, label + ".before-export")
        verify_peer(label + ".before-export")
        row["export_calls"] = 1
        row["export_path"] = str(destination)
        calibration.report_changed()
        row["export_return"] = calibration.call(label + ".SaveDraftingStandard.once",
                                               lambda: extension.SaveDraftingStandard(str(destination)))
        calibration.report_changed()
        calibration.persist()
        require(row["export_return"] is True, "SaveDraftingStandard did not return strict True")
        row["export"] = file_info(destination)[0]
        calibration.report_changed()
        calibration.source_file(destination, "custom-native-export")
        observed = observe(document, "drawing", front, final_state, context, label + ".after-export", expected_name)
        require(calibration.standard_key(observed) == calibration.standard_key(final), "export changed drawing preferences")
        calibration.custom_export = destination
    verify_peer(label + ".before-save")

    def persisted(doc, kind, foreground, known, edit, step):
        return observe(doc, kind, foreground, known, edit, step, expected_name)

    reopened = calibration.standard_roundtrip(document, "drawing", front, final, final_state, context, row, label,
                                              False, observe=persisted)
    row["success"] = True
    calibration.report_changed()
    calibration.persist()
    return reopened


GENERATION_FIELD = "bent_leader.enabled"


def generate_fixture(calibration, document, case):
    """Seed one custom field, copy once, and export only the proven current name."""
    from .document_annotations import ANNOTATION_FIELDS

    name = calibration.args.custom_name
    require(re.fullmatch(r"SWCLI_Custom_GB_[0-9a-f]{12}", name), "invalid generated custom name")
    destination = calibration.output / (name + ".sldstd")
    require(not destination.exists() and not destination.is_symlink(), "generation output already exists")
    baseline = Path(case["baseline"]["path"])
    baseline_info = {"sha256": case["baseline"]["sha256"], "size": case["baseline"]["size"]}
    require(file_info(baseline)[0] == baseline_info, "source drawing bytes differ from baseline")
    require(Path(calibration.get(document, "GetPathName", "generate")).resolve() == baseline,
            "generation target is not the owned baseline drawing")
    row = case["fixture_generation"] = {"expected_name": name, "field": GENERATION_FIELD,
                                        "steps": {}, "output": str(destination)}
    calibration.report_changed()
    state = list(calibration.call("generate.state", lambda: calibration.native_state(document)))
    edit = calibration.writable(document, "generate")
    guard = calibration.call("generate.capture-identity", lambda: capture_foreground(calibration.app, document))

    def verify(known, label):
        calibration.call(label + ".verify-identity", lambda: verify_foreground(calibration.app, document, guard))
        calibration.call(label + ".verify-edit", lambda: calibration.verify_context(calibration.app, document, edit))
        require(list(calibration.call(label + ".verify-state", lambda: calibration.native_state(document))) == known,
                "generation state changed while observing the document")

    def observe(known, stage):
        label = "generate." + stage
        verify(known, label + ".before-read")
        snapshot = calibration.standard_observe(document, "drawing", document, known, edit, label)
        identity = read_identity(calibration, document, label)
        row[stage] = {"identity": identity, "profile": snapshot, "state": known}
        calibration.report_changed()
        calibration.persist()
        verify(known, label + ".after-read")
        return row[stage]

    def call_once(method, action):
        label = "generate." + method
        calibration.mutation_guard(document, document, state, edit, label + ".guard")
        verify(state, label + ".preflight")
        receipt = row["steps"][method] = {"attempted": True, "may_have_changed": True}
        calibration.report_changed()
        receipt["native_return"] = calibration.call(label + ".once", action)
        calibration.report_changed()
        calibration.persist()
        require(receipt["native_return"] is True, method + " did not return strict True")

    before = observe(state, "before")
    builtin = {item.strip().casefold() for item in before["identity"]["supplied_names"]}
    require(state[0] == 3 and state[2] is False and before["profile"]["standard"] == {"value": "gb", "native_value": 7}
            and before["identity"]["name"].casefold() == "gb" and "gb" in builtin and name.casefold() not in builtin,
            "fixture generation needs a clean drawing with the built-in GB standard selected")
    field = ANNOTATION_FIELDS[GENERATION_FIELD]
    require((calibration.constants["swDetailingAnnotationUseBentLeaders"],
             calibration.constants["swDetailingNoOptionSpecified"]) == (field["preference"], field["option"]),
            "installed bent-leader toggle ID differs")

    def observed_toggle(snapshot):
        node = snapshot["profile"]["observed_defaults"]["annotations"][GENERATION_FIELD]
        require(type(node["value"]) is bool and node["value"] is node["native_value"], "invalid native toggle")
        return node["value"]

    old = observed_toggle(before)
    target = not old
    row["toggle"] = {"before": old, "requested": target}
    calibration.report_changed()
    extension = calibration.get(document, "Extension", "generate")
    call_once("SetUserPreferenceToggle", lambda: extension.SetUserPreferenceToggle(field["preference"], field["option"], target))
    state = calibration.changed_context(document, document, state, edit, "generate.after-toggle")
    seeded = observe(state, "seeded")
    require(observed_toggle(seeded) is target, "seed toggle did not read back")
    current_name = seeded["identity"]["name"].strip().casefold()
    require(current_name not in builtin and current_name not in BUILTIN_NAMES and current_name != name.casefold(),
            "GB edit did not expose a distinct current custom name; use the separate UI fixture procedure")
    call_once("CopyDraftingStandard", lambda: extension.CopyDraftingStandard(name))
    state = calibration.changed_context(document, document, state, edit, "generate.after-copy")
    copied = observe(state, "copied")
    require(copied["identity"]["name"] == name,
            "CopyDraftingStandard did not select the requested custom name; use the separate UI fixture procedure")
    require(calibration.standard_key(copied["profile"]["observed_defaults"]) ==
            calibration.standard_key(seeded["profile"]["observed_defaults"]), "Copy changed the sampled drafting settings")
    require(not destination.exists() and not destination.is_symlink(), "generation output became occupied")
    call_once("SaveDraftingStandard", lambda: extension.SaveDraftingStandard(str(destination)))
    exported, _ = file_info(destination)
    calibration.source_file(destination, "generated-custom-standard")
    after = observe(state, "after_export")
    require(calibration.standard_key(after) == calibration.standard_key(copied),
            "export changed current name, sampled profile or drawing state")
    require(file_info(baseline)[0] == baseline_info, "source drawing bytes changed during fixture generation")
    row["fixture"] = {"path": str(destination), **exported}
    row["baseline_unchanged"] = True
    row["success"] = True
    calibration.report_changed()
    calibration.persist()

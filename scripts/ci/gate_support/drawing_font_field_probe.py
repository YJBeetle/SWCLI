"""Run one unpublished drawing-font experiment with a saved-file witness."""

from copy import deepcopy
from hashlib import sha256
from math import isclose
from pathlib import Path
import json
import stat

from swcli.document_font_scopes import validate_font_scopes
from swcli.font_snapshot import (
    FONT_MEMBERS, font_native_normalizations, font_requested_value_matches, font_snapshot,
    validate_font_snapshot,
)


FIELDS = {
    "height_mm": 4.5,
    "height_points": 22,
    "bold": True,
    "italic": True,
    "underline": True,
    "strikeout": True,
}
PAIRS = {"linear": (1, 206), "general_table": (7, 0)}
SEED_SHA256 = {
    "linear": "e6f442b605320ac1209d80a4893bf2e00591ae0616c12a3f6311fe3d84b0a35e",
    "general_table": "e8e60fb74c178c2adad6e71da0384f96a4dc10afd029f1e170b0669a0dbdd974",
}
ORIGINAL_SHA256 = {
    "linear": "f48778f6f98f6d2ef30e58c8653a61cc3828c465691178ccb10bd537fe926a71",
    "general_table": "45a6a846daa61eb0f50703e1b3d788ec3a104cde5dab07f16d03fabf7081064a",
}


class Conflict(RuntimeError):
    """A full font CAS observation differs."""


class ReadOnly(RuntimeError):
    """The target is actually open read-only."""


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def exact(old, new):
    """Full evidence comparisons preserve the distinction between bool, int and float."""
    if type(old) is not type(new):
        return False
    if isinstance(old, dict):
        return old.keys() == new.keys() and all(exact(value, new[key]) for key, value in old.items())
    if isinstance(old, (list, tuple)):
        return len(old) == len(new) and all(exact(left, right) for left, right in zip(old, new))
    return old == new


def compare_cas(snapshot, expected):
    require(set(expected) == {"legacy", "scope"}, "Expected separate complete legacy and selected-scope snapshots")
    validate_font_scopes(expected["legacy"])
    validate_font_snapshot(expected["scope"])
    if not exact(snapshot["legacy"], expected["legacy"]):
        raise Conflict("Legacy font CAS differs")
    if not exact(font_snapshot(snapshot["raw"]), expected["scope"]):
        raise Conflict("Selected font CAS differs")


def transition(scope, field, value, before, after):
    old, new = before["raw"], after["raw"]
    member = FONT_MEMBERS[field]
    normalizations = font_native_normalizations(old, new, member)
    require(font_requested_value_matches(font_snapshot(new), field, value),
            "Document default did not read back the requested value and active unit")
    require(exact(before["legacy"], after["legacy"]) and exact(before["protected"], after["protected"]),
            "Another document font default changed")
    old_object, new_object = before["witness"], after["witness"]
    require(exact(old_object["identity"], new_object["identity"]), "Inheritance roles, identity or text changed")
    require(exact(old_object["local"], new_object["local"]), "Local override changed")
    require(all(exact(new, inherited) for inherited in new_object["inherited"]),
            "Inheriting object did not follow the complete raw default")
    if scope == "linear":
        old_display, new_display = old_object["display"], new_object["display"]
        require(old_display["face"] == new_display["face"] == new["TypeFaceName"],
                "The inherited display changed font name")
        if field == "height_mm":
            require(isclose(new_display["height_m"], value / 1000.0, rel_tol=1e-12, abs_tol=1e-12),
                    "The inherited display did not follow the millimeter height")
        elif field == "height_points":
            # Read the renderer in metres. Its point conversion is part of the observation.
            require(new_display["height_m"] > old_display["height_m"],
                    "The inherited display did not grow for the chosen point target")
        else:
            require(exact(old_display["height_m"], new_display["height_m"]),
                    "Style changed the inherited display height")
    return normalizations


class Journal:
    def __init__(self, output, report):
        self.path = output / "report.json"
        self.stage = "setup"
        self.data = dict(report, success=False, failure=None, cleanup_errors=[], cleanup=[], frames={},
                         calls={"assignment": 0, "setter": 0, "save_flag": 0, "save": 0}, controls={})

    def flush(self):
        pending = self.path.with_suffix(".tmp")
        pending.write_text(json.dumps(self.data, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        pending.replace(self.path)

    def step(self, stage):
        self.stage = stage
        self.data["stage"] = stage
        self.flush()

    def clean(self, stage, callback):
        try:
            callback()
        except Exception as error:
            event = dict(stage=stage, type=type(error).__name__, message=str(error))
            self.data["cleanup_errors"].append(event)
        else:
            self.data["cleanup"].append(stage)
        self.flush()

    def capture(self, host, name):
        buffer, snapshot = host.observe()
        self.data["frames"][name] = snapshot
        self.flush()
        return buffer, snapshot


def edit(host, journal, scope, field, value, expected, *, stamp):
    before_state = host.state(read_only=False)
    if type(stamp) is not int or before_state["stamp"] != stamp:
        raise Conflict("Drawing update stamp changed")
    host.check(before_state, read_only=False)
    buffer, before = host.observe()
    compare_cas(before, expected)
    host.check(before_state, read_only=False)
    if font_requested_value_matches(font_snapshot(before["raw"]), field, value):
        return False
    require(before_state["modified"] is False, "Expected a clean drawing for a changed write")
    member = FONT_MEMBERS[field]
    journal.data["frames"]["before_assignment"] = before
    journal.step("assign-buffer")
    journal.data["calls"]["assignment"] += 1
    journal.flush()
    host.assign(buffer, member, value / 1000.0 if field == "height_mm" else value)
    raw_buffer = host.raw_font(buffer)
    journal.data["buffer"] = raw_buffer
    journal.flush()
    journal.data["buffer_normalizations"] = font_native_normalizations(before["raw"], raw_buffer, member)
    # Final document readback proves the active mode. The buffer may still report its old mode.
    target = value / 1000.0 if field == "height_mm" else value
    actual = raw_buffer[member]
    require((type(actual) in (int, float) and isclose(actual, target, rel_tol=1e-12, abs_tol=1e-12))
            if field == "height_mm" else exact(actual, target), "The detached buffer did not read the requested field")
    _, live = journal.capture(host, "after_buffer")
    require(exact(live, before), "Changing the buffer modified the live drawing")
    host.check(before_state, read_only=False)
    journal.step("set-document-default")
    journal.data["calls"]["setter"] += 1
    journal.flush()
    returned = host.set_format(PAIRS[scope], buffer)
    journal.data["setter_returned"] = returned
    journal.flush()
    require(returned is True, "SetUserPreferenceTextFormat did not return true")
    _, after = journal.capture(host, "after_setter")
    after_state = host.state(read_only=False)
    journal.data["setter_state"] = after_state
    journal.flush()
    host.check(after_state, read_only=False)
    journal.data["readback_normalizations"] = transition(scope, field, value, before, after)
    journal.step("verify-dirty-and-pre-save")
    if after_state["modified"] is False:
        journal.data["calls"]["save_flag"] += 1
        journal.flush()
        host.mark_dirty()
    dirty = host.state(read_only=False)
    journal.data["pre_save_state"] = dirty
    journal.flush()
    require(dirty["modified"] is True, "The drawing did not become dirty")
    host.check(dirty, read_only=False)
    _, final = journal.capture(host, "pre_save")
    require(exact(final, after), "Font witness changed before SaveAs3")
    return True


def stopped_control(journal, name, expected_error, callback):
    before = journal.data["calls"].copy()
    try:
        result = callback()
    except (Conflict, ReadOnly) as error:
        require(type(error) is expected_error, "Control stopped at the wrong boundary: " + name)
        result = type(error).__name__
    else:
        require(expected_error is None and result is False, "Control did not reject or return a no-op: " + name)
        result = "same_value"
    require(journal.data["calls"] == before, "Control performed a mutating call: " + name)
    journal.data["controls"][name] = dict(result=result, mutation_calls=0)
    journal.flush()


def original_state(path):
    return dict(sha256=digest(path), read_only=not bool(path.stat().st_mode & stat.S_IWRITE))


def run_case(output, scope, field, seed, sealed, make_host, provenance):
    """Each invocation handles one field and creates at most one saved drawing."""
    output.mkdir(parents=True, exist_ok=False)
    value = FIELDS[field]
    journal = Journal(output, {"scope": scope, "field": field, "value": value,
                               "preference": list(PAIRS[scope]), "source": provenance,
                               "hosts": {}, "open": {}, "save": {}})
    work = output / (scope + "-work.SLDDRW")
    saved = output / (scope + "-saved.SLDDRW")
    active = None
    original = None
    try:
        journal.step("pin-and-copy-seed")
        original = original_state(seed)
        require(original["sha256"] == SEED_SHA256[scope], "Seed SHA-256 differs")
        journal.data["seed"] = original
        with work.open("xb") as stream:
            stream.write(seed.read_bytes())
        work.chmod(stat.S_IREAD | stat.S_IWRITE)
        require(digest(work) == original["sha256"], "Editable copy differs from the seed")
        journal.step("open-writer")
        active = make_host(scope, journal, "writer", {work, saved})
        active.start()
        active.open(work, read_only=False)
        write_state = active.state(read_only=False)
        require(write_state["modified"] is False, "Opened drawing is already dirty")
        _, baseline = journal.capture(active, "baseline")
        active.qualify(baseline)
        expected = sealed["cas"]
        compare_cas(baseline, expected)
        require(not font_requested_value_matches(expected["scope"], field, value), "Target is not a changed control")
        journal.step("control-cas-and-same-value")
        for key in ("legacy", "scope"):
            stale = deepcopy(expected)
            target = stale[key]["dimensions"] if key == "legacy" else stale[key]
            target["bold"] = not target["bold"]
            stopped_control(journal, key + "_cas", Conflict,
                            lambda: edit(active, journal, scope, field, value, stale, stamp=write_state["stamp"]))
        stopped_control(journal, "stale_stamp", Conflict, lambda: edit(
            active, journal, scope, field, value, expected, stamp=write_state["stamp"] + 1))
        same_field = field
        if field == "height_points" and expected["scope"]["height_mode"] == "millimeters":
            # Same numeral in the inactive representation would still be a mode change.
            same_field = "height_mm"
        stopped_control(journal, "same_value", None, lambda: edit(
            active, journal, scope, same_field, expected["scope"][same_field], expected, stamp=write_state["stamp"]))
        require(edit(active, journal, scope, field, value, expected, stamp=write_state["stamp"]) is True,
                "Changed case was a no-op")
        journal.step("control-target-already-active")
        dirty = journal.data["pre_save_state"]
        changed_scope = font_snapshot(journal.data["frames"]["pre_save"]["raw"])
        stopped_control(journal, "same_target", None, lambda: edit(
            active, journal, scope, field, value,
            {"legacy": expected["legacy"], "scope": changed_scope}, stamp=dirty["stamp"]))
        active.check(dirty, read_only=False)
        journal.step("save-as")
        journal.data["calls"]["save"] += 1
        journal.flush()
        active.save_as(saved, journal.data["save"])
        require(saved.is_file() and saved.stat().st_size > 512 and digest(saved) != original["sha256"],
                "SaveAs3 produced no distinct drawing")
        require(active.state(read_only=False)["modified"] is False, "Saved drawing is still dirty")
        journal.step("close-writer")
        active.cleanup()
        active = None
        require(not journal.data["cleanup_errors"] and journal.data["hosts"]["writer"]["exit_confirmed"] is True,
                "Writer cleanup or exit failed")
        saved.chmod(stat.S_IREAD)
        original_saved = journal.data["saved"] = original_state(saved)
        journal.step("open-independent-reader")
        active = make_host(scope, journal, "reader", {saved})
        active.start()
        require(journal.data["hosts"]["writer"]["pid"] != journal.data["hosts"]["reader"]["pid"],
                "Independent read-only reopen reused the writer host")
        active.open(saved, read_only=True)
        read_state = active.state(read_only=True)
        _, persisted = journal.capture(active, "reopened_read_only")
        transition(scope, field, value, baseline, persisted)
        require(exact(persisted, journal.data["frames"]["pre_save"]), "Saved font witness differs from pre-save")
        active.check(read_state, read_only=True)
        require(read_state["modified"] is False, "Independent read-only reopen is dirty")
        stopped_control(journal, "read_only", ReadOnly, lambda: edit(
            active, journal, scope, field, value, {"legacy": persisted["legacy"], "scope": font_snapshot(persisted["raw"])}, stamp=read_state["stamp"]))
        active.check(read_state, read_only=True)
        journal.step("close-independent-reader")
        active.cleanup()
        active = None
        require(not journal.data["cleanup_errors"] and journal.data["hosts"]["reader"]["exit_confirmed"] is True,
                "Reader cleanup or exit failed")
        require(original_state(saved) == original_saved, "Independent reader altered the saved file")
        require(digest(work) == original["sha256"], "The work drawing was overwritten")
        require(original_state(seed) == original, "The fixed input changed")
        journal.data["success"] = True
    except Exception as error:
        journal.data["failure"] = dict(stage=journal.stage, type=type(error).__name__, message=str(error))
    finally:
        if active is not None:
            active.cleanup()
        if original is not None:
            journal.clean("verify-seed", lambda: require(original_state(seed) == original, "The fixed input changed"))
        journal.data["success"] = journal.data["success"] and not journal.data["cleanup_errors"]
        journal.flush()
    return journal.data

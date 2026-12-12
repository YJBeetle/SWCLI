"""One private move of this trial's freshly generated floating instance."""
import hashlib
from pathlib import Path

from swcli.hosts import windows_assembly_mates as mates
from swcli.hosts.native_trace import native_call
from swcli.hosts.windows import _com_value
from swcli.hosts.windows_assembly_target_observation import (
    AssemblyTargetObservationError, integer, require, require_active_assembly,
    require_clean_readonly, require_writable_assembly, transform,
)
from swcli.hosts.windows_dimensions import _variant
from swcli.hosts.windows_documents import open_windows_document_with_handle
from swcli.hosts.windows_entity_geometry import _numbers
from swcli.hosts.windows_native_files import save_as_native_windows

from .assembly_target_public_plan import durable
from .component_transform import Witness, _free_pair, _points, _propose, _references
from .concentric_fixture import _close_pair
from .concentric_mate_inventory import _sha

SETTER = "IComponent2.Transform2.set"


def _match(actual, expected):
    require(len(actual) == len(expected) == 16 and
            all(abs(a-b) <= 1e-10 for a, b in zip(actual, expected)), "unexpected component pose")


def _open(app, path, readonly, call, live, frame):
    receipt, doc = call("move-open-" + path.name, lambda: open_windows_document_with_handle(
        str(path), app=app, mode="resolved", read_only=readonly))
    live["document"] = doc
    frame[path.name] = receipt
    require(receipt["ok"] is True and doc is not None, "move open failed")
    mode = receipt["open_mode"]
    require(receipt["api_errors"] == 0
            and receipt["read_only"] is readonly and mode["actual_read_only"] is readonly
            and mode["actual"] == "resolved" and mode["view_only"] is False
            and Path(receipt["document"]["path"]) == path and receipt["document"]["modified"] is False,
            "unexpected move open")
    if path.suffix == ".SLDASM":
        require(mode["resolved_count"] == 2 and mode["lightweight_count"] == mode["suppressed_count"] == 0,
                "unresolved move assembly")
    return doc


def _put(component, detached):
    component.Transform2 = detached


def move_once(app, output, call, case, live, baseline, *, asymmetric=False, gate=None):
    """No externally selected source, component, angle, transform or destination."""
    if gate is None:
        require(case["mated"]["reopen"]["result"]["refused"] is True, "missing mate control")
    else:
        from .reopened_pose import Guard
        require(type(gate) is Guard and gate.witness is baseline and not asymmetric and "mated" not in case,
                "invalid reopen authority")
    require(isinstance(baseline, Witness) and "move" not in case, "missing or consumed observation")
    filename = "plate.SLDPRT" if asymmetric else "cylinder.SLDPRT"
    free, source, moved = (output / name for name in ("free.SLDASM", filename, "moved.SLDASM"))
    motion = (0., 0., 0.) if asymmetric else (5., -2., 1.)
    assembly, part_path, hashes, config, part_config, names, target, delta, angle = baseline.key
    preview = case["free"]["reopen"]["result"]
    require(assembly == free and part_path == source and target == names[1]
            and tuple(case["free"]["names"]) == names and delta == motion and angle == 90.
            and preview["prior_references_checked"] is True
            and hashes == (preview["assembly_sha256"], preview["source_sha256"]), "unexpected generated fixture")
    if asymmetric:
        identity = [1., 0., 0., 0., 1., 0., 0., 0., 1.]
        _match(baseline.poses[0], identity + [0., 0., -.005, 1., 0., 0., 0.])
        _match(baseline.poses[1], identity + [.040, -.012, .025, 1., 0., 0., 0.])
    expected = _propose(list(baseline.poses[1]), delta, angle)
    if asymmetric:
        _match(expected, [0., 1., 0., -1., 0., 0., 0., 0., 1., .040, -.012, .025, 1., 0., 0., 0.])
    require(expected == preview["proposed_transform"], "candidate changed")
    frame = case["move"] = dict(attempted=False, expected=expected, target=target, public_acceptance=False)

    def inputs():
        require(all(p.is_file() and p.resolve() == p and not p.is_symlink() for p in (free, source))
                and (_sha(free), _sha(source)) == hashes, "input changed")

    def destination():
        require(not moved.exists() and not moved.is_symlink() and moved.resolve() == moved, "occupied destination")

    def sample(doc, part, path, phase, refs, *, prior=None, stamp=None, control_target=target):
        def current():
            require_active_assembly(app, doc)
            return (require_clean_readonly(doc) if phase == "reopen" else
                    require_writable_assembly(doc, allow_modified=phase == "rebuilt"))

        state = current()
        require(Path(state["path"]) == path and state["configuration"] == config
                and mates.read(app, "RevisionNumber") == "33.5.0", "wrong active assembly")
        require(stamp is None or state["update_stamp"] == stamp, "stale writer stamp")

        def active():
            require(current() == state, "assembly drift")

        pair = _free_pair(app, doc, names, control_target, source, part, part_config, active)
        references = _references(app, doc, pair, refs, active)
        if prior:
            for old, new in zip(prior, pair):
                require(mates.same(app, old.native, new.native) and mates.same(app, old.source, new.source)
                        and old.facts["state"] == new.facts["state"], "writer identity changed")
        require(tuple(pair[0].facts["pose"]) == baseline.poses[0], "anchor moved")
        goal = baseline.poses[1] if phase in ("before", "commit") else expected
        _match(pair[1].facts["pose"], goal)
        points = _points(utility, mates.read(pair[1].native, "Transform2"), goal)
        if asymmetric:
            from .asymmetric_move import witness
            bore = native_call("asymmetric-move", "plate-witness." + phase,
                               lambda: witness(utility, part, pair, phase not in ("before", "commit")))
        if phase in ("commit", "rebuilt"):
            again = _free_pair(app, doc, names, control_target, source, part, part_config, active)
            for old, late in zip(pair, again):
                require(mates.same(app, late.native, old.native) and late.facts == old.facts,
                        "late instance drift")
        active()
        inputs()
        frame[phase] = dict(assembly=state, components=[p.facts for p in pair], points_m=points,
                            refs_sha256=[hashlib.sha256(r).hexdigest() for r in references],
                            previous_resolved=refs is not None)
        if asymmetric:
            frame[phase]["plate"] = bore
        return pair, references

    inputs()
    destination()
    require(integer(mates.read(app, "GetDocumentCount"), "catalog") == 0, "nonempty writer catalog")
    writer = frame["writer"] = {}
    part = _open(app, source, True, call, live, writer)
    doc = _open(app, free, False, call, live, writer)
    stamp = integer(writer[free.name]["document"]["update_stamp"], "open stamp")
    utility = mates.read(app, "GetMathUtility")
    utility._FlagAsMethod("CreatePoint")
    utility._FlagAsMethod("CreateTransform")
    for label, changes, reason in (("stale", dict(stamp=stamp+1), "stale writer stamp"),
                                   ("fixed", dict(stamp=stamp, control_target=names[0]), "fixed target")):
        try:
            sample(doc, part, free, "before", baseline.references, **changes)
        except AssemblyTargetObservationError as error:
            require(str(error) == reason, "unexpected writer refusal: " + str(error))
            writer[label] = reason
        else:
            raise RuntimeError("invalid writer control accepted")
    pair, refs = sample(doc, part, free, "before", baseline.references, stamp=stamp)
    if gate is not None:
        ticket = gate.issue(app, doc, part, stamp, pair, frame)
    detached = mates.read(utility, "CreateTransform", _variant("double-array", tuple(expected)))
    frame["candidate_points_m"] = _points(utility, detached, expected)

    def commit():
        _match(_numbers(mates.read(detached, "ArrayData"), 16, "move transform"), expected)
        current, _ = sample(doc, part, free, "commit", refs, prior=pair, stamp=stamp)
        if gate is not None:
            gate.consume(ticket, app, doc, part, stamp, current, frame)
            inputs()
        destination()
        frame["attempted"] = True
        native_call("component-move", SETTER, lambda: _put(current[1].native, detached))
        frame["returned"] = True

    call("move-once", commit)
    frame["immediate"] = transform(pair[1].native)
    _match(frame["immediate"], expected)
    frame["rebuild"] = call("rebuild-move", lambda: _com_value(doc, "EditRebuild3"))
    require(frame["rebuild"] is True, "move rebuild failed")

    def save():
        sample(doc, part, free, "rebuilt", refs, prior=pair)
        if gate is not None:
            rebuilt = frame["rebuilt"]["assembly"]
            require(rebuilt["modified"] is True and rebuilt["update_stamp"] > stamp,
                    "reopened writer did not advance")
        destination()
        inputs()
        require_active_assembly(app, doc)
        require(require_writable_assembly(doc, allow_modified=True) == frame["rebuilt"]["assembly"],
                "assembly changed before save")
        return save_as_native_windows(str(moved), document=doc)

    saved = frame["save"] = call("save-moved", save)
    require(saved["ok"] is True and saved["api_saved"] is True and saved["save_errors"] == saved["save_warnings"] == 0,
            "move save failed")
    digest = frame["moved_sha256"] = _sha(moved)
    require(digest != hashes[0], "moved file matches original")
    # Save As adopts a new file identity. Re-anchor fresh references against
    # the same native objects before closing; resolve those in the new file.
    saved_pair, saved_refs = sample(doc, part, moved, "saved", None, prior=pair)
    del pair, detached, saved_pair
    _close_pair(app, doc, part, source, call, live, writer)
    del doc, part
    reader = frame["reader"] = {}
    part = _open(app, source, True, call, live, reader)
    doc = _open(app, moved, True, call, live, reader)
    sample(doc, part, moved, "reopen", saved_refs,
           stamp=integer(reader[moved.name]["document"]["update_stamp"], "reopen stamp"))
    _close_pair(app, doc, part, source, call, live, reader)
    inputs()
    require(_sha(moved) == digest, "moved file changed during reopen")
    frame["success"] = True
    durable(output / "move.json", frame)

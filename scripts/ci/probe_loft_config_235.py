"""Private, supervised experiment. Never call on an existing user document.

Seed a second configuration, then edit exactly once on a separate copy. A third
process reads a copy of the result. No changes to the public single-config gate.
"""
import hashlib
import json
import math
import sys
from pathlib import Path

from swcli.hosts import windows_loft_edit as loft
from swcli.hosts.windows import _com_value as get
from swcli.hosts.windows_documents import _diagnose_features
from swcli.hosts.windows_feature_depth import _running_command
from swcli.hosts.windows_loft_scope import _read_scope, require, same
from swcli.hosts.windows_loft_selection import _count, _deselect_first, _selected_cut
from swcli.hosts.windows_multibody_references import capture_census, observe_census
from swcli.hosts.windows_parametric import snapshot, state

SOURCE = "8c8d77bf7a621479afdf2bc0e5546c94f0312906c10941b2fb49c83e2fbb9b3e"
PEER = "Loft235Peer"
ALL = [0, 1, 2, 3]
PAIR = [0, 2]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_manifest(meta, stage, sha):
    require(meta["stage"] == stage and meta["sha256"] == sha and meta["peer"] == PEER
            and isinstance(meta["primary"], str) and meta["primary"].strip()
            and meta["primary"].casefold() != PEER.casefold(), "configuration handoff mismatch")
    labels = meta["profiles"] + meta["guides"] + [meta["cut"]]
    require(len(meta["profiles"]) == 3 and len(meta["guides"]) == 4
            and all(isinstance(n, str) and n.strip() for n in labels)
            and len(set(n.casefold() for n in labels)) == 8, "ambiguous loft names")
    retained = meta["retained"]
    require(set(retained) == {"primary", "peer"}
            and all(type(i) is int for indices in retained.values() for i in indices)
            and retained["primary"] == (ALL if stage == "seed" else PAIR)
            and (retained["peer"] == ALL or stage == "write" and retained["peer"] == PAIR),
            "unexpected affected configurations")


def _frame(doc):
    initial, rows = state(doc), []
    health = _diagnose_features(doc, 500, observations=rows)
    frame = snapshot(doc, initial, rows, health["truncated"])
    require(health["healthy"] and frame["scope"] == "tree_end" and not frame["equations"]
            and get(get(doc, "Extension"), "NeedsRebuild2") == 0, "unhealthy configuration")
    return frame


def _names(frame):
    def names(kind):
        return [f["name"] for f in frame["features"] if f["kind"] == kind]
    cut, = names("BlendCut")
    profiles = names("ProfileFeature")
    require(len(profiles) == 5 and not names("CirPattern"), "wrong source tree")
    return dict(profiles=profiles[-3:], guides=names("3DProfileFeature"), cut=cut)


def _mass(masses):
    target, control = masses
    require(abs(target[3]*1e9 - (750*math.pi-37.8)) < .01 and abs(control[3]*1e9-60*math.pi) < 1e-5
            and abs(control[4]*1e6-68*math.pi) < 1e-5
            and math.dist(control[:3], (.03, .0075, 0)) < 1e-8, "fixture geometry changed")
    return dict(target_mm3=target[3]*1e9, control_mm3=control[3]*1e9, control_mm2=control[4]*1e6)


def _access(app, doc, cut, bodies, registry, meta, guard, row, write, expected):
    """Only the peer after editing may have an unknown guide count."""
    passive = row["passive"] = {}
    _read_scope(get(cut, "GetDefinition"), passive)
    data = get(cut, "GetDefinition")
    guard()
    acquired = issued = False
    try:
        acquired = data.AccessSelections(doc, loft._null_dispatch()) is True
        require(acquired, "loft access failed")
        stamp = state(doc)[1]

        def locked():
            guard(idle=False)
            require(state(doc)[1] == stamp and same(app, cut, doc.FeatureByName(meta["cut"])),
                    "lost rollback identity")

        locked()
        count = row["count"] = get(data, "GetGuideCurvesCount")
        require(type(count) is int and count in (2, 4), "unexpected guide count")
        retained = ALL if count == 4 else PAIR
        require(expected is None or retained == expected, "guide count changed")
        wanted = (meta["profiles"], [meta["guides"][i] for i in retained], "explicit")
        body = loft._observe(app, doc, data, bodies, 0, wanted, registry, row)
        locked()
        if write:
            require(expected == ALL and state(doc)[0] == meta["primary"] and not get(doc, "IsOpenedReadOnly"),
                    "invalid private writer")
            plan = dict(intent="replace-guides", replacement=[meta["guides"][i] for i in PAIR])
            loft._stage(app, doc, data, plan, registry, body, locked, row)
            locked()
            issued = row["commit_attempted"] = True
            row["committed"] = cut.ModifyDefinition(data, doc, loft._null_dispatch()) is True
            require(row["committed"], "uncertain ModifyDefinition")
        return retained
    finally:
        if acquired and not issued:
            primary = sys.exc_info()[1]
            try:
                get(data, "ReleaseSelectionAccess")
                row["released"] = True
            except Exception as exc:
                row["release_error"] = str(exc)
                if primary is None:
                    raise


def _commit_cleanup(app, doc, cut, meta, guard, row):
    manager = get(doc, "SelectionManager")
    guard(idle=False)
    count = row["selected_after_commit"] = _count(manager)
    require(count in (0, 1) and state(doc)[2] and same(app, cut, doc.FeatureByName(meta["cut"])),
            "unexpected selection or lost committed cut")
    if count:
        stamp = state(doc)
        _selected_cut(app, manager, cut, row)
        guard(idle=False)
        require(state(doc) == stamp and _count(manager) == 1, "selection state changed")
        _selected_cut(app, manager, cut, {})
        returned = _deselect_first(manager)
        require(type(returned) is int and returned in (-1, 1), "selection cleanup failed")
    guard()


def _probe(app, doc, meta, guard, record, expected, *, write=False):
    guard()
    frame = _frame(doc)
    cut, _ = loft._resolve(app, doc, frame, meta["cut"], "BlendCut")
    registry = {}
    hits = loft._bind(app, doc, frame, meta["profiles"], meta["guides"], registry)
    census = sorted(observe_census(app, doc), key=lambda b: -len(b.faces))
    require([(len(b.faces), len(b.edges)) for b in census] == [(7, 14), (3, 2)], "unexpected topology")
    bodies = [b.body for b in census]
    binding = dict(bodies=capture_census(app, get(doc, "Extension"), census))
    row = dict(config=frame["configuration"], stamp=frame["update_stamp"], write=write, intersections_mm=hits)
    try:
        row["mass"] = _mass(loft._inventory(app, doc, bodies, 0, binding))
        require(state(doc)[1] == frame["update_stamp"], "stamp changed before access")
        retained = _access(app, doc, cut, bodies, registry, meta, guard, row, write, expected)
        if write:
            _commit_cleanup(app, doc, cut, meta, guard, row)
            row["rebuilt"] = doc.ForceRebuild3(False) is True
            require(row["rebuilt"] and state(doc)[1] > row["stamp"], "rebuild failed")
        guard()
        current = loft.bind_after_cut(app, doc, cut, bodies, 0, binding, "rebuilt", row)
        require(row["target_identity"][0]["cut_faces"] == 4, "missing cut faces")
        row["mass_after"] = _mass(loft._inventory(app, doc, current, 0, binding))
        final = _frame(doc)
        live, _ = loft._resolve(app, doc, final, meta["cut"], "BlendCut")
        require(same(app, cut, live), "cut changed")
        verified = loft._bind(app, doc, final, meta["profiles"], meta["guides"], registry)
        require(all(math.dist(p, q) <= 1e-6 for a, b in zip(verified, hits)
                    for p, q in zip(a, b)), "guide intersections changed")
        guard()
        return retained
    finally:
        record(loft=row)


def run(mode, app, folder, record):
    """Caller owns the empty hidden process and verifies each private copy."""
    import pythoncom
    from win32com.client import VARIANT

    def status_pair():
        return [VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, -1) for _ in range(2)]

    folder = Path(folder)
    path = folder / "cut.SLDPRT"
    reading = mode == "read"
    require(mode in ("seed", "write", "read") and path.is_absolute() and path.resolve() == path
            and path.is_file() and path.stat().st_nlink == 1 and not path.is_symlink(), "isolated copy required")
    original = digest(path)
    output = folder / ("config.json" if mode == "seed" else "edited.json")
    require(reading or not output.exists(), "existing handoff")
    if mode == "seed":
        require(original == SOURCE, "wrong 232 input")
    else:
        handoff = output if reading else folder / "config.json"
        require(handoff.is_file() and not handoff.is_symlink(), "missing handoff")
        meta = json.loads(handoff.read_text(encoding="utf-8"))
        validate_manifest(meta, "write" if reading else "seed", original)
    require(get(app, "Visible") is False and get(app, "GetDocumentCount") == 0
            and get(app, "RevisionNumber") == "33.5.0", "empty hidden 33.5.0 required")
    errors, warnings = status_pair()
    doc = app.OpenDoc6(str(path), 1, 3 if reading else 1, "", errors, warnings)
    record(opened=doc is not None, errors=errors.value, warnings=warnings.value, sha256=original, mode=mode)
    require(doc is not None and errors.value == warnings.value == 0, "open failed")
    primary, _, dirty = state(doc)
    require(not dirty and primary.casefold() != PEER.casefold(), "invalid initial state")
    names = {primary} if mode == "seed" else {primary, PEER}
    active = primary

    def guard(idle=True):
        require(get(app, "Visible") is False and get(app, "GetDocumentCount") == 1
                and same(app, get(app, "ActiveDoc"), doc) and get(doc, "GetType") == 1
                and Path(get(doc, "GetPathName")) == path and get(doc, "IsOpenedReadOnly") is reading
                and get(doc, "IsOpenedViewOnly") is False and state(doc)[0] == active
                and get(doc, "GetConfigurationCount") == len(names)
                and set(get(doc, "GetConfigurationNames")) == names
                and get(get(doc, "SketchManager"), "ActiveSketch") is None
                and _running_command(app)["ui_active"] is False, "configuration or document changed")
        if idle:
            require(_count(get(doc, "SelectionManager")) == 0, "unexpected selection")

    switching = False

    def switch(name):
        nonlocal active, switching
        guard()
        if active != name:
            switching = True
            ok = doc.ShowConfiguration2(name)
            record(switch=name, returned=ok, state=state(doc))
            require(ok is True, "configuration switch failed")
            active = name
            guard()
            switching = False

    guard()
    if mode == "seed":
        meta = dict(stage="seed", sha256=original, primary=primary, peer=PEER,
                    retained=dict(primary=ALL, peer=ALL), **_names(_frame(doc)))
        validate_manifest(meta, "seed", original)
        guard()
        record(add_configuration=PEER)
        added = get(doc, "ConfigurationManager").AddConfiguration2(PEER, "experiment", "", 0, "", "", True)
        names.add(PEER)
        active = state(doc)[0]
        require(added is not None and get(added, "Name") == PEER and get(added, "GetParent") is None
                and active in names, "peer creation failed")
    require(meta["primary"] == primary, "primary configuration changed")
    try:
        if mode == "seed":
            switch(PEER)
            require(doc.ForceRebuild3(False) is True, "peer rebuild failed")
        for key in ("peer", "primary"):
            switch(meta[key])
            _probe(app, doc, meta, guard, record, meta["retained"][key], write=mode == "write" and key == "primary")
        if mode == "write":
            _probe(app, doc, meta, guard, record, PAIR)
            switch(PEER)
            guard()
            rebuilt = doc.ForceRebuild3(False)
            record(peer_rebuild=rebuilt, state=state(doc))
            require(rebuilt is True, "peer rebuild after guide edit failed")
            guard()
            affected = _probe(app, doc, meta, guard, record, None)
            switch(primary)
            _probe(app, doc, meta, guard, record, PAIR)
            meta.update(stage="write", retained=dict(primary=PAIR, peer=affected))
            validate_manifest(meta, "write", original)
    finally:
        if active != primary and not switching:
            primary_error = sys.exc_info()[1]
            try:
                switch(primary)
            except Exception as exc:
                record(restore_error=str(exc))
                if primary_error is None:
                    raise
    guard()
    require(digest(path) == original, "disk copy changed unexpectedly")
    if not reading:
        require(state(doc)[2], "write not observed")
        errors, warnings = status_pair()
        record(save_attempted=True, retained=meta["retained"])
        saved = doc.Save3(1, errors, warnings)
        record(api_saved=saved, errors=errors.value, warnings=warnings.value)
        require(saved is True and errors.value == warnings.value == 0, "save failed")
    guard()
    final = digest(path)
    require(not state(doc)[2] and (final == original) is reading, "unexpected save state")
    app.CloseDoc(get(doc, "GetTitle"))
    require(get(app, "GetDocumentCount") == 0 and digest(path) == final, "close or file drift")
    meta["sha256"] = final
    if not reading:
        with output.open("x", encoding="utf-8") as stream:
            json.dump(meta, stream, ensure_ascii=False)
    record(private_only=True, closed=True, manifest=meta)
    return final

"""Replay equation guide, loft-cut, pattern and endpoint constraint evidence."""
import math
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from check_parametric_edits import endpoints, transport
from swcli.hosts.windows_equation_guides import _bind_ends, _circle
from swcli.hosts.windows_parametric_edits import _derived_values, _verify_derived, _verify_direct_links
from swcli.result_schemas import validate_operation_result


ARCHIVES = {
    "guard02": "166427f7c7dd1e33935b44b15efdb6da4c066ae86771cd0f521f8a15c7002a0a",
    "varfixed01": "caa2e0a5bda7f796e91a838f9f047586ab8b95c815498826f9b2a3cad6af02ff",
    "guide01": "cf854e2090bba29a5aed5017961ebd9d09539ccf416c22d5bf53fb4b493cd58e",
    "ring01": "1d14d5503682dc7142ac60ed4c5b279c1280a1d112165526c51cef278fbe49a2",
    "ring02": "3d430450d6fe716571f5b14a7657b52c3243953ab024b194a2a0254f81f48ac7",
    "ringread01": "272e93d7326dfbfe8e0b709e2884fe710085d6d936b387673fe4863021914300",
    "guard01": "9b2269aa77395a284b17d4ea6346cf9eeee64bacc7e981b4908c9f0a745bb334",
    "conflict01": "87545509fd51a75053ddfc2c992cc3be38928855f72202439eb6fe2c2f979df7",
    "conflict02": "95c281fdc8d86dad1c8ec061dd31ea881e6f07c720c1210dfa09409d9d5fc90b",
    "fixed01": "67bae7e8b1070ad9d4fdf49ea9163d352c140d14ebf522bf4ff6f65a2b8bc5d4",
    "checkfixed01": "a8d3209a22ee25dc2b5aa0e4eca26613bb22ca5bf9d26f9d98ea1b6dcae3ab4c",
    "fixedguard01": "c5fb6aa1c4f29ed9be29f94b324341836b4a2318cfc27aa673fc9b6332f6de3d",
    "free01": "4fc4194625364be246dd99fbcb2d227f2ba54c8f703d55ba62bcb469183c939f",
}


def one(events, field):
    value, = [e[field] for e in events if field in e]
    return value


def source_hash(events):
    return one([e for e in events if "closed" in e], "source")


def curve(frame):
    return next(c for f in frame["features"] for c in f.get("equation_curves", []))


def samples(events, expected):
    rows = [e for e in events if "hits" in e]
    require([e["bulge"] for e in rows] == expected, "missing geometry stage")
    for row in rows:
        hits, control = row["hits"], row["control"]
        require(row["count"] == 23 and len(hits) == len(control) == 20, "incomplete face sampling")
        require(len({index for _, index in hits}) == 20 and
                all(0 <= index < 23 and 0 <= error < .01 for error, index in hits),
                "missing, duplicated or shifted cut face")
        require(all(error > .05 for error, _ in control), "negative sample too close")


def verify_recovery(folder):
    original = "c562da6734bdf7c1d61224a31a406dd1af888d09fe1edc9bab46308e128cc1c1"
    saved = "7953ec3b9196719ad6fee4ad881b7711be7f8b310c710c427a6c7d1942ae6488"
    _, first = records(folder, "curveunlock01",
        "33917f6f2053eca9a7049070601c61e4902b2635b22b420ffee8aa2b6d96cd32", 1)
    require("assert not rm.GetRelations(0)" in first[-1]["error"] and
            one(first, "closed") == source_hash(first) == original, "initial fixture failure")
    writer, events = records(folder, "curveunlock02",
        "3ea234323507fe6ac2d4fc62b18b1e5133c5c29cf9273cdf5cba0f24f1bea897", 0)
    require(one(events, "business") and events[-1] == {"complete": True} and
            one(events, "closed") == saved and source_hash(events) == original, "writer")
    require(one(events, "original") == [32] and one(events, "fixed") == 17 and
            one(events, "fixed_types") == [17, 32] and
            {"removed": True, "remaining": [32], "counts": [0, 0]} in events, "relation recovery")
    blocked, edited = [e["raw"] for e in events if "raw" in e]
    for result in (blocked, edited):
        validate_operation_result("document.set-curve", result)
        require(not result["cleanup_errors"], "curve cleanup")
    require(not blocked["ok"] and not blocked["attempted"] and not blocked["may_have_changed"]
            and not blocked["completed"] and one(events, "unchanged") and
            blocked["error"]["message"] == "constrained or unreadable curve endpoint", "fixed endpoint")
    idle = [e for e in events if "editing" in e]
    require(len(idle) == 3 and all(not e["editing"] and e["selected"] == 0 for e in idle) and
            idle[0]["stamp"] == blocked["document"]["update_stamp"] != idle[1]["stamp"] and
            idle[2]["stamp"] == edited["document"]["update_stamp"], "edit state")
    save = one(events, "saved")
    require(edited["ok"] and edited["completed"] == ["SetEquationParameters2", "ForceRebuild3"]
            and save["ok"] and save["api_saved"] and save["save_errors"] == save["save_warnings"] == 0
            and not save["document_after"]["modified"], "edit and save")
    reader, logs, results = transport(folder, "curveunlockread01",
        "0fde0063214c957e5215ce6255877f099da9495c131de65f8ef7c3c3e2dfa608")
    opened, checked, closed = results
    mode = opened["open_mode"]
    require(reader != writer and mode["actual"] == "resolved" and mode["actual_read_only"] and
            not mode["view_only"] and not opened["document"]["modified"] and closed["closed"] and
            {"closed": saved, "source": saved} in logs, "read-only reopen")
    for reply in (edited, checked):
        frame = reply["parametric"]
        curves = [c for f in frame["features"] for c in f.get("equation_curves", [])]
        require(frame["configuration"] == "P0B" and reply["diagnostics"]["healthy"] and
                reply["needs_rebuild"] == 0 and [c["xyz"][2] for c in curves] == ["7*t", "9*t"],
                "recovered equations")
        endpoints([c["endpoints_m"][1] for c in curves], [[.020, .002, .007], [.020, .003, .009]])


def verify_scale(folder):
    writer, events = records(folder, "scalering01",
        "0226d2f22b1d90d42d7b0fe1c8f7d2bd819da716a23aa6e07912419e2ef4e368", 0)
    reader, logs = records(folder, "scaleread01",
        "160e9af6448fb9d26619f73f0fc8ac5fedac21a8e6b87383a461dc96dc3e8e21", 0)
    key = "0a2856871a3ad8dcc7ff669e384d9be45660237fd4e593354771083a08688753"
    require(writer != reader and one(events, "closed") == key and
            source_hash(events) == "2cf089d092cbcfb68aa6362f49ade83df4dc5ebe11a158d8496656d0a72766b6"
            and source_hash(logs) == one(logs, "closed") == key, "scale model provenance")
    for run, phases in ((events, [2, 1]), (logs, [1])):
        require(one(run, "business") and run[-1] == {"complete": True}, "scale lifecycle")
        samples(run, [b for b in phases for _ in range(3)])
        require([row["t"] for row in run if "hits" in row] == [.25, .5, .75] * len(phases),
                "scale sampling stations")
    result = one(events, "raw")
    validate_operation_result("document.set-variables", result)
    require(result["ok"] and not result["cleanup_errors"] and
            result["completed"] == ["上0", "下0", "ForceRebuild3"], "scale batch")
    save = one(events, "saved")
    require(save["ok"] and save["api_saved"] and save["save_errors"] == save["save_warnings"] == 0
            and not save["document_after"]["modified"], "scale save")
    opened, diag = one(logs, "opened"), one(logs, "diag")
    mode = opened["open_mode"]
    require(opened["ok"] and mode["actual_read_only"] and mode["actual"] == "resolved"
            and not mode["view_only"] and not opened["document"]["modified"], "scale reopen")
    for reply in (result, diag):
        require(reply["ok"] and reply["diagnostics"]["healthy"] and not reply["diagnostics"]["truncated"]
                and reply["needs_rebuild"] == 0, "scale health")
    initial = one(events, "initial")
    changes = [dict(name=f"{prefix}0", expected=f'"{prefix}0" = {old}', value=new)
               for prefix, old, new in (("上", 20, 21), ("下", 18, 20))]
    derived = _derived_values(initial["equations"], changes)
    for reply in (result, diag):
        frame = reply["parametric"]
        changed = _verify_derived(frame["equations"], derived)
        _verify_direct_links(initial, frame, changes, changed)
    for frame, a, b in ((initial, 20, 18), (result["parametric"], 21, 20),
                        (diag["parametric"], 21, 20)):
        expected = {('"bulge"', '"上19" - "下19"'): a - b}
        for prefix, base in (("上", a), ("下", b)):
            expected[(f'"{prefix}0"', str(base))] = base
            for i in range(1, 20):
                expected[(f'"{prefix}{i}"', f'"{prefix}{i-1}" + 1')] = base + i
        rows = frame["equations"]
        require(frame["scope"] == "tree_end" and len(rows) == 41 and
                all(r["global_variable"] and r["configuration_option"] == 2 for r in rows) and
                {tuple(x.strip() for x in r["expression"].split("=")): r["value"] for r in rows}
                == expected, "scale dependency graph")
        features = frame["features"]
        require([f["kind"] for f in features[-4:]] ==
                ["3DProfileFeature", "BlendCut", "3DProfileFeature", "CirPattern"], "scale tree")
        guide, = features[-4]["equation_curves"]
        endpoints(guide["endpoints_m"], [[.0027, 0, 0], [.0027, .03, 0]])
        endpoints(guide["domain_quartiles_m"],
                  [[.0027 + .001 * (a - b) * t * (1 - t), .03 * t, 0] for t in (.25, .5, .75)])


def verify_interval(folder):
    writer, events = records(folder, "interval01",
        "27b9e51d8d1a5ee8459ba4c33a09f4470b67f0184ad2e90d214d5df3d79c76ef", 0)
    reader, reopened, results = transport(folder, "intervalread01",
        "33b8393ae7c3ff6f001cc4f67971c58e5332f1a0035569ce50c545e23e787f67")
    _, guard = records(folder, "intervalguard01",
        "000aff78269526becec9b9c830703ac5527f692bc6cb1b6a69bbb8b99a69c61f", 0)
    for run in (events, guard):
        require(one(run, "business") and one(run, "unchanged") and run[-1] == {"complete": True},
                "interval lifecycle")
    stale, trim, update = [e["raw"] for e in events if "raw" in e]
    for reply, reason in ((stale, "unsupported curve state"),
                          (one(guard, "raw"), "interval edit requires a trailing 3D sketch without downstream features")):
        validate_operation_result("document.set-curve", reply)
        require(not reply["ok"] and not reply["attempted"] and not reply["may_have_changed"]
                and not reply["completed"] and not reply["cleanup_errors"]
                and reply["error"]["message"] == reason, "interval refusal")
    require(source_hash(guard) == one(guard, "closed") ==
            "2cf089d092cbcfb68aa6362f49ade83df4dc5ebe11a158d8496656d0a72766b6", "guide changed")
    samples(guard, [2])
    for reply, action, step in ((trim, "set-curve", "SetEquationParameters2"), (update, "set-variables", "总量")):
        validate_operation_result("document." + action, reply)
        require(reply["ok"] and reply["completed"] == [step, "ForceRebuild3"]
                and not reply["cleanup_errors"], "interval edit")
    key = "b5a5bb600979e8d66d0956470a2d1c4fa0199b73ed9cfe78dc9db780eeda4f78"
    save = one(events, "saved")
    require(save["ok"] and save["api_saved"] and save["save_errors"] == save["save_warnings"] == 0
            and not save["document_after"]["modified"] and one(events, "closed") == key
            and source_hash(events) == "1c08582458d99548c9267bb89cab320b5c31dedc8b5bc863be26db430ac136bf",
            "interval save")
    opened, checked, closed = results
    mode = opened["open_mode"]
    require(reader != writer and mode["actual"] == "resolved" and mode["actual_read_only"]
            and not mode["view_only"] and not opened["document"]["modified"] and closed["closed"]
            and one(reopened, "closed") == source_hash(reopened) == key, "interval reopen")
    original = one(events, "before")
    for reply, span in ((trim, 15), (update, 12), (checked, 12)):
        frame = reply["parametric"]
        a, b = [c for f in frame["features"] for c in f.get("equation_curves", [])]
        require(frame["configuration"] == "P0B" and reply["diagnostics"]["healthy"] and reply["needs_rebuild"] == 0
                and a["xyz"] == original["xyz"] and a["segment_id"] == original["segment_id"]
                and a["parameter_range"] == [.25, .75] and 0 < a["length_m"] < original["length_m"]
                and b["parameter_range"] == [0, 1], "interval state")
        endpoints(a["endpoints_m"], [[span*t/1000, (1+t*t)/1000, 7*t/1000] for t in (.25, .75)])
        endpoints(b["endpoints_m"], [[0, .002, 0], [span/1000, .003, .008]])


def verify_guide_sections(folder):
    writer, edits = records(folder, "guideguard01",
        "233eddc25874c0538c3e0dc799f5b1c6883a1f3ac09b95084ae00a3c2f788dd8", 0)
    reader, read = records(folder, "guidescope01",
        "972231d1dd12d5bab84f479741909aa64181a32419b3ca85fdb120ce1676e62f", 0)
    for run in (edits, read):
        require(one(run, "business") and run[-1] == {"complete": True}, "guide lifecycle")
    key = "cdace363c63a9367297f1c5c2c7ba2a0b86f343a167eac7948a3ac391b82ad95"
    require(writer != reader and one(edits, "closed") == one(read, "closed") == source_hash(read) == key
            and source_hash(edits) == "2cf089d092cbcfb68aa6362f49ade83df4dc5ebe11a158d8496656d0a72766b6",
            "guide saved model")
    shortened, shifted, updated = [e["raw"] for e in edits if "raw" in e]
    require(edits.count({"unchanged": True}) == 2, "guide unchanged snapshots")
    for refusal in (shortened, shifted):
        validate_operation_result("document.set-curve", refusal)
        require(not refusal["ok"] and not refusal["attempted"] and not refusal["may_have_changed"]
                and not refusal["cleanup_errors"] and not refusal["completed"]
                and refusal["error"]["message"] == "loft guide edit must preserve both endpoints",
                "guide write refusal")
    validate_operation_result("document.set-variables", updated)
    save = one(edits, "saved")
    require(updated["ok"] and updated["completed"] == ["bulge", "ForceRebuild3"]
            and not updated["cleanup_errors"] and save["api_saved"] and save["ok"]
            and not save["document_after"]["modified"] and save["save_errors"] == save["save_warnings"] == 0,
            "guide bend save")
    opened, diag = one(read, "opened"), one(read, "diag")
    mode = opened["open_mode"]
    require(mode["actual"] == "resolved" and mode["actual_read_only"] and not mode["view_only"]
            and diag["diagnostics"]["healthy"] and diag["needs_rebuild"] == 0
            and one(read, "released") > one(read, "stamp") and one(read, "dirty") is False,
            "guide reader state")
    require(one(read, "profiles") == [[[1, 1], [0, 0]], [[0, 0], [1, 1]]]
            and one(read, "guide_match") == one(read, "scope") == one(read, "original") == [1, 1],
            "profile, guide or scoped body identity")
    cut = diag["parametric"]["features"][-3]
    owner = {"name": cut["name"], "type": "BlendCut"}
    sections = [e["section"] for e in read if "section" in e]
    circles = {i: _circle(section, owner) for i, section in enumerate(sections)}
    for item in (one(edits, "curve"), curve(updated["parametric"]), one(read, "curve")):
        require(_bind_ends(item["endpoints_m"], circles) == (0, 1), "guide section assignment")
    samples(edits, [2, 1])
    samples(read, [1])


def verify_loft_failures(folder):
    source = "cdace363c63a9367297f1c5c2c7ba2a0b86f343a167eac7948a3ac391b82ad95"
    runs = {}
    for name, digest in (
        ("emptyloft01", "0bbb87fc7fe418dbe5642950806f6d0d3c18642768501b23ede18d4c9e7a587f"),
        ("missloft01", "7a6b6ac321ae19b35176ab141583948d154a0fe4dd70f46e2039d1cadc69a326"),
        ("restoreloft01", "2890e30a1457551f12189fc52c570af9b8aa1949bf93b7eeeaec94cc06960341"),
    ):
        _, run = records(folder, name, digest, 0)
        require(one(run, "business") and run[-1] == {"complete": True} and
                one(run, "closed") == source_hash(run) == source, "loft copy changed")
        require(one(run, "diag")["diagnostics"]["healthy"], "initial loft health")
        validate_operation_result("document.diagnose", one(run, "after"))
        runs[name] = run
    empty, miss, restore = runs["emptyloft01"], runs["missloft01"], runs["restoreloft01"]
    def scope_count(run):
        return one([e for e in run if "explicit" in e and "count" in e], "count")

    require(one(empty, "after_set") == 0 and one(empty, "modify") is False
            and one(empty, "force") and one(empty, "accessed") and scope_count(empty) == 1
            and one(empty, "after")["diagnostics"]["healthy"], "empty scope was not committed")
    require(one(miss, "force") is False and one(miss, "accessed") and scope_count(miss) == 1,
            "missing intersection control")
    for run in (miss, restore):
        failed = one(run, "after")
        require(failed["needs_rebuild"] == 0 and not failed["diagnostics"]["healthy"] and
                [(i["type"], i["code"], i["severity"]) for i in failed["diagnostics"]["issues"]]
                == [("BlendCut", 1, "error"), ("CirPattern", 1, "error")], "native loft error changed")
    require([e["typed"] for e in restore if "typed" in e] == [[1, False], [1, False]]
            and all(i["code_name"] == "swFeatureErrorUnknown"
                    for i in one(restore, "after")["diagnostics"]["issues"])
            and scope_count(restore) == 1 and one(restore, "explicit") and not one(restore, "auto")
            and one(restore, "same") == [1, 1], "scope or feature error mismatch")
    radii = [e["radius_after"] for e in restore if "radius_after" in e]
    require(len(radii) == 4 and all(abs(r - expected) < 1e-9 for r, expected in
            zip(radii, [.0015, .0015, .005, .005])), "loft section radius")
    recovered = one(restore, "recovered")
    validate_operation_result("document.diagnose", recovered)
    require(recovered["diagnostics"]["healthy"] and recovered["needs_rebuild"] == 0 and
            recovered["parametric"]["features"] == one(restore, "diag")["parametric"]["features"],
            "loft recovery")
    samples(restore, [1])


def verify_phase_references(folder):
    key = "41cdd87e246f41595ab6471c18707dcc36bcbffdfade9ebfbec96098f6615f62"
    archives = {
        "phasecapture01": "3042c69bf3ab0ac76ff3af21bb52d58163e32cd50363cad93dd88d91dc6952cf",
        "phaseread01": "697540e194a501d299237a7e5cba14e03c9f73477676eb159dc4bd9be674f462",
        "phaseproduct01": "13ea0dd6678906eb13dc3efb264b88694d91947d20634fdb040e3689fc695562",
    }
    pids = set()
    captured = None
    for name, sha in archives.items():
        pid, events = records(folder, name, sha, 0)
        mode = one(events, "opened")["open_mode"]
        require(pid not in pids and mode["actual_read_only"] and mode["actual"] == "resolved"
                and not mode["view_only"] and one(events, "business") and events[-1] == {"complete": True}
                and source_hash(events) == one(events, "closed") == key, "phase reader lifecycle")
        pids.add(pid)
        samples(events, [1])
        diag = one(events, "diag")
        post = one(events, "check" if name == "phaseproduct01" else "post")
        require(diag["diagnostics"]["healthy"] and diag["diagnostics"] == post["diagnostics"]
                and not post["document"]["modified"] and post["parametric"] ==
                dict(diag["parametric"], update_stamp=post["parametric"]["update_stamp"])
                and post["parametric"]["update_stamp"] > diag["parametric"]["update_stamp"], "phase restoration")
        if name == "phaseproduct01":
            validate_operation_result("document.verify-loft-scope", post)
            proof = post["loft_scope"]
            require(not post["ok"] and post["error"]["message"] == "loft scope body differs"
                    and not post["cleanup_errors"] and proof["released"] and not proof["identity_verified"]
                    and proof["matches_rollback_body"] and not proof["matches_tree_end_body"]
                    and proof["scope_reference_status"] == "matches_tree_end", "unsafe reference promotion")
            continue
        tokens = one(events, "tokens")
        require(set(tokens) == {"end", "cut", "live", "scope"} and all(bytes.fromhex(t) for t in tokens.values())
                and one(events, "released") and one(events, "live") == [1, 1] and one(events, "end") == [0, 0],
                "reference capture")
        # Byte equality only checks transport. The actual proof is the native matrix below.
        require(captured is None or tokens == captured, "reader did not use the original references")
        rows = [e for e in events if "role" in e]
        expected = [(stage, role) for stage in ("before", "during", "after") for role in tokens
                    if captured is not None or stage != "before" or role in ("end", "cut")]
        require([(e["stage"], e["role"]) for e in rows] == expected, "missing reference observation")
        for row in rows:
            pairs = {"end": [1, 1]}
            if row["role"] == "cut":
                pairs = {"cut": [1, 1]}
            elif row["stage"] == "during":
                pairs = {"end": [0, 0], "live": [1, 1], "scope": [1, 1]}
            require(type(row["status"]) is int and row["status"] == 0 and row["present"] is True
                    and row["pairs"] == pairs, "wrong native reference target")
        captured = tokens


def verify_replaced_body(folder):
    key = "cdace363c63a9367297f1c5c2c7ba2a0b86f343a167eac7948a3ac391b82ad95"
    _, first = records(folder, "swapbody01",
        "6b7cc1cf2a562998c68e1100a22a4be7dc08144125b58dfaa7b19e197d90df28", 1)
    require("old.Select2" in one(first, "error") and one(first, "restored")
            and not any("removed" in e for e in first)
            and one(first, "closed") == source_hash(first) == key, "selection fixture failure")
    for name, sha in (
        ("swapselect01", "d5032b0471e17a1b694350bfe7851bc3b1bd7bfe40aa76bca973d91f63cafb6c"),
        ("swapcompare01", "b66e6ccb4bf7207e64c9a8fdd00378e45731eaff0d0cc1b8a37c0febfb2529a1"),
    ):
        _, events = records(folder, name, sha, 0)
        require(one(events, "closed") == source_hash(events) == key and one(events, "business")
                and events[-1] == {"complete": True}, "replacement lifecycle")
        require(one(events, "selected") == [1, 1] and one(events, "removed") == "DeleteBody"
                and one(events, "remaining") == 0 and one(events, "inserted") == "BaseBody"
                and one(events, "stock") == one(events, "replacement") and one(events, "restored")
                and one(events, "force"), "body replacement")
        post, check = one(events, "post"), one(events, "check")
        validate_operation_result("document.diagnose", post)
        validate_operation_result("document.verify-loft-scope", check)
        scope = check["loft_scope"]
        require(post["diagnostics"]["healthy"] and post["needs_rebuild"] == 0
                and post["diagnostics"] == check["diagnostics"] and not check["ok"]
                and check["error"]["message"] == "loft scope body differs"
                and not check["cleanup_errors"] and scope["released"] and not scope["identity_verified"]
                and scope["body_count"] == 1 and scope["explicit"] and not scope["auto_select"]
                and scope["stamp_after"] == check["parametric"]["update_stamp"] > scope["stamp_before"],
                "unexpected replacement diagnosis")
        if name == "swapcompare01":
            require(scope["matches_rollback_body"] and not scope["matches_tree_end_body"]
                    and one(events, "scope_rollback") == one(events, "scope_new")
                    == one(events, "rollback_new") == [1, 1]
                    and one(events, "scope_end") == one(events, "rollback_end")
                    == one(events, "replacement_match") == [0, 0], "scope phase mismatch")
        samples(events, [1])

    writer, saved = records(folder, "swapsave01",
        "9ca89bca48707080772b1825970aa1c243e65fb5428b5b19d68b2d2d6c17df5c", 0)
    reader, opened = records(folder, "swapread01",
        "a606cd1d732820f3e7495bd38884cdf8906d272ab6806b1b791a9569ecfc92fc", 0)
    file_sha = "41cdd87e246f41595ab6471c18707dcc36bcbffdfade9ebfbec96098f6615f62"
    save = one(saved, "saved")
    require(writer != reader and source_hash(saved) == key and one(saved, "closed") ==
            source_hash(opened) == one(opened, "closed") == file_sha, "saved file binding")
    require(save["ok"] and save["api_saved"] and not save["document_after"]["modified"]
            and save["save_errors"] == save["save_warnings"] == 0, "replacement save")
    for events in (saved, opened):
        require(one(events, "business") and events[-1] == {"complete": True}, "persistence lifecycle")
        samples(events, [1])
    mode = one(opened, "opened")["open_mode"]
    diag = one(opened, "diag")
    require(mode["actual_read_only"] and mode["actual"] == "resolved" and not mode["view_only"]
            and diag["diagnostics"]["healthy"] and not diag["document"]["modified"], "replacement reopen")
    check = one(opened, "check")
    validate_operation_result("document.verify-loft-scope", check)
    proof = check["loft_scope"]
    require(diag["parametric"] == one(saved, "post")["parametric"]
            and check["parametric"] == dict(diag["parametric"], update_stamp=proof["stamp_after"])
            and not check["document"]["modified"] and not check["cleanup_errors"]
            and check["diagnostics"] == diag["diagnostics"] and not check["ok"]
            and check["error"]["message"] == "loft scope body differs"
            and proof["released"] and not proof["identity_verified"]
            and proof["explicit"] and not proof["auto_select"] and proof["body_count"] == 1
            and proof["matches_rollback_body"] and not proof["matches_tree_end_body"]
            and proof["stamp_after"] > proof["stamp_before"] == diag["parametric"]["update_stamp"], "scope mismatch after reopen")


def verify_scope_modes(folder):
    cases = {
        "autoloft01": "302078c7546784692a22512bb73a2a8b27cf8dd032fed534c5eeeb3af780000f",
        "brokenauto01": "88b65efc640f6c14ae63bf35b33b0e642cb9ac718a618ed58463d93f27dc53f1",
        "unscoped01": "aba5ce61dcbbdbcf22aaa41df081a5eb2bb4370c211bb45b6e3435829efce00f",
    }
    for name, sha in cases.items():
        _, events = records(folder, name, sha, 0)
        healthy = name != "brokenauto01"
        explicit = name != "unscoped01"
        require(one(events, "business") and events[-1] == {"complete": True}
                and one(events, "closed") == source_hash(events) ==
                "cdace363c63a9367297f1c5c2c7ba2a0b86f343a167eac7948a3ac391b82ad95", "scope copies")
        staged, = [e for e in events if "staged_auto" in e]
        fresh, = [e for e in events if "bodies" in e]
        require(one(events, "scope") == one(events, "original") == [1, 1]
                and staged == dict(staged_auto=explicit, staged_count=0, explicit=explicit)
                and one(events, "modify") is healthy and one(events, "force") is healthy
                and one(events, "accessed") and fresh == dict(
                    count=int(explicit), auto=False, explicit=explicit, bodies=1), "scope definition")
        check = one(events, "check")
        validate_operation_result("document.verify-loft-scope", check)
        proof = check["loft_scope"]
        require(check["ok"] is explicit and proof["identity_verified"] is explicit
                and proof["released"] and proof["explicit"] is explicit
                and proof["body_count"] == int(explicit) and proof["auto_select"] is False
                and proof["stamp_after"] == check["parametric"]["update_stamp"] > proof["stamp_before"]
                and not check["cleanup_errors"] and check["diagnostics"] == one(events, "after")["diagnostics"]
                and check["diagnostics"]["healthy"] is healthy, "health independent of scope")
        if not explicit:
            require(check["error"]["message"] == "expected one explicitly scoped loft body"
                    and check["may_have_changed"] and check["attempted"], "implicit scope refusal")
        if not healthy:
            # This check preceded the private AutoSelect experiment.
            require(one(events, "post_auto")["diagnostics"] == check["diagnostics"]
                    and [(i["type"], i["code"]) for i in check["diagnostics"]["issues"]]
                    == [("BlendCut", 1), ("CirPattern", 1)]
                    and one(events, "recovered")["diagnostics"]["healthy"], "geometry conflict")
        samples(events, [1])


def verify_public_scope(folder):
    from swcli.result_schemas import OperationResultInvalid

    reader, observed, results = transport(folder, "publicscope01",
        "0804bce7effc73769f9d40988d98a48478cb90b2417653130764f7acdc88c557")
    other, broken = records(folder, "brokenscope01",
        "53307086eb59d026805c026572d77889b2d0a3ebe18baf8e85d02b25f6bb1450", 0)
    key = "cdace363c63a9367297f1c5c2c7ba2a0b86f343a167eac7948a3ac391b82ad95"
    require(reader != other and one(broken, "business") and broken[-1] == {"complete": True},
            "scope lifecycle")
    for events in (observed, broken):
        require(one(events, "closed") == source_hash(events) == key, "scope file changed")
    opened, before, lease, good, released, closed = results
    mode = opened["open_mode"]
    require(mode["actual_read_only"] and mode["actual"] == "resolved" and not mode["view_only"]
            and not good["document"]["modified"] and closed["closed"], "scope reader mode")
    op = "document.verify-loft-scope"
    refused = one(observed, "refusal")["result"]
    validate_operation_result(op, refused)
    require(not refused["ok"] and not refused["attempted"] and not refused["may_have_changed"]
            and not refused["completed"] and not refused["cleanup_errors"]
            and refused["document"]["update_stamp"] == before["parametric"]["update_stamp"]
            and refused["error"]["message"] == "wrong loft cut target", "wrong index not refused cleanly")
    bad = one(broken, "check")
    for result, stamps in ((good, (249, 251)), (bad, (285, 288))):
        validate_operation_result(op, result)
        proof = result["loft_scope"]
        require(result["ok"] and (proof["stamp_before"], proof["stamp_after"]) == stamps
                and proof["profiles"] == ["草图4", "草图5"] and proof["guide"] == "3D草图1",
                "scope roles or stamps")
        for field, invalid in (("body_count", -1), ("auto_select", True), ("released", False),
                               ("matches_rollback_body", False), ("matches_tree_end_body", False),
                               ("scope_reference_status", "matches_tree_end"),
                               ("identity_verified", False), ("stamp_after", stamps[0])):
            try:
                validate_operation_result(op, dict(result, loft_scope=dict(proof, **{field: invalid})))
            except OperationResultInvalid:
                continue
            raise ValueError("invalid scope proof accepted: " + field)
    require(good["parametric"] == dict(before["parametric"], update_stamp=251)
            and good["diagnostics"]["healthy"] and not bad["diagnostics"]["healthy"]
            and bad["diagnostics"] == one(broken, "after")["diagnostics"]
            and [(i["type"], i["code"]) for i in bad["diagnostics"]["issues"]]
            == [("BlendCut", 1), ("CirPattern", 1)], "scope check masked model health")
    require(one(broken, "recovered")["diagnostics"]["healthy"], "geometry not restored")
    samples(broken, [1])


def verify_local_guide_factor(folder):
    original = "cdace363c63a9367297f1c5c2c7ba2a0b86f343a167eac7948a3ac391b82ad95"
    saved = "de20c6d48b26ddd3e46c4df72fcb6b89a719b5a201c219486559f3e1143e58a3"
    writer, events = records(folder, "loftfactor01",
        "57b354015e4fcf9935a4666842d77a336a4b67839f9a50369abe68e868a49af5", 0)
    reader, reopened = records(folder, "loftfactorread01",
        "d5c7193490643320f1c0e315aa37b1bf21987516688513772645a92d420f1581", 0)
    _, failed = records(folder, "loftfactorlink01",
        "e2249b307be3d5209deab21da892d3703735d6e70210994f07f06a462f0de3dc", 1)
    _, linked = records(folder, "loftfactorrelink01",
        "033ae8181de8effb46a24858a1b3cc9dab2078ca9bf26624caaff53defd9086b", 0)
    require("KeyError: 'open_mode'" in failed[-1]["error"] and not any("raw" in e for e in failed),
            "unexpected first fixture failure")
    mode = one(reopened, "opened")["open_mode"]
    require(writer != reader and mode["actual"] == "resolved" and mode["actual_read_only"]
            and not mode["view_only"], "independent resolved read-only host")
    require(source_hash(events) == original and one(events, "closed") == saved and all(
        source_hash(run) == one(run, "closed") == saved for run in (reopened, failed, linked)), "guide copies")
    save = one(events, "saved")
    require(save["ok"] and save["api_saved"] and not save["document_after"]["modified"]
            and save["save_errors"] == save["save_warnings"] == 0, "guide save")
    reference = one(events, "curve")
    scope = "document.verify-loft-scope"
    for run, phases, ops in ((events, [1, 2], [scope, "document.set-curve", scope]),
                             (reopened, [2], [scope]), (linked, [2, 1], [scope, "document.set-variables", scope])):
        require(one(run, "business") and run[-1] == {"complete": True}, "guide lifecycle")
        samples(run, phases)
        replies = [e["raw"] for e in run if "raw" in e]
        require([r["action"] for r in replies] == ops, "guide operation sequence")
        for i, reply in enumerate(replies):
            validate_operation_result(ops[i], reply)
            require(reply["ok"] and reply["diagnostics"]["healthy"] and reply["needs_rebuild"] == 0,
                    "guide health")
            frame = reply["parametric"]
            item = curve(frame)
            factor = "" if run is events and i == 0 else "2*"
            value = .5 if run is linked and i else 1.
            require(item["xyz"] == ['2.7+' + factor + '"bulge"*t*(1-t)', '30*t', '0*t']
                    and item["segment_id"] == reference["segment_id"]
                    and frame["equations"][0]["value"] == value, "guide expression or segment")
            endpoints(item["endpoints_m"], reference["endpoints_m"])
            if ops[i] == scope:
                proof = reply["loft_scope"]
                require(proof["guide"] == frame["features"][-4]["name"] and proof["identity_verified"]
                        and frame["features"][-1]["kind"] == "CirPattern", "guide ownership")
            elif run is events:
                require(reply["completed"] == ["SetEquationParameters2", "ForceRebuild3"], "guide write")


def verify(folder):
    verify_local_guide_factor(folder)
    verify_phase_references(folder)
    verify_replaced_body(folder)
    verify_scope_modes(folder)
    verify_public_scope(folder)
    verify_loft_failures(folder)
    verify_guide_sections(folder)
    verify_interval(folder)
    verify_scale(folder)
    verify_recovery(folder)
    runs = {}
    failures = {"conflict01", "conflict02", "fixed01"}
    for name, digest in ARCHIVES.items():
        pid, events = records(folder, name, digest, int(name in failures))
        if name in failures:
            require("AssertionError" in events[-1]["error"], "missing historical failure")
        else:
            require(events[-1] == {"complete": True} and {"business": True} in events, name)
        require((one(events, "closed") != source_hash(events)) == (name == "ring02"), "disk change")
        for e in events:
            if "raw" in e:
                validate_operation_result(e["operation"], e["raw"])
        runs[name] = events

    for name in ("guide01", "ring01", "ring02"):
        require(one(runs[name], "cut") == "BlendCut", "missing loft cut")
        require(one(runs[name], "raw")["ok"], "variable edit")
    writer, reader = runs["ring02"], runs["ringread01"]
    for events in (writer, runs["ring01"]):
        require(one(events, "pattern") == "CirPattern", "missing circular pattern")
        samples(events, [1, 2])
    save = one(writer, "saved")
    require(save["api_saved"] and save["save_errors"] == save["save_warnings"] == 0
            and not save["document_after"]["modified"], "save failure")
    require(one(writer, "exit_pid") != one(reader, "exit_pid"), "shared process")
    for name in ("ringread01", "guard01", "guard02", *failures, "checkfixed01", "fixedguard01"):
        require(source_hash(runs[name]) == one(writer, "closed"), "unrelated fixture")
    mode = one(reader, "opened")["open_mode"]
    require(mode["actual"] == "resolved" and mode["actual_read_only"] and not mode["view_only"], "open")
    diag = one(reader, "diag")
    require(diag["diagnostics"]["healthy"] and not diag["document"]["modified"]
            and diag["needs_rebuild"] == 0, "dirty or unhealthy reopen")
    samples(reader, [2])
    samples(runs["guard01"], [2, 1.5])
    samples(runs["guard02"], [2, 1.25])
    batch = runs["varfixed01"]
    accepted, blocked = [e["raw"] for e in batch if "raw" in e]
    require(accepted["ok"] and accepted["completed"] == ["span", "ForceRebuild3"]
            and one(batch, "fixed") == 17 and one(batch, "unchanged") and not blocked["ok"]
            and blocked["error"]["message"] == "constrained or unreadable curve endpoint"
            and not blocked["attempted"] and not blocked["may_have_changed"]
            and not blocked["completed"], "dependent endpoint preflight")
    for frame, x in ((diag["parametric"], .0032), (one(runs["guard01"], "raw")["parametric"], .003075)):
        c = curve(frame)
        require(math.dist(c["domain_quartiles_m"][1], [x, .015, 0]) < 1e-9 and
                math.dist(c["endpoints_m"][1], [.0027, .03, 0]) < 1e-9, "guide shape")

    for name in failures:
        old = one(runs[name], "raw")
        require(old["ok"] and old["diagnostics"]["healthy"] and
                curve(old["parametric"])["endpoints_m"] != one(runs[name], "before")["endpoints_m"],
                "missing unexpected endpoint change")
    require(one(runs["fixed01"], "fixed") == 17, "missing fixed relation")
    before, after = [e for e in runs["checkfixed01"] if "points" in e and "stage" in e]
    require(before["points"] == [0, 0] and after["points"] == [0, 1] and 17 in after["types"]
            and before["solver"] == after["solver"] == 2, "point relation contrast")
    fixed = runs["fixedguard01"]
    refusal = one(fixed, "raw")
    require(one(fixed, "fixed") == 17 and one(fixed, "unchanged") and not refusal["ok"]
            and not refusal["attempted"] and not refusal["may_have_changed"]
            and refusal["error"]["message"] == "constrained or unreadable curve endpoint", "guard")
    free = one(runs["free01"], "raw")
    require(free["ok"] and math.dist(curve(free["parametric"])["endpoints_m"][1],
                                    [.02, .002, .009]) < 1e-9, "free endpoint edit")
    print("Guide replay passed. Historical fixture failures retained.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))

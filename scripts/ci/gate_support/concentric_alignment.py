"""Private generated controls and original mate/face references for a fresh host."""
import json
import math
from pathlib import Path

from swcli.hosts import windows_assembly_mates as mates
from swcli.hosts.windows_assembly_target_observation import (
    _resolve, integer, require, require_active_assembly, require_writable_assembly,
)
from swcli.hosts.windows_documents import open_windows_document_with_handle
from swcli.hosts.windows_entity_references import _reference_bytes

from .assembly_target_public_plan import durable
from .concentric_fixture import _check_alignment, _close_pair, run_pairs
from .concentric_mate_inventory import Witness, _sha, compare_controls

LABELS = ("aligned", "anti-aligned")
PART = "cylinder.SLDPRT"
MANIFEST = "alignment-manifest.json"


def _capture(app, assembly, feature, faces, key):
    """Capture the actual CreateMate return and original staged endpoints before first close."""
    require_active_assembly(app, assembly)
    state = require_writable_assembly(assembly)
    require(Path(state["path"]) == key[0] and state["configuration"] == key[3],
            "saved assembly or configuration differs")
    interfaces = mates.OfficialInterfaces(app)
    interfaces.check_resolver()
    extension = interfaces.bind(mates.read(assembly, "Extension"), "IModelDocExtension")

    def capture(obj, *, feature=False):
        ref = _reference_bytes(mates.read(extension, "GetPersistReference3", obj))
        resolved = _resolve(extension, ref)
        if feature:
            resolved = interfaces.bind(resolved, "IFeature")
        require(mates.same(app, obj, resolved), "saved reference changed native identity")
        return ref

    original = capture(interfaces.bind(feature, "IFeature"), feature=True)
    require(len(faces) == 2 and not mates.same(app, *faces), "saved cylinder endpoints alias")
    refs = tuple(capture(face) for face in faces)
    require_active_assembly(app, assembly)
    require(require_writable_assembly(assembly) == state, "saved assembly changed during reference capture")
    return Witness(key, original, refs)


def _checked_open(reply):
    mode = reply["open_mode"]
    require(reply["ok"] is True and all(type(reply[k]) is int and reply[k] == 0
                                       for k in ("api_errors", "api_warnings"))
            and mode["actual"] == "resolved" and mode["matches_request"] is True
            and mode["actual_read_only"] is True and mode["view_only"] is False, "unsafe native open")


def match_frames(original, current):
    """A reopened stamp may change. The endpoint roles, source, mate and poses may not."""
    require(all(original[k] == current[k] for k in (
        "assembly_sha256", "source_sha256", "source_configuration", "source_cylinder",
        "endpoints", "alignment", "native_alignment", "mate_name"))
        and original["assembly"]["configuration"] == current["assembly"]["configuration"],
        "reopened relationship differs")
    match_poses(original["transforms"], current["transforms"])


def match_poses(original, current):
    require(len(original) == len(current) == 2
            and all(len(left) == len(right) == 16
                    and all(type(x) in (float, int) and type(y) in (float, int)
                            and math.isclose(x, y, abs_tol=1e-10, rel_tol=0) for x, y in zip(left, right))
                    for left, right in zip(original, current)),
            "reopened pose differs")


def writer(app, output, constants, plane, reverse, call, case, report, live, **kwargs):
    witnesses = {}

    def retain(app, assembly, feature, faces, key):
        witness = _capture(app, assembly, feature, faces, key)
        witnesses[key[-1]] = dict(feature=witness.feature.hex(), faces=[f.hex() for f in witness.faces])
        return witness

    controls = run_pairs(app, output, call, case, live, fixtures=tuple(zip(LABELS, (0, 1))),
                         check=_check_alignment, capture_saved=retain)
    case["comparison"] = compare_controls(*controls)
    for label in LABELS:
        initial = case[label]["initial"]
        for frame in (initial, case[label]["reopen"]):
            _checked_open(frame[PART])
            _checked_open(frame[label+".SLDASM"])
            require(frame["result"]["prior_references_checked"] is True, "missing previous references")
        match_frames(initial["result"], case[label]["reopen"]["result"])
    durable(output/"saved-references.json", witnesses)
    case["success"] = True


def _digest(path):
    require(path.is_file() and not path.is_symlink(), "missing or redirected fixture file")
    return _sha(path)


def _json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def seal(root):
    """Call only after the held writer process has exited and the runner returned zero."""
    exit_info = _json(root/"exit.json")
    report = _json(root/"report.json")
    case, = report["cases"]
    pid = integer(report["host"]["process_id"], "writer PID")
    require(pid > 0 and exit_info["cad"]["pid"] == pid and exit_info["success"] is True
            and integer(exit_info["cad_exit"], "CAD exit") == integer(exit_info["harness_exit"], "harness exit") == 0
            and report["success"] is case["success"] is True and report["cleanup_errors"] == [],
            "unclean writer")
    rows = {label: case[label]["initial"]["result"] for label in LABELS}
    compare_controls(*rows.values())
    files = {name: _digest(root/name) for name in (PART, "exit.json", "saved-references.json",
                                                   *(label+".SLDASM" for label in LABELS))}
    for label, row in rows.items():
        require(row["assembly_sha256"] == files[label+".SLDASM"] and row["source_sha256"] == files[PART],
                "writer fixture changed")
    durable(root/MANIFEST, dict(cad_pid=pid, root=str(root), files=files, observations=rows))
    return _digest(root/MANIFEST)


def load_controls(root, digest, *, cad_pid=None):
    """Bind exact same-path inputs. No filename supplied by a manifest is ever opened."""
    require(_digest(root/MANIFEST) == digest, "writer manifest digest differs")
    packet = _json(root/MANIFEST)
    pid = integer(packet["cad_pid"], "writer PID")
    require(pid > 0 and pid != cad_pid and root == Path(packet["root"]), "expected new CAD and original writer root")
    files = packet["files"]
    names = {PART, "exit.json", "saved-references.json", *(label+".SLDASM" for label in LABELS)}
    require(set(files) == names and all(_digest(root/name) == files[name] for name in names),
            "writer files changed")
    rows = packet["observations"]
    require(set(rows) == set(LABELS), "missing alignment control")
    compare_controls(*(rows[label] for label in LABELS))
    for label, row in rows.items():
        path = root/(label+".SLDASM")
        require(Path(row["assembly"]["path"]) == path and row["assembly_sha256"] == files[path.name]
                and row["source_sha256"] == files[PART], "fixture binding differs")
    return rows


def _witness(root, label, row):
    refs = _json(root/"saved-references.json")[label]
    require(len(refs["faces"]) == 2, "expected two original face references")
    key = (root/(label+".SLDASM"), root/PART, (row["assembly_sha256"], row["source_sha256"]),
           row["assembly"]["configuration"], tuple(e["component_name"] for e in row["endpoints"]), label)
    return Witness(key, _reference_bytes(bytes.fromhex(refs["feature"])),
                   tuple(_reference_bytes(bytes.fromhex(ref)) for ref in refs["faces"]))


def reader(app, output, constants, plane, reverse, call, case, report, live, *, writer_root, digest, **kwargs):
    pid = report["host"]["process_id"]
    expected = load_controls(writer_root, digest, cad_pid=pid)
    observations = []
    for label in LABELS:
        row = case[label] = {}
        previous = _witness(writer_root, label, expected[label])
        assembly, source, _, config, names, _ = previous.key

        def opened(path):
            reply, doc = call("open-readonly", lambda: open_windows_document_with_handle(
                str(path), app=app, mode="resolved", read_only=True))
            live["document"] = doc
            row[path.name] = reply
            _checked_open(reply)
            require(Path(mates.read(doc, "GetPathName")) == path, "reopened another file")
            return doc

        part, asm = opened(source), opened(assembly)
        stamp = integer(mates.read(asm, "GetUpdateStamp"), "reopened stamp")
        args = dict(assembly_path=assembly, source_path=source, expected_stamp=stamp,
                    configuration=config, component_names=names)
        result, _ = _check_alignment(app, asm, part, label, args, row, previous)
        row["result"] = result
        match_frames(expected[label], result)
        observations.append(result)
        # Exercise the production inventory separately from the original reference observer.
        inventory = mates.observe(app, asm, document_id="alignment-control", expected_update_stamp=stamp)
        inventory.verify_context()
        row["host_mates"] = inventory.mates
        check_mate(inventory.mates, result)
        require(inventory.assembly == result["assembly"]
                and all(mates.same(app, part, item.source) for item in inventory.components),
                "assembly changed or different source opened")
        del inventory
        _close_pair(app, asm, part, source, call, live, row)
        del asm, part
        load_controls(writer_root, digest, cad_pid=pid)
        durable(output/(label+"-reader.json"), row)
    case["comparison"] = compare_controls(*observations)
    case["success"] = True


def check_mate(rows, expected):
    mate, = rows
    require(mate["name"] == expected["mate_name"] and mate["kind"] == "concentric"
            and mate["alignment"] == expected["alignment"]
            and mate["endpoints"] == [dict(end, surface_kind="cylinder") for end in expected["endpoints"]],
            "mate endpoints, type or orientation differ")

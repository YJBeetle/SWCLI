"""Hosted x64. Public CLI, SDK and MCP 2:1 to 1:1 with independent read-only reopen."""
import argparse
import importlib
import json
import os
from pathlib import Path
import re
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_support.assembly_target_public_plan import digest, durable, require

view = importlib.import_module("verify-drawing-view-public")
ROUTES = ("cli", "sdk", "mcp")
ROOT = "public-view-scale"
SCALE = "drawing.view.scale"
SAVE = "IModelDocExtension.SaveAs3"
PUT = "ScaleDecimal.put"
REBUILD = "EditRebuild3"
SINGLE = ("plate.SLDPRT", "original.SLDDRW", "scaled.SLDDRW")
FILES = {route + "-" + name for route in ROUTES for name in SINGLE} | {"cli-three.SLDDRW"}


def geometry(value, scaled):
    if not scaled:
        return view.geometry(value, False)
    for field, expected in {
        "position_m": [.1485, .125],
        "outline_m": [.1403, .1058, .1567, .1442],
        "transform": [0, 0, 1, 0, 1, 0, -1, 0, 0, .1525, .125, 0, 1, 0, 0, 0],
        "scale_ratio": [1, 1],
    }.items():
        actual = value[field]
        require(len(actual) == len(expected) and all(
            type(x) in (int, float) and abs(x-y) <= 1e-8 for x, y in zip(actual, expected)),
            "unexpected scaled view " + field)
    require(value["use_sheet_scale"] is False and value["use_parent_scale"] is False,
            "scaled view inherited its scale")
    return {key: value[key] for key in ("sheet", "view", "configuration")}


def check_files(base, files):
    require(set(files) == FILES, "incomplete generated files")
    for name, sha in files.items():
        path = base / name
        require(path.is_file() and not path.is_symlink() and path.stat().st_size and digest(path) == sha,
                "missing or changed " + name)


def planned(reader):
    for route in ROUTES:
        prefix = route + "-"
        if not reader:
            yield prefix + "save-part", "document.save-as", "native-save-as", SAVE
            yield prefix + "insert", "drawing.view.insert", "view-insert", "CreateDrawViewFromModelView3"
            yield prefix + "insert", "drawing.view.insert", "drawing", REBUILD
            for _ in range(2):
                yield prefix + "insert", "drawing.view.insert", "view-move", view.DEPENDENTS
            yield prefix + "save-before", "document.save-as", "native-save-as", SAVE
        for label in (("position",) if reader else ("old", "position")):
            for _ in range(2):
                yield prefix + label, view.POSITION, "view-move", view.DEPENDENTS
        if not reader:
            # Two ticket observations followed by a final read immediately before the write.
            for stage, call in ([("view-move", view.DEPENDENTS)] * 3
                                + [("view-scale", PUT), ("drawing", REBUILD), ("view-move", view.DEPENDENTS)]):
                yield prefix + "scale", SCALE, stage, call
            yield prefix + "save-after", "document.save-as", "native-save-as", SAVE
            if route == "cli":
                yield "cli-three", "drawing.standard-views", "drawing-insert", "Create3rdAngleViews2"
                yield "cli-three", "drawing.standard-views", "drawing", REBUILD
                yield "cli-save-three", "document.save-as", "native-save-as", SAVE


def trace(root, reader):
    order = list(planned(reader))
    labels = dict.fromkeys(label for label, *_ in order)
    labels.update(dict.fromkeys(["cli-three-refused"] if reader else [r + "-stale" for r in ROUTES]))
    ids = {key: view.load(root / (key + ".json"))["request_id"] for key in labels}
    require(all(type(i) is str and i.strip() for i in ids.values()) and len(set(ids.values())) == len(ids),
            "missing or reused request ID")
    events = []
    with (root / "daemon.stderr").open("rb") as stream:
        for line in stream:
            if b"swcli.native-call" not in line:
                continue
            row = json.loads(line)
            call = row["call"]
            if (call in (SAVE, "CreateDrawViewFromModelView3", "Create3rdAngleViews2")
                    or call == view.DEPENDENTS
                    or row["stage"] == "view-scale" or call in (PUT, "UseSheetScale.put", "Position.put",
                                                              "UseParentScale.put", "ScaleRatio.put")
                    or call == REBUILD and row["operation"] in (
                        "drawing.view.insert", "drawing.standard-views", view.POSITION, SCALE)):
                events.append(row)
    # _get wraps _com_value, so each drawing rebuild has one nested read call.
    require(len(events) == sum(4 if call == REBUILD else 2 for _, _, _, call in order), "missing or extra native view edit, rebuild, save or observation")
    worker = events[0]["worker_pid"]
    previous = {}
    stream = iter(events)
    for label, operation, stage, call in order:
        begin = next(stream)
        seq = begin["sequence"]
        require(type(seq) is int and seq > previous.get(label, 0), "invalid sequence")
        pairs = [(begin, "begin", stage, seq)]
        if call == REBUILD:
            pairs += [(next(stream), "begin", "read", seq + 1), (next(stream), "end", "read", seq + 1)]
        pairs.append((next(stream), "end", stage, seq))
        previous[label] = seq + int(call == REBUILD)
        for event, phase, expected_stage, expected_seq in pairs:
            require(event["event"] == "swcli.native-call" and event["phase"] == phase
                    and event["request_id"] == ids[label] and event["operation"] == operation
                    and type(event["sequence"]) is int and event["sequence"] == expected_seq
                    and type(event["worker_pid"]) is int and event["worker_pid"] == worker > 0
                    and event["stage"] == expected_stage and event["call"] == call,
                    "unexpected native call for " + label + " " + call)
    return dict(worker_pid=worker, requests=ids, calls=len(order))


def route_case(client, base, route, leases, files, prior):
    reader = prior is not None
    prefix = route + "-"

    def cli(label, *args, **kwargs):
        return client.cli(prefix + label, *args, **kwargs)

    scoped = SimpleNamespace(cli=cli, session=client.session)
    part, before, after = [base / (prefix + name) for name in SINGLE]
    if not reader:
        files[part.name] = view.plate(cli, part, client.session)
        template = view.drawing_template(None, installation=Path(view.host.owned.EXPECTED_CI_IMAGE).parent)
        create = ("document", "create", "--type", "drawing", "--template", str(template),
                  "--projection", "third-angle")
    source = view.opened(cli, "source", part)["document_id"]
    doc = view.opened(cli, "reopen", after) if reader else cli("drawing", *create)["document"]
    target = view.acquire(scoped, "lease", doc, leases)
    stamp = doc["update_stamp"]
    if reader:
        identity = prior[route]
    else:
        inserted = cli("insert", "drawing", "view", "insert", source, *target, "--if-update-stamp", str(stamp))
        identity = geometry(inserted, False)
        files[before.name], stamp = view.save(cli, "before", before, target, client.session)
    guard = (*target, "--if-update-stamp", str(stamp))
    ctx = dict(document_id=doc["document_id"], lease_id=target[-1], expected_update_stamp=stamp)
    args = dict(source_document_id=source)

    def position(label, surface):
        if surface == "cli":
            result = cli(label, "drawing", "view", "position", source, *guard)
        else:
            result = getattr(client, surface)(prefix + label, view.POSITION, args, **ctx)
        require(geometry(result, reader) == identity and result["read_only"] is reader
                and result["source_document_id"] == source and result["session_id"] == client.session
                and result["document"]["document_id"] == doc["document_id"]
                and result["update_stamp"] == stamp and result["document"]["modified"] is False
                and ("snapshot_id" in result) != reader, "position or identity mismatch")
        return result

    if not reader:
        old = position("old", "cli")
    current = position("position", route)
    if not reader:
        ticket = current["snapshot_id"]
        require(old["snapshot_id"] != ticket, "view ticket reused")
        scale = ("drawing", "view", "scale", source, "--view", current["view"],
                 "--sheet", current["sheet"], "--snapshot-id")
        denied = cli("stale", *scale, old["snapshot_id"], *guard, expected=1)
        require("stale view ticket" in denied["error"]["message"]
                and denied["mutation"] == dict(attempted=False, may_have_changed=False, native_succeeded=False),
                "old view ticket accepted or wrong refusal")
        if route == "cli":
            changed = cli("scale", *scale, ticket, *guard)
        else:
            params = dict(args, view=current["view"], sheet=current["sheet"], snapshot_id=ticket)
            changed = getattr(client, route)(prefix + "scale", SCALE, params, **ctx)
        require(geometry(changed, True) == identity and changed["snapshot_id"] == ticket
                and changed["source_document_id"] == source and changed["session_id"] == client.session
                and changed["document"]["document_id"] == doc["document_id"]
                and changed["document"]["modified"] is True and changed["read_only"] is False
                and changed["mutation"] == dict(attempted=True, may_have_changed=True, native_succeeded=True)
                and changed["cleanup_errors"] == [], "scaled view or edit receipt differs")
        files[after.name], _ = view.save(cli, "after", after, target, client.session)
        require(files[before.name] != files[after.name], "identical original and scaled drawing")
    require(cli("close", "document", "close", *target)["closed"], "drawing did not close")
    catalog = cli("parts", "document", "list")
    if catalog["count"]:
        require([d["document_id"] for d in catalog["documents"]] == [source], "unexpected remaining documents")
    if route == "cli":
        if not catalog["count"]:
            source = view.opened(cli, "second-source", part)["document_id"]
        three = base / "cli-three.SLDDRW"
        negative = view.opened(cli, "three-open", three) if reader else cli("three-new", *create)["document"]
        target = view.acquire(scoped, "three-lease", negative, leases)
        if not reader:
            views = cli("three", "drawing", "standard-views", source,
                        "--configuration", identity["configuration"], *target)
            require(len(views["views"]) == 3, "expected three standard views")
            files[three.name], _ = view.save(cli, "three", three, target, client.session)
        else:
            denied = cli("three-refused", "drawing", "view", "position", source, *target,
                         "--if-update-stamp", str(negative["update_stamp"]), expected=1)
            require("expected exactly one independent right view" in denied["error"]["message"],
                    "unexpected multi-view result")
        require(cli("close-three", "document", "close", *target)["closed"], "three close failed")
    if cli("remaining", "document", "list")["count"]:
        require(cli("finish", "document", "close", "--document", source)["closed"], "source close failed")
    require(cli("empty", "document", "list")["count"] == 0, "route left open documents")
    return identity


def scenario(root, endpoint, session, cli):
    reader = root.name == ROOT + "-reader"
    base = root.with_name(ROOT) if reader else root
    prior, files = None, {}
    if reader:
        writer = view.load(base / "report.json")
        require(writer["success"] is True and writer["session"] != session
                and writer["cad_exit"] == writer["daemon_exit"] == 0
                and writer["forced_cad"] is False and writer["forced_daemon"] is False
                and not writer["cleanup_errors"] and writer["native_after"] == [], "unclean writer")
        prior, files = writer["business"]["identities"], writer["business"]["files"]
        check_files(base, files)
    require(cli("empty", "document", "list")["count"] == 0, "host not empty")
    client = view.Clients(root, endpoint, session, cli)
    leases = {}
    try:
        identities = {route: route_case(client, base, route, leases, files, prior) for route in ROUTES}
        require(client.surfaces == {"sdk", "mcp"}, "incomplete public clients")
        check_files(base, files)
        return dict(files=files, identities=identities, trace=trace(root, reader))
    except Exception:
        try:
            view.discard_remaining(cli, leases)
        except Exception as cleanup:
            durable(root / "cleanup-failure.json", str(cleanup))
        raise
    finally:
        primary = sys.exc_info()[1]
        try:
            client.stdio.close()
        except Exception as exc:
            durable(root / "stdio-failure.json", str(exc))
            if primary is None:
                raise
        finally:
            durable(root / "mcp-info.json", client.stdio.info)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    output = parser.parse_args().output
    reader = output.with_name(ROOT + "-reader")
    require(output.is_absolute() and output.name == ROOT
            and all(not os.path.lexists(p) for p in (output, reader)), "fresh hosted output required")
    require(sys.version_info[:2] == (3, 14) and os.environ.get("RUNNER_ARCH") == "X64"
            and re.fullmatch("[0-9a-f]{40}", os.environ["GITHUB_SHA"]), "wrong hosted runtime")
    if view.host.run_host(output, scenario, "scale-writer"):
        return 1
    try:
        return view.host.run_host(reader, scenario, "scale-reader")
    finally:
        if reader.is_dir():
            reader.rename(output / "reader")


if __name__ == "__main__":
    raise SystemExit(main())

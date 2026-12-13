"""Hosted-only public creation, edit and read-only rediscovery of a horizontal dimension."""
import argparse
from contextlib import contextmanager
from functools import partial
import importlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import sysconfig
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_support import public_constraints as constraints
from gate_support.assembly_target_public_plan import digest, durable, require
from gate_support.public_next_trace import verify_edits
from swcli.hosts.native_trace import native_call
from swcli.hosts.windows_dimensions import _INPUT_VALUE_ON_CREATE, _integer
from swcli.hosts.windows_rectangle_dimensions import _prompt
from swcli.result_schemas import validate_operation_result

public = importlib.import_module("verify-public-next")
host = importlib.import_module("verify-cli-batch")
REF = "refs/heads/codex/v03-length-x64-1213"
EXPECTED = dict(
    GITHUB_ACTIONS="true", GITHUB_REPOSITORY="YJBeetle/SWCLI", GITHUB_EVENT_NAME="workflow_dispatch",
    GITHUB_REF=REF, GITHUB_WORKFLOW_REF="YJBeetle/SWCLI/.github/workflows/ci.yml@" + REF,
    GITHUB_RUN_ATTEMPT="1", GITHUB_JOB="solidworks-e2e", SWCLI_NATIVE_PROFILE="full",
    RUNNER_ARCH="X64", RUNNER_OS="Windows", RUNNER_ENVIRONMENT="github-hosted",
)
ROUTES = ("cli", "sdk", "mcp")
WRITE = "sketch.line-length"
READ = WRITE + "-inspect"
PROMPT = "hosted-length-prompt"


def hosted_route(env, head, output, checkout):
    require(all(env.get(k) == v for k, v in EXPECTED.items())
            and re.fullmatch("[1-9][0-9]*", env.get("GITHUB_RUN_ID", ""))
            and re.fullmatch("[0-9a-f]{40}", head)
            and head == env.get("GITHUB_SHA") == env.get("GITHUB_WORKFLOW_SHA") == checkout,
            "expected the dedicated first-attempt hosted length checkout")
    temp = Path(env["RUNNER_TEMP"])
    require(temp.is_absolute() and output.is_absolute() and not output.is_symlink()
            and output.resolve() == temp.resolve(strict=True) / "public-line-length",
            "expected a dedicated temporary length directory")


def hosted(head, output):
    base = Path(__file__).resolve().parents[2]
    require(sys.platform == "win32" and sys.flags.isolated and sysconfig.get_platform() == "win-amd64"
            and Path(os.environ["GITHUB_WORKSPACE"]).resolve(strict=True) == base,
            "isolated hosted Windows x64 checkout required")
    checkout = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=base).strip()
    hosted_route(os.environ, head, output, checkout)
    require(not subprocess.check_output(["git", "status", "--porcelain", "--", "scripts/ci", "src/swcli",
                                         ".github/workflows/ci.yml"], cwd=base), "execution sources changed")


def load(path):
    return json.loads(path.read_bytes())


@contextmanager
def temporary_prompt(app, evidence):
    def read(phase):
        return native_call(PROMPT, "Get." + phase, lambda: _prompt(app))

    def set_toggle(phase, value):
        native_call(PROMPT, "Set." + phase, lambda: app.SetUserPreferenceToggle(_INPUT_VALUE_ON_CREATE, value))

    errors = evidence["errors"] = []
    original = evidence["original"] = read("before")
    failed = False
    try:
        if original:
            set_toggle("disable", False)
            evidence["disabled"] = read("disabled")
            require(evidence["disabled"] is False, "prompt still enabled")
        yield
    except BaseException:
        failed = True
        raise
    finally:
        # A setter can report an exception after the native value already changed.
        if original:
            try:
                set_toggle("restore", original)
            except Exception as error:
                errors.append("restore: " + str(error))
        try:
            evidence["final"] = read("after")
            require(evidence["final"] is original, "prompt restoration mismatch")
        except Exception as error:
            errors.append("readback: " + str(error))
        if errors and not failed:
            raise RuntimeError(f"dimension prompt cleanup failed: {errors}")


def permitted(root, request):
    if not request or request.get("operation") != WRITE:
        return None
    for route in ROUTES:
        path = root / f"permit-{route}.json"
        if not path.exists():
            continue
        permit = load(path)
        if permit["request_id"] != request["request_id"]:
            continue
        require(set(permit) == {"operation", "request_id", "session_id", "document_id", "lease_id",
                                "expected_update_stamp", "parameters"}
                and set(permit["parameters"]) == {"sketch_id"}
                and all(request.get(k) == v for k, v in permit.items())
                and not (root / f"prompt-{route}.json").exists(), "wrong or reused prompt permit")
        return route
    return None


def hosted_worker(head, root, request_queue, response_queue, lifecycle_queue, visible, timeout, attach_existing):
    """Wrap only the owning STA's context. The original worker dispatches every request."""
    from swcli.daemon import server

    require(visible is False and attach_existing is False, "expected a fresh hidden worker")
    wait, sequence = server._wait_for_worker_request, server.native_api_sequence
    current = None

    def remember(*args, **kwargs):
        nonlocal current
        current = wait(*args, **kwargs)
        return current

    @contextmanager
    def wrapped(app, *, enabled):
        route = permitted(root, current)
        if route is None:
            with sequence(app, enabled=enabled):
                yield
            return
        hosted(head, root)
        admission = load(root / "admitted.json")
        pid = _integer(app, "GetProcessID")
        require(enabled and admission["session"] == current["session_id"]
                and admission["daemon_pid"] == os.getppid() and admission["cad_identity"]["pid"] == pid,
                "hosted length admission differs")
        evidence = dict(request_id=current["request_id"], cad_pid=pid, worker_pid=os.getpid())
        try:
            with temporary_prompt(app, evidence), sequence(app, enabled=enabled):
                yield
        finally:
            durable(root / f"prompt-{route}.json", evidence)

    server._wait_for_worker_request, server.native_api_sequence = remember, wrapped
    try:
        server._worker_main(request_queue, response_queue, lifecycle_queue, visible, timeout, attach_existing)
    finally:
        server._wait_for_worker_request, server.native_api_sequence = wait, sequence


def daemon(head, root, argv):
    from swcli.cli import main
    from swcli.daemon import server

    hosted(head, root)
    require(len(argv) == 8 and argv[:5] == ["daemon", "serve", "--host", "127.0.0.1", "--port"]
            and argv[5].isdigit() and argv[6:] == ["--tray", "off"], "wrong daemon invocation")
    original = server._worker_main
    server._worker_main = partial(hosted_worker, head, root)
    try:
        return main(argv)
    finally:
        server._worker_main = original


class Clients(public.Clients):
    def sdk(self, label, operation, parameters, **context):
        args = dict(operation=operation, parameters=parameters, session_id=self.session, **context)
        durable(self.root / (label + ".intent.json"), dict(surface="sdk", arguments=args))
        method = {constraints.CREATE: self.client.sketch.line_constraints,
                  WRITE: self.client.sketch.line_length, READ: self.client.sketch.line_length_inspect}[operation]
        body = dict(method(**parameters, **context).raw)
        durable(self.root / (label + ".json"), body)
        require(body["success"] is True and not body.get("replayed") and body["result"]["ok"] is True,
                f"{label}: {body.get('error')}")
        self.surfaces.add("sdk")
        return body["result"]


def verified(result, operation, doc, sketch):
    validate_operation_result(operation, {k: v for k, v in result.items() if k != "request_id"})
    require(result["ok"] and result["document"]["document_id"] == doc and result["sketch_id"] == sketch
            and result["constraint_status"] == 2 and result["relation_count"] == 3
            and result["driving"] and abs(result["length_mm"] - 11) <= 1e-6,
            "missing driving length on selected sketch")
    if operation == WRITE:
        require(result["setter_status"] == 0 and result["rebuilt"] is True
                and abs(result["initial_length_mm"] - math.sqrt(101)) <= 1e-6, "setter or rebuild differs")
    return {k: result[k] for k in ("horizontal", "vertical")}


def exercise(client, output, route):
    prefix = "constraints-" + route + "-"
    path = output / (prefix + "part.SLDPRT")
    require(not path.exists() and not path.is_symlink(), "refuse existing part")
    pending = []

    def cli(label, *args, expected=0):
        return client.cli(prefix + label, *args, expected=expected)

    def close(label):
        args = pending.copy()
        pending.clear()
        require(cli(label, "document", "close", *args)["closed"], "part close failed")
        require(cli(label + "-empty", "document", "list")["count"] == 0, "part still open")
        require(digest(path) == sha, "part bytes changed")

    def inspect(label, document, original_id):
        doc = document["document_id"]
        rows = cli(label + "-profiles", "sketch", "list", "--document", doc)["sketches"]
        require(len(rows) == 1 and not rows[0]["absorbed"], "expected one free sketch")
        sketch = rows[0]["sketch_id"]
        require((sketch == original_id) is (label == "writer"), "wrong sketch handle scope")
        stamp = document["update_stamp"]
        rid = str(uuid.uuid4())
        if route == "cli":
            value = cli(label, "--request-id", rid, "sketch", "line-length-inspect", sketch,
                        "--document", doc, "--if-update-stamp", str(stamp))
        else:
            value = getattr(client, route)(prefix + label, READ, dict(sketch_id=sketch), request_id=rid,
                                           document_id=doc, expected_update_stamp=stamp)
        require(value["update_stamp"] == stamp and value["document"]["modified"] is document["modified"],
                "query changed the document")
        return verified(value, READ, doc, sketch)

    def reject(label, document, stamp):
        refused = cli(label, "sketch", "line-length", sketch, *pending, "--if-update-stamp", str(stamp), expected=1)
        require(refused["error"]["type"] == "DocumentUpdateConflict"
                and not refused.get("modification_may_have_happened"), "unexpected refusal")
        after = cli("after-" + label, "document", "inspect", *target)["document"]
        require(after["update_stamp"] == document["update_stamp"] and after["modified"] == document["modified"],
                "refusal modified part")

    try:
        doc = cli("create", "document", "create", "--type", "part")["document"]["document_id"]
        target = ["--document", doc]
        pending[:] = target
        lease = cli("lease", "document", "lease", "acquire", *target, "--ttl-seconds", "600")["lease"]
        require(lease["document_id"] == doc and lease["session_id"] == client.session, "wrong lease")
        pending.extend(["--lease", lease["lease_id"]])
        before = cli("before", "document", "inspect", *target)["document"]
        context = dict(document_id=doc, expected_update_stamp=before["update_stamp"], lease_id=lease["lease_id"])
        if route == "cli":
            lines = cli("create-lines", "sketch", "line-constraints", "--plane", "front", *pending,
                        "--if-update-stamp", str(before["update_stamp"]))
        else:
            lines = getattr(client, route)(prefix + "create-lines", constraints.CREATE, dict(plane="front"), **context)
        constraints.verified(lines, constraints.CREATE, doc)
        sketch = lines["sketch_id"]
        stamp = lines["update_stamp"]
        if route == "cli":
            reject("stale", lines["document"], stamp + 1)
        context.update(expected_update_stamp=stamp, request_id=str(uuid.uuid4()))
        parameters = dict(sketch_id=sketch)
        durable(output / f"permit-{route}.json",
                dict(operation=WRITE, session_id=client.session, parameters=parameters, **context))
        if route == "cli":
            result = cli("drive", "--request-id", context["request_id"], "sketch", "line-length", sketch,
                         *pending, "--if-update-stamp", str(stamp))
        else:
            result = getattr(client, route)(prefix + "drive", WRITE, parameters, **context)
        changed = verified(result, WRITE, doc, sketch)
        if route == "cli":
            reject("duplicate", result["document"], result["update_stamp"])
        require(inspect("writer", result["document"], sketch) == changed, "inconsistent live endpoints")
        saved = cli("save", "document", "save-as", str(path), *pending,
                    "--if-update-stamp", str(result["update_stamp"]))
        require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                and not saved["document"]["modified"] and not saved.get("warnings")
                and path.stat().st_size >= 512 and path.samefile(saved["document"]["path"]), "save failed")
        sha = digest(path)
        close("close")
        opened = cli("open", "document", "open", str(path), "--read-only", "--mode", "resolved")
        fresh, mode = opened["document"], opened["open_mode"]
        pending[:] = ["--document", fresh["document_id"]]
        require(opened["api_errors"] == opened["api_warnings"] == 0 and fresh["document_id"] != doc
                and path.samefile(fresh["path"]) and mode["actual_read_only"] and not mode["view_only"]
                and mode["actual"] == "resolved" and mode["matches_request"] and not fresh["modified"],
                "wrong read-only reopen")
        final = inspect("reader", fresh, sketch)
        after = cli("after", "document", "inspect", *pending)["document"]
        require(not after["modified"] and after["update_stamp"] == fresh["update_stamp"]
                and final == changed, "reader changed document or endpoints")
        close("finish")
        return dict(route=route, initial_mm=result["initial_length_mm"], length_mm=result["length_mm"],
                    reopened=final, sha256=sha)
    except Exception:
        if pending:
            try:
                cli("cleanup", "document", "close", *pending, "--discard")
            except Exception as exc:
                print(f"line length cleanup failed: {exc}", file=sys.stderr)
        raise


def expected_calls(mode, original):
    dimension = ("dimension-observation", "IDimension.GetSystemValue3")
    display = ("read", "GetDisplayDimension")
    if mode != "drive":
        return [dimension, display]
    toggle = ("line-length", "GetUserPreferenceToggle.swInputDimValOnCreate")
    return [
        (PROMPT, "Get.before"),
        *([(PROMPT, "Set.disable"), (PROMPT, "Get.disabled")] if original else []),
        toggle, ("line-length", "ModelDoc2.EditSketch"), toggle,
        ("line-length", "ModelDoc2.AddHorizontalDimension2"), dimension,
        ("line-length", "SketchManager.InsertSketch(exit)"), dimension, display, toggle,
        ("line-length", "Dimension.SetSystemValue3"), ("read", "EditRebuild3"), dimension, display,
        *([(PROMPT, "Set.restore")] if original else []), (PROMPT, "Get.after"),
    ]


def verify_trace(root, creation):
    worker = creation["worker_pid"]
    cad = load(root / "admitted.json")["cad_identity"]["pid"]
    steps, ids = [], {}
    for route in ROUTES:
        evidence = load(root / f"prompt-{route}.json")
        original = evidence["original"]
        require(type(original) is bool and evidence["final"] is original and evidence["errors"] == []
                and (not original or evidence["disabled"] is False)
                and evidence["worker_pid"] == worker and evidence["cad_pid"] == cad, "unrestored or wrong host")
        for mode in ("drive", "writer", "reader"):
            label = f"constraints-{route}-{mode}"
            request = ids[label] = load(root / (label + ".json"))["request_id"]
            if mode == "drive":
                require(evidence["request_id"] == request == load(root / f"permit-{route}.json")["request_id"],
                        "wrong prompt request")
            op = WRITE if mode == "drive" else READ
            steps.extend((request, op, stage, method) for stage, method in expected_calls(mode, original))
    require(len(set(ids.values())) == 9 and all(ids.values())
            and not set(ids.values()).intersection(creation["requests"].values()), "duplicate request")
    events = []
    with (root / "daemon.stderr").open("rb") as stream:
        for line in stream:
            if b"swcli.native-call" not in line:
                continue
            event = json.loads(line)
            if (event["stage"] in (PROMPT, "line-length") or event["operation"] in (WRITE, READ)
                    and (event["stage"] == "dimension-observation"
                         or event["call"] in ("EditRebuild3", "GetDisplayDimension"))):
                events.append(event)
    expected = [(*step, phase) for step in steps for phase in ("begin", "end")]
    require([(e["request_id"], e["operation"], e["stage"], e["call"], e["phase"]) for e in events] == expected
            and all(e["worker_pid"] == worker for e in events)
            and all(a["sequence"] == b["sequence"] for a, b in zip(events[::2], events[1::2]))
            and len({(e["request_id"], e["sequence"]) for e in events}) == len(steps),
            "missing or unexpected dimension call, worker or request")
    return dict(worker_pid=worker, requests=ids, calls=len(steps))


def scenario(root, endpoint, session, cli):
    require(cli("catalog-before", "document", "list")["count"] == 0, "initial documents")
    client = Clients(root, endpoint, session, cli)
    try:
        cases = [exercise(client, root, route) for route in ROUTES]
        require(client.surfaces == {"sdk", "mcp"} and cli("catalog-after", "document", "list")["count"] == 0,
                "missing transports or open documents")
        created = verify_edits(root, "constraints")
        return dict(cases=cases, creation=created, edits=verify_trace(root, created))
    finally:
        try:
            client.stdio.close()
        finally:
            durable(root / "mcp-info.json", client.stdio.info)


def main(argv):
    if argv and argv[0] == "--prompt-daemon":
        return daemon(argv[1], Path(argv[2]), argv[3:])
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--expected-head", required=True)
    args = parser.parse_args(argv)
    hosted(args.expected_head, args.output)
    return host.run_host(args.output, scenario, "public-line-length", hosted_length_head=args.expected_head)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

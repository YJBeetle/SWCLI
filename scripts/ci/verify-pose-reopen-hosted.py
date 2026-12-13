"""One supervised generated-only public close/reopen pose trial. Run from the repository root."""
import argparse
import importlib.util
import importlib.metadata
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from types import SimpleNamespace
from zipfile import ZipFile

REF = "refs/heads/codex/v03-pose-x64-1213"
SCRIPT = Path(__file__).resolve()
CI = SCRIPT.parent
ENV = dict(GITHUB_REPOSITORY="YJBeetle/SWCLI", GITHUB_EVENT_NAME="workflow_dispatch",
           GITHUB_REF=REF, GITHUB_JOB="solidworks-e2e", GITHUB_RUN_ATTEMPT="1",
           GITHUB_WORKFLOW_REF="YJBeetle/SWCLI/.github/workflows/ci.yml@" + REF,
           RUNNER_ENVIRONMENT="github-hosted", RUNNER_OS="Windows", RUNNER_ARCH="X64",
           SWCLI_NATIVE_PROFILE="full", POSE_GRANT="pose-cylinder-reopen-once")
sys.path.insert(0, str(CI))
from gate_support.assembly_target_public_plan import digest, durable, require


def load(name):
    spec = importlib.util.spec_from_file_location(name, CI / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


batch = load("verify-cli-batch")
mates = load("verify-assembly-mates-public")
pose, read = mates.pose, mates.read


def check_route(values, head):
    require(all(values.get(k) == v for k, v in ENV.items()), "wrong hosted route or write authorization")
    require(re.fullmatch("[0-9a-f]{40}", head) and head == values["GITHUB_SHA"] == values["GITHUB_WORKFLOW_SHA"]
            and re.fullmatch("[1-9][0-9]*", values["GITHUB_RUN_ID"]), "head, run or workflow mismatch")


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def check_tree(expected_head, route=None):
    head = git("rev-parse", "HEAD")
    check_route(os.environ if route is None else route, head)
    require(head == expected_head and Path.cwd().resolve() == CI.parents[1], "unexpected checkout")
    require(not git("status", "--porcelain", "--untracked-files=all", "--", "scripts/ci", "src/swcli",
                    ".github/workflows/ci.yml"), "dirty execution sources")
    return head


def installation(wheel):
    import swcli
    import mcp
    version = importlib.metadata.version("mcp")
    match = re.fullmatch(r"1\.([0-9]+)\.[0-9]+", version)
    require(match and int(match[1]) >= 30 and mcp.__file__, "wrong MCP")
    directory = Path(swcli.__file__).resolve().parent
    require(directory.is_relative_to(Path(sys.prefix).resolve()) and not directory.is_relative_to(Path.cwd()),
            "expected installed SWCLI")
    with ZipFile(wheel) as archive:
        items = [item for item in archive.namelist() if item.startswith("swcli/")]
        expected = git("ls-files", "src/swcli").splitlines()
        require(expected and sorted(items) == sorted(name[4:] for name in expected), "wheel scope")
        for name in items:
            require(archive.read(name) == (directory.parent/name).read_bytes() == (Path("src")/name).read_bytes(),
                    "wheel/source/install mismatch: " + name)
        require({p.relative_to(directory.parent).as_posix() for p in directory.rglob("*")
                 if p.is_file() and "__pycache__" not in p.parts} == set(items), "unexpected installed files")
    return dict(wheel=wheel.name, sha256=digest(wheel), files=len(items), version=swcli.__version__, mcp=version,
                python=list(sys.version_info[:3]))


def drive(root, endpoint, session, cli):
    # run_host owns startup, health, stop and retained handles. Only the
    # existing public scenario sends CAD requests, through its own proxy.
    grant = read(root/"grant.json")
    require(grant["write_authorized"] is True and grant["case"] == pose.REOPEN_CASE
            and grant["fixtures"] == {} and grant["fixture_recipe"] == pose.RECIPE, "unexpected pose grant")
    parent = root/"parent"
    parent.mkdir()
    args = SimpleNamespace(output=root, case=pose.REOPEN_CASE, packet_sha=digest(root/"grant.json"),
                           outer_stop=time.monotonic()+1800)
    run = mates.Run(parent, grant, args)
    run.report["grant_sha256"] = run.report.pop("packet_sha")
    run.report["control_session"] = session
    try:
        run.proxy = mates.WireProxy(endpoint, parent/"wire", authorize=run.authorize)
        run.proxy.start()
        run.report["pose"] = pose.run(run, reopen=True)
        run.catalog("closed-catalog", ())
    except BaseException as exc:
        run.report["first_error"] = run.report["first_error"] or dict(type=type(exc).__name__, message=str(exc))
        raise
    finally:
        for resource in (run.mcp, run.proxy):
            if resource is not None:
                try:
                    resource.close()
                except Exception as exc:
                    run.report["cleanup_errors"].append(str(exc))
        if run.mcp is not None:
            run.report["mcp_stdio"] = run.mcp.info
        if run.proxy is not None:
            run.report["cleanup_errors"].extend(run.proxy.errors)
        if run.planned:
            run.report["cleanup_errors"].append("unconsumed wire authorizations")
        run.report["success"] = run.report["first_error"] is None and not run.report["cleanup_errors"]
        durable(parent/"parent-report.json", run.report)
    require(run.report["success"], "pose transport cleanup failed")
    return run.report["pose"]


def business(parent, report):
    requests = report["requests"]
    expected = set("""empty-catalog new-part circle extrude part-save part-close source new-assembly
        insert-0 insert-1 baseline-save old-lease old-active old-preview old-release baseline-close
        baseline-catalog baseline-empty writer-source writer-assembly lease active closed-ticket pose-fixed sdk mcp stale-snapshot preview wrong-stamp
        move pose-replay moved-save release close-moved after-write-catalog reader-source reader-assembly
        reader-targets reader-mates reader-close after-reader-catalog closed-catalog""".split())
    require(expected <= requests.keys() <= expected | {"after-write-source", "after-reader-source","baseline-source"}
            and set(requests.values()) == {p.name for p in (parent/"wire").iterdir()}, "wrong requests")

    def result(label):
        key = requests[label]
        wire = parent/"wire"/key
        route = read(wire/"receipt.json")
        req, res = read(wire/"request.bin"), read(wire/"response.bin")
        val = read(parent/label/"stdout.bin")
        status = int(label in pose.NEGATIVE or label == "closed-ticket")
        require(pose._same_json(read(parent/label/"exit.json"), dict(exit=status, unknown=False))
                and route["forward_attempts"] == 1 and route["request_sha256"] == digest(wire/"request.bin")
                and route["response_sha256"] == digest(wire/"response.bin")
                and req["request_id"] == res["request_id"] == val["request_id"] == key
                and req["operation"] == val["action"] and req["session_id"] == "assembly-mate-public"
                and res["success"] is val["ok"] is (status == 0), "wire or exit mismatch: " + label)
        if status:
            require(res["error"]["code"] == val["error"]["type"], "error differs")
        else:
            require(pose._same_json(res["result"], {k:v for k,v in val.items() if k != "request_id"}), "CLI differs")
        return val

    for label in requests.keys() - {"sdk", "mcp"}:
        result(label)
    for label in ("empty-catalog", "closed-catalog"):
        require(result(label)["documents"] == [] and result(label)["count"] == 0, "nonempty catalog")
    return pose.audit(parent, report, result)


def review_host(root):
    report = read(root/"report.json")
    admitted = read(root/"admitted.json")
    require(report["success"] is True and not report["cleanup_errors"] and "first_error" not in report
            and report["native_after"] == [] and report["forced_daemon"] is report["forced_cad"] is False
            and type(report["daemon_exit"]) is type(report["cad_exit"]) is int
            and report["daemon_exit"] == report["cad_exit"] == 0, "owned exits or cleanup differ")
    for key in ("session", "daemon_pid", "endpoint", "python_machine", "cad_machine", "cad_identity", "installed"):
        require(admitted[key] == report[key], "identity changed: " + key)
    require(report["python_machine"] == report["cad_machine"] == dict(process_machine=0, native_machine=0x8664),
            "expected native AMD64")
    observation = read(root/"cad-os-identity.json")
    identity = report["cad_identity"]
    path = observation["image_path_identity"]
    require(observation["observed_identity"] == identity and observation["requested_pid"] == identity["pid"]
            and observation["expected_image"] == batch.owned.EXPECTED_CI_IMAGE
            and observation["terminate_right"] is True and path["raw_stat"] == path["expected_stat"]
            and all(path[k] is True for k in ("samefile", "recorded_file_ids_match", "file_ids_available",
                                               "expanded_matches_expected")), "CAD file identity differs")
    expanded = observation["admission_identity"]
    require(expanded == dict(identity, image=expanded["image"]), "CAD times or PID differ")
    batch.owned.validate_identity(expanded, identity["pid"], observation["launch_timestamp"],
                                  observation["observed_timestamp"], batch.owned.EXPECTED_CI_IMAGE)
    events = [json.loads(line) for line in (root/"daemon.stdout").read_bytes().splitlines() if line.strip()]
    start, = [item for item in events if item.get("phase") == "host-acquired"]
    ready, = [item for item in events if item.get("action") == "daemon.serve"]
    health = read(root/"health.json")["result"]
    host = ready["host"]
    require(start["host"]["owned_by_daemon"] is True and ready["ok"] is True
            and ready["endpoint"] == report["endpoint"] and health["host_connected"] is True
            and host == health["host"] and host["owned_by_daemon"] is True
            and host["shared_interactive"] is host["visible"] is False and host["platform"] == "windows"
            and host["revision"] == "33.5.0" and host["process_id"] == identity["pid"] == start["host"]["process_id"]
            and type(read(root/"health.exit.json")) is type(read(root/"stop.exit.json")) is int
            and read(root/"health.exit.json") == read(root/"stop.exit.json") == 0
            and read(root/"stop.json")["result"]["stopping"] is True, "daemon health or cleanup differs")
    return report


def audit(root, head, run_id, wheel_sha):
    grant = read(root/"grant.json")
    check_route(grant["route"], head)
    require(read(root.parent/"pose-reopen-once.json") == grant
            and grant["route"]["GITHUB_RUN_ID"] == run_id and grant["source_commit"] == head
            and grant["write_authorized"] is True
            and grant["fixtures"] == {} and grant["case"] == pose.REOPEN_CASE and grant["fixture_recipe"] == pose.RECIPE
            and grant["installation"] == read(root/"after-installation.json")
            and grant["installation"]["python"][:2] in ([3,12],[3,14])
            and grant["installation"]["files"] > 0 and grant["installation"]["sha256"] == wheel_sha
            and grant["adapter_sha256"] == digest(SCRIPT), "unexpected hosted grant")
    report = review_host(root)
    parent = root/"parent"
    trial = read(parent/"parent-report.json")
    require(trial["case"] == pose.REOPEN_CASE and trial["source_commit"] == head
            and trial["success"] is True and trial["first_error"] is None and trial["cleanup_errors"] == []
            and trial["grant_sha256"] == digest(root/"grant.json") and trial["control_session"] == report["session"]
            and trial["pose"] == report["business"] and digest(parent/"daemon.stderr") == digest(root/"daemon.stderr"),
            "trial incomplete")
    return dict(head=head, run_id=run_id, wheel_sha256=wheel_sha, cad_pid=report["cad_identity"]["pid"],
                daemon_pid=report["daemon_pid"], cad_exit=report["cad_exit"], daemon_exit=report["daemon_exit"],
                **business(parent, trial))


def execute(expected_head, expected_wheel):
    require(sys.platform == "win32" and sys.flags.isolated and sys.version_info[:2] in ((3,12), (3,14)), "hosted Windows -I only")
    head = check_tree(expected_head)
    temp = Path(os.environ["RUNNER_TEMP"]).resolve()
    wheel, = (temp/"swcli-dist").glob("*.whl")
    require(digest(wheel) == expected_wheel, "unapproved wheel")
    root = temp/pose.REOPEN_CASE
    require(not os.path.lexists(root), "new hosted output required")
    route = {key:os.environ[key] for key in (*ENV, "GITHUB_SHA", "GITHUB_RUN_ID", "GITHUB_WORKFLOW_SHA")}
    grant = dict(route=route, source_commit=head, write_authorized=True,
                 fixtures={}, case=pose.REOPEN_CASE, fixture_recipe=pose.RECIPE, installation=installation(wheel),
                 adapter_sha256=digest(SCRIPT), workflow_sha256=digest(".github/workflows/ci.yml"))
    # Consume the one-run authorization before any daemon or CAD startup.
    durable(temp/"pose-reopen-once.json", grant)

    def scenario(output, endpoint, session, cli):
        require(output == root and read(temp/"pose-reopen-once.json") == grant, "grant changed")
        durable(root/"grant.json", grant)
        return drive(root, endpoint, session, cli)

    for key in list(os.environ):
        if key.upper().startswith("SWCLI_"):
            del os.environ[key]
    status = batch.run_host(root, scenario, "pose")
    require(status == 0, "hosted trial failed; preserve report.json")
    require(check_tree(expected_head, route) == head and digest(wheel) == expected_wheel, "postflight inputs differ")
    durable(root/"after-installation.json", installation(wheel))
    shutil.copyfile(root/"daemon.stderr", root/"parent"/"daemon.stderr")
    facts = audit(root, head, route["GITHUB_RUN_ID"], grant["installation"]["sha256"])
    durable(root/"audit.json", facts)
    print(json.dumps(facts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", nargs=4, metavar=("ROOT", "HEAD", "RUN_ID", "WHEEL_SHA256"))
    parser.add_argument("--execute", nargs=2, metavar=("EXPECTED_HEAD", "WHEEL_SHA256"))
    args = parser.parse_args()
    require(bool(args.audit) != bool(args.execute), "choose execute or offline audit")
    if args.audit:
        output, *pins = args.audit
        replay = audit(Path(output), *pins)
        require(replay == read(Path(output)/"audit.json"), "offline replay differs")
        print(json.dumps(replay))
    else:
        execute(*args.execute)

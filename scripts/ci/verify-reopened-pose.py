"""One hosted, generated-only private pose trial, or replay its original receipts."""
import argparse
import importlib.util
import json
import os
import ntpath
from pathlib import Path
import re
import secrets
import subprocess
import sys
import sysconfig
import time
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from gate_support import unit_owned_native as owned
from gate_support.assembly_target_public_plan import digest, durable, require
from gate_support.step_periodic_launch import worker_python, verify_worker_identity, verify_worker_receipt

CASE = "reopened-pose"
IMAGE = Path(owned.EXPECTED_CI_IMAGE)
ABI = dict(process_machine=0, native_machine=0x8664)
ROUTE = dict(GITHUB_REPOSITORY="YJBeetle/SWCLI", GITHUB_EVENT_NAME="workflow_dispatch",
             GITHUB_RUN_ATTEMPT="1", RUNNER_ARCH="X64", RUNNER_OS="Windows",
             RUNNER_ENVIRONMENT="github-hosted", SWCLI_NATIVE_PROFILE="full")


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE/(name+".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def read(path):
    return json.loads(path.read_bytes())


def route(env, head):
    require(all(env.get(k) == v for k,v in ROUTE.items()) and re.fullmatch("[0-9a-f]{40}", head)
            and env["GITHUB_SHA"] == env["GITHUB_WORKFLOW_SHA"] == head
            and re.fullmatch("[1-9][0-9]*", env["GITHUB_RUN_ID"])
            and env["GITHUB_REF"].startswith("refs/heads/")
            and env["GITHUB_WORKFLOW_REF"] == "YJBeetle/SWCLI/.github/workflows/ci.yml@" + env["GITHUB_REF"],
            "official first-attempt manual full checkout required")


def runtime(wheel):
    import swcli
    import win32api
    require(sys.flags.isolated and sys.version_info[:2] == (3, 14) and sysconfig.get_platform() == "win-amd64",
            "isolated native Windows 3.14 required")
    base = HERE.parents[1]
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=base).strip()
    env = {k:os.environ[k] for k in (*ROUTE, "GITHUB_RUN_ID", "GITHUB_WORKFLOW_SHA", "GITHUB_SHA",
                                    "GITHUB_REF", "GITHUB_WORKFLOW_REF")}
    route(env, head)
    require(not subprocess.check_output(["git", "status", "--porcelain", "--", "scripts/ci", "src/swcli"],
                                        cwd=base), "execution sources changed")
    installed = Path(sysconfig.get_path("purelib")).resolve()
    require(Path(swcli.__file__).resolve() == installed/"swcli"/"__init__.py", "not installed wheel")
    files = subprocess.check_output(["git", "ls-files", "src/swcli"], text=True, cwd=base).splitlines()
    with ZipFile(wheel) as archive:
        names = sorted(n for n in archive.namelist() if n.startswith("swcli/"))
        require(names and names == sorted(n[4:] for n in files), "wheel inventory")
        for name in names:
            require(archive.read(name) == (installed/name).read_bytes() == (base/"src"/name).read_bytes(),
                    "wheel differs: "+name)
    require({p.relative_to(installed).as_posix() for p in (installed/"swcli").rglob("*")
             if p.is_file() and "__pycache__" not in p.parts} == set(names), "unexpected installed files")
    return dict(head=head, route=env, installed_files=len(names), wheel_sha256=digest(wheel),
                image_sha256=digest(IMAGE), constants_sha256=digest(IMAGE.with_name("swconst.tlb")),
                machine=load("verify-cli-batch").native_x64(win32api.GetCurrentProcess()))


def process_binding(grant, worker, cad):
    return dict(nonce=grant["nonce"], head=grant["runtime"]["head"], parent=grant["parent_pid"],
                worker=worker, session=grant["session"], cad=cad)


def worker(root, wheel):
    from gate_support.reopened_pose import study
    from swcli.host_processes import solidworks_process_ids
    runner = load("verify-circle-position")
    check = load("verify-component-transform").check
    grant = read(root/"grant.json")
    pipe = sys.stdin.buffer
    proof = verify_worker_identity(grant, pipe)
    require(pipe.readline(128) == (grant["nonce"]+"\n").encode() and grant["write_generated_once"] is True
            and grant["runtime"] == runtime(wheel) and runner.session(os.getpid()) == grant["session"]
            and solidworks_process_ids() == [], "worker launch or environment differs")
    durable(root/"worker.json", proof)

    def scenario(app, output, constants, plane, reverse, call, case, report, live, **kwargs):
        admission = read(root/"admission.json")
        binding = process_binding(grant, os.getpid(), admission["cad"])
        require(report["host"]["revision"] == "33.5.0" and report["host"]["visible"] is False
                and report["host"]["process_id"] == binding["cad"]["pid"], "unexpected native host")
        durable(root/"claim.tmp", binding)
        (root/"claim.tmp").rename(root/"claim.json")
        require(pipe.readline(128) == (digest(root/"approved.json")+"\n").encode()
                and read(root/"approved.json") == dict(binding, machine=ABI)
                and solidworks_process_ids() == [binding["cad"]["pid"]], "no matching retained admission")
        durable(root/"admitted.json", binding)
        study(app, output, call, case, live, check, grant)

    return runner.run(root, IMAGE.with_name("swconst.tlb"), IMAGE, scenario=scenario, label=CASE)


def supervise(root, wheel):
    import win32event
    import win32process
    from swcli.host_processes import solidworks_process_ids
    runner = load("verify-circle-position")
    executable, env = worker_python()
    grant = dict(case=CASE, fixtures=[], public_acceptance=False, write_generated_once=True,
                 parent_pid=os.getpid(), parent_prefix=sys.prefix, launch_executable=executable,
                 session=runner.session(os.getpid()), nonce=secrets.token_hex(32), runtime=runtime(wheel))
    require(solidworks_process_ids() == [], "CAD already running")
    root.mkdir()
    durable(root/"grant.json", grant)
    record = dict(forced_worker=False, forced_cad=False, cleanup_errors=[], success=False)
    command = [executable, "-IB", __file__, "--worker", "--output", str(root), "--wheel", str(wheel)]
    child = handle = None
    verified = False
    try:
        with (root/"worker.stdout").open("xb") as out, (root/"worker.stderr").open("xb") as err:
            launched = time.time()
            child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=out, stderr=err, env=env)
            record.update(worker_pid=child.pid, command=command)
            child.stdin.write(f"{child.pid}\n{grant['nonce']}\n".encode())
            child.stdin.flush()
            deadline = time.monotonic() + 240
            while not (root/"claim.json").exists():
                require(child.poll() is None and time.monotonic() < deadline, "no admitted CAD claim")
                time.sleep(.1)
            verify_worker_receipt(read(root/"worker.json"), grant, child.pid)
            claim = read(root/"claim.json")
            pid = claim["cad"]["pid"]
            require(claim == process_binding(grant, child.pid, claim["cad"])
                    and solidworks_process_ids() == [pid]
                    and runner.session(child.pid) == runner.session(pid) == grant["session"], "wrong session or claim")
            handle, identity = owned.capture(pid, launched, observe=lambda val: durable(root/"parent-identity.json", val))
            require(identity == claim["cad"] and not owned.exited(handle) and child.poll() is None,
                    "retained CAD identity differs")
            machine = load("verify-cli-batch").native_x64(handle)
            verified = True
            durable(root/"approved.json", dict(claim, machine=machine))
            child.stdin.write((digest(root/"approved.json")+"\n").encode())
            child.stdin.flush()
            child.wait(timeout=600)
    except Exception as exc:
        record["first_error"] = str(exc)
    finally:
        if child is not None:
            try:
                child.stdin.close()
                if child.poll() is None:
                    try:
                        child.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        record["forced_worker"] = True
                        child.kill()
                record["worker_exit"] = child.wait(timeout=10)
            except Exception as exc:
                record["cleanup_errors"].append(str(exc))
        if handle is not None:
            try:
                if win32event.WaitForSingleObject(handle, 30000) != win32event.WAIT_OBJECT_0:
                    require(verified, "unverified PID left untouched")
                    record["forced_cad"] = True
                    owned.terminate(handle, identity)
                    require(win32event.WaitForSingleObject(handle, 10000) == win32event.WAIT_OBJECT_0, "CAD pending")
                record["cad_exit"] = win32process.GetExitCodeProcess(handle)
            except Exception as exc:
                record["cleanup_errors"].append(str(exc))
            finally:
                handle.Close()
        try:
            record["native_after"] = solidworks_process_ids()
            record["runtime_after"] = runtime(wheel)
        except Exception as exc:
            record["cleanup_errors"].append(str(exc))
        record["success"] = (verified and "first_error" not in record and not record["cleanup_errors"]
                             and not record["forced_worker"] and not record["forced_cad"]
                             and record.get("native_after") == [] and record.get("runtime_after") == grant["runtime"]
                             and record.get("worker_exit") == record.get("cad_exit") == 0)
        durable(root/"supervisor.json", record)
    require(record["success"], "supervised trial failed; retain original evidence")
    durable(root/"audit.json", audit(root))


def audit_ticket(move, grant, models):
    receipt = move["authorization"]
    binding = receipt["binding"]
    before = move["before"]
    require(all(receipt[key] == "absent or stale ticket" for key in ("missing", "stale", "replay"))
            and receipt["consumed"] == receipt["issued"] != receipt["superseded"]
            and all(re.fullmatch("[0-9a-f]{64}", receipt[key]) for key in ("issued", "superseded")),
            "ticket controls failed")
    require(binding["grant"] == grant["nonce"] and binding["stamp"] == before["assembly"]["update_stamp"]
            and binding["inputs"] == [models["free.SLDASM"], models["cylinder.SLDPRT"]]
            and binding["facts"]["configuration"] == before["assembly"]["configuration"]
            and move["rebuilt"]["assembly"]["update_stamp"] > binding["stamp"]
            and move["rebuilt"]["assembly"]["modified"] is True, "writer stamp or provenance mismatch")
    components = binding["facts"]["components"]
    require([item["name"] for item in components] == ["cylinder-1", "cylinder-2"]
            and [dict((k,v) for k,v in item.items() if k != "reference_sha256") for item in components]
            == before["components"] == move["commit"]["components"]
            and [item["reference_sha256"] for item in components] == before["refs_sha256"]
            and all(re.fullmatch("[0-9a-f]{64}", item["reference_sha256"]) for item in components)
            and len({item["reference_sha256"] for item in components}) == 2, "writer components changed")


def audit(root):
    grant, sup, worker, status, initial, claim, ack = [read(root/(key+".json")) for key in
        ("grant", "supervisor", "worker", "exit", "admission", "claim", "approved")]
    rt = grant["runtime"]
    route(rt["route"], rt["head"])
    require(grant["case"] == CASE and grant["fixtures"] == [] and grant["public_acceptance"] is False
            and grant["write_generated_once"] is True and re.fullmatch("[0-9a-f]{64}", grant["nonce"])
            and sup["runtime_after"] == rt and rt["machine"] == ABI and rt["installed_files"] > 0
            and all(re.fullmatch("[0-9a-f]{64}", rt[k]) for k in ("image_sha256", "wheel_sha256", "constants_sha256")),
            "grant or runtime mismatch")
    require(sup["success"] is True and "first_error" not in sup and sup["cleanup_errors"] == sup["native_after"] == []
            and sup["forced_worker"] is sup["forced_cad"] is False
            and all(type(sup[k]) is int and sup[k] == 0 for k in ("worker_exit", "cad_exit")),
            "incomplete natural exits")
    pid = sup["worker_pid"]
    identity = status["cad"]
    require(worker["parent_pid"] == grant["parent_pid"] and worker["isolated"] is True
            and worker["prefix"] == grant["parent_prefix"] and worker["base_executable"] == grant["launch_executable"]
            and ntpath.normcase(worker["process_image"]) == ntpath.normcase(grant["launch_executable"])
            and worker["worker_pid"] == worker["spawned_pid"] == pid == status["worker_pid"] == initial["worker_pid"]
            and initial["cad"] == identity and grant["session"] == initial["cad_session"] == initial["worker_session"]
            == status["worker_session"] == status["cad_session"]
            and claim == read(root/"admitted.json") == process_binding(grant, pid, identity)
            and ack == dict(claim, machine=ABI), "admission chain differs")
    for name in ("identity", "parent-identity"):
        proof = read(root/(name+".json"))
        details = proof["image_path_identity"]
        require(proof["requested_pid"] == identity["pid"] and proof["observed_identity"] == identity
                and proof["terminate_right"] is (name == "parent-identity")
                and proof["expected_image"] == owned.EXPECTED_CI_IMAGE
                and proof["admission_identity"] == dict(identity, image=details["expansion"]["expanded_image"])
                and details["raw_stat"] == details["expected_stat"] and all(details[k] is True for k in
                    ("file_ids_available", "samefile", "recorded_file_ids_match", "expanded_matches_expected")),
                "retained CAD path or PID differs")
        owned.validate_identity(proof["admission_identity"], identity["pid"], proof["launch_timestamp"],
                                proof["observed_timestamp"], owned.EXPECTED_CI_IMAGE)
    report = read(root/"report.json")
    require(report["diagnostic_case"] == CASE and report["full_acceptance_eligible"] is False
            and report["host"]["visible"] is False and "mated" not in report["cases"][0],
            "unexpected native scenario")
    trial = load("audit-component-move").audit(lambda name: (root/name).read_bytes(), reopened=True)
    require({p.name for p in root.iterdir() if p.suffix.upper() in (".SLDASM", ".SLDPRT")} == set(trial["models"]),
            "unexpected model")
    audit_ticket(read(root/"move.json"), grant, trial["models"])
    return dict(**trial, source_commit=rt["head"], wheel_sha256=rt["wheel_sha256"], run_id=rt["route"]["GITHUB_RUN_ID"],
                cad_pid=identity["pid"], worker_exit=sup["worker_exit"], cad_exit=sup["cad_exit"],
                original_sha256={p.name:digest(p) for p in root.iterdir() if p.is_file() and p.name != "audit.json"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--wheel", type=Path)
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--move-once", action="store_true")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--audit", action="store_true")
    args = parser.parse_args()
    root = args.output.resolve()
    if args.audit:
        require(not (args.generate or args.move_once or args.worker or args.wheel), "audit only")
        result = audit(root)
        require(result == read(root/"audit.json"), "original hashes or replay differ")
        print(json.dumps(result))
        return 0
    require(sys.platform == "win32" and args.wheel and args.wheel.is_file()
            and root == Path(os.environ["RUNNER_TEMP"]).resolve()/"v03-reopened-pose"
            and ((args.worker and not args.generate and not args.move_once) or
                 (not args.worker and args.generate and args.move_once)), "expected explicit generated move in fixed root")
    if args.worker:
        return worker(root, args.wheel.resolve())
    supervise(root, args.wheel.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

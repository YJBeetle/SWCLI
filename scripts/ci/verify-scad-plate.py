"""Hosted x64 plate-depth trial driven by the isolated SCAD and planning tools."""
import argparse
import importlib
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_support.assembly_target_public_plan import digest, durable, require
from gate_support.public_plate import verify_metrics
from swcli._model_metrics import two_hole_plate
from swcli.cli import _strict_json
from swcli.two_hole_plate import validate

depths = importlib.import_module("verify-public-plate-depths")
DEV = Path(__file__).resolve().parents[1] / "dev"
CONVERTER = DEV / "scad-plate.py"
PLANNER = DEV / "plan-plate.py"
SOURCE = DEV / "scad-plate.scad"
PREFIX = "plate-cli-"


def read(path):
    return _strict_json(path.read_text(encoding="utf-8"))


def stages(hashes):
    for label, role, args, src, dest, parent in (
            ("scad", "converter", ["--unit", "mm"], "plate.scad", "scad-output.json", "source"),
            ("plan", "planner", ["-"], "scad-output.json", "scad-plan.json", "scad")):
        script = CONVERTER if role == "converter" else PLANNER
        command = [sys.executable, "-I", "-B", str(script), *args]
        yield label, dict(command=command, stdin=src, stdout=dest, input_sha256=hashes[parent],
                          script_sha256=hashes[role])


def generate(root):
    with (root / "plate.scad").open("xb") as stream:
        stream.write(SOURCE.read_bytes())
    hashes = dict(source=digest(SOURCE), converter=digest(CONVERTER), planner=digest(PLANNER))
    for label, intent in stages(hashes):
        command, src, dest = intent["command"], intent["stdin"], intent["stdout"]
        require(digest(root / src) == intent["input_sha256"] and digest(command[3]) == intent["script_sha256"],
                "input or script changed")
        durable(root / (label + ".intent.json"), intent)
        stderr = root / (label + ".stderr")
        with (root / src).open("rb") as inp, (root / dest).open("xb") as out, stderr.open("xb") as err:
            code = subprocess.run(command, stdin=inp, stdout=out, stderr=err, timeout=30).returncode
        durable(root / (label + ".exit.json"), code)
        require(code == 0 and not stderr.stat().st_size, label + " failed or emitted diagnostics")
        hashes[label] = digest(root / dest)
    durable(root / "scad-hashes.json", hashes)
    return hashes


def checked_plan(root, hashes):
    paths = dict(source=SOURCE, converter=CONVERTER, planner=PLANNER,
                 scad=root / "scad-output.json", plan=root / "scad-plan.json")
    require(hashes == read(root / "scad-hashes.json") == {k: digest(p) for k, p in paths.items()}
            and digest(root / "plate.scad") == hashes["source"], "SCAD inputs or outputs changed")
    for stage, intent in stages(hashes):
        require(read(root / (stage + ".intent.json")) == intent, "converter or planner command differs")
        code = read(root / (stage + ".exit.json"))
        require(type(code) is int and code == 0 and not (root / (stage + ".stderr")).stat().st_size,
                "converter or planner exit differs")
    params, plan = read(paths["scad"]), read(paths["plan"])
    validate(**params)
    require(params == depths.cases()["cli"] and plan["operation"] == depths.sizes.OP
            and plan["offline"] is True and plan["executed"] is False and plan["measured"] is False
            and json.dumps(params, sort_keys=True) == json.dumps(plan["parameters"], sort_keys=True),
            "unexpected SCAD parameters or plan")
    argv = ["feature", "two-hole-plate", "--plane", "front"]
    for key in ("lower_left_mm", "upper_right_mm", "holes", "depth_mm"):
        argv.extend(["--" + key.replace("_", "-"), json.dumps(params[key])])
    require(plan["cli_args"] == argv, "unexpected planned CLI arguments")
    require(plan["estimate"] == two_hole_plate(**params), "offline estimate differs")
    return plan


def guarded(root, session, plan, stale):
    before = read(root / (PREFIX + "before.json"))["document"]
    lease = read(root / (PREFIX + "lease.json"))["lease"]
    require(before["document_id"] == lease["document_id"] and lease["session_id"] == session
            and type(before["update_stamp"]) is int, "unbound plate target")
    return [*plan["cli_args"], "--document", before["document_id"], "--lease", lease["lease_id"],
            "--if-update-stamp", str(before["update_stamp"] + int(stale))]


def cli_prefix(command):
    require(isinstance(command, list) and command and isinstance(command[0], str)
            and command[0].strip(), "missing daemon interpreter")
    for flags in (["-I", "-u"], ["-I", "-B", "-u"]):
        base = [command[0], *flags, "-m", "swcli"]
        if command[:len(base) + 2] == [*base, "daemon", "serve"]:
            return base
    raise ValueError("unexpected daemon command prefix")


def audit(root, hashes, session, endpoint, business):
    plan = checked_plan(root, hashes)
    case, = [item for item in business["cases"] if item["route"] == "cli"]
    require(case["dimensions"] == plan["parameters"]
            and case["sha256"] == digest(root / (PREFIX + "part.SLDPRT")), "plate file or dimensions differ")
    for frame in ("initial", "reopened"):
        verify_metrics(case[frame], plan["parameters"])
    base = cli_prefix(read(root / "daemon.intent.json"))
    rows = []
    for label, stale in (("stale", True), ("create-plate", False)):
        stem = PREFIX + label
        intent = root / (stem + ".intent.json")
        expected = [*base, "--endpoint", "%s:%d" % endpoint, "--session", session, "--request-timeout", "120",
                    *guarded(root, session, plan, stale), "--json"]
        code = read(root / (stem + ".exit.json"))
        require(read(intent) == expected and type(code) is int and code == int(stale), "CLI intent or exit differs")
        path = root / (stem + ".json")
        receipt = read(path)
        require(receipt["action"] == plan["operation"] and receipt["ok"] is (not stale), "wrong plate outcome")
        if stale:
            require(receipt["error"]["type"] == "DocumentUpdateConflict", "stale guard failed")
        else:
            require(receipt["dimensions"] == plan["parameters"]
                    and receipt["document"]["document_id"] == expected[expected.index("--document") + 1]
                    and receipt["session_id"] == session, "plate receipt differs")
        rows.append(dict(label=stem, exit_code=code, request_id=receipt["request_id"],
                         intent_sha256=digest(intent), receipt_sha256=digest(path)))
    require(all(isinstance(row["request_id"], str) and row["request_id"] for row in rows)
            and rows[0]["request_id"] != rows[1]["request_id"],
            "missing or duplicate request IDs")
    durable(root / "scad-audit.json", dict(hashes=hashes, requests=rows, part_sha256=case["sha256"]))


def scenario(root, endpoint, session, cli):
    hashes = generate(root)
    cases = depths.cases()
    cases["cli"] = checked_plan(root, hashes)["parameters"]
    pending = [PREFIX + "stale", PREFIX + "create-plate"]

    def planned_cli(label, *args, **kwargs):
        if label in (PREFIX + "stale", PREFIX + "create-plate"):
            stale = label == PREFIX + "stale"
            require(pending and pending.pop(0) == label and kwargs.get("expected", 0) == int(stale),
                    "unexpected CLI plate sequence")
            command = guarded(root, session, checked_plan(root, hashes), stale)
            require(list(args[-6:]) == command[-6:], "runtime context differs")
            return cli(label, *command, **kwargs)
        return cli(label, *args, **kwargs)

    business = depths.sizes.scenario(root, endpoint, session, planned_cli,
                                     plan=lambda: cases, clients=depths.DepthClients)
    require(not pending, "missing planned CLI calls")
    audit(root, hashes, session, endpoint, business)
    return dict(business, scad_audit_sha256=digest(root / "scad-audit.json"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    host = importlib.import_module("verify-cli-batch")
    raise SystemExit(host.run_host(parser.parse_args().output, scenario, "public"))

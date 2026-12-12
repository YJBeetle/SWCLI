"""Private hosted x64 trial of the offline OpenSCAD rectangle converter."""

import argparse
from functools import partial
from hashlib import sha256
import importlib
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_support import batch_model_references as model
from gate_support.assembly_target_public_plan import digest, durable, require

host = importlib.import_module("verify-cli-batch")
CONVERTER = Path(__file__).resolve().parents[1] / "dev" / "scad-rectangle-batch.py"
SOURCE = b"linear_extrude(height=10) square([40,30],center=true);\n"
FIXTURE = CONVERTER.with_name("scad-rectangle-40x30x10.scad")
FIXTURE_SHA256 = "9b84eab7d7eb88f9e5df15348829c13bdf8deb83d571822a045870630858a2eb"


def fixture_bytes():
    data = FIXTURE.read_bytes()
    require(sha256(data).hexdigest() == FIXTURE_SHA256, "parameterized SCAD fixture differs")
    return data


def generate(root, *, parameterized=False):
    source = root / "prism.scad"
    output = root / "scad-output.json"
    data = fixture_bytes() if parameterized else SOURCE
    with source.open("xb") as stream:
        stream.write(data)
    cmd = [sys.executable, "-I", "-S", "-B", str(CONVERTER), "--unit", "mm"]
    hashes = dict(converter=digest(CONVERTER), source=digest(source))
    if parameterized:
        require(hashes["source"] == FIXTURE_SHA256, "parameterized SCAD copy differs")
        hashes["fixture"] = FIXTURE_SHA256
    durable(root / "scad.intent.json", dict(command=cmd, **hashes))
    with source.open("rb") as inp, output.open("xb") as out, (root / "scad.stderr").open("xb") as err:
        code = subprocess.run(cmd, stdin=inp, stdout=out, stderr=err, timeout=15).returncode
    durable(root / "scad.exit.json", code)
    require(code == 0 and not (root / "scad.stderr").stat().st_size, "converter failed or emitted diagnostics")
    generated = json.loads(output.read_bytes())
    require(generated == model.PLAN[:2]
            and type(generated[1]["parameters"]["sketch_id"]["$ref"]["step"]) is int,
            "unexpected converter output")
    # Keep the original numeric representation and reference. Only the trial can save.
    durable(root / "scad-plan.json", generated + [{"operation": "document.save"}])
    hashes.update(output=digest(output), plan=digest(root / "scad-plan.json"))
    durable(root / "scad-hashes.json", hashes)
    return hashes


def checked_plan(root, hashes):
    files = dict(converter=CONVERTER, source=root / "prism.scad",
                 output=root / "scad-output.json", plan=root / "scad-plan.json")
    require(all(digest(path) == hashes[key] for key, path in files.items()), "converter artifacts changed")
    plan = json.loads(files["plan"].read_bytes())
    expected = SOURCE
    if "fixture" in hashes:
        require(hashes["fixture"] == FIXTURE_SHA256, "unexpected SCAD fixture hash")
        expected = fixture_bytes()
    require(files["source"].read_bytes() == expected and plan == model.PLAN
            and plan[:2] == json.loads(files["output"].read_bytes())
            and plan == json.loads((root / "plan.json").read_bytes()), "generated and control plans differ")
    return plan


def audit(root, hashes, business):
    plan = checked_plan(root, hashes)
    argv = json.loads((root / "batch.intent.json").read_bytes())
    require(argv[-9:-7] == ["batch", str(root / "scad-plan.json")],
            "CLI did not use the generated plan")
    wire = json.loads((root / "wire.json").read_bytes())
    require(not wire["errors"] and len(wire["records"]) == len(plan)
            and [row["request_id"] for row in wire["records"]] == business["sent"], "wire order differs")
    rows = []
    for i, (step, record) in enumerate(zip(plan, wire["records"])):
        directory = root / "wire" / record["request_id"]
        request = directory / "request.bin"
        response = directory / "response.bin"
        require(record["forward_attempts"] == 1 and record["success"] is True
                and digest(request) == record["request_sha256"] and digest(response) == record["response_sha256"],
                "wire evidence differs")
        sent = json.loads(request.read_bytes())
        params = dict(step.get("parameters", {}))
        if i == 1:
            previous = rows[0]["request_id"]
            reply = json.loads((root / "wire" / previous / "response.bin").read_bytes())
            require(reply["request_id"] == previous and reply["result"]["sketch"]["sketch_id"] == business["sketch_id"],
                    "sketch response differs")
            params["sketch_id"] = business["sketch_id"]
        require(sent["request_id"] == record["request_id"] and sent["operation"] == step["operation"]
                and json.dumps(sent["parameters"], sort_keys=True) == json.dumps(params, sort_keys=True),
                "wire request differs from converter plan")
        rows.append(dict(request_id=sent["request_id"], operation=step["operation"], parameters=params,
                         request_sha256=record["request_sha256"], response_sha256=record["response_sha256"]))
    durable(root / "scad-audit.json", dict(hashes=hashes, requests=rows, part_sha256=business["part_sha256"]))


def scenario(root, endpoint, session, cli, *, parameterized=False):
    hashes = generate(root, parameterized=parameterized)

    def converted_cli(label, *args, **kwargs):
        if label == "batch":
            require(args[:2] == ("batch", str(root / "plan.json")), "unexpected control batch command")
            checked_plan(root, hashes)
            return cli(label, "batch", str(root / "scad-plan.json"), *args[2:], **kwargs)
        return cli(label, *args, **kwargs)

    business = host.drive_model_references(root, endpoint, session, converted_cli)
    audit(root, hashes, business)
    return dict(business, scad_audit_sha256=digest(root / "scad-audit.json"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--parameterized", action="store_true",
                        help="use the pinned named-constant fixture instead of the literal prism")
    args = parser.parse_args(argv)
    trial = scenario
    if args.parameterized:
        fixture_bytes()  # Fail before starting the owned host.
        trial = partial(scenario, parameterized=True)
    return host.run_host(args.output, trial, "scad", cleanup_batch=True)


if __name__ == "__main__":
    raise SystemExit(main())

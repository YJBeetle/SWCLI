"""Build and bind the four scratch inputs for the public offset CLI gate."""

import hashlib
import json

from swcli.hosts.native_trace import trace_native_request

from .revolve_direction import finish_run, matches_plane_frame, require
from .revolve_offset import CONTROLS, CASE, OffsetBackend, require_save
from .revolve_plane_observation import describe_error

REF = "refs/heads/codex/revolve-offset-public-20261201"
PROFILE = "internal-revolve-offset-public-fixtures"
PUBLIC_PROFILE = "front-offset-120-revolve-public"
CASES = (*CONTROLS, "offset")


def run_fixtures(backend, evidence, source_commit):
    report = dict(profile=PROFILE, source_commit=source_commit, planned_cases=list(CASES),
                  fixtures={}, matrix_enabled=False, public_acceptance=False,
                  success=False, cleanup_errors=[], evidence_errors=[])
    backend.call = evidence.call
    try:
        evidence.save(report)
        report["host"] = evidence.call("owned-host", backend.start)
        report["installed_plane_contract"] = evidence.call("installed-plane-contract", backend.read_contract)
        evidence.save(report)
        for name in CASES:
            row = report["fixtures"][name] = {}
            evidence.call(f"{name}-fixture", lambda: backend.fixture_offset(name,row))
            evidence.save(report)
            with trace_native_request(f"offset-fixture-save-{name}", PROFILE):
                row["saved"] = evidence.call(f"{name}-save", lambda: backend.save(CASE,filename=f"{name}.SLDPRT"))
            evidence.save(report)
            require_save(row["saved"])
            evidence.call(f"{name}-close",backend.close)
        report["success"] = True
    except BaseException as error:
        failure = describe_error(error)
        failure["type"] = getattr(error,"code",failure["type"])
        report["failure"] = failure
    finally:
        finish_run(backend,evidence,report)
    return report


def verify_fixture_artifacts(output, report):
    require(report["profile"] == PROFILE and report["planned_cases"] == list(CASES)
            and list(report["fixtures"]) == list(CASES), "offset seed report differs from the fixed plan")
    files = {}
    for name,row in report["fixtures"].items():
        sketch = row["sketch"]
        require(sketch["ok"] is True and matches_plane_frame(sketch["model_to_sketch_transform"],"front")
                and sketch["geometry_verification"]["passed"] is True,
                "offset seed geometry was not observed before save")
        require_save(row["saved"])
        path = output/f"{name}.SLDPRT"
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        require(digest == row["saved"]["file_sha256"] and path.stat().st_size == row["saved"]["file_size_bytes"],
                "offset seed file differs from the original save receipt")
        files[name] = dict(sha256=digest,sketch_name=sketch["sketch"]["name"])
    traces = []
    forbidden = {"FeatureRevolve2","OpenDoc6","OpenDoc7","SaveAs","SaveAs2","Save3"}
    for line in (output/"stderr.log").read_text(encoding="utf-8",errors="replace").splitlines():
        if '"event": "swcli.native-call"' in line:
            row = json.loads(line)
            call = row["call"]
            require(call.split(".")[-1] not in forbidden,"offset fixture preparation performed a rotation or alternate save/open")
            if call == "IModelDocExtension.SaveAs3":
                traces.append((row["request_id"],row["phase"]))
    require(traces==[(f"offset-fixture-save-{name}",phase) for name in CASES for phase in ("begin","end")],
            "offset seeds were not saved exactly once each")
    return files


def verified_fixtures(output, head, wheel_sha256, installation):
    def read(name):
        return json.loads((output/name).read_text(encoding="utf-8"))

    report = read("report.json")
    parent, child = read("source-proof-parent.json"), read("source-proof.json")
    require(parent == child and parent["source_commit"] == report["source_commit"] == head
            and parent["wheel_sha256"] == wheel_sha256 and parent["installation"] == installation
            and report["success"] is True and report["owned_cleanup_completed"] is True
            and report["public_acceptance"] is False and not report["cleanup_errors"] and not report["evidence_errors"]
            and report["host"]["revision"] == "33.5.0" and report["host"]["owned"] is True
            and report["host"]["prior_pids"] == [], "offset seeds are not from the completed exact candidate host")
    return dict(files=verify_fixture_artifacts(output,report),
                report_sha256=hashlib.sha256((output/"report.json").read_bytes()).hexdigest(),
                trace_sha256=hashlib.sha256((output/"stderr.log").read_bytes()).hexdigest())

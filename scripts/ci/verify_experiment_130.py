"""Single SDK stage on synthetic parts only. Caller owns the isolated daemon."""
import hashlib
import math
import time
from pathlib import Path

from swcli.sdk import Client


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def verify_activation(result, source, plan):
    evidence = result["activation"]
    mode = evidence["verified_by"]
    if mode in ("already-active", "native-status"):
        expected = mode == "native-status"
        require(evidence == dict(verified_by=mode, attempted=expected, status_returned=expected,
                                 status=0 if expected else None)
                and (not expected or type(evidence["status"]) is int), "invalid native activation receipt")
        return
    require(mode == "hidden-pair-postconditions" and evidence["attempted"] is True
            and evidence["status_returned"] is False and type(evidence["status"]) is int
            and evidence["status"] == -2147483648, "unverified snapshot activation")
    proof = evidence["postconditions"]
    require(proof["revision"] == "33.5.0" and proof["configuration"] == plan["configuration"]
            and proof["source_stamp"] == source["update_stamp"] and type(proof["copy_stamp"]) is int
            and proof["source_modified"] is source["modified"] and proof["copy_modified"] is False
            and all(proof[key] is True for key in (
                "identities_verified", "files_unchanged", "configurations_unchanged", "stamps_unchanged",
                "both_hidden", "both_healthy", "selection_empty", "neither_requires_rebuild", "policy_restored")),
            "incomplete hidden-pair evidence")


def same_measurement(before, after):
    """Compare re-reads in mm, mm² and mm³ with no scale-dependent tolerance."""
    def close(a, b):
        return (type(a) in (int, float) and type(b) in (int, float)
                and math.isfinite(a) and math.isfinite(b) and abs(a - b) <= 1e-6)

    return (before.keys() == after.keys() == {"solid_body_count", "volume_mm3", "surface_area_mm2", "centroid_mm"}
            and type(before["solid_body_count"]) is type(after["solid_body_count"]) is int
            and before["solid_body_count"] == after["solid_body_count"] == 1
            and all(close(before[key], after[key]) for key in ("volume_mm3", "surface_area_mm2"))
            and before["centroid_mm"].keys() == after["centroid_mm"].keys() == {"x", "y", "z"}
            and all(close(before["centroid_mm"][axis], after["centroid_mm"][axis]) for axis in "xyz"))


def digest(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1
            and path.stat().st_size > 0, "unexpected file")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _timeout_readback(client, plan, ctx, lease_id, record):
    """Submit once. All later requests are fresh read-only inventories."""
    short = Client(endpoint=client.endpoint, session_id=client.session_id, timeout_seconds=0.001)
    response = short.document.preview_experiment(**plan, **ctx, lease_id=lease_id)
    record(sdk=response.raw, deadline_ms=1)
    require(not response.replayed and response.raw.get("error", {}).get("code") == "WorkerTimeout"
            and "result" not in response.raw, "expected a single uncertain timeout")
    deadline = time.monotonic() + 90
    blocked = 0
    while time.monotonic() < deadline:
        fresh = client.document.list()
        require(not fresh.replayed, "unexpected cached inventory")
        if fresh.raw.get("error", {}).get("code") == "ExperimentRecoveryRequired":
            blocked += 1
            time.sleep(min(1., .1 * blocked))
            continue
        record(sdk=fresh.raw, deferred_reads=blocked)
        inventory = fresh.require_result()
        require(inventory["session_id"] == client.session_id and inventory["count"] == 1
                and len(inventory["documents"]) == 1, "incomplete recovery inventory")
        source, = inventory["documents"]
        require(source["document_id"] == ctx["document_id"] and source["modified"] is True
                and source["update_stamp"] == ctx["expected_update_stamp"] and source["active"] is True
                and not source["path"], "source missing or changed after timeout")
        return
    raise RuntimeError("no fresh document readback after experiment timeout")


def run(mode, endpoint, base, record):
    length_trial = mode in ("dimension", "dimension-read")
    require(length_trial or mode in ("write", "read", "seed", "multi", "readmulti", "timeout"), "unknown stage")
    reader = mode in ("read", "readmulti", "dimension-read")
    dual = mode in ("multi", "readmulti")
    client = Client(endpoint=endpoint, timeout_seconds=180)
    doc = client.document

    def call(method, **kwargs):
        record(begin=method.__qualname__, sdk_input=kwargs)
        response = method(**kwargs)
        record(sdk=response.raw)
        require(not response.replayed, "unexpected daemon replay")
        result = response.require_result()
        require(result.get("session_id", client.session_id) == client.session_id and result.get("ok", True),
                "wrong session or outcome")
        return result

    runtime = call(client.daemon.runtime_status)
    require(runtime["daemon_sw_owned"] and runtime["other_sw_running"] is False and call(doc.list)["count"] == 0,
            "need a dedicated empty instance")
    output = base / ("seed.SLDPRT" if mode == "seed" else "experiment.SLDPRT")
    if length_trial:
        output = base / "dimension.SLDPRT"
    if not reader:
        for path in (output, output.with_suffix(".sha256")):
            require(not path.exists() and not path.is_symlink(), "output already exists")
    source = None
    if reader or dual:
        source = output if reader else base / "dual.SLDPRT"
        original = digest(source)
        require(source.with_suffix(".sha256").read_text(encoding="ascii").strip() == original, "wrong fixture")
        result = call(doc.open, path=str(source), mode="resolved", read_only=reader)
        flags = result["open_mode"]
        state = result["document"]
        require(flags["actual"] == "resolved" and flags["actual_read_only"] is reader
                and flags["view_only"] is False and flags["matches_request"]
                and result["api_errors"] == result["api_warnings"] == 0
                and source.samefile(state["path"]) and not state["modified"], "wrong open mode")
    else:
        state = call(doc.create, type="part")["document"]
        require(not state["path"], "expected new untitled part")

    require(state["active"] and state["type"] == 1, "not the active part")
    did = state["document_id"]
    lease = call(doc.lease.acquire, document_id=did, ttl_seconds=600)["lease"]
    require(lease["document_id"] == did and lease["session_id"] == client.session_id, "lease mismatch")
    ctx = dict(document_id=did, expected_update_stamp=state["update_stamp"])

    def write(method, **kwargs):
        result = call(method, lease_id=lease["lease_id"], **ctx, **kwargs)
        current = result.get("document_after", result["document"])
        require(current["document_id"] == did and current["active"] and current["type"] == 1,
                "document switched")
        ctx["expected_update_stamp"] = current["update_stamp"]
        return result

    if length_trial:
        _length_stage(client, ctx, call, write, reader)
    elif source is None:
        rect = write(client.sketch.rectangle, plane="front", width_mm=40, height_mm=30)
        write(client.feature.extrude, sketch_id=rect["sketch"]["sketch_id"], depth_mm=10)
        edges = call(client.entity.list, kind="edge", **ctx)["entities"]
        require(len(edges) == 12, "unexpected stock")

        def matches(edge):
            points = edge["parameter_data"]
            a, b = sorted([points["start_point_mm"], points["end_point_mm"]], key=lambda pt:pt[2])
            return math.dist(a, [20,15,0]) < 1e-6 and math.dist(b, [20,15,10]) < 1e-6
        edge, = [e for e in edges if e["curve_kind"] == "line" and matches(e)]
        fillet = write(client.feature.fillet, entity_id=edge["entity_id"], radius_mm=2)
        require(fillet["verification"]["passed"] and fillet["rebuilt"] and not fillet["cleanup_errors"],
                "fillet not verified")

    loss = 40 * (1 - math.pi/4)

    def observe(suppressed):
        inspected = call(doc.inspect, detail="structure", **ctx)
        configs = inspected["structure"]["configurations"]
        require(configs["count"] == (2 if dual else 1) and configs["active"] in configs["names"],
                "wrong configurations")
        frame = call(doc.diagnose, parametric=True, **ctx)
        feature, = [f for f in frame["parametric"]["features"] if f["kind"] == "Fillet"]
        measure = call(doc.measure, **ctx)
        volume = measure["metrics"]["volume_mm3"]
        require(inspected["document"] == measure["document"] == frame["document"]
                and frame["parametric"]["configuration"] == configs["active"]
                and frame["diagnostics"]["healthy"] and not frame["diagnostics"]["truncated"]
                and frame["needs_rebuild"] == 0 and feature["suppressed"] is suppressed
                and abs(volume - (12000 if suppressed else 12000-loss)) < 1e-5,
                "wrong state or volume")
        return configs, feature["name"], inspected["document"], measure["metrics"]

    if not length_trial:
        before = observe(reader)
    if mode in ("write", "multi", "timeout"):
        configs, name, live, _ = before
        require(live["modified"] is (mode != "multi"), "wrong original dirty state")
        plan = dict(configuration=configs["active"], configurations=configs["names"],
                    source_modified=live["modified"], scope="active-configuration",
                    feature=dict(name=name, kind="Fillet", expected_suppressed=False, suppress=True))
        if mode == "timeout":
            _timeout_readback(client, plan, ctx, lease["lease_id"], record)
            again = observe(False)
            current = call(client.daemon.runtime_status)
            require(again[:3] == before[:3] and same_measurement(before[3], again[3])
                    and current["daemon_sw_pid"] == runtime["daemon_sw_pid"] and current["daemon_sw_owned"]
                    and current["other_sw_running"] is False, "in-memory source or host was replaced")
            require(call(doc.close, discard=True, lease_id=lease["lease_id"], **ctx)["closed"]
                    and call(doc.list)["count"] == 0 and not output.exists(), "unexpected save or close failure")
            record(proof=True, mode=mode, pid=current["daemon_sw_pid"], source_unchanged=True)
            return
        preview = write(doc.preview_experiment, prepare_apply=True, **plan)
        verify_activation(preview, live, plan)
        require(preview["document"] == live and preview["source_unchanged"] and preview["discarded"]
                and abs(preview["added_mm3"]-loss) < 1e-5 and preview["removed_mm3"] < 1e-5,
                "preview result failed")
        repeated = observe(False)
        require(repeated[:3] == before[:3] and same_measurement(before[3], repeated[3])
                and (source is None or digest(source) == original),
                "preview or isolation failed")
        applied = write(doc.apply_experiment, preview_id=preview["preview_id"], **plan)
        after = observe(True)
        require(applied["ticket_consumed"] and applied["attempted"] and after[:2] == before[:2]
                and applied["document"] == after[2] and after[2]["path"] == live["path"]
                and after[2]["modified"] and abs(applied["volume_mm3"]-after[3]["volume_mm3"]) < 1e-5
                and (source is None or digest(source) == original), "replay failed")
    if not reader:
        saved = write(doc.save_as, output=str(output))
        require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                and not saved["document"]["modified"] and output.samefile(saved["document"]["path"]),
                "explicit save failed")
    final = digest(output)
    require(call(doc.close, discard=False, lease_id=lease["lease_id"], **ctx)["closed"]
            and call(doc.list)["count"] == 0 and digest(output) == final
            and (source is None or digest(source) == original), "close or file drift")
    if not reader:
        with output.with_suffix(".sha256").open("x", encoding="ascii") as stream:
            stream.write(final)
    record(proof=True, mode=mode, sha256=final, pid=runtime["daemon_sw_pid"])


def _length_stage(client, ctx, call, write, reader):
    """Measure a driven cylinder again through public dimension and solid APIs."""
    doc = client.document
    if reader:
        sketch, = call(client.sketch.list, **ctx)["sketches"]
        require(sketch["absorbed"] and sketch["type"] == "ProfileFeature", "unexpected reopened sketch")
        driver = call(client.dimension.discover_diameter, sketch_id=sketch["sketch_id"], **ctx)["dimension"]
    else:
        sketch = write(client.sketch.circle, plane="front", radius_mm=5, center_x_mm=3, center_y_mm=4)["sketch"]
        driver = write(client.sketch.dimension_diameter, sketch_id=sketch["sketch_id"], diameter_mm=16)["dimension"]
        write(client.feature.extrude, sketch_id=sketch["sketch_id"], depth_mm=10)

    def verify(diameter):
        result = call(client.dimension.inspect, dimension_id=driver["dimension_id"], **ctx)
        facts = result["dimension"]
        center = result["geometry_verification"]["actual_center_mm"]
        require(math.dist([center[a] for a in ("x", "y", "z")], [3, 4, 0]) <= 1e-6
                and facts["kind"] == "diameter" and facts["unit"] == "millimeter"
                and facts["native_name"] == driver["native_name"] and facts["sketch_id"] == sketch["sketch_id"]
                and facts["driven_state"] == 2 and abs(facts["value"] - diameter) <= 1e-6
                and not result["equation_control"]["controlled"] and not result["design_table_controlled"]
                and result["geometry_verification"]["passed"] and not result["editing"]
                and result["document"]["update_stamp"] == ctx["expected_update_stamp"],
                "diameter binding or circle changed")
        measured = call(doc.measure, **ctx)
        r = diameter / 2
        m = measured["metrics"]
        require(result["document"] == measured["document"] and m["solid_body_count"] == 1
                and abs(m["volume_mm3"] - math.pi*r*r*10) <= 1e-5
                and abs(m["surface_area_mm2"] - 2*math.pi*r*(10+r)) <= 1e-5,
                "wrong cylinder geometry")
        return measured["document"], m

    if reader:
        require(not verify(20)[0]["modified"], "reader dirty")
        return
    before, metrics = verify(16)
    require(before["modified"] and not before["path"] and not driver["read_only"], "wrong trial source")
    parameter, owner, *_ = driver["native_name"].split("@")
    require(owner == sketch["name"], "unexpected owner")
    plan = dict(configuration=driver["configuration"], configurations=[driver["configuration"]],
                source_modified=True, scope="active-configuration",
                dimension=dict(name=owner, kind=sketch["type"], parameter=parameter,
                               expected_mm=16, value_mm=20))
    trial = write(doc.preview_experiment, prepare_apply=True, **plan)
    verify_activation(trial, before, plan)
    require(trial["document"] == before and trial["source_unchanged"] and trial["discarded"]
            and abs(trial["added_mm3"] - 360*math.pi) <= 1e-5 and trial["removed_mm3"] <= 1e-6,
            "wrong trial source or material delta")
    repeated, measured = verify(16)
    require(repeated == before and same_measurement(metrics, measured), "original cylinder drifted")
    applied = write(doc.apply_experiment, preview_id=trial["preview_id"], **plan)
    current, final = verify(20)
    require(applied["document"] == current and current["modified"] and not current["path"]
            and applied["before_mm"] == trial["before_mm"] and applied["after_mm"] == trial["after_mm"]
            and applied["trial_difference_mm3"] <= 1e-6
            and abs(applied["volume_mm3"] - final["volume_mm3"]) <= 1e-5, "dimension replay mismatch")

"""Isolated SDK writer and independent read-only verifier. No client-side COM."""
import hashlib
import json
import math
from pathlib import Path
import uuid

from swcli.sdk import Client

INITIAL = ['"rise"*t', '20*t', '0*t']
UPDATED = ['"rise"*sin(t)+t^4', '23*t', '2*cos(t)+0.2*t^12']
GUIDE = ['2.7+0.8*t*(1-t)', '30*t', '0']
BENT = ['2.7+0.8*t*(1-t)+0.1*t*(1-t)*(t-0.5)', '30*t', '0']


def require(value, message):
    if not value:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(frame, dual, xyz, interval, locks):
    guides = [f for f in frame["features"] if f.get("equation_curves")]
    require(len(guides) == (2 if dual else 1) and frame["scope"] == "tree_end", "unexpected fixture tree")
    guide, = [f for f in guides if f["equation_curves"][0]["xyz"] == xyz]
    curve, = guide["equation_curves"]
    require(curve["parameter_range"] == interval and curve["locked"] == locks and not curve["angle_range"]
            and curve["rotation_and_offsets"] == [0, 0, 0], "curve definition differs")
    if dual:
        require(any(f["kind"] == "BlendCut" and not f["suppressed"] for f in frame["features"]),
                "missing guided cut")
    else:
        row, = frame["equations"]
        require(row["global_variable"] and row["expression"].partition("=")[0].strip() == '"rise"'
                and row["value"] == 3, "variable changed")
    ends = curve["endpoints_m"]
    interior = curve["domain_quartiles_m"]
    require(len(ends) == 2 and len(interior) == 3, "incomplete native samples")
    previous = None
    for index, p in enumerate([ends[0], *interior, ends[-1]]):
        scale = 30 if dual else 23 if xyz == UPDATED else 20
        t = p[1] * 1000 / scale
        if index in (0, 4):
            require(abs(t-interval[index//4]) <= 1e-9, "wrong native interval")
        require(previous is None or previous < t, "reversed sampling")
        previous = t
        if dual:
            expected = (2.7+.8*t*(1-t)+(.1*t*(1-t)*(t-.5) if xyz == BENT else 0), 30*t, 0)
        elif xyz == UPDATED:
            expected = (3*math.sin(t)+t**4, 23*t, 2*math.cos(t)+.2*t**12)
        else:
            expected = (3*t, 20*t, 0)
        require(math.dist([1000*v for v in p], expected) <= (1e-6 if index in (0, 4) else .0005),
                "unexpected native curve sample")
    return guide["name"], curve["segment_id"]


def run(mode, endpoint, base, record):
    dual = mode in ("dual-write", "dual-read")
    reading = mode in ("read", "dual-read")
    path, receipt = base/"curve.SLDPRT", base/"curve.json"
    require(mode in ("write", "read", "dual-write", "dual-read") and base.is_absolute()
            and path.is_file() and not path.is_symlink() and receipt.exists() is reading,
            "isolated input required")
    initial_hash = digest(path)
    if reading:
        reference = json.loads(receipt.read_text(encoding="utf-8"))
        require(reference["sha256"] == initial_hash and reference["dual"] is dual, "unexpected saved input")
    client = Client(endpoint=endpoint, session_id="curve-"+uuid.uuid4().hex, timeout_seconds=120)
    doc = client.document
    seen = set()

    def call(operation, **params):
        request_id = uuid.uuid4().hex
        record(method=operation.__name__, request_id=request_id, parameters=params)
        reply = operation(request_id=request_id, **params)
        record(sdk=reply.raw)
        require(not reply.replayed and reply.request_id == request_id and request_id not in seen,
                "mismatched or replayed response")
        seen.add(request_id)
        return reply.require_result()

    require(call(doc.list)["count"] == 0, "exclusive host required")
    opened = call(doc.open, path=str(path), mode="resolved", read_only=reading)
    descriptor, flags = opened["document"], opened["open_mode"]
    require(flags["actual"] == "resolved" and flags["actual_read_only"] is reading and not flags["view_only"]
            and descriptor["active"] and not descriptor["modified"] and Path(descriptor["path"]) == path,
            "unexpected open state")
    ctx = dict(document_id=descriptor["document_id"], expected_update_stamp=descriptor["update_stamp"])
    auth = {}
    source, target = (GUIDE, BENT) if dual else (INITIAL, UPDATED)
    domain = [-.01, 1.]
    free = [False, False]
    locks = free if dual else [True, False]
    result = call(doc.diagnose, parametric=True, **ctx)
    frame = result["parametric"]
    require(result["diagnostics"]["healthy"] and not result["diagnostics"]["truncated"]
            and result["needs_rebuild"] == 0 and frame["update_stamp"] == ctx["expected_update_stamp"],
            "unhealthy input")
    if reading:
        name, ids = check(frame, dual, target, domain, locks)
        require([name, ids, frame["configuration"]] == reference["identity"], "saved binding differs")
    else:
        state = (source, [0., 1.], free)
        name, ids = check(frame, dual, *state)
        lease = call(doc.lease.acquire, document_id=ctx["document_id"], ttl_seconds=240)["lease"]
        require(lease["document_id"] == ctx["document_id"], "foreign lease")
        auth["lease_id"] = lease["lease_id"]
        steps = [(target, [0., 1.], free), (target, domain, free)]
        if not dual:
            steps.append((target, domain, locks))
        for xyz, interval, flags in steps:
            result = call(doc.set_curve, **ctx, **auth, configuration=frame["configuration"], sketch=name,
                          segment_id=ids, expected_xyz=state[0], xyz=xyz, expected_range=state[1],
                          parameter_range=interval, expected_locked=state[2], locked=flags)
            state = (xyz, interval, flags)
            require(check(result["parametric"], dual, *state) == (name, ids), "lost original segment")
            ctx["expected_update_stamp"] = result["parametric"]["update_stamp"]
        require(digest(path) == initial_hash, "unexpected implicit save")
        saved = call(doc.save, **ctx, **auth)
        after = saved["document_after"]
        require(saved["api_saved"] and saved["save_errors"] == saved["save_warnings"] == 0
                and not after["modified"] and after["document_id"] == ctx["document_id"]
                and Path(after["path"]) == path, "explicit save failed")
        ctx["expected_update_stamp"] = after["update_stamp"]
    final = digest(path)
    require(call(doc.close, **ctx, **auth)["closed"] and call(doc.list)["count"] == 0, "close failed")
    require(final == digest(path) and (initial_hash == final) is reading, "unexpected on-disk state")
    if not reading:
        with receipt.open("x", encoding="utf-8") as out:
            json.dump(dict(identity=[name, ids, frame["configuration"]], dual=dual, sha256=final), out)
    record(complete=True, sha256=final)
    return final

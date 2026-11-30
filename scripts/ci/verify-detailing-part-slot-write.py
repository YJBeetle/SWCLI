"""Private owned Windows persistence gate for the part-slot drawing default."""

from contextlib import redirect_stderr
import hashlib
import importlib.util
import json
import os
from pathlib import Path
from shutil import copyfile
from uuid import uuid4

from swcli.daemon.operations import DocumentUpdateConflict
from swcli.hosts.native_trace import native_call, trace_native_request
from swcli.hosts.windows import _com_value, _error
from swcli.hosts.windows_custom_properties import _require_writable
from swcli.hosts.windows_feature_inspection import _same


def load(filename):
    spec = importlib.util.spec_from_file_location(Path(filename).stem, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


readonly = load("verify-detailing-slot-probe.py")
probe, gate, shared = readonly.probe, readonly.gate, readonly.shared
require = gate.require
PROFILE = "drawing-detailing-part-slot-write-v1"
FIELD = probe.PART_SLOTS
BASELINE = {
    field: field in {"auto_center_marks.part_holes", "auto_center_marks.hole_pattern_connection_lines"}
    for field in probe.SNAPSHOT_FIELDS
}
READ = readonly.OBSERVE
SET = "detailing-slot.private-set"
SAVE = "detailing-slot.save"
CLOSE = "detailing-slot.close"
OPEN = "detailing-slot.open"
SAVE_API = "IModelDocExtension.SaveAs3"
OPEN_API = "SldWorks.OpenDoc6"
CLOSE_API = "SldWorks.CloseDoc"
ACTIVATE_API = "SldWorks.ActivateDoc3"
CASES = (
    ("part-slot-enabled.SLDDRW", True, "auto_center_marks.part_holes"),
    ("part-slot-disabled.SLDDRW", False, "auto_center_marks.assembly_slots"),
)


def check_inputs(args):
    require(args.drawing_template.name.casefold() == "gb.drwdot"
            and args.drawing_template_sha256 == readonly.GB_TEMPLATE_SHA256,
            "private write gate requires the retained official GB A4 gb.drwdot")
    return readonly.check_inputs(args)


def validate_edit(field, value, expected_options):
    return probe.expected_slot_snapshot(expected_options, field=field, value=value)


class Backend(shared.NativeBackend):
    """Use the real registry, native lifecycle and SaveAs3 without any public registration."""

    def __init__(self, app, output, template, swconst, report, pid, standards):
        super().__init__(app, output, template, swconst, report)
        self.session = "detailing-part-slot-private"
        self.pid, self.standards = pid, standards
        self.revision = "33.5.0"

    def prepare(self):
        from swcli.hosts.windows_parts import create_part_windows_with_handle

        self.document = readonly.create_drawing(self.app, self.template)
        require(self.document is not None, "NewDocument returned no drawing")
        made, self.foreground = create_part_windows_with_handle(app=self.app)
        self.report["foreground_creation"] = made
        require(made["ok"] and self.foreground is not None, "could not create the foreground part")
        self.front = self.registry.register(self.foreground)
        self.registry.set_current(self.front, session_id=self.session)
        self.register()
        return readonly.fixture_state(self.app, self.document, self.foreground, self.standards)

    def update(self, document_id, field, value, expected_options, expected_update_stamp, lease_id):
        adapter = self.legacy
        result = {"ok": False, "mutation": {"attempted": False, "may_have_changed": False}}
        try:
            desired = validate_edit(field, value, expected_options)
            entry = self.registry.resolve(document_id, session_id=self.session)
            require(entry is self.entry and _same(self.app, entry.document, self.document),
                    "private write targets only the current owned fixture")
            state = self.registry.describe(entry, session_id=self.session)
            if type(expected_update_stamp) is not int or state["update_stamp"] != expected_update_stamp:
                raise DocumentUpdateConflict("the selected drawing no longer matches the expected update stamp")
            require(type(lease_id) is str and lease_id, "an explicit drawing lease is required")
            require(self.registry.require_lease(entry, session_id=self.session, lease_id=lease_id) is not None,
                    "the selected drawing has no active lease")
            document = entry.document
            _require_writable(document)
            snapshot = adapter._snapshot(self.app, document)
            require(snapshot[0][1] == expected_update_stamp, "drawing stamp changed during guard checks")
            current = probe.observe_slots(app=self.app, document=document, owned_pid=self.pid)
            before = result["before"] = current["options"]
            adapter._verify(self.app, document, snapshot)
            if before != expected_options:
                raise ValueError("drawing detailing snapshot no longer matches complete expected_options")
            if before == desired:
                result.update(ok=True, options=before, changed=False)
                return result

            constants = current["official_constants"]
            enum, option = constants[probe.SNAPSHOT_FIELDS[FIELD]], constants["swDetailingNoOptionSpecified"]
            extension = _com_value(document, "Extension")
            result.update(native_inputs=dict(enum=enum, option=option, value=value),
                          mutation={"attempted": True, "may_have_changed": True})
            returned = native_call("document-detailing-part-slot", gate.SETTER,
                                   lambda: extension.SetUserPreferenceToggle(enum, option, value))
            result["native_return"] = returned if type(returned) is bool else None
            result["native_return_type"] = type(returned).__name__
            require(returned is True, "part-slot setter did not return strict True")
            readback = result["after_set"] = probe.observe_slots(
                app=self.app, document=document, owned_pid=self.pid)["options"]
            require(readback == desired, "part-slot setter failed readback or changed a sentinel")
            adapter._verify(self.app, document, snapshot, changed=True)
            final_state = adapter._snapshot(self.app, document)
            final = result["after_dirty"] = probe.observe_slots(
                app=self.app, document=document, owned_pid=self.pid)["options"]
            require(final == desired, "part-slot snapshot changed while marking the drawing dirty")
            adapter._verify(self.app, document, (final_state[0], *snapshot[1:]))
            result.update(ok=True, options=final, changed=True)
        except Exception as exc:
            result["error"] = _error(exc)
        return result

    def rotate_lease(self):
        old_id = self.lease["lease_id"]
        self.registry.release_lease(old_id, session_id=self.session)
        self.lease = self.registry.acquire_lease(self.entry, session_id=self.session, ttl_seconds=1800)
        return {"retired": old_id, "current": self.lease["lease_id"]}

def inspect_trace(envelope, operation, expected):
    rows = envelope["trace"]
    require(rows and "trace_error" not in envelope and all(row.get("event") == "swcli.native-call" for row in rows),
            "native trace is missing or unreadable")
    gate.check_trace(envelope, operation, getters=expected.count(gate.GETTER),
                     setters=expected.count(gate.SETTER), snapshot_width=len(probe.SNAPSHOT_FIELDS))
    calls = [row["call"] for row in rows if row["phase"] == "begin" and row["sequence"] != 0]
    # check_trace enforces the optional dirty flag exactly between the second
    # and third snapshots. The private mode also binds actual file operations.
    observed = [call for call in calls if "Preference" in call
                or call in (SAVE_API, OPEN_API, CLOSE_API, ACTIVATE_API)]
    require(observed == expected, "unexpected native preference, save, close or open call sequence")
    allowed = set(expected)
    if gate.SETTER in expected:
        allowed.add(gate.DIRTY)
    require(not any(call not in allowed and call.rsplit(".", 1)[-1].startswith(
        ("Set", "Save", "Open", "Close", "New", "Activate", "Edit", "ForceRebuild", "Exit")) for call in calls),
        "unexpected native mutation in operation trace")


def capture(output, operation, payload, function):
    request_id = "part-slot-" + uuid4().hex
    path = output / "native-trace.jsonl"
    offset = path.stat().st_size if path.exists() else 0
    with path.open("a", encoding="utf-8", buffering=1) as stream, redirect_stderr(stream):
        with trace_native_request(request_id, operation):
            result = function()
    envelope = dict(request_id=request_id, request=payload, result=result, trace=[])
    try:
        with path.open("rb") as stream:
            stream.seek(offset)
            envelope["trace"] = [json.loads(line) for line in stream.read().splitlines()]
    except (OSError, UnicodeError, ValueError) as exc:
        envelope["trace_error"] = str(exc)
    return envelope


def check_read(envelope, expected):
    inspect_trace(envelope, READ, [gate.GETTER] * 8)
    result = envelope["result"]
    require(probe._checked_snapshot(result["options"]) == expected
            and result["official_constants"] == probe.REFERENCE_CONSTANTS
            and all(type(value) is int for value in result["official_constants"].values()),
            "native read differs from the full expected snapshot or official enum map")


def check_edit(envelope, expected, *, mode, initial):
    result = envelope["result"]
    if mode == "write":
        inspect_trace(envelope, SET, [gate.GETTER] * 8 + [gate.SETTER] + [gate.GETTER] * 16)
        require(result["ok"] is result["changed"] is result["native_return"] is True
                and result["native_return_type"] == "bool"
                and result["mutation"] == dict(attempted=True, may_have_changed=True)
                and result["native_inputs"] == dict(enum=402, option=0, value=expected[FIELD])
                and type(result["native_inputs"]["enum"]) is type(result["native_inputs"]["option"]) is int
                and result["native_inputs"]["value"] is expected[FIELD]
                and probe._checked_snapshot(result["before"]) == initial
                and all(probe._checked_snapshot(result[key]) == expected
                        for key in ("after_set", "after_dirty", "options")),
                "strict True setter/readback evidence is incomplete or a sentinel changed")
    else:
        inspect_trace(envelope, SET, [gate.GETTER] * (8 if mode in {"same", "snapshot"} else 0))
        require(result["mutation"] == dict(attempted=False, may_have_changed=False)
                and "native_return" not in result, "same-value or refused request attempted mutation")
        if mode == "same":
            require(result["ok"] is True and result["changed"] is False
                    and probe._checked_snapshot(result["before"]) == probe._checked_snapshot(result["options"]) == expected,
                    "same-value request did not preserve the eight values")
        else:
            error = result["error"]
            kinds = {"snapshot": "ValueError", "stamp": "DocumentUpdateConflict",
                     "lease": "DocumentLeaseConflict", "readonly": "ValueError"}
            messages = {"snapshot": "complete expected_options", "stamp": "expected update stamp",
                        "lease": "does not own document", "readonly": "not writable"}
            require(result["ok"] is False and error["type"] == kinds[mode] and messages[mode] in error["message"],
                    "guard refused for a different reason: " + str(error))
            if mode == "snapshot":
                require(probe._checked_snapshot(result["before"]) == expected, "snapshot refusal lost live values")
            if mode == "readonly":
                require(any(row["phase"] == "begin" and row["call"] == "IsOpenedReadOnly"
                            for row in envelope["trace"]), "read-only guard lacked an actual native check")


def check_save(envelope, path):
    inspect_trace(envelope, SAVE, [SAVE_API])
    result = envelope["result"]
    require(result["ok"] is result["save_attempted"] is result["api_saved"] is True
            and all(type(result[key]) is int and result[key] == 0 for key in ("save_errors", "save_warnings"))
            and result["document"]["modified"] is False and os.path.samefile(result["document"]["path"], path)
            and os.path.samefile(result["output"], path), "SaveAs3 did not save a clean drawing with exact true/0/0")


def check_open(envelope, state, path, *, readonly_open):
    inspect_trace(envelope, OPEN, [OPEN_API, ACTIVATE_API])
    result = envelope["result"]
    gate.check_background(state, readonly=readonly_open)
    require(result["ok"] is True and result["read_only"] is readonly_open
            and all(type(result[key]) is int and result[key] == 0 for key in ("api_errors", "api_warnings"))
            and state["modified"] is False and os.path.samefile(state["path"], path),
            "OpenDoc6 or the actual native document state does not match the required reopen")


def check_close(envelope, old_id):
    inspect_trace(envelope, CLOSE, [CLOSE_API])
    require(envelope["result"] == dict(retired_id=old_id, native_catalog_count=1, stale_id_refused=True),
            "actual native close or retired registry identity is unproven")


def ensure_same_context(before, after):
    gate.check_background(before, readonly=False)
    gate.check_background(after, readonly=False)
    require(all(before[key] == after[key] for key in ("document_id", "path", "title", "layout", "foreground"))
            and after["modified"] is True, "write did not preserve drawing identity/layout or mark it dirty")


def intent(document, mode, expected, lease, guard_field, expected_stamp=None):
    options = dict(expected)
    value = expected[FIELD]
    if mode in ("snapshot", "stamp", "lease", "readonly"):
        value = not value
    if mode == "snapshot":
        options[guard_field] = not options[guard_field]
    return dict(document_id=document["document_id"], lease_id=lease, field=FIELD, value=value,
                expected_options=options, expected_update_stamp=(
                    document["update_stamp"] if expected_stamp is None else expected_stamp))


def run_case(engine, backend, output, entry, name, value, guard_field, initial):
    after = validate_edit(FIELD, value, initial)
    path = output / name

    def step(key, function):
        return engine.step(key, function, entry, key)

    def observe(name, *, opened_readonly=False):
        state = step(name, backend.observe)
        gate.check_background(state, readonly=opened_readonly)
        return state

    def operation(key, op, request, function, *, should_succeed=True):
        envelope = step(key, lambda: capture(output, op, request, function))
        engine.fresh_request(envelope)
        result = envelope["result"]
        if should_succeed and result.get("ok") is False:
            engine.report.setdefault("first_business_error", dict(stage=key, error=result.get("error")))
            engine.persist()
        return envelope

    def read(key, state, expected):
        envelope = operation(key, READ, dict(document_id=state["document_id"]),
                             lambda: probe.observe_slots(app=backend.app, document=backend.document, owned_pid=backend.pid))
        check_read(envelope, expected)

    def edit(mode, state, snapshot, lease, *, stamp=None):
        request = intent(state, mode, snapshot, lease, guard_field, stamp)
        expected = after if mode == "write" else snapshot
        envelope = operation(mode, SET, request, lambda: backend.update(**request),
                             should_succeed=mode in ("write", "same"))
        check_edit(envelope, expected, mode=mode, initial=snapshot)

    before = observe("state_before")
    require(before["modified"] is False, "the working drawing must begin clean")
    read("initial_read", before, initial)
    require(observe("state_after_initial_read") == before, "initial read changed the drawing")
    entry["write_lease"] = backend.lease["lease_id"]
    request = intent(before, "write", initial, entry["write_lease"], guard_field)
    request["value"] = value
    envelope = operation("write", SET, request, lambda: backend.update(**request))
    check_edit(envelope, after, mode="write", initial=initial)
    written = observe("state_after_write")
    ensure_same_context(before, written)

    leases = step("lease_rotation", backend.rotate_lease)
    for mode, lease, stamp in (
        ("same", leases["current"], None),
        ("snapshot", leases["current"], None),
        ("stamp", leases["current"], written["update_stamp"] + 1),
        ("lease", leases["retired"], None),
    ):
        edit(mode, written, after, lease, stamp=stamp)
        require(observe(mode + "_state") == written, "no-op or refusal changed the drawing")

    require(not path.exists(), "native SaveAs3 destination must be new")
    saved = operation("save", SAVE, dict(path=str(path)), lambda: backend.save(path))
    check_save(saved, path)
    entry["file"] = step("hash_saved_file", lambda: gate.file_proof(path))
    closed = operation("writable_close", CLOSE, dict(document_id=written["document_id"]), backend.close)
    check_close(closed, written["document_id"])
    opened = operation("readonly_open", OPEN, dict(path=str(path), read_only=True), lambda: backend.reopen(path, True))
    reopened = observe("readonly_state", opened_readonly=True)
    check_open(opened, reopened, path, readonly_open=True)
    require(reopened["document_id"] != written["document_id"]
            and reopened["layout"] == written["layout"] and reopened["foreground"] == written["foreground"],
            "read-only reopen reused a retired identity or changed layout/foreground")
    read("reopened_read", reopened, after)
    entry["readonly_lease"] = backend.lease["lease_id"]
    edit("readonly", reopened, after, entry["readonly_lease"])
    require(observe("readonly_after_refusal", opened_readonly=True) == reopened, "read-only refusal changed the drawing")
    read("readonly_final_read", reopened, after)
    require(observe("readonly_after_read", opened_readonly=True) == reopened, "read-only read changed the drawing")
    closed = operation("readonly_close", CLOSE, dict(document_id=reopened["document_id"]), backend.close)
    check_close(closed, reopened["document_id"])
    entry["file_after"] = step("hash_closed_file", lambda: gate.file_proof(path))
    require(entry["file_after"] == entry["file"], "close/reopen/read/refusal changed original drawing bytes")
    entry["success"] = True
    engine.persist()
    return after


def run_write(app, pid, args, output, engine, report, live, standards):
    backend = live["backend"] = Backend(app, output, args.drawing_template, args.swconst, report, pid, standards)
    check_fixture(engine.step("prepare_owned_fixture", backend.prepare, report, "fixture"))
    snapshot = BASELINE
    for index, (name, value, guard) in enumerate(CASES):
        entry = dict(name=name, value=value)
        report["writes"].append(entry)
        if index:
            base = output / CASES[0][0]
            seed_dir = output / "work"
            seed_dir.mkdir()
            seed = seed_dir / "part-slot-enabled-working-copy.SLDDRW"
            def copy_seed():
                require(not seed.exists(), "reverse working path already exists")
                copyfile(base, seed)
                return gate.file_proof(seed)
            proof = engine.step("copy_reverse_seed", copy_seed, entry, "seed")
            require(all(proof[key] == report["writes"][0]["file"][key] for key in ("sha256", "size")),
                    "reverse starting copy differs from the independently accepted forward drawing")
            opened = engine.step("open_reverse_seed", lambda: capture(
                output, OPEN, dict(path=str(seed), read_only=False), lambda: backend.reopen(seed, False)), entry, "seed_open")
            engine.fresh_request(opened)
            if opened["result"].get("ok") is False:
                report.setdefault("first_business_error", dict(stage="open_reverse_seed", error=opened["result"].get("error")))
                engine.persist()
            state = engine.step("observe_reverse_seed", backend.observe, entry, "seed_state")
            check_open(opened, state, seed, readonly_open=False)
        snapshot = run_case(engine, backend, output, entry, name, value, guard, snapshot)
        engine.unchanged_files()
    require(snapshot == BASELINE, "two-edge sequence did not restore the retained initial default in the second artifact")
    report["plan_complete"] = True
    engine.persist()


def verify_case(output, record, expected, name, value, guard, prior, worker_pid):
    require(record["name"] == name and record["value"] is value and record["success"] is True,
            "wrong or incomplete part-slot edge")
    desired = validate_edit(FIELD, value, expected)
    path = output / name
    before, written, reopened = (record[key] for key in ("state_before", "state_after_write", "readonly_state"))
    require(record["state_after_initial_read"] == before, "initial read changed the drawing")
    ensure_same_context(before, written)
    require(before["modified"] is False and reopened["layout"] == written["layout"]
            and reopened["foreground"] == written["foreground"]
            and record["readonly_after_refusal"] == record["readonly_after_read"] == reopened,
            "initial, reopened or final drawing state drift")
    if prior is None:
        require(before["path"] == "", "forward edge did not begin in the unsaved fixture")
    else:
        seed = output / "work/part-slot-enabled-working-copy.SLDDRW"
        require(record["seed"] == gate.file_proof(seed)
                and all(record["seed"][key] == prior["file"][key] for key in ("sha256", "size"))
                and record["seed_state"] == before, "reverse edge is not the preserved independent working copy")
        check_open(record["seed_open"], before, seed, readonly_open=False)
        require(record["seed_open"]["request"] == dict(path=str(seed), read_only=False), "wrong seed open request")

    rotation = record["lease_rotation"]
    require(record["write_lease"] == rotation["retired"] != rotation["current"]
            and record["readonly_lease"] not in (rotation["retired"], rotation["current"]),
            "stale lease control did not reuse a genuinely retired lease")
    for key in ("write_lease", "readonly_lease"):
        require(type(record[key]) is str and record[key].startswith("l-"), "missing real lease identity")
    require(type(rotation["current"]) is str and rotation["current"].startswith("l-"), "missing live lease identity")

    write = intent(before, "write", expected, record["write_lease"], guard)
    write["value"] = value
    requests = [("initial_read", READ, dict(document_id=before["document_id"])), ("write", SET, write)]
    check_read(record["initial_read"], expected)
    check_edit(record["write"], desired, mode="write", initial=expected)
    for mode, lease, stamp in (
        ("same", rotation["current"], None),
        ("snapshot", rotation["current"], None),
        ("stamp", rotation["current"], written["update_stamp"] + 1),
        ("lease", rotation["retired"], None),
    ):
        require(record[mode + "_state"] == written, "no-op or refusal did not preserve the state")
        check_edit(record[mode], desired, mode=mode, initial=desired)
        requests.append((mode, SET, intent(written, mode, desired, lease, guard, stamp)))

    check_save(record["save"], path)
    check_close(record["writable_close"], written["document_id"])
    check_open(record["readonly_open"], reopened, path, readonly_open=True)
    check_read(record["reopened_read"], desired)
    check_edit(record["readonly"], desired, mode="readonly", initial=desired)
    check_read(record["readonly_final_read"], desired)
    check_close(record["readonly_close"], reopened["document_id"])
    require(record["file"] == record["file_after"] == gate.file_proof(path), "retained SLDDRW bytes changed")
    reopened_id = dict(document_id=reopened["document_id"])
    requests.extend((
        ("save", SAVE, dict(path=str(path))),
        ("writable_close", CLOSE, dict(document_id=written["document_id"])),
        ("readonly_open", OPEN, dict(path=str(path), read_only=True)),
        ("reopened_read", READ, reopened_id),
        ("readonly", SET, intent(reopened, "readonly", desired, record["readonly_lease"], guard)),
        ("readonly_final_read", READ, reopened_id),
        ("readonly_close", CLOSE, reopened_id),
    ))
    ordered = []
    if prior is not None:
        ordered.append(record["seed_open"])
    for key, op, payload in requests:
        envelope = record[key]
        request = envelope["request"]
        require(request == payload and all(row["operation"] == op for row in envelope["trace"]),
                "native receipt belongs to a different request: " + key)
        if op == SET:
            validate_edit(request["field"], request["value"], request["expected_options"])
            require(type(request["expected_update_stamp"]) is int, "request has no native update stamp")
        ordered.append(envelope)
    require(all(row["worker_pid"] == worker_pid for envelope in ordered for row in envelope["trace"]),
            "raw call belongs to a different worker")
    return desired, ordered


def check_fixture(fixture):
    readonly.check_sheet(fixture["sheet"])
    require(fixture["drafting_standard"] == 7 and fixture["sheet"]["projection"] == "first-angle"
            and fixture["views"] == [] and fixture["drawing"]["type"] == 3
            and fixture["foreground"]["type"] == 1 and fixture["drawing"]["path"] == fixture["foreground"]["path"] == "",
            "owned fixture is not the retained GB A4 drawing")


def verify_report(output, watchdog, args, *, final=True):
    report_path = output / "report.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    readonly.verify_run(output, watchdog, args, report, profile=PROFILE, mode="private-write", final=final)
    require(report["plan_complete"] is True and "first_business_error" not in report,
            "write plan stopped or recorded a native business error")
    require(check_inputs(args) == report["inputs_before"], "write input profile differs")
    check_fixture(report["fixture"])
    writes = report["writes"]
    require(type(writes) is list and len(writes) == len(CASES), "expected exactly two native SaveAs3 edges")
    ids = [record[key]["document_id"] for record in writes for key in ("state_before", "readonly_state")]
    require(len(set(ids)) == 4 and writes[0]["state_before"]["layout"] == writes[1]["state_before"]["layout"]
            and writes[0]["state_before"]["foreground"] == writes[1]["state_before"]["foreground"],
            "drawing IDs, layouts or retained foreground drifted between cases")
    expected, envelopes, prior = BASELINE, [], None
    for record, (name, value, guard) in zip(writes, CASES):
        expected, ordered = verify_case(output, record, expected, name, value, guard, prior, watchdog["process_id"])
        envelopes.extend(ordered)
        prior = record
    paths = [output / name for name, _, _ in CASES]
    require(not any(path.is_symlink() for path in paths) and not os.path.samefile(*paths)
            and len({record["file"]["sha256"] for record in writes}) == len(CASES), "native output drawings are not distinct")
    raw = [json.loads(line) for line in (output / "native-trace.jsonl").read_text(encoding="utf-8").splitlines()]
    requests = [envelope["request_id"] for envelope in envelopes]
    require(expected == BASELINE and len(set(requests)) == len(requests)
            and raw == [row for envelope in envelopes for row in envelope["trace"]],
            "missing, duplicated or unbound raw native calls")
    watchdog["worker_report_sha256"] = hashlib.sha256(report_path.read_bytes()).hexdigest()
    watchdog["native_trace_sha256"] = hashlib.sha256((output / "native-trace.jsonl").read_bytes()).hexdigest()
    if final:
        watchdog["private_write_accepted"] = True
    return report


def main(argv=None):
    args, output, supervision = shared.supervised_worker(
        __doc__, argv, require_wheel=True, configure_parser=readonly.bound_inputs)
    require(not args.supervision_probe, "this route requires explicit supervised native write mode")
    return readonly.run_owned(args, output, supervision, profile=PROFILE, mode="private-write",
                              work=run_write, verify=verify_report, check=check_inputs)


if __name__ == "__main__":
    raise SystemExit(main())

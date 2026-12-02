"""Private SOLIDWORKS experiment for CreateMate across two assembly configurations."""
import json
import shutil
import stat
from pathlib import Path

from . import assembly_mate_creation_public as creation
from .assembly_mate_creation_public import same_path
from .assembly_target_public_plan import digest, durable, require

CASE = "probe-mate-configurations"
SUPPRESSION_CASE = "probe-mate-peer-suppression"
NAMED_CASE = "probe-mate-named-suppression"
SUPPRESSION_CASES = (SUPPRESSION_CASE, NAMED_CASE)
SAVED_FIXTURE = "configuration-baseline.SLDASM"
SAVED_SHA = "3406d8ce5fe9c447663bbf39a4a0f07104b21eed556900b9ad19a264db4cb4a9"
ORIGINAL = "默认"
MATE_NAME = "平行1"
PHASES = ("write", "public-baseline", "reopen", "reopen-target", "reopen-peer")
PEER = "SWCLI-Isolation-Peer"


def expected_mate(row, suppressed):
    return row["mates"] == [{"name": MATE_NAME, "type": "MateParallel", "suppressed": suppressed}]


def verify_suppression(target_before, peer_before, target_after, peer_after):
    require(expected_mate(target_after, False) and expected_mate(peer_after, True), "unexpected suppression matrix")
    require(target_after["instances"] == target_before["instances"], "default occurrence facts changed")
    require(peer_before["instances"].keys() == peer_after["instances"].keys(), "peer occurrences changed")
    for name, after in peer_after["instances"].items():
        before = peer_before["instances"][name]
        require(after["transform"] == before["transform"] and after["fixed"] is before["fixed"]
                and after["associations"] in ([], before["associations"]),
                "peer pose or mate association changed outside the suppression result")


def suppression_constants(pythoncom, path):
    expected = {"swSuppressFeature": 0, "swSpecifyConfiguration": 3}
    values = {}
    library = pythoncom.LoadTypeLib(str(path))
    for index in range(library.GetTypeInfoCount()):
        info = library.GetTypeInfo(index)
        attributes = info.GetTypeAttr()
        if attributes.typekind != pythoncom.TKIND_ENUM:
            continue
        for offset in range(attributes.cVars):
            descriptor = info.GetVarDesc(offset)
            name = info.GetDocumentation(descriptor[0])[0]
            if name in expected:
                require(name not in values, "ambiguous installed suppression enum")
                values[name] = descriptor.value
    require(values == expected, "installed suppression enums differ")
    return values


def observe_named_suppression(names, state, query, persist):
    """Read by exact singleton name so return ordering cannot identify a configuration."""
    for name, expected in names.items():
        before = state()
        receipt = {"name": name, "before": before}
        try:
            values = query(name)
            receipt["returned"] = values
            receipt["after"] = state()
        except Exception as error:
            receipt["error"] = {"type": type(error).__name__, "message": str(error)}
            raise
        finally:
            persist(name, receipt)
        require(before == receipt["after"], "named suppression read changed assembly state")
        require(type(values) in (tuple, list) and len(values) == 1 and type(values[0]) is bool
                and values[0] is expected, "named suppression read differs from active-configuration observation")


def configuration_ids(active, names, named, read, expected=None):
    """Verify native configuration identity within the exact assembly."""
    def identifier(configuration):
        value = read(configuration, "GetID")
        require(type(value) is int, "configuration ID is unavailable")
        return value

    active_name = read(active, "Name")
    require(active_name in names and len(names) == len(set(names)), "invalid configuration names")
    ids = {}
    for name in names:
        configuration = named(name)
        require(configuration is not None and read(configuration, "Name") == name,
                "named configuration lookup differs")
        ids[name] = identifier(configuration)
    require(identifier(active) == ids[active_name], "active and named configuration IDs differ")
    require(len(set(ids.values())) == len(ids), "configuration IDs collide")
    require(expected is None or ids == expected, "persisted configuration IDs changed")
    return active_name, ids


def select_configuration(name, expected_names, current, show, persist):
    """Record the native return and independently read back configuration identity."""
    before, names = current()
    require(set(names) == expected_names and name in names, "unexpected configuration switch scope")
    receipt = {"before": before, "requested": name, "attempted": before != name, "returned": None}
    try:
        if receipt["attempted"]:
            receipt["returned"] = show(name)
        after, names = current()
        receipt.update(after=after, names_after=list(names))
    except Exception as error:
        receipt["error"] = {"type": type(error).__name__, "message": str(error)}
        raise
    finally:
        persist(receipt)
    require(not receipt["attempted"] or receipt["returned"] is True, "configuration switch failed")
    require(after == name and set(names) == expected_names, "configuration switch readback differs")


def worker(app, output, intent):
    """Execute on the owned daemon's initialized STA."""
    import pythoncom
    import win32com.client
    from swcli.hosts import windows_assembly_mates as native
    from swcli.hosts.windows_assembly_mate_create import _stage
    from swcli.hosts.windows_assembly_target_observation import (
        MAX_FACES, _component_inputs, _geometry, transform,
    )

    phase = intent["phase"]
    suppression = intent.get("suppression", False)
    named_probe = intent.get("named_probe", False)
    path = output / "work" / "mate-result.SLDASM"
    baseline = output / "work" / "baseline.SLDASM"
    source_path = Path(intent["source"])
    require(source_path == output.parent.parent / "fixtures" / creation.SOURCE,
            "unexpected probe source")
    require(native.read(app, "GetProcessID") == intent["pid"], "different owned CAD process")
    before = intent["before"]
    source_digest = intent["source_sha256"]
    original = None
    record = {"before": before, "source": source_digest, "observations": {}}

    def retain(label, value):
        record[label] = value
        durable(output / f"configuration-{label}.json", value)

    def examine(document, expected=None):
        native.require_active_assembly(app, document)
        require(native.read(document, "GetType") == 2 and same_path(native.read(document, "GetPathName"), path),
                "native assembly is outside this ticket")
        manager = native.read(document, "ConfigurationManager")
        active = native.read(manager, "ActiveConfiguration")
        names = native.sequence(native.read(document, "GetConfigurationNames"), "configuration names", 2)
        require(len(names) == native.read(document, "GetConfigurationCount"), "configuration count differs")
        name, ids = configuration_ids(
            active, names, lambda key: native.read(document, "GetConfigurationByName", key), native.read,
        )
        if expected is not None:
            require(name == expected and set(names) == {original, PEER}, "configuration set or active name differs")
        return manager, name, ids

    def observe(document, name, label, read_only):
        _, _, ids = examine(document, name)
        flags = {key: native.read(document, method) for key, method in (
            ("readonly", "IsOpenedReadOnly"), ("view_only", "IsOpenedViewOnly"), ("modified", "GetSaveFlag"),
        )}
        require(flags["readonly"] is read_only and flags["view_only"] is False
                and (not read_only or flags["modified"] is False), "native document flags differ")
        components = sorted(native.read(document, "GetComponents", True), key=lambda c: native.read(c, "Name2"))
        require(len(components) == 2, "fixture requires two resolved instances")
        instances = {}
        for component in components:
            instance = native.read(component, "Name2")
            require(same_path(native.read(component, "GetPathName"), source_path), "unexpected component source")
            require(native.read(component, "ReferencedConfiguration") == intent["source_configuration"],
                    "component source configuration changed")
            mates = native.read(component, "GetMates") or ()
            instances[instance] = {"transform": transform(component), "get_mates_count": len(mates)}
            if suppression:
                source = native._component(component)
                require(same_path(source.facts["state"]["path"], source_path), "resolved read-only source path differs")
                interfaces = native.OfficialInterfaces(app)
                instances[instance]["fixed"] = source.facts["fixed"]
                require(len(mates) <= 1, "unexpected mate associations")
                associations = []
                for raw in mates:
                    mate = native._component_mate(raw, interfaces)
                    require(native.read(mate, "Type") == 3 and native.read(mate, "Alignment") == 0
                            and native.read(mate, "GetMateEntityCount") == 2, "mate association differs")
                    owners = []
                    for index in range(2):
                        entity = interfaces.bind(native.read(mate, "MateEntity", index), "IMateEntity2")
                        owner = native.read(entity, "ReferenceComponent")
                        native_index = native.unique_index(app, owner, components, "mate component association")
                        reference = native.read(entity, "Reference")
                        face = interfaces.bind(reference, "IFace2")
                        face_owner = native.read(interfaces.bind(reference, "IEntity"), "GetComponent")
                        require(native.same(app, owner, face_owner) and _geometry(face)["surface_kind"] == "plane",
                                "mate association lacks exact planar instance owner")
                        owners.append(native.read(components[native_index], "Name2"))
                    require(sorted(owners) == [native.read(c, "Name2") for c in components],
                            "mate association did not join both planned instances")
                    associations.append(sorted(owners))
                instances[instance]["associations"] = associations
        features, _ = native._mate_features(app, document, lambda: examine(document, name))
        rows = []
        for kind, feature in features:
            suppressed = native.sequence(
                native.read(feature, "IsSuppressed2", 1, win32com.client.VARIANT(pythoncom.VT_EMPTY, None)),
                "active suppression", 1,
            )
            require(len(suppressed) == 1 and type(suppressed[0]) is bool, "suppression is unknown")
            rows.append({"name": native.read(feature, "Name"), "type": kind, "suppressed": suppressed[0]})
        result = {"active": name, "configuration_ids": ids, "flags": flags, "mates": rows, "instances": instances}
        record["observations"][label] = result
        durable(output / f"configuration-{label}.json", result)
        return result

    def select(document, name, label):
        def current():
            _, active, ids = examine(document)
            return active, tuple(ids)

        select_configuration(name, {original, PEER}, current,
                             lambda target: native.read(document, "ShowConfiguration2", target),
                             lambda receipt: durable(output / f"configuration-switch-{label}.json", receipt))

    def native_state(document, active):
        _, _, ids = examine(document, active)
        modified = native.read(document, "GetSaveFlag")
        stamp = native.read(document, "GetUpdateStamp")
        require(type(modified) is bool and type(stamp) is int and stamp >= 0,
                "native stamp or dirty state unavailable")
        return {"active": active, "configuration_ids": ids, "update_stamp": stamp, "modified": modified}

    def named_reads(document, feature, active, expected, label):
        options = suppression_constants(pythoncom, Path(intent["swconst"]))
        def query(name):
            encoded = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_BSTR, (name,))
            return native.read(feature, "IsSuppressed2", options["swSpecifyConfiguration"], encoded)

        def persist(name, receipt):
            key = "target" if name == original else "peer"
            record.setdefault("named_reads", {}).setdefault(label, {})[name] = receipt
            durable(output / f"configuration-named-{label}-{key}.json", receipt)

        observe_named_suppression(expected, lambda: native_state(document, active), query, persist)

    def save(document, ids):
        require(digest(path) == digest(baseline) == before and digest(source_path) == source_digest,
                "fixture bytes changed before explicit save")
        errors = win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
        warnings = win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
        retain("save_attempted", True)
        saved = document.Save3(1, errors, warnings)
        retain("save", {"ok": saved, "errors": errors.value, "warnings": warnings.value})
        require(saved is True and errors.value == warnings.value == 0 and native.read(document, "GetSaveFlag") is False,
                "explicit native Save3 did not succeed cleanly")
        final = digest(path)
        require(final != before, "saved assembly bytes did not change")
        retain("after", final)
        _, _, saved_ids = examine(document, original)
        retain("saved_configuration_ids", saved_ids)
        require(saved_ids == ids, "saved configuration IDs changed")

    document = native.read(app, "ActiveDoc")
    if phase == "public-baseline":
        require(intent.get("public_readback") is True and suppression, "unexpected public baseline phase")
        original = ORIGINAL
        observe(document, original, "public_baseline", False)
    elif phase == "write" and suppression:
        from swcli.hosts.windows_feature_depth import _running_command

        original = ORIGINAL
        _, _, ids = examine(document)
        require(ids == {original: 0, PEER: 1}
                and native.read(document, "IsOpenedReadOnly") is False
                and native.read(document, "GetSaveFlag") is False, "saved fixture identity differs")
        retain("original_configuration", original)
        retain("configuration_ids", ids)
        select(document, PEER, "peer-before")
        peer_before = observe(document, PEER, "peer_before", False)
        select(document, original, "target-before")
        target_before = observe(document, original, "target_before", False)
        for row in (target_before, peer_before):
            require(expected_mate(row, False)
                    and all(len(item["associations"]) == 1 for item in row["instances"].values()),
                    "baseline parallel mate is not active and associated in both configurations")
        native._require_idle_edit(app, document)
        features, _ = native._mate_features(app, document, lambda: examine(document, original))
        require(len(features) == 1 and features[0][0] == "MateParallel", "ambiguous parallel feature")
        feature = features[0][1]
        require(native.read(feature, "Name") == MATE_NAME, "native feature name differs")
        require(_running_command(app)["ui_active"] is False, "native modal command is active")
        options = suppression_constants(pythoncom, Path(intent["swconst"]))
        config_names = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_BSTR, (PEER,))
        if named_probe:
            named_reads(document, feature, original, {original: False, PEER: False}, "before")
            retain("before_native_write", native_state(document, original))
        retain("suppression_intent", {"feature": MATE_NAME, "active": original, "target": [PEER], **options})
        returned = native.read(feature, "SetSuppression2", options["swSuppressFeature"],
                               options["swSpecifyConfiguration"], config_names)
        retain("suppression_return", returned)
        if named_probe:
            retain("after_native_write", native_state(document, original))
        require(returned is True, "specified peer suppression did not succeed")
        require(native.read(document, "EditRebuild3") is True, "default rebuild failed")
        if named_probe:
            require(record["after_native_write"]["modified"] is True
                    and record["before_native_write"]["modified"] is False, "expected clean-to-dirty write")
            current, _ = native._mate_features(app, document, lambda: examine(document, original))
            require(len(current) == 1 and native.same(app, current[0][1], feature), "mate identity changed")
            named_reads(document, current[0][1], original, {original: False, PEER: True}, "after")
        target_after = observe(document, original, "target_after", False)
        select(document, PEER, "peer-after")
        peer_after = observe(document, PEER, "peer_after", False)
        verify_suppression(target_before, peer_before, target_after, peer_after)
        select(document, original, "before-save")
        save(document, ids)
    elif phase == "write":
        manager, original, baseline_ids = examine(document)
        require(tuple(baseline_ids) == (original,) and original != PEER
                and native.read(document, "IsOpenedReadOnly") is False
                and native.read(document, "GetSaveFlag") is False, "expected a fresh writable single-config fixture")
        retain("original_configuration", original)
        peer = native.read(manager, "AddConfiguration2", PEER, "", "", 0, "", "", True)
        require(peer is not None and native.read(peer, "Name") == PEER
                and native.read(peer, "GetParent") is None
                and native.read(peer, "SuppressNewFeatures") is False,
                "independent peer creation or its new-feature policy differs")
        _, _, ids = examine(document)
        require(ids.get(original) == baseline_ids[original]
                and ids.get(PEER) == native.read(peer, "GetID"), "added configuration IDs differ")
        retain("configuration_ids", ids)
        select(document, PEER, "peer-before")
        peer_before = observe(document, PEER, "peer_before", False)
        select(document, original, "target-before")
        target_before = observe(document, original, "target_before", False)
        require(not peer_before["mates"] and not target_before["mates"], "expected empty baseline MateGroup")
        components = sorted(native.read(document, "GetComponents", True), key=lambda c: native.read(c, "Name2"))
        inputs = [_component_inputs(app, c, native.read(c, "Name2"), MAX_FACES) for c in components]
        require([entry["fixed"] for entry in inputs] == [True, False], "fixture instance roles differ")
        faces = []
        for entry in inputs:
            def at_origin(face):
                geometry = _geometry(face)
                plane = geometry["surface_geometry"].get("plane")
                return plane and abs(abs(plane["surface_normal"][2]) - 1) < 1e-12 and abs(plane["point_mm"][2]) < 1e-9

            matches = [face for face in entry["source_faces"] if at_origin(face)]
            require(len(matches) == 1, "fixture plane is ambiguous")
            mapped = native.read(entry["native"], "GetCorresponding", matches[0])
            require(mapped is not None and sum(native.same(app, mapped, face) for face in entry["body_faces"]) == 1,
                    "fixture plane is outside the intended assembly component")
            faces.append(mapped)
        draft = _stage(app, document, "parallel", tuple(faces), None, None, None)
        examine(document, original)
        retain("create_attempted", True)
        feature = native.read(document, "CreateMate", draft)
        require(feature is not None and native.read(document, "EditRebuild3") is True, "native mate creation or rebuild failed")
        features, _ = native._mate_features(app, document, lambda: examine(document, original))
        require(len(features) == 1 and native.same(app, feature, features[0][1]),
                "returned mate does not match the native MateGroup")
        target_after = observe(document, original, "target_after", False)
        require(len(target_after["mates"]) == 1 and target_after["mates"][0]["type"] == "MateParallel"
                and target_after["mates"][0]["suppressed"] is False, "target configuration did not activate the parallel mate")
        select(document, PEER, "peer-after")
        peer_after = observe(document, PEER, "peer_after", False)
        retain("peer_changed", {key: peer_before[key] != peer_after[key] for key in ("mates", "instances")})
        select(document, original, "before-save")
        save(document, ids)
    else:
        require(phase in PHASES[1:], "unexpected configuration probe phase")
        if intent.get("public_readback"):
            require(phase in ("reopen-target", "reopen-peer"), "unexpected public readback phase")
            write = {"original_configuration": ORIGINAL, "saved_configuration_ids": {ORIGINAL: 0, PEER: 1}}
        else:
            write = json.loads((output / "configuration-write.json").read_bytes())
        original = write["original_configuration"]
        _, _, reopened_ids = examine(document)
        retain(f"{phase}-configuration_ids", reopened_ids)
        record["reopened_configuration_ids"] = reopened_ids
        require(reopened_ids == write["saved_configuration_ids"], "persisted configuration IDs changed")
        if phase in ("reopen", "reopen-target"):
            if phase == "reopen":
                select(document, original, "target-reopened")
            observe(document, original, "target_reopened", True)
            if named_probe:
                features, _ = native._mate_features(app, document, lambda: examine(document, original))
                require(len(features) == 1 and features[0][0] == "MateParallel"
                        and native.read(features[0][1], "Name") == MATE_NAME, "readonly mate differs")
                named_reads(document, features[0][1], original, {original: False, PEER: True}, "reopened")
        if phase in ("reopen", "reopen-peer"):
            if phase == "reopen":
                select(document, PEER, "peer-reopened")
            observe(document, PEER, "peer_reopened", True)
    durable(output / f"configuration-{phase}.json", record)


def _worker_entry(output, *args, **kwargs):
    """Install the ticket-local trigger in the Windows spawn child."""
    from swcli.daemon import server

    original_worker = server._worker_main
    dispatch = server.execute_operation
    seen = set()

    def execute(app, operation, parameters, **context):
        if (operation == "document.list" and context["session_id"] == "assembly-mate-public"
                and not (output / "configuration-cleanup.json").exists()):
            for phase in PHASES:
                marker = output / f"configuration-{phase}-intent.json"
                if phase in seen or not marker.is_file():
                    continue
                intent = json.loads(marker.read_bytes())
                require(intent["phase"] == phase, "configuration trigger differs")
                require(phase == "write" or "write" in seen or intent.get("public_readback") is True, "configuration write was not attempted")
                seen.add(phase)
                try:
                    worker(app, output, intent)
                except Exception as error:
                    durable(output / f"configuration-{phase}-error.json",
                            dict(type=type(error).__name__, message=str(error)))
                    raise
                break
        return dispatch(app, operation, parameters, **context)

    server.execute_operation = execute
    return original_worker(*args, **kwargs)


def daemon_main(output, argv):
    from functools import partial
    from swcli import cli
    from swcli.daemon import server

    server._worker_main = partial(_worker_entry, output)
    return cli.main(argv)


def run(ticket, fixtures):
    suppression = ticket.args.case in SUPPRESSION_CASES
    named_probe = ticket.args.case == NAMED_CASE
    if suppression:
        source_path = fixtures / creation.SOURCE
        work = ticket.output / "work"
        work.mkdir()
        path, baseline = work / "mate-result.SLDASM", work / "baseline.SLDASM"
        shutil.copyfile(fixtures / SAVED_FIXTURE, baseline)
        shutil.copyfile(baseline, path)
        path.chmod(stat.S_IREAD | stat.S_IWRITE)
        before = digest(baseline)
        require(before == digest(path) == SAVED_SHA, "saved fixture copy differs")
        ticket.catalog("empty-setup-catalog", ())
    else:
        source_path, path, baseline, before = creation.setup(ticket, fixtures, "parallel")
    source_digest = ticket.data["fixtures"][source_path.name]
    source = ticket.open("probe-source", source_path, 1)
    writable = creation._command(
        ticket, "probe-writable", ["document", "open", str(path)], "document.open",
        {"path": str(path), "read_only": False, "configuration": ""},
    )["document"]
    require(writable["modified"] is False and same_path(writable["path"], path), "wrong writable fixture")

    def trigger(phase):
        durable(ticket.output / f"configuration-{phase}-intent.json", dict(
            phase=phase, source=str(source_path), source_configuration=ticket.data["configuration"],
            source_sha256=source_digest, before=before, pid=ticket.report["host"]["pid"],
            suppression=suppression, named_probe=named_probe, swconst=str(Path(ticket.data["host"]["path"]).with_name("swconst.tlb")),
        ))
        ticket.cli(f"probe-{phase}-worker", ["document", "list"], operation="document.list")
        return json.loads((ticket.output / f"configuration-{phase}.json").read_bytes())

    record = trigger("write")
    ticket.close("probe-close-written", writable)
    creation._close_source_after(ticket, "probe-written-remainder", source)
    opened_ids = {writable["document_id"]}
    phases = (("reopen-target", ORIGINAL), ("reopen-peer", PEER)) if suppression else (("reopen", ""),)
    for phase, config in phases:
        source = ticket.open(f"probe-{phase}-source", source_path, 1)
        label = "probe-reopen-readonly" if phase == "reopen" else f"probe-{phase}-readonly"
        if config:
            opened = creation._command(
                ticket, label, ["document", "open", str(path), "--read-only", "--configuration", config],
                "document.open", {"path": str(path), "read_only": True, "configuration": config},
            )
            reopened = opened["document"]
            require(opened["read_only"] is True and opened["api_errors"] == 0
                    and reopened["modified"] is False and same_path(reopened["path"], path),
                    "named readonly open failed")
        else:
            reopened = ticket.open(label, path, 2)
        require(reopened["document_id"] not in opened_ids, "readonly reopen did not create a new document")
        opened_ids.add(reopened["document_id"])
        reopened_result = trigger(phase)
        record["reopened_configuration_ids"] = reopened_result["reopened_configuration_ids"]
        record["observations"].update(reopened_result["observations"])
        if "named_reads" in reopened_result:
            record["named_reads"].update(reopened_result["named_reads"])
        ticket.close(f"probe-close-{phase}", reopened)
        creation._close_source_after(ticket, f"probe-{phase}-remainder", source)
    for config in ("target", "peer"):
        live, persisted = (record["observations"][f"{config}_{phase}"] for phase in ("after", "reopened"))
        require(all(live[key] == persisted[key] for key in ("active", "configuration_ids", "mates", "instances")),
                "configuration mate or occurrence facts changed after reopen")
    require(digest(path) == record["after"] and digest(baseline) == before and digest(source_path) == source_digest,
            "readonly experiment changed persisted bytes")
    record["complete"] = True
    durable(ticket.output / "configuration-probe.json", record)
    return record


def close_ticket_documents(ticket, fixtures):
    """Close only the ticket's pinned source and disposable assembly on failure."""
    durable(ticket.output / "configuration-cleanup.json", {"abort_probe": True})
    source = fixtures / creation.SOURCE
    assembly = ticket.output / "work" / "mate-result.SLDASM"
    listed = ticket.cli("diagnostic-close-catalog", ["document", "list"], operation="document.list")
    docs = listed["documents"]
    require(listed["count"] == len(docs) <= 2
            and all(same_path(row["path"], source) or same_path(row["path"], assembly) for row in docs)
            and len({row["path"].casefold() for row in docs}) == len(docs), "unexpected diagnostic documents")
    for row in sorted(docs, key=lambda item: not same_path(item["path"], assembly)):
        is_assembly = same_path(row["path"], assembly)
        if not is_assembly:
            remaining = ticket.cli("diagnostic-source-catalog", ["document", "list"], operation="document.list")
            if not remaining["documents"]:
                continue
            require(len(remaining["documents"]) == 1
                    and remaining["documents"][0]["document_id"] == row["document_id"]
                    and same_path(remaining["documents"][0]["path"], source), "remaining source identity changed")
            row = remaining["documents"][0]
        require(row["modified"] is False or is_assembly, "refusing to discard fixture source changes")
        argv = ["document", "close", "--document", row["document_id"]]
        if row["modified"]:
            argv.append("--discard")
        closed = ticket.cli("diagnostic-close-assembly" if is_assembly else "diagnostic-close-source",
                            argv, operation="document.close")
        require(closed["closed"] is True, "diagnostic document failed to close")


def audit(parent, report, data, result):
    """Check the diagnostic receipt and the public close/reopen evidence."""
    evidence = json.loads((parent / "configuration-probe.json").read_bytes())
    require(evidence == report["configuration_probe"] and evidence.get("complete") is True,
            "configuration journal differs from the completed parent report")
    require(evidence["save"] == {"ok": True, "errors": 0, "warnings": 0}, "explicit save receipt differs")
    ids = evidence["configuration_ids"]
    require(set(ids) == {evidence["original_configuration"], PEER}
            and len(set(ids.values())) == 2 and all(type(value) is int for value in ids.values())
            and evidence["saved_configuration_ids"] == evidence["reopened_configuration_ids"] == ids
            and all(row["configuration_ids"] == ids for row in evidence["observations"].values()),
            "configuration names or IDs differ across creation, save and reopen")
    work = parent / "work"
    require(digest(work / "baseline.SLDASM") == evidence["before"]
            and digest(work / "mate-result.SLDASM") == evidence["after"] != evidence["before"]
            and evidence["source"] == data["fixtures"][creation.SOURCE], "configuration fixture hashes differ")
    writable = result("probe-writable")["document"]
    opened_ids = {writable["document_id"]}
    suppression = data["case"] in SUPPRESSION_CASES
    phases = ("reopen-target", "reopen-peer") if suppression else ("reopen",)
    result("probe-write-worker")
    for phase in phases:
        result(f"probe-{phase}-worker")
        label = "probe-reopen-readonly" if phase == "reopen" else f"probe-{phase}-readonly"
        reopened = result(label)
        doc_id = reopened["document"]["document_id"]
        require(reopened["read_only"] is True and doc_id not in opened_ids, "reopen transport evidence differs")
        opened_ids.add(doc_id)
    if suppression:
        rows = evidence["observations"]
        require(evidence["before"] == SAVED_SHA and evidence["suppression_return"] is True
                and evidence["suppression_intent"]["target"] == [PEER], "suppression scope evidence differs")
        verify_suppression(rows["target_before"], rows["peer_before"], rows["target_reopened"], rows["peer_reopened"])
    if data["case"] == NAMED_CASE:
        named = evidence["named_reads"]
        require(set(named) == {"before", "after", "reopened"}, "missing named suppression stages")
        for label, rows in named.items():
            require(set(rows) == {ORIGINAL, PEER}, "named suppression matrix is incomplete")
            for name, row in rows.items():
                suffix = "target" if name == ORIGINAL else "peer"
                persisted = json.loads((parent / f"configuration-named-{label}-{suffix}.json").read_bytes())
                state = row["before"]
                require(row == persisted and row["name"] == name and row["after"] == state
                        and state["active"] == ORIGINAL and state["configuration_ids"] == ids
                        and state["modified"] is (label == "after") and type(state["update_stamp"]) is int
                        and row["returned"] == [name == PEER and label != "before"],
                        "named suppression stage or native state differs")
        require(evidence["before_native_write"] == named["before"][ORIGINAL]["after"]
                and evidence["after_native_write"]["modified"] is True, "write boundary state differs")
    return {"configuration_probe": evidence}

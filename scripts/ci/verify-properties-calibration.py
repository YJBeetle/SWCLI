"""Owned native fixture proof for a15 property reads, followed by the existing full gate."""

import argparse
from functools import partial
import hashlib
import importlib.util
import json
from pathlib import Path

from swcli.hosts.windows_configurations import active_configuration_name
from swcli.daemon.documents import DocumentRegistry
from swcli.daemon.operations import execute_operation
from swcli.hosts.windows import _com_value
from swcli.hosts.windows_assemblies import create_assembly_windows_with_handle
from swcli.hosts.windows_documents import open_windows_document_with_handle
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_parts import create_part_windows_with_handle
from swcli.hosts.windows_custom_properties import _read_properties, _state
from swcli.result_schemas import validate_operation_result

spec = importlib.util.spec_from_file_location(
    "_properties_owned_harness", Path(__file__).with_name("verify-through-all-calibration.py")
)
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)
checked = harness.checked

# The existing CI entry runs with -I, so resolve the sibling script explicitly.
evidence_spec = importlib.util.spec_from_file_location(
    "_property_fixture_evidence", Path(__file__).with_name("gate_support") / "property_fixture_evidence.py",
)
evidence = importlib.util.module_from_spec(evidence_spec)
evidence_spec.loader.exec_module(evidence)
FIXTURE = evidence.FIXTURE


def observe_reopened(document):
    return dict(path=_com_value(document, "GetPathName"), type=_com_value(document, "GetType"),
                read_only=_com_value(document, "IsOpenedReadOnly"), modified=_com_value(document, "GetSaveFlag"))


def require_empty(app, name, call, case, field):
    count = case[field] = call(name, lambda: _com_value(app, "GetDocumentCount"))
    checked(type(count) is int and count == 0, "owned document catalog is not empty: " + name)


def calibrate_case(app, output, constants, plane, reverse, call, case, report, live, *, profile_kind,
                   templates=None):
    creator = create_part_windows_with_handle if profile_kind == "part" else create_assembly_windows_with_handle
    template = (templates or {}).get(profile_kind)
    create_args = {"app": app}
    if template is not None:
        template_path, template_sha256 = template
        checked(hashlib.sha256(template_path.read_bytes()).hexdigest() == template_sha256,
                "explicit fixture template changed")
        case["template_input"] = dict(path=str(template_path), sha256=template_sha256)
        create_args["template"] = str(template_path)
    made, document = call("create-properties-fixture", lambda: creator(**create_args))
    live["document"] = document
    case.update(kind=profile_kind, creation=made)
    checked(made["ok"] and document is not None, "fixture creation failed")
    extension = _com_value(document, "Extension")
    manager = call("document-property-manager", lambda: extension.CustomPropertyManager(""))
    baseline = case["template_document_properties"] = call(
        "read-template-document-properties", lambda: _read_properties(manager, None),
    )
    checked(baseline == [], "property fixture requires an empty document-property template")
    configuration = active_configuration_name(document)
    scoped = extension.CustomPropertyManager(configuration)
    baseline = case["template_configuration_properties"] = call(
        "read-template-configuration-properties", lambda: _read_properties(scoped, None),
    )
    checked(baseline == [], "property fixture requires an empty configuration-property template")
    for name, (type_code, value) in FIXTURE.items():
        status = call("seed-document-property-" + name, lambda: manager.Add3(name, type_code, value, 0))
        checked(status == 0 and type(status) is int, "fixture property creation failed")
    checked(call("seed-configuration-shadow", lambda: scoped.Add3("Drawing No", 30, "configuration-only", 0)) == 0,
            "configuration shadow fixture failed")
    foreground = None
    first_error = None
    try:
        foreground_result, foreground = call("create-foreground", lambda: create_part_windows_with_handle(app=app))
        checked(foreground_result["ok"] and foreground is not None, "foreground creation failed")
        registry = DocumentRegistry(app)
        entry = registry.register(document)
        front = registry.register(foreground)
        registry.set_current(front, session_id="properties-reader")
        registry.acquire_lease(entry, session_id="fixture-writer", ttl_seconds=600)

        def read(name=None):
            result = execute_operation(
                app, "document.properties", {} if name is None else {"name": name},
                documents=registry, session_id="properties-reader", document_id=entry.document_id,
                expected_update_stamp=_com_value(document, "GetUpdateStamp"),
            )
            validate_operation_result("document.properties", result)
            checked(result["ok"], "property read failed: " + str(result))
            checked(not result["document"]["active"] and not result["document"]["current"],
                    "background property read changed document selection")
            return result

        before = _state(document)
        case["listing"] = call("list-properties", read)
        rows = {row["name"]: row for row in case["listing"]["properties"]}
        checked(set(rows) == set(FIXTURE), "document listing leaked or lost fixture properties")
        for name, (type_code, value) in FIXTURE.items():
            row = rows[name]
            checked(row["raw_value"] == value and row["type_code"] == type_code,
                    "native property text/type differs from fixture")
            case.setdefault("lookups", {})[name] = call("lookup-" + name, lambda: read(name))
            checked(case["lookups"][name]["properties"] == [row], "lookup/list mismatch")
        checked(rows["Drawing No"]["evaluated_value"] == "", "empty property was lost")
        case["missing"] = call("lookup-missing", lambda: read("Absent property"))
        checked(case["missing"]["properties"] == [], "missing property became present")
        case["state_before"], case["state_after"] = before, _state(document)
        checked(before == case["state_after"], "reads modified fixture state")
        checked(_com_value(app, "GetProcessID") == report["host"]["process_id"], "owned host changed")
    except BaseException as error:
        first_error = error
        raise
    finally:
        if foreground is not None:
            try:
                call("close-foreground", lambda: app.CloseDoc(_com_value(foreground, "GetTitle")))
            except Exception as error:
                if first_error is None:
                    raise
                report["cleanup_errors"].append(dict(stage="close-foreground", error=str(error)))

    path = output / ("properties." + ("SLDPRT" if profile_kind == "part" else "SLDASM"))
    case["save"] = call("save-properties", lambda: save_as_native_windows(str(path), document=document))
    checked(case["save"]["ok"], "native property fixture save failed")
    case["file_sha256"] = digest = hashlib.sha256(path.read_bytes()).hexdigest()
    call("close-properties-fixture", lambda: app.CloseDoc(_com_value(document, "GetTitle")))
    live["document"] = document = None
    require_empty(app, "prove-fixture-closed", call, case, "closed_document_count")
    opened, document = call("reopen-properties-readonly", lambda: open_windows_document_with_handle(str(path), app=app, read_only=True))
    live["document"] = document
    case["reopen"] = opened
    checked(opened["ok"] and opened["api_errors"] == opened["api_warnings"] == 0, "fixture reopen failed")
    native = case["reopened_native_state"] = call("observe-reopened-native-state", lambda: observe_reopened(document))
    checked(native["read_only"] is True and native["modified"] is False,
            "reopened fixture is not actually read-only and clean")
    registry = DocumentRegistry(app)
    entry = registry.register(document)
    reopened = call("read-reopened-properties", lambda: execute_operation(
        app, "document.properties", {}, documents=registry,
        session_id="properties-reader", document_id=entry.document_id,
    ))
    case["reopened_properties"] = reopened
    validate_operation_result("document.properties", reopened)
    checked(reopened["ok"] and reopened["properties"] == case["listing"]["properties"],
            "saved/reopened properties differ")
    checked(_com_value(document, "GetSaveFlag") is False, "readonly property observation modified the fixture")
    call("close-reopened-properties", lambda: app.CloseDoc(_com_value(document, "GetTitle")))
    live["document"] = None
    require_empty(app, "prove-fixture-cleanup", call, case, "final_document_count")
    case["reopened_file_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    checked(case["reopened_file_sha256"] == digest, "readonly reopen/read/close changed saved file bytes")
    if template is not None:
        final_sha256 = case["template_final_sha256"] = hashlib.sha256(template_path.read_bytes()).hexdigest()
        checked(final_sha256 == template_sha256, "explicit fixture template changed during preparation")
    case["success"] = True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--swconst", type=Path, required=True)
    parser.add_argument("--part-template", type=Path, help="explicit empty .prtdot for this fixture")
    parser.add_argument("--assembly-template", type=Path, help="explicit empty .asmdot for this fixture")
    args = parser.parse_args(argv)
    if (args.part_template is None) != (args.assembly_template is None):
        parser.error("supply both explicit fixture templates or neither")
    templates = {}
    if args.part_template is not None:
        for kind, path, extension in (("part", args.part_template, ".prtdot"),
                                      ("assembly", args.assembly_template, ".asmdot")):
            path = path.resolve()
            if not path.is_file() or path.suffix.casefold() != extension:
                parser.error("explicit " + kind + " fixture template must be an existing " + extension)
            templates[kind] = path, hashlib.sha256(path.read_bytes()).hexdigest()
    checked(args.swconst.is_file(), "official swconst type library is required")
    args.output_dir.mkdir()
    output = args.output_dir.resolve()
    status = harness.run(
        output, args.swconst.resolve(), False,
        case_runner=partial(calibrate_case, templates=templates), case_plan=[("part", "front", False), ("assembly", "front", False)],
        diagnostic_case="document-properties-calibration",
    )
    # The harness's native error remains the exit result. A failed capture can
    # still be inspected offline without overwriting either original receipt.
    if status != 0:
        return status
    audit = evidence.audit(output)
    (output / "structure-audit.json").write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    return 0 if audit["structure_complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

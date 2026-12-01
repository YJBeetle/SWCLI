"""Private owned-host validation for one nested assembly reference context."""

import argparse
from copy import deepcopy
from dataclasses import replace
import hashlib
import importlib.util
from itertools import count
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from swcli.assembly_reference_contracts import assembly_path
from swcli.hosts.native_trace import trace_native_request
from swcli.hosts.windows import _dispatch
from swcli.hosts.windows_assembly_references import AssemblyReferenceOwnerMismatch, AssemblyReferenceScopeMismatch
from swcli.hosts.windows_assembly_target_observation import OfficialInterfaces, sequence, value
from swcli.hosts.windows_documents import open_windows_document_with_handle
from swcli.topology_references import document_path

# The isolated Python invocation excludes the script directory from sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_support.nested_assembly_references import (
    NonResolvedOccurrence, SUPPRESSION_STATES, capture_nested, compare_nested,
)

spec = importlib.util.spec_from_file_location("_nested_owned_harness", Path(__file__).with_name("verify-through-all-calibration.py"))
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)
require = harness.checked
GROUP_TIMEOUT = 1800
PROBE_SCOPE = "private-nested-assembly-references"


def read_constants(pythoncom, path):
    library = pythoncom.LoadTypeLib(str(path))
    observed = {}
    for index in range(library.GetTypeInfoCount()):
        info = library.GetTypeInfo(index)
        attributes = info.GetTypeAttr()
        if attributes.typekind != pythoncom.TKIND_ENUM:
            continue
        for offset in range(attributes.cVars):
            item = info.GetVarDesc(offset)
            name = info.GetDocumentation(item[0])[0]
            if name in SUPPRESSION_STATES:
                require(name not in observed and type(item.value) is int, "ambiguous installed suppression enum")
                observed[name] = item.value
    require(observed == SUPPRESSION_STATES, "installed suppression states differ from the bounded gate")
    return observed


def interface_evidence(app):
    interfaces = OfficialInterfaces(app)
    interfaces.check_resolver()
    expected = {
        "IComponent2": {"GetParent": 0, "GetChildren": 0, "GetSuppression2": 0, "GetCorresponding": 1},
        "IEntity": {"GetComponent": 0},
    }
    records = {}
    for type_name, methods in expected.items():
        info = interfaces.info(type_name)
        records[type_name] = observed = {}
        for index in range(info.GetTypeAttr().cFuncs):
            descriptor = info.GetFuncDesc(index)
            name = info.GetDocumentation(descriptor[0])[0]
            if name in methods:
                require(name not in observed and len(descriptor[2] or ()) == methods[name],
                        "unexpected installed signature for " + type_name + "." + name)
                observed[name] = repr(tuple(descriptor))
        require(observed.keys() == methods.keys(), "installed type library lacks " + type_name + " probe methods")
    return records


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def open_document(app, path, document_type, live, receipts, *, suppressed=False):
    result, document = open_windows_document_with_handle(str(path), app=app, read_only=True, mode="resolved")
    receipts.append(result)
    if document is not None:
        live["document"] = document
    # A native assembly containing only a suppressed occurrence can have no
    # resolved members. Its read-only and suppression receipts are still required.
    mode = result.get("open_mode", {})
    require(result["ok"] and document is not None and result["api_errors"] == 0
            and mode.get("actual_read_only") is True and mode.get("view_only") is False
            and "observation_error" not in mode, "could not prove actual native read-only open: " + repr(result))
    require(value(document, "GetType") == document_type and value(document, "GetSaveFlag") is False,
            "unexpected native document type or modified flag")
    canonical = assembly_path if document_type == 2 else document_path
    require(canonical(value(document, "GetPathName")) == canonical(str(path)), "native open resolved a different path")
    require(mode.get("suppressed_count", 0) >= 1 if suppressed else mode.get("actual") == "resolved",
            "native open did not exhibit the planned resolved or suppressed control")
    return document


def close_fixtures(app, paths, live, call):
    planned = {str(path).casefold() for path in paths}
    for path in paths:
        raw = call("read-catalog-before-close", lambda: sequence(value(app, "GetDocuments"), "open documents", 3))
        documents = tuple(_dispatch(document) for document in raw)
        require(all(value(doc, "GetPathName").casefold() in planned for doc in documents),
                "another document entered the owned fixture host")
        matches = [doc for doc in documents if value(doc, "GetPathName").casefold() == str(path).casefold()]
        require(len(matches) <= 1, "document path is ambiguous at fixture close")
        if matches:
            title = value(matches[0], "GetTitle")
            live["document"] = None
            call("close-" + path.name, lambda: app.CloseDoc(title))
    require(value(app, "GetDocumentCount") == 0, "native fixture close did not empty the catalogue")


def refuse(action, error_type, *, verify=None):
    try:
        action()
    except error_type as error:
        if verify is not None:
            verify(error)
        return {"type": type(error).__name__, "message": str(error)}
    raise RuntimeError("negative control did not reject with " + error_type.__name__)


def run_case(app, output, constants, _plane, _reverse, call, case, _report, live, *, profile_kind, paths):
    source, subassembly, root, suppressed_root = paths
    before = {str(path): digest(path) for path in paths}
    case.update(scope=profile_kind, input_sha256=before, opens=[], controls={})
    case["official_interfaces"] = call("installed-nested-interfaces", lambda: interface_evidence(app))

    request_numbers = count(1)

    def observed(label, action):
        def invoke():
            with trace_native_request(f"{next(request_numbers)}:{label}", PROBE_SCOPE):
                return action()
        return call(label, invoke)

    def open_fixture(path, doc_type, *, suppressed=False):
        return observed("open-" + path.name, lambda: open_document(
            app, path, doc_type, live, case["opens"], suppressed=suppressed))

    def positive_root(path):
        open_fixture(source, 1)
        open_fixture(subassembly, 2)
        return open_fixture(path, 2)

    expected = {
        "root_path": assembly_path(str(root)), "subassembly_path": assembly_path(str(subassembly)),
        "source_path": document_path(str(source)),
    }
    document = positive_root(root)
    snapshot = observed("capture-root-context", lambda: capture_nested(app, document, expected))
    case["scope_observed"] = snapshot.scope
    case["capture"] = {
        "parent_reference_sha256": hashlib.sha256(snapshot.parent_reference).hexdigest(),
        "member_counts_by_instance": [[len(row["faces"]), len(row["edges"])] for row in snapshot.instances],
    }
    require(case["capture"]["member_counts_by_instance"] == [[6, 12], [6, 12]],
            "owned fixture must have the six faces and twelve edges of a box in each instance")
    close_fixtures(app, (root, subassembly, source), live, call)

    document = positive_root(root)
    case["reopened_correspondence"] = observed("compare-reopened-root-context",
                                               lambda: compare_nested(app, document, snapshot))
    for kind in ("component", "faces", "edges"):
        first, second = deepcopy(snapshot.instances)
        if kind == "component":
            first[kind], second[kind] = second[kind], first[kind]
        else:
            first[kind][0], second[kind][0] = second[kind][0], first[kind][0]
        swapped = replace(snapshot, instances=(first, second))
        case["controls"]["swap_" + kind] = observed(
            "reject-swap-" + kind, lambda: refuse(lambda: compare_nested(app, document, swapped),
                                                  AssemblyReferenceOwnerMismatch))
    # The saved dependencies are unchanged; a mismatched scope claim must stop
    # before any member resolution, as the portable controls also verify.
    for role in ("subassembly", "source"):
        key = role + "_path"
        stem, extension = snapshot.scope[key].rsplit(".", 1)
        wrong = replace(snapshot, scope={**snapshot.scope, key: stem + "-other." + extension})
        case["controls"]["wrong_" + key] = observed(
            "reject-" + key, lambda: refuse(lambda: compare_nested(app, document, wrong),
                                            AssemblyReferenceScopeMismatch))
    close_fixtures(app, (root, subassembly, source), live, call)

    other = output / "same-bytes-other-root.SLDASM"
    shutil.copyfile(root, other)
    require(digest(other) == before[str(root)], "different-path root control did not retain identical bytes")
    document = positive_root(other)
    case["controls"]["different_root_path"] = observed(
        "reject-different-root-path", lambda: refuse(lambda: compare_nested(app, document, snapshot),
                                                    AssemblyReferenceScopeMismatch))
    close_fixtures(app, (other, subassembly, source), live, call)
    require(digest(other) == before[str(root)], "different-path read-only control changed its file")

    document = open_fixture(suppressed_root, 2, suppressed=True)
    non_resolved = replace(snapshot, scope={**snapshot.scope, "root_path": assembly_path(str(suppressed_root))})

    def exact_suppressed(error):
        require(error.role == "subassembly" and error.status == constants["swComponentSuppressed"],
                "control rejected a different native occurrence or suppression state")
        case["suppression_status"] = error.status

    case["controls"]["non_resolved"] = observed(
        "reject-actual-suppressed-parent", lambda: refuse(lambda: compare_nested(app, document, non_resolved),
                                                        NonResolvedOccurrence, verify=exact_suppressed))
    close_fixtures(app, (suppressed_root, subassembly, source), live, call)
    require({str(path): digest(path) for path in paths} == before, "read-only probe changed a fixture file")
    case["success"] = True


def fixture_paths(args, parser):
    expected = (".sldprt", ".sldasm", ".sldasm", ".sldasm")
    try:
        paths = tuple(path.resolve(strict=True) for path in (args.source, args.subassembly, args.root, args.suppressed_root))
        if len({path.name.casefold() for path in paths}) != 4:
            raise ValueError("fixture filenames must be distinct within the owned host")
        if any(path.suffix.casefold() != suffix or not path.is_file() or not path.stat().st_size
               for path, suffix in zip(paths, expected)):
            raise ValueError("provide nonempty saved SLDPRT and SLDASM fixtures")
        if not args.swconst.is_file():
            raise ValueError("the installed swconst.tlb is required")
        return paths
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "subassembly", "root", "suppressed-root", "output-dir", "swconst"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if sys.platform != "win32":
        parser.error("native proof requires the assigned Windows Console")
    paths = fixture_paths(args, parser)
    output = args.output_dir.resolve()
    if args.worker:
        harness.read_constants = read_constants

        def case(*values, **options):
            return run_case(*values, **options, paths=paths)

        return harness.run(output, args.swconst.resolve(), False, case_runner=case,
                           case_plan=[(PROBE_SCOPE, "front", False)], diagnostic_case=PROBE_SCOPE)

    output.mkdir(parents=True, exist_ok=False)
    command = [sys.executable, "-I", str(Path(__file__).resolve()), "--worker",
               "--source", str(paths[0]), "--subassembly", str(paths[1]), "--root", str(paths[2]),
               "--suppressed-root", str(paths[3]), "--output-dir", str(output), "--swconst", str(args.swconst.resolve())]
    supervision = {"scope": PROBE_SCOPE, "source_commit": os.environ.get("GITHUB_SHA"),
                   "full_acceptance_eligible": False, "group_timeout_seconds": GROUP_TIMEOUT}
    with (output / "worker.stdout.log").open("xb") as out, (output / "worker.stderr.log").open("xb") as err:
        try:
            worker = subprocess.run(command, stdout=out, stderr=err, timeout=GROUP_TIMEOUT,
                                    env={**os.environ, "SWCLI_TRACE_NATIVE_CALLS": "1"})
            supervision["worker_exit"] = worker.returncode
        except subprocess.TimeoutExpired as exc:
            supervision.update(worker_exit=124, cleanup_confirmed=False,
                               supervision_error={"type": type(exc).__name__, "message": str(exc)})
    (output / "supervisor.json").write_text(json.dumps(supervision, indent=2) + "\n", encoding="utf-8")
    return supervision["worker_exit"]


if __name__ == "__main__":
    raise SystemExit(main())

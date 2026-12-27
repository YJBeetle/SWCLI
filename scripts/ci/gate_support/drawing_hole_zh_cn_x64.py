"""Strict Simplified Chinese hole-table acceptance on a preinstalled x64 host."""
import json
import os
from pathlib import Path
import re
import subprocess
import sysconfig
import unicodedata

from gate_support import drawing_hole_x64 as fixture
from swcli.hosts import windows_drawing_hole_tables as product
from swcli.hosts.drawing_geometry import numbers, require
from swcli.hosts.windows import _dispatch
from swcli.hosts.windows_document_unit_profile import _read_snapshot
from swcli.hosts.windows_drawing_bom import _table_dispatch
from swcli.hosts.windows_drawing_details import _close, _same, _target
from swcli.hosts.windows_drawings import _get
from swcli.hosts.windows_native_files import save_as_native_windows
from swcli.hosts.windows_step_export import _read_native_enum_constants


SCOPE = "chinese-simplified-hole-table-x64"
LANGUAGE = "chinese-simplified"
ZH_TEMPLATE_SHA256 = "c94e1c77183df2b25b9f982c96be04fa501dd7ee18d5e4b5d4366f96eac77dbd"
ZH_MSI_SHA256 = "5cec107018e93ed039ead54b71ff805c1d0a237424e636f4b11b278c06ce5dea"
ZH_MSI_SIZE = 11633152
ZH_MSI_THUMBPRINT = "DCBFBB4055B20974CBADAF823B98037E985026FB"
PRODUCT_RELATIVE = Path("src/swcli/hosts/windows_drawing_hole_tables.py")
PRODUCT_SHA256 = "2e8b3922c3d70fdb252b0ff92b8324a7bda259394d3392849fefa5670b9f039c"
ACCEPTANCE_FILES = (
    "scripts/ci/diagnose-drawing-exit-x64.py",
    "scripts/ci/gate_support/drawing_hole_zh_cn_x64.py",
    "scripts/ci/gate_support/drawing_hole_x64.py",
    "scripts/ci/gate_support/drawing_hole_geometry.py",
    "scripts/ci/gate_support/drawing_shutdown.py",
    "scripts/ci/gate_support/unit_owned_native.py",
    PRODUCT_RELATIVE.as_posix(),
)
TABLE_ROWS = [
    ["<FONT size=3.5>标签", "<FONT size=3.5>X 位置", "<FONT size=3.5>Y 位置", "<FONT size=3.5>大小"],
    ["A1", "0.47", "0.47", "<MOD-DIAM>0.16 贯穿"],
    ["B1", "1.18", "0.79", "<MOD-DIAM>0.24 贯穿"],
]


def signature_receipt(file):
    """Read the vendor signature via the Windows trust engine."""
    script = """
$ErrorActionPreference = 'Stop'
$signature = Get-AuthenticodeSignature -LiteralPath $env:SWCLI_HOLE_ZH_SIGNED_FILE
$publisher = if ($signature.SignerCertificate) {
    $signature.SignerCertificate.GetNameInfo('SimpleName', $false)
}
$thumbprint = if ($signature.SignerCertificate) {
    $signature.SignerCertificate.Thumbprint
}
@{ status = $signature.Status.ToString(); publisher = $publisher; thumbprint = $thumbprint } |
    ConvertTo-Json -Compress
"""
    env = {**os.environ, "SWCLI_HOLE_ZH_SIGNED_FILE": str(file)}
    data = subprocess.check_output(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
         "[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding; " + script],
        env=env, timeout=60, encoding="utf-8",
    )
    result = json.loads(data)
    result["sha256"] = fixture.digest(file)
    result["size"] = file.stat().st_size
    return result


def require_publisher(signature):
    publisher = signature.get("publisher")
    require(isinstance(publisher, str), "installed SOLIDWORKS digital signature publisher is missing")
    canonical = "".join(character for character in unicodedata.normalize("NFKD", publisher)
                        if not unicodedata.combining(character)).casefold().rstrip(".")
    require(signature.get("status") == "Valid" and canonical == "dassault systemes solidworks corp"
            and re.fullmatch(r"[0-9A-Fa-f]{40}", signature.get("thumbprint") or "") is not None,
            "expected the vendor-signed installed SOLIDWORKS executable")


def language_package_receipt(package):
    require(package.is_absolute() and package.name.casefold() == "chinese-simplified.msi"
            and package.is_file(), "expected the existing official Simplified Chinese MSI")
    evidence = signature_receipt(package)
    require_publisher(evidence)
    require(evidence["sha256"] == ZH_MSI_SHA256 and evidence["size"] == ZH_MSI_SIZE
            and evidence["thumbprint"] == ZH_MSI_THUMBPRINT, "Simplified Chinese MSI differs from the signed witness")
    return {**evidence, "installed_by_gate": False}


def check_checkout(repo, expected_commit, manifest_sha256=None):
    require(re.fullmatch(r"[0-9a-f]{40}", expected_commit or "") is not None, "exact source commit required")
    if manifest_sha256 is not None:
        manifest_path = repo / "acceptance-source.json"
        require(re.fullmatch(r"[0-9a-f]{64}", manifest_sha256) is not None
                and fixture.digest(manifest_path) == manifest_sha256, "acceptance source-manifest SHA differs")
        manifest = fixture.read_json(manifest_path)
        require(manifest["source_commit"] == expected_commit and set(manifest["files"]) == set(ACCEPTANCE_FILES),
                "acceptance manifest commit or inventory differs")
        for name, expected in manifest["files"].items():
            entry = repo / name
            require(entry.resolve().is_relative_to(repo.resolve()) and not entry.is_symlink()
                    and fixture.digest(entry) == expected, f"acceptance source bytes differ for {name}")
        return {"kind": "source-manifest", "sha256": manifest_sha256}

    head = subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True, timeout=15).strip()
    require(head == expected_commit, "checkout differs from the approved exact commit")
    diff = subprocess.check_output(
        ["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=normal", "--", "scripts/ci", "src/swcli"],
        text=True, timeout=15,
    )
    require(not diff, "acceptance source or test entry has uncommitted changes")
    return {"kind": "git-checkout"}


def check_product_identity(repo):
    checkout_source = (repo / PRODUCT_RELATIVE).resolve()
    installed_source = Path(product.__file__).resolve()
    site_packages = Path(sysconfig.get_path("purelib")).resolve()
    require(installed_source != checkout_source and installed_source.is_relative_to(site_packages),
            "expected the Chinese operation from the installed wheel")
    require(fixture.digest(installed_source) == fixture.digest(checkout_source) == PRODUCT_SHA256,
            "installed Chinese hole-table source differs from the integration candidate")
    return PRODUCT_SHA256


def require_language(app, note):
    language = _get(app, "GetCurrentLanguage")
    note("hole-runtime-language", language=language)
    require(language == LANGUAGE, "the native CAD process did not report chinese-simplified")


def template_identity(image):
    localized = image.resolve().parent / "lang" / LANGUAGE
    template = localized / fixture.HOLE_TEMPLATE
    require(localized.is_dir() and localized.resolve() == localized
            and template.is_file() and not template.is_symlink() and template.resolve() == template
            and template.stat().st_size > 0, "expected the installed Simplified Chinese letters hole template")
    return template, {"name": template.name, "sha256": fixture.digest(template), "size": template.stat().st_size}


def check_runtime(app, image, note):
    require_language(app, note)
    template, identity = template_identity(image)
    note("hole-installed-template", template=identity)
    require(identity["sha256"] == ZH_TEMPLATE_SHA256, "installed Chinese template differs from the native witness")
    tlb = image.resolve().with_name("swconst.tlb")
    enum = _read_native_enum_constants(tlb, {
        "swViewEntityType_e": {"swViewEntityType_Edge", "swViewEntityType_Vertex"},
        "swTableAnnotationType_e": {"swTableAnnotation_HoleChart"},
    })
    note("hole-installed-enums", swconst_sha256=fixture.digest(tlb), enums=enum)
    require(enum == {"swViewEntityType_Edge": 1, "swViewEntityType_Vertex": 2, "swTableAnnotation_HoleChart": 1},
            "native Chinese hole table enumeration differs")
    return template, identity


def read_bound_table(app, drawing, view_name, expected_name):
    features = fixture.member_hole_features(drawing, view_name)
    require(len(features) == 1 and _get(features[0], "Name") == expected_name,
            "the saved view does not contain the same single hole-table feature")
    feature = features[0]
    native = _get(feature, "GetSpecificFeature2")
    require(native is not None and _same(app, _get(native, "GetFeature"), feature),
            "the native hole table did not round-trip to its feature")
    annotations = _get(native, "GetTableAnnotations")
    require(isinstance(annotations, (list, tuple)) and len(annotations) == 1,
            "expected exactly one native hole chart annotation")
    annotation = _dispatch(annotations[0])
    require(_get(_table_dispatch(annotation), "Type") == 1
            and _same(app, _get(_get(annotation, "HoleTable"), "GetFeature"), feature),
            "annotation does not round-trip to the hole-table feature as Type 1")
    table = {"annotation_type": 1}
    product._snapshot(annotation, table)
    return table


def observe_geometry(app, drawing, part, target, note):
    native = {}
    views, front, view = _target(drawing, native, **target)
    require(len(views) == 3 and all(_same(app, _get(candidate, "ReferencedDocument"), part) for candidate in views),
            "the three model views must bind the explicit runner-generated part")
    units = _read_snapshot(drawing, 3)
    note("hole-units", units=units)
    fixture.require_ips(units)
    plan = product._selection_plan(
        app, front, view, fixture.DATUM, (.02, -.015, .008), (-.02, .015, .008), fixture.HOLES)
    marks = [mark for mark, _ in plan]
    require(marks == fixture.MARKS, "native Chinese hole marks differ")
    circles = []
    for _, edge in plan[3:]:
        x, y, z, _, _, _, radius = numbers(_get(_get(edge, "GetCurve"), "CircleParams"), 7, "native circle")
        circles.append((x, y, z, radius))
    require(all(_close(actual, wanted) for actual, wanted in zip(circles, fixture.HOLES)),
            "the native hole circle radius or center differs")
    views = [{key: value for key, value in row.items() if key != "path"} for row in native["views"]]
    note("hole-physical-geometry", marks=marks, circles_m=circles, views=views)
    return {"geometry": views, "units": units, "circles_m": circles}


def verified_table(app, drawing, target, name, state, note):
    table = read_bound_table(app, drawing, target["parent_view"], name)
    note("hole-native-raw-display-and-type", table=table)
    require(table["rows"] == table["raw_rows"] == TABLE_ROWS, "native Simplified Chinese table cells differ")
    table["holes_by_tag"] = product._hole_rows(table, fixture.DATUM, state["circles_m"], state["units"])
    require(_close(table["holes_by_tag"]["A1"], (12, 12, 4))
            and _close(table["holes_by_tag"]["B1"], (30, 20, 6)),
            "numeric Chinese hole callouts differ from the independently observed model")
    return table


def write_table(app, drawing, part, target, template, finish, note):
    import pythoncom
    from win32com.client import VARIANT

    status = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
    active = app.ActivateDoc3(_get(drawing, "GetTitle"), False, 1, status)
    require(active is not None and _same(app, active, drawing), "failed to activate the exact synthetic drawing")
    state = observe_geometry(app, drawing, part, target, note)
    require(not fixture.member_hole_features(drawing, target["parent_view"]), "synthetic drawing already has a hole table")
    note("hole-write-intent", product_sha256=PRODUCT_SHA256, marks=fixture.MARKS)
    result = product.insert_plate_hole_table(app=app, document=drawing, target=target, datum=fixture.DATUM,
        x_endpoint=(.02, -.015, .008), y_endpoint=(-.02, .015, .008), holes=fixture.HOLES,
        template=template, position=(.2, .19))
    note("hole-native-writer-return", result=result)
    require(result["ok"] and result["mutation"]["attempted"] and result["mutation"]["table_returned"]
            and not result["cleanup_errors"] and result["selection_marks"] == fixture.MARKS,
            "installed Chinese product writer failed")
    require(result["drawing_units"] == state["units"] and _get(part, "GetSaveFlag") is False,
            "Chinese writer changed the units or dirtied the part")
    state["table"] = verified_table(app, drawing, target, result["table"]["feature"], state, note)
    require(state["table"]["raw_rows"] == result["table"]["raw_rows"]
            and state["table"]["rows"] == result["table"]["rows"],
            "bound feature data differs from the product writer response")
    saved = save_as_native_windows(str(finish), document=drawing)
    note("hole-native-SaveAs3", result=saved)
    require(saved["ok"] and saved["api_saved"] is True and saved["save_errors"] == saved["save_warnings"] == 0
            and _get(drawing, "GetSaveFlag") is False, "Chinese drawing native SaveAs3 failed")
    return state


def verify_saved(app, drawing, part, target, expected, note):
    before = tuple(_get(document, "GetUpdateStamp") for document in (drawing, part))
    state = observe_geometry(app, drawing, part, target, note)
    state["table"] = verified_table(app, drawing, target, expected["table"]["feature"], state, note)
    require(json.loads(json.dumps(state)) == expected, "persisted Chinese table/geometry/units differ")
    after = tuple(_get(document, "GetUpdateStamp") for document in (drawing, part))
    note("hole-read-only-update-stamps", before=before, after=after)
    require(before == after and _get(part, "GetSaveFlag") is False and _get(drawing, "GetSaveFlag") is False,
            "read-only Chinese hole-table observation changed a native document")


def observe_chinese_case(args, app, note):
    evidence = args.output.parent
    final_contract = evidence / "hole-writer-contract.json"
    template, identity = check_runtime(app, args.expected_image, note)
    destination = args.fixtures / args.case
    if args.case == "hole-writer":
        source = args.fixtures
        names = {fixture.PART, fixture.DRAWING}
        expected = fixture.read_json(evidence / "fixture-sha256.json")
        drawing_name = fixture.DRAWING
    else:
        require(args.case == "hole-reader", "unrecognized Simplified Chinese hole-table phase")
        source = args.fixtures / "hole-writer"
        names = {fixture.PART, fixture.SAVED}
        contract = fixture.read_json(final_contract)
        require(contract["scope"] == SCOPE and contract["template"] == identity
                and contract["product_sha256"] == PRODUCT_SHA256, "Chinese reader handoff provenance differs")
        expected = contract["files"]
        drawing_name = fixture.SAVED

    require(set(expected) == names, "Chinese synthetic phase inventory differs")
    fixture.prepare_copy(source, destination, expected)
    part_path, drawing_path = (destination / fixture.PART).resolve(), (destination / drawing_name).resolve()
    readonly = args.case == "hole-reader"
    part = fixture.open_document(app, part_path, 1, True, note)
    drawing = fixture.open_document(app, drawing_path, 3, readonly, note)
    target = fixture.front_target(evidence, part_path)
    if readonly:
        verify_saved(app, drawing, part, target, contract["state"], note)
    else:
        finish = (destination / fixture.SAVED).resolve()
        state = write_table(app, drawing, part, target, template, finish, note)
        expected[fixture.SAVED] = fixture.digest(finish)
        fixture.write_json(final_contract, {"scope": SCOPE, "template": identity, "state": state,
            "product_sha256": PRODUCT_SHA256, "files": {name: expected[name] for name in (fixture.PART, fixture.SAVED)}})
    require(fixture.input_digests(destination, expected) == expected,
            "Chinese phase changed an uncustodied file")
    require(template_identity(args.expected_image)[1] == identity, "installed Chinese template changed")
    return expected

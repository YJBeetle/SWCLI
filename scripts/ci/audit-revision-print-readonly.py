"""Audit a single independent read-only revision-table virtual-print acceptance."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import unicodedata

from pypdf import PdfReader

GEOMETRY = ("front_view", "top_view", "right_view", "detail_geometry", "detail_label_b",
            "detail_locator_circle", "detail_label_separator")
TABLE = ("revision_headers", "revision_row_a", "revision_date_2026_12_02", "table_grid", "no_table_view_overlap")
FIELDS = GEOMETRY + TABLE
HEADERS = ("区域", "修订", "说明", "日期", "通过")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read_last(folder, prefix):
    path = sorted(folder.glob(prefix + "-[0-9][0-9][0-9].json"))[-1]
    return json.loads(path.read_text(encoding="utf-8"))


def physical_pdf(path):
    reader = PdfReader(path, strict=True)
    if len(reader.pages) != 1:
        raise ValueError("Expected exactly one page of virtual-print PDF")
    page = reader.pages[0]
    boxes = [(float(box.width), float(box.height)) for box in (page.mediabox, page.cropbox)]
    is_a4 = all(abs(width - 841.89) < 2 and abs(height - 595.28) < 2 for width, height in boxes)
    text = unicodedata.normalize("NFKC", page.extract_text())
    compact = "".join(text.split())
    revision_row = any(re.search(r"(?<!\w)A\s+2026/12/2(?!\d)", line) for line in text.splitlines())
    return {"producer": reader.metadata.producer, "boxes": boxes, "text": text, "a4_landscape": is_a4,
            "full_header_fields": [header for header in HEADERS if header in compact],
            "a_and_date_on_one_line": revision_row, "detail_label_scale": "1:1" in compact and text.count("B") >= 2,
            "valid": (reader.metadata.producer == "Microsoft: Print To PDF" and is_a4 and revision_row
                      and all(header in compact for header in HEADERS) and "1:1" in compact and text.count("B") >= 2)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("reader-dir", "output-dir"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--outer-exit-file", type=Path)
    parser.add_argument("--review", type=Path)
    args = parser.parse_args()
    args.output_dir.mkdir()
    gate = args.reader_dir / "gate"
    worker = read_last(gate, "revision")
    supervisor = read_last(args.reader_dir, "supervisor")
    p = worker.get("print", {})
    pfile = gate / "revision-lower-margin.PDF"
    pdf = None
    if pfile.is_file():
        actual = digest(pfile)
        if actual != p.get("artifact", {}).get("sha256"):
            raise ValueError("virtual print output does not match the native receipt")
        target = args.output_dir / "rendered"
        subprocess.check_call(("pdftoppm", "-f", "1", "-singlefile", "-r", "150", "-png", str(pfile), str(target)),
                              timeout=30)
        pdf = {**physical_pdf(pfile), "native_pdf_sha256": actual, "render_sha256": digest(target.with_suffix(".png")),
               "required_visual_fields": FIELDS}
    reviewed = args.review is not None and pdf is not None
    if reviewed:
        review = json.loads(args.review.read_text(encoding="utf-8"))
        if review.get("render_sha256") != pdf["render_sha256"] or any(
            type(review.get(field)) is not bool for field in FIELDS):
            raise ValueError("missing visual fields or render hash mismatch")
        reviewed = all(review[field] for field in FIELDS)
    outer = int(args.outer_exit_file.read_text(encoding="utf-8-sig").strip()) if args.outer_exit_file else None
    report = {
        "pdf_content": pdf,
        "visual_complete": reviewed,
        "queue_gate_passed": (worker.get("printer_before") is not None
                              and worker.get("printer_before") == worker.get("printer_after")
                              and worker.get("print_job_evidence", {}).get("classification")
                              in ("matched_exact_job", "no_job_seen")),
        "source_and_scratch_hashes": worker.get("copy_after_sha256"),
        "architecture": worker.get("cad_architecture"),
        "worker_exit_code": supervisor.get("worker_exit_code"),
        "cad_exit_code": supervisor.get("cad_exit_code"),
        "cad_natural_exit": supervisor.get("cad_signaled_before_cleanup") is True and not supervisor.get("cad_forced"),
        "outer_exit_code": outer,
        "historical_fixture_writer": worker.get("historical_writer"),
    }
    report["reader_acceptance_passed"] = (p.get("returned_without_exception") is True and p.get("stable") is True
                                          and worker.get("ok") is True and supervisor.get("ok") is True
                                          and report["queue_gate_passed"] and pdf is not None and pdf["valid"]
                                          and reviewed and report["cad_natural_exit"]
                                          and report["cad_exit_code"] == report["worker_exit_code"] == outer == 0)
    (args.output_dir / "audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(args.review is not None and not report["reader_acceptance_passed"])


if __name__ == "__main__":
    raise SystemExit(main())

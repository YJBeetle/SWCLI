"""Replay only the two pinned S14 private workstation observations, without COM."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

from gate_support.sweep_cut_engineering import evaluate_sample
from gate_support.sweep_cut_profile import analyze_outlet
from swcli.sweep_cut import AFTER_VOLUME, SweepCutRejected, verify_sources, verify_volumes

PINS = {
    "on": "256059ac8656539fe2670a6f9e3854029d9f19e96e4489da3cb6d0b9762670ad",
    "smooth": "fe467df7d2795e8d2be8c97172dda2ee122a34b9d6c1517e174720c1ac9a8d9e",
}


def replay(folder, mode):
    case = "direct-s14-" + mode
    path = folder / f"v03-{case}-25d9cdd2b69b-01-original.zip"
    with path.open("rb") as source:
        if hashlib.sha256(source.read()).hexdigest() != PINS[mode]:
            raise ValueError("workstation archive checksum differs")
        with ZipFile(source) as archive:
            if archive.testzip() is not None:
                raise ValueError("bad CRC")

            def read(name):
                return json.loads(archive.read(f"receipt/{case}/{name}.json"))

            profile, path_frame = read("frames")
            geometry = verify_sources(profile, path_frame, read("path")["geometry_verification"]["lengths_mm"])
            report, census, rings = read("fixture-report"), read("port-census"), read("section-circles")
            before, after = read("mass-before-2"), read("mass-after-2")
    try:
        verify_volumes(before["volume_mm3"], after["volume_mm3"])
    except SweepCutRejected as exc:
        strict_error = exc.code
    else:
        raise ValueError("expected a strict volume rejection in these pinned observations")
    try:
        assessment = evaluate_sample(census, rings, before, after)
    except ValueError as exc:
        assessment = dict(sample_within_budget=False, reason=str(exc))
    if assessment["sample_within_budget"] != (mode == "smooth"):
        raise ValueError(f"unexpected {mode} assessment: {assessment}")
    return dict(sha256=PINS[mode], geometry=geometry, native_type=report["native_type"],
                original_error=report["first_error"]["error"], original_success=report["success"],
                native_acceptance=False, strict_error=strict_error, engineering=assessment,
                volume_delta_mm3=after["volume_mm3"]-AFTER_VOLUME,
                face_count=len(census["faces"]), analytic_rings=len(rings),
                outlet=analyze_outlet(census["ports"]["exit"]["edges"][0]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    print(json.dumps({k: replay(args.folder, k) for k in PINS}, indent=2, allow_nan=False))

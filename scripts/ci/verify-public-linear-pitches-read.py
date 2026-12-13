"""Reopen the previous host's generated native parts in a new read-only session."""
import argparse
import importlib
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gate_support.assembly_target_public_plan import digest, require
from gate_support.public_linear_pitches import snapshot, trace, writer_manifest


def read_case(folder, item, command):
    case = item["case"]
    part = folder / (case+".SLDPRT")

    def cli(label, *args):
        return command(case+"-"+label, *args)

    require(digest(part) == item["sha256"], "writer artifact changed")
    opened = cli("open", "document", "open", str(part), "--mode", "resolved", "--read-only")
    doc, mode = opened["document"], opened["open_mode"]
    target = ["--document", doc["document_id"]]
    closing = False
    try:
        require(mode["actual_read_only"] is True and mode["view_only"] is False and mode["matches_request"]
                and mode["actual"] == "resolved" and opened["api_errors"] == opened["api_warnings"] == 0
                and not doc["modified"] and doc["type"] == 1 and part.samefile(doc["path"]), "wrong reopen")
        observed = snapshot(cli, "reader", target, doc, item["seed"], item["pattern"], item["pitch_mm"])
        health = cli("model-health", "document", "diagnose", *target)
        require(health["diagnostics"]["healthy"] and not health["diagnostics"]["truncated"]
                and health["needs_rebuild"] == 0 and health["document"] == doc, "dirty or unhealthy reader")
        closing = True
        require(cli("finish", "document", "close", *target)["closed"]
                and cli("empty", "document", "list")["count"] == 0 and digest(part) == item["sha256"],
                "document left open or bytes changed")
        return dict(case=case, sha256=item["sha256"], holes=observed["holes"], metrics=observed["metrics"])
    except Exception:
        if not closing:
            try:
                cli("cleanup", "document", "close", *target)
            except Exception as exc:
                print(f"reader cleanup failed: {exc}", file=sys.stderr)
        raise


def scenario(root, endpoint, session, cli):
    folder = root.parent / "public-linear-pitches"
    cases = writer_manifest(folder, session)
    require(cli("catalog-before", "document", "list")["count"] == 0, "initial documents")
    return dict(cases=[read_case(folder, item, cli) for item in cases], native=trace(root, reader=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    host = importlib.import_module("verify-cli-batch")
    raise SystemExit(host.run_host(parser.parse_args().output, scenario, "public"))

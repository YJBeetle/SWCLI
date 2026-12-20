"""Trace a new synthetic file through preview open modes without starting CAD.

The file is kept. Supply a fresh, absolute destination in an isolated directory.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path

from swcli.hosts.windows_variable_preview_files import _open_for_discard, capture, version


def run(path, record):
    path = Path(path)
    if not path.is_absolute() or not path.parent.is_dir() or path.is_symlink():
        raise ValueError("expected a fresh absolute path")
    payload = b"SWCLI isolated file identity test\n" * 4096

    def observe(stage, state):
        identity = [item.hex() if isinstance(item, bytes) else item for item in state.identity]
        record(stage=stage, identity=identity, changed=state.changed, written=state.written, size=state.size,
               attributes=state.attributes, links=state.links)

    with path.open("x+b") as stream:
        stream.write(payload)
        stream.flush()
        observe("writer-flushed", version(stream))
    baseline = capture(path)
    if baseline.digest != hashlib.sha256(payload).hexdigest():
        raise ValueError("synthetic bytes differ")
    observe("writer-closed", baseline.version)
    with path.open("r+b") as stream:
        observe("writable-open", version(stream))
        observe("parallel-read", capture(path).version)
    observe("writable-closed", capture(path).version)
    if os.name == "nt":
        with _open_for_discard(path) as stream:
            observe("exclusive-open", version(stream))
    final = capture(path)
    observe("final", final.version)
    record(same_bytes=baseline.digest == final.digest, same_version=baseline.version == final.version)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    run(args.path, lambda **event: print(json.dumps(event), flush=True))

"""One SDK stage per isolated host. Transfer the part and JSON to each reader."""
import json
from pathlib import Path

from swcli.sdk import Client

import verify_cut_end_sdk as gate
from verify_hub_sdk import digest, require


def _edit(client, path, receipt):
    # The first writer closed the clean 2 mm offset. Rediscover both short IDs.
    require(digest(path) == receipt["sha256"], "original offset bytes changed")
    context = gate._lease(client, gate._open(client, path, read_only=False))
    ids = gate._target_ids(client, context, path, 2)
    references = receipt["references"]
    edited = client.feature.set_cut_end(**ids, offset_mm=1.25, expected_offset_mm=2,
                                         references=references, **context).require_result()
    require(edited["previous_end_condition"] == edited["end_condition"] == "offset-from-face"
            and edited["native_end_condition"] == 5 and edited["reference_type"] == 3
            and edited["previous_offset_mm"] == 2 and edited["references"] == references,
            "unexpected previous offset or changed reference")
    gate._geometry(dict(offset_mm=2, geometry=edited["before_geometry"]), 2)
    gate._geometry(edited, 1.25)
    gate._advance(context, edited["document"], path=path)
    require(digest(path) == receipt["sha256"], "edit saved implicitly")
    saved = client.document.save(**context).require_result()
    gate._saved(saved)
    after = saved["document_after"]
    require(after["modified"] is False and Path(after["path"]) == path and type(after["update_stamp"]) is int,
            "unexpected state after saving re-edit")
    context["expected_update_stamp"] = after["update_stamp"]
    sha = gate._close(client, context, path)
    require(sha != receipt["sha256"], "saved bytes unchanged")
    return dict(sha256=sha, offset_mm=1.25, references=references, end_condition="offset-from-face")


def run(mode, endpoint, base, record):
    """write/read for offset re-edit. write-face/read-face for direct up-to-face."""
    require(mode in ("write", "read", "write-face", "read-face"), "unknown cut stage")
    face = mode.endswith("-face")
    path = Path(base) / ("face.SLDPRT" if face else "offset.SLDPRT")
    meta = path.with_suffix(".json")
    require(not meta.is_symlink() and not path.is_symlink(), "expected independent files")

    class RecordedClient(Client):
        def _dispatch(self, envelope, *args, **kwargs):
            record(request=envelope)
            response = super()._dispatch(envelope, *args, **kwargs)
            record(response=response.raw)
            return response

    client = RecordedClient(endpoint=endpoint)
    if mode.startswith("write"):
        require(not meta.exists(), "receipt already exists")
        if face:
            receipt = gate.writer(client, path, 0, end_condition="up-to-face")
        else:
            first = gate.writer(client, path, 2)
            record(baseline=first)
            receipt = _edit(client, path, first)
        with meta.open("x", encoding="utf-8") as stream:
            json.dump(receipt, stream)
    else:
        receipt = json.loads(meta.read_text(encoding="utf-8"))
        require((receipt["end_condition"], receipt["offset_mm"]) ==
                (("up-to-face", 0) if face else ("offset-from-face", 1.25)), "wrong reader case")
        require(gate.reader(client, path, receipt) == receipt, "reader differs")
    record(stage=mode, receipt=receipt, receipt_sha256=digest(meta))
    return receipt

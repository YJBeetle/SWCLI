"""Private staging and no-overwrite publication for an opted-in STEP derivative."""

from hashlib import sha256
import json
import os
from uuid import uuid4

from .step_id_normalization import MAX_BYTES, normalize_ids
from .windows_step_export import StepExportError


def evidence_path(output):
    return output.with_name(output.name + ".swcli-step-evidence")


def _write(stream, data):
    stream.write(data)
    stream.flush()
    os.fsync(stream.fileno())


class NormalizationArtifacts:
    def __init__(self, output, result):
        self.output = output
        self.directory = evidence_path(output)
        self.original = self.directory / ("native-" + uuid4().hex + output.suffix)
        self.manifest = self.directory / "edits.json"
        self.pending = self.directory / ".normalized.pending"
        self.result = result
        self.pending_created = False
        try:
            self.directory.mkdir()
        except FileExistsError as exc:
            raise StepExportError("StepEvidenceExists", "STEP evidence directory already exists") from exc
        self.evidence = {"mode": "lossy-default-ids", "evidence_directory": str(self.directory)}

    def prepare(self, protocol, split):
        if self.original.is_symlink():
            raise StepExportError("StepNormalizationRefused", "native STEP is not a regular file")
        self.evidence["original_path"] = str(self.original)
        with self.original.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        try:
            derived, edits = normalize_ids(raw, protocol, split)
        except ValueError as exc:
            raise StepExportError("StepNormalizationRefused", str(exc)) from exc
        self.evidence.update(edits)
        with self.pending.open("xb") as stream:
            self.pending_created = True
            _write(stream, derived)
        payload = dict(self.evidence, manifest_path=str(self.manifest), protocol=protocol, split_periodic_faces=split,
                       output=str(self.output), publication="prepared")
        manifest = (json.dumps(payload, indent=2) + "\n").encode("utf-8")
        with self.manifest.open("xb") as stream:
            _write(stream, manifest)
        self.evidence["manifest_path"] = str(self.manifest)
        self.manifest_sha256 = sha256(manifest).hexdigest()
        return self.pending

    def publish(self):
        for path, expected in (
            (self.original, self.evidence["original_sha256"]),
            (self.pending, self.evidence["normalized_sha256"]),
            (self.manifest, self.manifest_sha256),
        ):
            if not path.is_file() or path.is_symlink():
                raise StepExportError("StepPublicationFailed", "STEP evidence path changed before publication")
            with path.open("rb") as stream:
                actual = sha256(stream.read(MAX_BYTES + 1)).hexdigest()
            if actual != expected:
                raise StepExportError("StepPublicationFailed", "STEP evidence bytes changed before publication")
        try:
            # A single same-volume operation fails if the final name exists.
            # No fallback may overwrite an existing target.
            os.link(self.pending, self.output)
        except FileExistsError as exc:
            raise StepExportError("OutputExists", "output was created during STEP export") from exc
        except OSError as exc:
            raise StepExportError("StepPublicationFailed", str(exc)) from exc

    def finish(self):
        try:
            if self.original.is_file():
                self.evidence["original_path"] = str(self.original)
                self.result["step_normalization"] = self.evidence
                if "original_sha256" not in self.evidence and not self.original.is_symlink():
                    with self.original.open("rb") as stream:
                        raw = stream.read(MAX_BYTES + 1)
                    if len(raw) <= MAX_BYTES:
                        self.evidence["original_sha256"] = sha256(raw).hexdigest()
            if self.pending_created:
                self.pending.unlink(missing_ok=True)
            if "original_path" not in self.evidence:
                # rmdir is intentional. Never recursively remove this directory.
                self.directory.rmdir()
        except OSError as exc:
            self.result.setdefault("warnings", []).append({
                "code": "step-evidence-cleanup-failed", "message": str(exc),
            })

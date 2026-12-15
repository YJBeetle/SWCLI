"""Append-only stderr evidence shared by the document CLI gates."""

import hashlib
import json
import os


class DocumentTrace:
    """Parse the growing log once per gate and seal the observed bytes at snapshot.

    CLI requests normally finish one at a time. Keep byte ranges, not parsed COM
    events, for other IDs already in stderr (including offline replay). Re-read
    those ranges only if subsequently requested, verifying their original hash.
    """

    def __init__(self, path, verified, malformed):
        self.path = path
        self.verified = verified
        self.malformed = malformed
        self._identity = None
        self._offset = 0
        self._prefix = hashlib.sha256()
        self._pending = {}
        self._failed = False

    def _check(self, stream):
        stat = os.fstat(stream.fileno())
        identity = (stat.st_dev, stat.st_ino)
        if self._identity is not None and identity != self._identity:
            raise RuntimeError("native trace file was replaced")
        if stat.st_size < self._offset:
            raise RuntimeError("native trace file was truncated")
        self._identity = identity
        return stat.st_size

    def _parse(self, raw, offset):
        line = raw.decode("utf-8" if offset else "utf-8-sig")
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            if '"swcli.native-call"' in line:
                raise RuntimeError(self.malformed) from None
            return None
        if (type(row) is dict and row.get("event") == "swcli.native-call"
                and isinstance(row.get("request_id"), str)):
            return row
        return None

    def _earlier(self, stream, request):
        records = []
        for start, end, digest in self._pending.pop(request, ()):
            stream.seek(start)
            raw = stream.read(end - start)
            if hashlib.sha256(raw).digest() != digest.digest():
                raise RuntimeError("native trace request prefix changed")
            for line in raw.splitlines(keepends=True):
                records.append(self._parse(line, start))
                start += len(line)
        return records

    def _consume(self, stream, request):
        limit = self._check(stream)
        records = self._earlier(stream, request)
        stream.seek(self._offset)
        while self._offset < limit:
            raw = stream.readline(limit - self._offset)
            if not raw.endswith(b"\n"):
                raise RuntimeError("native trace has an incomplete final line")
            start = self._offset
            self._offset += len(raw)
            self._prefix.update(raw)
            row = self._parse(raw, start)
            if row is None:
                continue
            key = row["request_id"]
            if key in self.verified:
                raise RuntimeError("native trace repeated a verified request ID")
            if key == request:
                records.append(row)
            else:
                spans = self._pending.setdefault(key, [])
                if not spans or spans[-1][1] != start:
                    spans.append([start, start, hashlib.sha256()])
                spans[-1][1] = self._offset
                spans[-1][2].update(raw)
        self._check(stream)
        return records

    def records(self, request):
        if self._failed:
            raise RuntimeError("native trace previously failed integrity checks")
        self._failed = True
        with self.path.open("rb") as stream:
            records = self._consume(stream, request)
        self._failed = False
        return records

    def snapshot(self):
        # Include cleanup calls and reject any late records for verified IDs.
        self.records(None)
        digest = hashlib.sha256()
        with self.path.open("rb") as stream:
            self._check(stream)
            remaining = self._offset
            while remaining:
                chunk = stream.read(min(remaining, 1024 * 1024))
                if not chunk:
                    raise RuntimeError("native trace file was truncated")
                digest.update(chunk)
                remaining -= len(chunk)
        # The path may have been replaced while the old descriptor was open.
        with self.path.open("rb") as current:
            self._check(current)
        if digest.digest() != self._prefix.digest():
            raise RuntimeError("native trace prefix changed before snapshot")
        return {"path": str(self.path), "prefix_size_bytes": self._offset,
                "prefix_sha256": digest.hexdigest(), "verified_request_count": len(self.verified)}

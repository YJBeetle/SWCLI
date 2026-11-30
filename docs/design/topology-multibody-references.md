# Multibody part references

`entity reference-snapshot` captures all solid bodies and their complete face
and edge sets in a saved single-configuration part. `entity reference-compare`
checks that the captured topology has a one-to-one native correspondence with
the current topology at the same canonical Windows path and exact configuration.
The bounded first slice supports two to four solids, no sheet bodies, at most
64 faces and 64 edges in total, and a part outside sketch edit. The native query
includes hidden solid and sheet bodies. Body descriptors contain face and edge
observations in the enumeration order of this result.

```powershell
swcli entity reference-snapshot --document d-xxxxxx --json > snapshot.json
swcli entity reference-compare --document d-yyyyyy --reference-file snapshot.json --json
```

SDK methods are `client.entity.reference_snapshot` and
`client.entity.reference_compare`. MCP exposes the same operations through
`capabilities` and `execute`. Both operations run on the resident worker with
the ordinary document selector and optional update-stamp guard.

Each row of `correspondence` is indexed by the original snapshot's body
position. Its `body` is the position in the returned current body list.
`faces` and `edges` map source member positions to positions within that
current body. Positions can change after rebuild or reopen. SOLIDWORKS must
resolve each body, face and edge reference with status zero and prove exact
identity with `IsSame`. The comparator requires complete coverage and exact
body ownership. Geometry is descriptive evidence. The read checks the document,
configuration, stamp, edit state, foreground and census before publication.
Failed comparisons return the first error and any subsequent state-check
warning. This operation issues no short edit handles. Existing single-solid
operations use the separate `swref1` contract.

The snapshot is caller-held data scoped to a saved path and configuration.
Distinct files at distinct paths are rejected even when copied byte for byte.
The path may be reused by a different file, so it does not identify a file
generation by itself. Split, merge, missing or duplicate resolution, and other
changes that break the bijection fail closed. A successful comparison
describes current native identity and coverage. Assembly instance context,
split/merge candidate reporting, and same-path replacement detection are outside
this slice.

## Windows native gate

Install the candidate package in the Python environment that will own the
disposable SOLIDWORKS instance. From the exact candidate checkout, use a fresh
output directory on that Windows host:

```powershell
$env:GITHUB_SHA = (git rev-parse HEAD)
python scripts/ci/run-topology-targeted.py --multibody --output-dir C:\swcli-proof\multibody-001
```

The launcher starts one owned daemon on loopback and waits for its startup
receipt. The public group has a 600-second request limit and a 1800-second
group limit. The standalone group is `scripts/ci/verify-topology-multibody.py`
and can target an already-owned empty daemon using `--output-dir`,
`--host-output-dir`, `--endpoint` and `--request-timeout 600`.

The gate builds two disjoint rectangular solids using the public modeling
commands and verifies every body, face and edge through CLI, SDK and MCP.
Fixture geometry independently checks the demonstrated mappings. The gate
also uses an intentionally swapped face and edge, a mismatched configuration
in the caller snapshot, and a byte-identical copy at another path. It requires
success through rebuild and a background read-only reopen, and rejection when
the original two-body file acquires a third solid. Native files, their digests,
the original failure event and separate cleanup errors remain in the proof
directory. See `targeted.json`, daemon traces and `public/modeling.json`.

Windows execution is pending. In particular, the earlier single-solid
face/edge proof does not establish that `IBody2` supports the required direct
round-trip across rebuild and save/reopen. The installed native gate must prove
that behavior before accepting the first multibody slice.

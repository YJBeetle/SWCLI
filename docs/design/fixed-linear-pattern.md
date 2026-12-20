# Fixed one-direction linear feature pattern

Creation remains separate from the [A12 pitch edits during creation and after explicit reopen preparation](linear-pattern-edit-a12.md). The edit candidate preserves the original LPattern and is pending native acceptance; this document's creation evidence does not prove editing.

This candidate accepts the calibrated Windows SOLIDWORKS 33.5.0 part only.
Its fixture is a centered 60 × 30 mm front-plane profile extruded from Z=0
to Z=10 mm. The exact seed is the sole native Cut with a blind hole at
X=Y=0, diameter 4 mm and depth 4 mm. The direction is the exact straight
edge at Y=15, Z=0. The operation produces exactly three instances
including the seed along +X. Choose a pitch P of 6, 8, 10 or 12 mm.
The three hole centers are at X=0, P and 2P mm. Other pitches,
counts, directions and skipped instances are rejected.

```text
swcli --session model feature linear-pattern CUT_ID EDGE_ID --pitch-mm 8 --total-instances 3 --document DOC_ID --if-update-stamp STAMP --lease LEASE_ID --json
```

The operation is `feature.linear-pattern` through the schema and MCP
`execute`, and `client.feature.linear_pattern(...)` through the SDK.
For any supported pitch, add `--include-references` (SDK `include_references=True`,
MCP `include_references: true`) to capture the original pattern, seed and
direction edge. In text output, copy the JSON after `References:`. With `--json`, keep the entire `references` object. After explicit save
and read-only reopen, pass its JSON to `feature linear-pattern-verify-axis
--references JSON` with the new document, current stamp and lease. Selection
access can advance the stamp. Refresh handles afterward. Capture failure
after creation retains the mutation report. Inspect the document before
any further write. Only creation at 8 mm can start [a sequence of verified pitch edits](linear-pattern-edit-a12.md#同一会话连续改距) in that session.

Creation verifies the seed, direction persistent reference, exact native
selection at marks 4 and 1, active configuration and update stamp.
The installed SW2025 private probe confirmed
`CreateDefinition(swFmLPattern=6)` and `CreateFeature`. A Cut may report
display type `ICE`; use the native underlying type, and also verify its
blind definition and independent seed geometry.

After one creation call, the receipt requires an `LPattern` feature,
verified seed and direction references, no second direction or skipped
instances, independent three-hole geometry and a healthy rebuild. A
possible mutation retires old topology handles and preserves the first
error and any registered feature. The operation does not save the part.

## Three-client Windows verification

Use the same installed wheel for both phases on a dedicated hosted x64 runner
with SOLIDWORKS 33.5.0 and no open CAD processes. Both directories must be
new siblings under RUNNER_TEMP. The scripts start separate daemon and CAD
processes and require clean exits.

```powershell
python -I scripts/ci/verify-public-linear-pitches.py --output "$env:RUNNER_TEMP\public-linear-pitches"
if ($LASTEXITCODE -ne 0) { throw "Writer failed" }
python -I scripts/ci/verify-public-linear-pitches-read.py --output "$env:RUNNER_TEMP\public-linear-pitches-read"
if ($LASTEXITCODE -ne 0) { throw "Reader failed" }
```

The writer uses CLI, typed SDK and MCP stdio for separate 8 mm patterns and
CLI for a 10 mm control. It checks refusal of invalid pitch, count, stale
stamp, seed and edge before creation. Preserve each phase's report, requests,
replies and native trace along with the four parts. The reader verifies the
writer's hashes, actual resolved read-only opens, feature names, plate bounds,
cylinder axes, blind floors and mass properties. Both pitches have the same
volume and surface area. The X coordinates and centroid distinguish them.
The new 8 mm cases still require native verification.

## Original 10 mm public Windows gate

Install the candidate wheel in a dedicated Windows environment. Start an
empty, owned native host and run from the matching checkout. Use new output
directories and record the shell exit of each invocation.

```powershell
python scripts/ci/verify-linear-pattern.py --phase save --output-dir C:\swcli-evidence\pattern-write-01 --request-timeout 20
# Confirm the writer CAD process and endpoint have exited. Start a new empty daemon and host.
python scripts/ci/verify-linear-pattern.py --phase reopen --writer-directory C:\swcli-evidence\pattern-write-01 --output-dir C:\swcli-evidence\pattern-read-01 --request-timeout 20
```

The gate checks wrong seed, wrong direction, wrong pitch/count, lease
conflicts and a stale update stamp before the positive request. It requires
unchanged stamp across the refusals, and zero mutation flags for both
target refusals. It then verifies the native feature, exact identities,
geometry and stale old edge handle; saves the scratch part; and confirms
an independent reader sees actual resolved read-only mode, the same
feature tree, three holes, a single solid of 18000 − 48π mm³, and matching
file bytes after close. Archive both JSON/JSONL receipts, native part and
process exit evidence.

The private Windows run passed save and independent actual read-only
reopen for this fixture. The initial probe stopped before insertion when
it treated the display type ICE as the seed kind. Its first-failure
journal is separately retained in the candidate evidence alongside the
private native digest manifest. The [public 10 mm run](linear-pattern-windows-evidence.md) also passed.

[Official pattern feature data mapping](https://help.solidworks.com/2025/english/api/sldworksapiprogguide/Overview/Pattern_Features_and_their_Feature_Data_Objects.htm?id=2addcab287b54c25b9172129bc9aa23d)

## References on creation

Windows host validation used two generated plates and the operation dispatcher.
The writer created each pattern with references enabled, saved and closed it
without editing the pitch. A separate SOLIDWORKS process opened byte-identical
copies resolved and read-only. Both sets of pattern, seed and direction
references matched in both directions. Hole centers along X were 0/8/16 and
0/10/20 mm. Selection access was released, the update stamp advanced by two,
and both files stayed clean with unchanged SHA-256. Both processes and tasks
exited with code zero. CLI, SDK and MCP request routing was tested separately
in portable tests.

Private evidence SHA-256
- Writer `8d3bbdfcb5eaee5fc7e346750b1d7c76fe7e6c537c10fbc9ff7eaffac43035b7`
- Reader `a091c6b575932f0effa47663047a1f5c604f495b1b6a80fcb47783cfddea6e6c`

The same host procedure covered direct creation at 6 and 12 mm in a separate
run. The new reader verified all three original references in both directions,
floor centers at X=0/6/12 and 0/12/24 mm respectively, Y=0 and Z=4 mm, and
unchanged source and copy hashes. Both CAD processes and scheduled tasks
exited with code zero. These cases do not enable editing from 6 or 12 mm.

- Writer `71f1e4af5801fb162214fe50d9a195db5df0d78b6c8cb840ae4da7edc3cc9314`
- Reader `0aafc52cf3622f40d610144477ae4334bccc2638601369fa0a9460a0b4d6c931`

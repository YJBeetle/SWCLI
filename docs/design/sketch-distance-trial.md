# Private driving length trial for two independent lines

Windows validation is pending. The [earlier line trial](../verification/line-constraints-fd472ec9.md)
established only the direction constraints. This experiment adds no public
operation. It accepts neither an existing file nor an identifier.

Use an exclusive idle Windows installation with SOLIDWORKS 2025 SP5 and an
installed wheel matching this checkout. The existing line trial's retained
handle checks apply. The dedicated installation must already have the
dimension input prompt (`swInputDimValOnCreate`) disabled. The script only
reads that setting. An enabled prompt or an unreadable value stops the trial
before creating the part. Use a fresh output directory under an existing parent.

```powershell
python -I scripts/ci/verify-sketch-distance.py --write-generated-part --output-dir C:\Workspace\SWCLI-native-acceptance\sketch-distance-01
```

1. Generate a new empty part and the [two front lines](line-constraints.md).
   Check both direction relations, their actual and definition entities, four
   distinct endpoints and the original solved coordinates.
2. Re-enter the same profile and select just the horizontal segment. Check
   its sketch-local identity again via the selection manager. Call
   `AddHorizontalDimension2` once. The expected initial length is √101 mm.
   Require a single horizontal driving parameter on this sketch and exclude
   equation and design table control.
3. Leave edit mode and verify the generated parameter by live COM identity.
   Set it to 11 mm once in the current configuration via `SetSystemValue3`.
   Require integer status 0, a successful rebuild, unchanged configuration,
   healthy features and no pending rebuild. Measure the result from both
   endpoints independently of the configured dimension value.
4. Save only `SketchDistance.SLDPRT`, close, reopen read-only in the same
   CAD process, then rediscover the feature, relations, lines and parameter
   without using IDs from the writer. Require a clean, non-view-only part,
   stable update stamp during observation and matching file hashes after
   both closes.

All distances use a tolerance of 0.000001 mm. The horizontal line stays at
y = 3 mm. Either or both free ends may move outward to account for the
length increment. The vertical line must retain both original solved
endpoints. Both lines must match their post-rebuild positions on reopen.
The trial expects exactly two direction relations in the relation manager,
a separate display dimension and an underconstrained sketch. A different
native census or unreadable display chain fails the trial and needs review.

Retain `identity.json`, `admission.json`, `report.json`, `trace.jsonl`,
`native-call.jsonl`, `exit.json`, the generated file and the outer process
receipts. Check for one add, one setter, one save and one read-only reopen
in order. Require zero native save/open errors and warnings, no cleanup
errors, and numeric exit 0 separately for the retained CAD process,
harness, worker and launcher. Preserve first failures and any partial
artifacts. There is no automatic retry.

Run the portable controls from the repository root with dependencies installed.

```sh
PYTHONPATH=src:tests python -m unittest test_sketch_distance_trial
```

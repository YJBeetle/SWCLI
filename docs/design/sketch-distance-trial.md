# Private driving length trial for two independent lines

[Hosted Windows x64 trial](https://github.com/YJBeetle/SWCLI/actions/runs/49087913418)
at `dc6993bb422a974abeb042f7884d3ccb6087b918` passed on the generated part.
The initial horizontal length was √101 mm. A single edit changed it to
11 mm, retained after rebuild, save and read-only reopen. The three relations
were horizontal, vertical and distance. The distance referenced the two
horizontal endpoints and the display dimension matched the driving parameter.
The input prompt was restored before editing. CAD and the harness exited 0.
The trial ZIP SHA-256 was
`167d3e6bf889c576e8ce191cc3ad94e106db419f7c79c49bcdb71e550f81337c`.

[The previous run](https://github.com/YJBeetle/SWCLI/actions/runs/49078652527)
restored the prompt but stopped before editing because the direction-only
check expected two relations. That run recorded a count of three without
identifying the third relation. The extra relation is checked only in this
private trial.

The [earlier line trial](../verification/line-constraints-fd472ec9.md)
established only the direction constraints. This experiment adds no public
operation. It accepts neither an existing file nor an identifier.

Use an exclusive idle Windows installation with SOLIDWORKS 2025 SP5 and an
installed wheel matching this checkout. The existing line trial's retained
handle checks apply. The default entry requires the
dimension input prompt (`swInputDimValOnCreate`) disabled. This entry only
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
Before dimension creation, require the original two direction relations.
After creation, after the length edit and on read-only reopen, require one
horizontal (4), one vertical (5) and one distance (1) relation in any order.
The sketch must remain underconstrained. The distance relation must be
unsuppressed and its `GetDisplayDimension` parameter must match the single
horizontal driving parameter by live native identity. Both the actual and
definition entities must identify the horizontal line or its two distinct
endpoints in this sketch. Any missing or ambiguous binding fails the trial.
The public two-line observer still rejects additional relations.

Hosted run 49078652527 created a horizontal parameter of √101 mm and
restored the original prompt. The next census was three, with zero external,
dangling or overdefining relations. The old guard stopped there before
checking their types, editing the length or saving. The third relation's
identity remains unverified in that run.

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

## Disposable hosted prompt control

Run 49018559827 stopped at `input_on_create.preflight=true` before creating a
part. The retained CAD exit was 0 and the harness exit was 1. That result
leaves the dimension operation untested.

Only the following explicit mode can temporarily suppress the prompt. Use
the first manual `full` dispatch of `YJBeetle/SWCLI/.github/workflows/ci.yml`
on `refs/heads/codex/v03-dim-x64-1213` in the `solidworks-e2e` job. Require
an isolated Windows x64 interpreter on a GitHub-hosted runner. The command
below assumes a fresh directory under `RUNNER_TEMP`.

```powershell
python -I -B scripts/ci/verify-sketch-distance.py --write-generated-part --hosted-temporary-prompt-head $env:GITHUB_SHA --output-dir "$env:RUNNER_TEMP\sketch-distance"
```

The entry checks the GitHub Actions environment, workspace, run ID,
attempt, workflow ref, `SWCLI_NATIVE_PROFILE=full`, and a clean source
checkout. The requested full SHA, Git HEAD, `GITHUB_SHA` and
`GITHUB_WORKFLOW_SHA` must agree. The usual owned CAD admission still
applies. No preference change is authorized on a workstation or VM.

If the original value is false the trial performs zero preference writes.
Otherwise it checks the route, PID and original value again immediately
before suppression. It requires a false readback before the single
`AddHorizontalDimension2` call and restores the original setting in
`finally`, even if the disable call raises. The case records all reads in
`input_on_create` and restoration outcomes in `prompt_change`. Any restore
exception, unconfirmed readback or mismatch fails the run before the length
setter. A simultaneous add failure remains the primary error. Check the
original value again before setting the length, before saving and after
the final close. A hard kill can interrupt cleanup, so the temporary mode
is confined to the disposable job.

# Depth editing for one front-plane capsule

The [Windows creation run](../verification/next-native-2026-12-12.md)
already covers a 10 mm blind extrusion and its same-process read-only reopen.
The [creation suite](mixed-contour-sketch.md) also has separate cases for a
translated profile and a cut. This experiment isolates one depth change.
The public candidate extends the existing `feature.set-depth` operation.
It accepts only the centered fixture as the first solid and final feature,
with forward merged blind depth 10 mm and requested depth 15 mm.
A translated sketch, another radius or span, a cut, a following feature or
any other depth transition is outside this experiment.

## Public invocation

Use one interface per change. Set `BOSS` from the extrusion result or a fresh
`feature list` after writable reopen. Check the feature, its absorbed sketch
and the document before editing. Use the explicit document ID, active lease
and current update stamp from the same session.

```bash
swcli --session modeler feature set-depth "$BOSS" --depth-mm 15 \
  --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" --json
```

The SDK call is `client.feature.set_depth(feature_id=boss, depth_mm=15,
document_id=doc, lease_id=lease, expected_update_stamp=stamp)`. MCP uses
`execute` with operation `feature.set-depth`, parameters `feature_id` and
`depth_mm`, and the same document, lease, stamp and session context.
Selection access can advance the stamp. Refresh it after every attempt.
Check `mutation`, `selection_checks`, the rebuilt depth and measured geometry.
The command never saves or retries a change.

## Windows evidence

The **private** run at `6e1a6af364cd254b3e34dea4073bc80ab006f0d8` used
SOLIDWORKS 33.5.0 in a Windows ARM64 VM. Writer PID 4436 changed the boss
once and saved it. Reader PID 9964 reopened the saved bytes read-only.
Both measured 4178.097245 mm³, 1628.318531 mm² and centroid (0, 0, 7.5) mm
within the stated tolerances. Both CAD processes, worker and launcher exited
0 without forced cleanup. The two direct parents were the primary front plane
and the absorbed sketch. The archive records these SHA-256 values.

- Archive `v03-depth-6e1a6af364cd-01-original.zip` — `a590a1f84c6879659ebe0502250969e293524376899b7b420a8e1f084d6a8c3b`
- Wheel — `36827ca7059144a31181fd7983a218c0fc9ccbe5b685dd005b3b5e539ec68894`
- Part — `e99481b2d0212d5d642169691c2e7df2886f8ed56e8ea35b733192c5a099e04b`

Public native validation is pending. On an exclusive hosted x64 Windows runner
with the reviewed wheel and MCP dependencies installed, run once under the
job timeout and retain the whole output directory.

```powershell
python -I scripts/ci/verify-public-contour-depth.py --output "$env:RUNNER_TEMP/public-contour-depth"
```

Three new parts exercise CLI, typed SDK and MCP in the same owned daemon.
The SDK case first saves and reopens the original writable part to require
fresh feature discovery. All three edited parts are reopened read-only in
that daemon. Each edit must have one matching setter, scope assignment,
commit and rebuild pair in the native trace. Check the final report for
independent numeric CAD and daemon exits. The portable checks are
`PYTHONPATH=src:tests python -m unittest test_public_capsule_depth`.

## Available offline

`scripts/ci/gate_support/contour_depth.py` provides a read-only assertion
function for an already admitted STA. Its inputs are live handles supplied by a
supervisor. The previous frame must come directly from that supervisor's prior
call. The returned dictionaries are observations with
`full_acceptance_eligible=false`. They confer no permission to edit.
Run the mocks from the checkout with
`PYTHONPATH=src:tests python -m unittest test_contour_depth`.

The fixed CCW fixture has centers (−10, 0) and (10, 0) mm and radius 5 mm.
Both native reads must resolve the exact live extrusion, the same absorbed
profile and its owner, and exactly two direct parents including the primary
front plane. The historical reopen records parent IDs [2, 42]. The depth probe resolves the
non-profile parent by native plane geometry. Stop if
the actual parent set differs. Never infer a plane from those IDs or names.

Check the native closed loop, two tangent lines, two oriented semicircles,
front transform, forward blind definition and a single non-sheet-metal solid.
In model millimeters let A = 200 + 25π and P = 40 + 10π. At depth d the
expected volume is Ad, surface area is 2A + Pd and centroid is (0, 0, d/2).
Increasing d from 10 to 15 must increase volume by 5A and move the centroid
2.5 mm in +Z. Each stage checks absolute predictions independently.
The historical archive confirms these geometry checks at d = 10 only.

## Private Windows reproduction

On an exclusive hosted Windows runner with the reviewed wheel installed,
invoke once from the approved checkout. Use a fresh directory within the
job's evidence root, under the job's existing external timeout.

```powershell
python -I scripts/ci/verify-contour-depth.py --write-generated-part --output "$env:RUNNER_TEMP/contour-depth"
```

The entry checks installed Python source bytes, then runs the existing
`verify-circle-position.py` supervisor serially for writer and reader.
Each phase has a separate CAD process in the same Python worker. Archive
both directories, including admission, `report.json`, `trace.jsonl`,
`native-call.jsonl`, `exit.json` and the writer's `Capsule.SLDPRT`.
A successful case alone does not establish either process exit. Failures
stop the sequence. No customer model, dispatch or public route is accepted.

For portable controls run
`PYTHONPATH=src:tests python -m unittest test_contour_depth_trial`.
The simulated two-host lifecycle checks sequencing and assertions only.

1. Verify the reviewed SHA and installed wheel. Use an exclusive new hidden
   host with a retained process handle and one fresh generated part. Reuse
   `probe_capsule` on front with `clockwise=False`. Retain the original
   sketch and boss handles from creation in the private harness. Record
   `observe_capsule_depth(phase="before", ...)` before any selection access.
   First establish the new parent and readback assertions on Windows.
2. In the private writer, apply the existing
   [depth guards](feature-depth-editing.md) for exact document, stamp,
   configuration, controls, selection scope and restoration. Reject extra
   selected contours and direction references. Recheck the live profile
   immediately before staging. Require one forward SetDepth to 0.015 m,
   staged readback, one ModifyDefinition and healthy rebuild. Preserve the
   original failure and every mutation flag. Never retry a failed write.
   No runtime patch to the public classifier is part of this design.
3. Call the observer with `phase="edited"`, the original handles and previous
   frame. Save once to a new SLDPRT only after the checks pass. Record its
   digest, close to an empty catalog and require natural numeric CAD exit 0.
4. In a newly admitted reader process verify the same file by path and SHA,
   reopen resolved read-only, and independently enumerate the unique boss
   and profile. Call with `phase="reopened"` and the edited frame. Compare
   the physical geometry and configuration across sessions. Native IDs are
   local to each open document. Check diagnostics, zero rebuild requirement,
   clean state and unchanged file SHA after close. Archive native call pairs,
   worker, CAD and supervisor exits separately. Forced or missing exits and
   partial files fail the experiment.

The private experiment covers only this generated boss.

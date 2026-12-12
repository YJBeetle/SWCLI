# Private depth check for one front-plane capsule

The [Windows creation run](../verification/next-native-2026-12-12.md)
already covers a 10 mm blind extrusion and its same-process read-only reopen.
The [creation suite](mixed-contour-sketch.md) also has separate cases for a
translated profile and a cut. This experiment isolates one depth change.
The public `feature.set-depth` implementation still classifies four segments
through its rectangle guard. The synthetic capsule must yield
`UnsupportedDepthProfile` before selection access, staging or commit.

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
front plane. The historical reopen records parent IDs [2, 42]. Identifying the
non-profile parent by native plane geometry is a new hypothesis to test. Stop if
the actual parent set differs. Never infer a plane from those IDs or names.

Check the native closed loop, two tangent lines, two oriented semicircles,
front transform, forward blind definition and a single non-sheet-metal solid.
In model millimeters let A = 200 + 25π and P = 40 + 10π. At depth d the
expected volume is Ad, surface area is 2A + Pd and centroid is (0, 0, d/2).
Increasing d from 10 to 15 must increase volume by 5A and move the centroid
2.5 mm in +Z. Each stage checks absolute predictions independently.
The historical archive confirms these geometry checks at d = 10 only.

## Private Windows entry, not executed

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

A successful experiment would cover this generated boss only. Arbitrary
opened sketches, inferred contour families, cuts, multiple configurations
and public depth editing need independent evidence.

# Private component transform preview

The public assembly insert operation passes an approximate center in millimeters to
`AddComponent5`. Existing mate and reference readers report `Transform2`. This
probe uses that observed pose as the starting point. It adds no public operation
and never assigns a component transform, solves a move or saves a preview.

The scope is one clean, read-only, active assembly with two resolved instances
of one loaded read-only part. Each document has one configuration. The first
instance is fixed and only the second can be previewed. Check both the complete
MateGroup and each component's GetMates. Reject unknown identity, stale stamp,
edit mode, selection, pending rebuild, scale, reflection or nonorthogonal basis.
Resolve assembly-context persistent references for **both** instances and match
them by bidirectional IsSame, including the references from the prior open.

Translation is in root XYZ millimeters, at most 100 mm per axis. Rotation is a
right-handed angle within ±180° about a root-parallel Z axis through the moving
instance's own origin. These bounds limit the experiment. With row vectors,
`R' = R Rz` and `t' = t + delta_mm / 1000`. Only the origin translates.
Check the original Transform2 and a detached MathUtility.CreateTransform by
mapping the origin and three 10 mm basis points through MultiplyTransform.
This checks coordinate conventions and native math. It cannot prove collision
clearance, solver behavior or persistence of a changed placement.

## Windows test plan

Use the exact installed candidate wheel on an idle hosted Windows x64 machine
with SOLIDWORKS 33.5.0 at the existing CI image path. Record the checkout and
wheel digests. Run serially under the existing owned-process controls with
a fresh output directory and no customer files.

```powershell
python -I scripts/ci/verify-component-transform.py --generate --output component-preview
```

1. Fixture generation saves a new radius 4 mm, depth 10 mm cylinder and two
   assemblies with two inserts each. Only the mated control creates a concentric
   mate. After closing the generated documents, open the source and assembly
   resolved and read-only twice in the same CAD process.
2. In both free observations expect stale, fixed and swapped requests to fail.
   A preview of (+5, −2, +1) mm and +90° should map local +X to root +Y for
   an identity starting basis. Check all eight native points, both original
   poses, the prior references on reopen, and unchanged part and assembly
   digests. Both mated observations must refuse before detached math.
3. Retain the four phase JSON files, generated inputs, admission, identity,
   native and harness traces, report and exit receipt. Check no move or save
   during observation. Require an empty catalog after each close, no cleanup
   error, and independent worker and retained CAD exit codes of zero. Preserve
   the first failure. Recovery or partial observations cannot pass this gate.

Only portable simulations have been run for this preview. The shared concentric
probe keeps its aligned and anti-aligned controls.

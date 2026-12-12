# Private component transform preview

The public assembly insert operation passes an approximate center in millimeters to
`AddComponent5`. Existing mate and reference readers report `Transform2`. The
default preview uses that observed pose as the starting point. It adds no public operation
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

## Preview evidence and separate move trial

The earlier preview at `f72b9a87f26b6d7bcf60c4e953aff37547ad1a65` passed on
the private Windows ARM64 VM running AMD64 SOLIDWORKS 33.5.0. Original receipt
ZIP SHA-256 `0410525f0413faa1a3c3d623f4e85614aa7f8a5bfa3d0ed11d6728ac1747b42a`.
The two actual origins were (0, 0, −5) and (0, 0, 25) mm. The detached preview
gave (5, −2, 26) mm with +90° rotation about Z. The trace contained two
detached previews and 16 point mappings. Worker and CAD exited 0. No component
was moved in that run.

A second, explicitly selected private trial adds one actual move to the same
generation and control sequence. It takes no existing model or user motion.
Use the same isolated host and admission requirements, with a new output path.

```powershell
python -I scripts/ci/verify-component-transform.py --generate --move-generated --output component-move
python -I scripts/ci/audit-component-move.py component-move
```

The writer opens only its own `free.SLDASM` writable with its source read-only.
It checks the previous observation against the files, component references,
both native poses, empty mate inventories and the current open stamp. It
rejects stale and fixed targets and checks the pair again immediately before
one [Transform2 assignment](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IComponent2~Transform2.html).
The setter has no success flag. Check actual pose immediately and after one
EditRebuild3, including the fixed anchor, then save exclusively to a new
`moved.SLDASM`. Capture new references against the same live objects after
Save As. Close the pair and resolve those references after fresh read-only
opens of the part and moved assembly in the same CAD process. No retries.

Retain `move.json` and all prior outputs. The offline audit also accepts a
VM ZIP with the `receipt/output/` layout and checks the exact cylinder geometry
expectations, native trace, file contents by SHA-256, report consistency and
owned host exit. Check packet, grant, wheel, launch and task status separately.
Only portable tests have run for the move trial. Neither trial authorizes a
public write operation.

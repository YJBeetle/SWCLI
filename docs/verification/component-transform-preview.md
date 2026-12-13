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
Neither trial authorizes a public write operation.

## Private Windows move result, 2026-12-12

The generated move passed at commit `165a59dffe2d399d0b0d6285246fbc5471475975`
on SOLIDWORKS 33.5.0, hidden, Console 1. The guest was Windows ARM64.
Python and SOLIDWORKS each reported AMD64 via ProcessMachineTypeInfo and
the executable PE header. IsWow64Process2 returned (0, 0xAA64) for each.
This run used the private Python harness, with no public CLI, SDK or MCP move.

| Check | Observed result |
| --- | --- |
| Controls | Both read-only passes refused the mated pair, fixed and swapped targets and stale stamps. The writable pass also refused a fixed target and stale stamp. |
| Before | Both components resolved to one read-only cylinder in configuration `默认`. The active writable assembly was clean at stamp 144. The anchor origin was (0, 0, −5) mm and the floating origin was (0, 0, 25) mm. |
| Motion | Trace sequence 16939 assigned Transform2 once. The immediate readback and EditRebuild3 at 16944 confirmed a +90° Z rotation with origin (5, −2, 26) mm. The assembly became modified at stamp 145. The anchor stayed fixed. |
| Save and reopen | SaveAs3 at 20371 returned true with zero errors and warnings. The new assembly was 71,883 bytes, clean at stamp 145. In the same CAD process, both files reopened resolved and read-only with zero errors and warnings. Both saved instance references resolved. The four basis points matched, with local +X along root +Y and local +Y along root −X. |
| Lifecycle | Closing the assembly left zero documents in both phases. Retained CAD PID 10092, worker PID 6628, launcher PID 324 and task all exited 0. No forced cleanup or cleanup errors. |

The complete trace has 23,966 paired calls including 14 OpenDoc7, four
SaveAs3 (three generated inputs and one result), three CreateTransform and
40 MultiplyTransform calls. The original cylinder and free assembly hashes
matched their read-only observations after closing the result. A cylinder is
rotationally symmetric, so the rotation proof comes from the native basis
and transformed points. This result is limited to the tested motion,
single configuration, empty mate inventory and same-process reopen.

| Local evidence | SHA-256 |
| --- | --- |
| `v03-component-165a59dffe2d.zip` | `5dd9508ed97810218d80dcf4786425e98f0c84acbe2affb4d860fcada5c1d03d` |
| `manifest.json` | `13be99c385ac0c047a23de9d11008166991d6d7cfc24c6b0e83d10f5cc3a9ed5` |
| Installed candidate wheel | `35699dfb8156f78dca484a7e423129ab3afbb67d76fdaa8f5670514db2c3171f` |
| `v03-component-165a59dffe2d-01-original.zip` | `cb53931d27614f38185ce2dbdc3a500cfa811bbb13fa1973bb8bbf8fe495b6b2` |
| `cylinder.SLDPRT` | `ce9f677e1d35af182ec82ab3058f9e761ad7429e56b9e4c7a8bb02104ceea3a0` |
| `free.SLDASM` | `8cf4bc83a57443f83fb580be70af046ab2fcd6d0e87f6ff502d7e412714f94b6` |
| `mated.SLDASM` | `39c17bcbddfd0ec43491d0d2fe8453b703f6f1cd232df74d5464648b50f5bfdb` |
| `moved.SLDASM` | `9c629a45acc7a40623f83ef029ec4776cbe4cac5ba76f85b20bb798c4b4ea657` |

Replay the original ZIP off-line with
`python -I scripts/ci/audit-component-move.py v03-component-165a59dffe2d-01-original.zip`.
The separate packet audit also checked the pinned source and wheel, parent and
child identities, grants, process architectures and final task result.

## Public generated pair

The public route accepts
one motion on a newly generated pair. It does not take an input assembly,
a stored digest, an arbitrary matrix or caller claims of generation.

On an owned hidden SOLIDWORKS 33.5.0 Windows worker, use an explicit session
and exact registered document IDs throughout. Use new absolute local paths.
The worker observes the following successful public operations in order.

1. Create a part with the default template. Sketch a front circle of radius
   4 mm at (0, 0). Extrude its exact sketch forward by 10 mm with merge on.
2. Save As to a new part, close it, then reopen that file with
   `--read-only --mode resolved`. The worker checks the same file identity
   and SHA-256 at creation, before and after open and during pose operations.
3. Create a new default assembly. Insert the loaded part at approximate
   centers (0, 0, 0) and (0, 0, 30) mm. Keep the returned second instance
   name. Save As to a new assembly and leave it active, clean and writable.
4. Acquire an exclusive assembly lease. Use the current update stamp,
   document ID and second name. The CLI examples use PowerShell variables
   from these receipts. Request JSON to capture the single-use ticket.

```powershell
$preview = swcli --session $session assembly pose preview --target $name --document $asm --lease $lease --if-update-stamp $stamp --json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or !$preview.ok) { throw "pose preview failed" }
swcli --session $session assembly pose move --target $name --snapshot-id $preview.snapshot_id --document $asm --lease $lease --if-update-stamp $stamp --json
```

Python uses `client.assembly.pose.preview` and `client.assembly.pose.move`.
MCP uses `execute` with `assembly.pose.preview` or `assembly.pose.move`.
The motion is (+5, −2, +1) mm in the root frame and +90° about the
root-parallel Z axis through the moving origin. The returned Transform2
array uses metres. The result remains dirty for an explicit Save As.

The worker keeps provenance in memory. Document list and lease acquire or
release can interleave. Other unrelated operations discard generation.
A new preview supersedes the old one. A move ticket lasts at most 120 seconds
and requires the same session, document, lease, stamp, target, geometry,
component references, both poses and empty mate inventory. The first write
attempt retires the related snapshots even on failure. Inspect
`mutation.may_have_changed` before recovery and never retry a write blindly.
No collision or general assembly solver guarantee is provided.

### Windows proof plan

Freeze the installed wheel and dependencies with the existing
`run-assembly-mates-public-packet.py` and
`verify-assembly-mates-public.py` supervisor. Include
`gate_support/assembly_pose_public.py` and the SDK/MCP frontend dependencies.
Choose case `pose-cylinder`, configuration `generated`, empty fixtures,
`fixture_recipe` equal to that module's `RECIPE`, `admission_only=false`
and explicit write authorization bound to the packet digest. Require an
empty catalog on entry and exit. Run once under the existing Console 1
admission. No fixture from the prior private archive is required.

The case checks CLI, SDK and MCP previews, fixed target, superseded ticket,
wrong stamp, one CLI move and replay refusal. It saves to a separate file,
closes the pair, then opens both read-only and checks the independent
`assembly.targets.list` transforms and empty `assembly.mates.list`.
Replay the ticket with the supervisor's `audit` role. Preserve raw requests,
native trace, first errors, original and saved digests, worker identity,
daemon and retained CAD exit codes. A partial receipt cannot qualify this route.

### Public trial 298a752a, failed ticket

Retain `v03-pose-298a752ac2e0-01-original.zip` (SHA-256
`37d2749d07f14d50b49b80679f41a320a31399e0a197a3692a9e28eb698e5e63`).
The original audit stopped at `single setter and rebuild required`.
Supervisor, bootstrap and task exited 1. Retained CAD and daemon handles
recorded 0 with no forced cleanup.

The corrected offline audit replayed 44,034 native events from worker
7120. Within the move request, setter 3871 preceded one rebuild with
outer assembly-mates span 3876 enclosing read span 3877. The earlier
extrusion had a separate rebuild. The three saves covered the part,
baseline and moved assembly. Read-only reopen checks passed offline.
The original ticket remains failed.

### Installed wheel trial on the still-open pair

[Hosted run 48998737128](https://github.com/YJBeetle/SWCLI/actions/runs/48998737128)
at `7b27cd2bc44c3f687d185fbb019744654d3ebc6e` passed the public
`pose-cylinder` case. Artifact 16628729026 had ZIP SHA-256
`158786ec148f439b57c5e025b7cb4ce2784abbddf8cdea041bca56904144f35a`.
The audit confirmed CLI, SDK and MCP previews, one CLI move, three saves,
a read-only reopen of the moved assembly and CAD and daemon exits of 0.
This run kept the baseline assembly open until the move.

### Candidate for reopening before the move

Windows verification is pending. After the first preview above, release
the lease, close the clean baseline assembly without discard and close
the source if still listed. Confirm an empty catalog with `document list`.
On the same worker in the same session, open the exact generated part
with `--mode resolved --read-only`, then the exact generated baseline
assembly with `--mode resolved` for writing. Do this only once. Acquire
a new lease and preview using the new document ID and stamp. Use only
the fresh ticket for the move. Save to a new assembly path.

The worker checks both file identities and hashes, configurations and
the original component references against the two native instances.
The old move ticket cannot authorize the new document. Restarting the
worker, supplying a copy or opening an arbitrary assembly gives no
generation history. The fixed transform, second instance, geometry,
mate and selection restrictions remain in effect.

The supervised entry point requires an explicitly authorized first
manual full run of `solidworks-e2e` on `codex/v03-pose-x64-1213`.
Install the single approved wheel in `$env:RUNNER_TEMP/swcli-dist` and
its dependencies including MCP 1.30 or newer within 1.x. Supply the
independently checked lowercase wheel digest in `$wheelSha`.

```powershell
$env:POSE_GRANT = 'pose-cylinder-reopen-once'
$env:SWCLI_NATIVE_PROFILE = 'full'
python -IB scripts/ci/verify-pose-reopen-hosted.py --execute $env:GITHUB_SHA $wheelSha
```

Preserve `pose-reopen-once.json` and the sibling `pose-cylinder-reopen`
directory from runner temp even after the first failure. Do not retry.
The successful archive can be audited offline from the same checkout
with `python -IB scripts/ci/verify-pose-reopen-hosted.py --audit <pose-cylinder-reopen-directory> <head> <run-id> <wheel-sha256>`.
A private transform trial alone cannot qualify this public route.

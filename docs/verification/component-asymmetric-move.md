# Private +90° eccentric plate trial

This opt-in Windows experiment creates every file in a new directory. It takes
no source path, component selection or motion from the caller. Run on an
exclusive SOLIDWORKS 33.5.0 host under the component move packet's retained
process supervisor, using the audited wheel and matching scripts.

```powershell
python -I scripts/ci/verify-component-transform.py --generate --move-generated --asymmetric --output NEW_DIRECTORY
python -I scripts/ci/audit-component-move.py --asymmetric NEW_DIRECTORY
```

A packet that imports the entry directly must pass `scenario=entry.asymmetric_probe`
and `label="asymmetric-move"` to the existing owned runner. The audit also
accepts a receipt ZIP with the `receipt/output/` prefix. Check packet identity,
admission and outer process results separately. Preserve the first failure
and the new directory. Never retry a setter in the same case.

The fixture is a front 40 × 30 × 10 mm plate with a through bore of radius
3 mm at local (4, 5) mm. The free assembly and the concentric negative control
share this source. The latter uses the cylindrical wall of the bore. Stale,
swapped, fixed and mated requests must be refused before assignment.

The initial bases are identity. The floating instance rotates about its own
Z axis through (40, −12, 25) mm with no translation. Positive rotation takes
local +X to assembly +Y. The bore at the source mid-plane gives a signed check.

| Instance | Initial bore centre in mm | Expected final centre in mm |
| --- | --- | --- |
| Fixed | (4, 5, 0) | (4, 5, 0) |
| Floating | (44, −7, 30) | (35, −8, 30) |

A clockwise turn gives (45, −16, 30). Orbiting the assembly origin gives
(7, 44, 30). The analytic check distinguishes both. Each sample measures the
source cylinder, centroid and volume and maps the bore midpoint via the two
live instance transforms using native MathPoint. It does not measure an
independent assembly tessellation.

After two resolved read-only previews, the writer revalidates the pair and
its references. The motion window permits one Transform2 assignment and one
EditRebuild3. Fixture creation has separate rebuilds. Only the new
`moved.SLDASM` may receive the result. Both saved references, fixed and moving
poses and physical witnesses must survive close and resolved read-only reopen
in the same CAD process. Clean original hashes and zero lifecycle exits are
required. The previous cylinder experiment remains separate. This gate does
not authorize edits to user assemblies or expose a public command.

## 2026-12-12 private Windows result

Passed once at `bdb4eb75c96ae35fae9e02ced0538b93cbe51c09`, SOLIDWORKS 33.5.0
on Windows ARM64 with AMD64 processes in session 1. This covers only the
generated free pair in `默认` and a same-process reopen. The mated pair was
rejected. No public component edit or general placement is qualified.

Of 25,474 paired calls, trace 18264 assigned Transform2 once and 18269
rebuilt the move. The floating origin stayed at (40, −12, 25) mm. Its bore
moved from (44, −7, 30) to (35, −8, 30) mm. The signed XY angle about that
origin was +90° after rebuild, save and reopen. The fixed pose and bore
remained unchanged. SaveAs3 at 21757 returned true with zero errors and
warnings. Both saved instance references resolved on actual read-only
reopen. CAD 1712, worker 9512, launcher 9540 and task exited 0 without
forced cleanup.

| Private evidence | SHA-256 |
| --- | --- |
| `v03-component-bdb4eb75c96a.zip` | `b0f726d4acf3adb246e1de36e0b1c4ef7de6e6391117a1004b7104df1eedd560` |
| Candidate wheel | `80ba8937ea765a8a755fb98b5e0205507abb90cd266bdd27cf433f9627f0bd57` |
| `v03-component-bdb4eb75c96a-01-original.zip` | `d5457adf2070fbbde7944ade631cc9db27ff87b61ee49e6f870ac08f416837cc` |
| `moved.SLDASM` | `05776db8646abb3d1a443497cbb8583cedfb73bce80bd96d3e1744fcb0f5a7e6` |

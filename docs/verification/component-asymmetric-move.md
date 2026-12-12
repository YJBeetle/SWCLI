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

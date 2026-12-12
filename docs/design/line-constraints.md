# Private horizontal and vertical line experiment

This Windows experiment creates one new unsaved part, then saves only its generated
`LineConstraints.SLDPRT`. There is no public write operation, input model, target
selection, or general sketch solver. The [private Windows trial](../verification/line-constraints-fd472ec9.md) passed for the generated fixture only.

The existing [center evidence](../verification/rectangle-dimensions-2026-10-08.md)
covers FIXED and COINCIDENT. This experiment reuses its owner, line and endpoint
identity checks and passes a one-element dispatch array to
[AddRelation](https://help.solidworks.com/2022/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ISketchRelationManager~AddRelation.html).
The installed swconst type library must confirm the
[direction codes](https://help.solidworks.com/2012/english/api/sldworksapi/Get_Sketch_Relations_Example_VB.htm),
[relation filters](https://help.solidworks.com/2025/english/api/swconst/SolidWorks.Interop.swconst~SolidWorks.Interop.swconst.swSketchRelationFilterType_e.html)
and [solver state](https://help.solidworks.com/2025/english/api/swconst/SolidWorks.Interop.swconst~SolidWorks.Interop.swconst.swConstrainedStatus_e.html?id=2.10.1.179).

Run once in an exclusive Windows session with the matching installed wheel and
SOLIDWORKS 2025 SP5. Supply an unused directory under an existing parent.

```powershell
python -I scripts/ci/verify-line-constraints.py --write-generated-part --output-dir C:\Workspace\SWCLI-native-acceptance\line-constraints-01
```

The front sketch starts with two separate oblique lines in millimetres.
The first runs from (2,3) to (12,4) and receives HORIZONTAL.
The second runs from (22,13) to (23,24) and receives VERTICAL.
The expected relation counts are 0, 1 and 2. Both lines retain free position
and length, so the sketch must remain underconstrained (2). Each solved endpoint
must remain within 2 mm of its seed. The constrained coordinate difference and
subsequent geometry drift must each stay within 0.000001 mm.

Both relation entity arrays must identify the intended local line and endpoints.
Any extra, suppressed, external, dangling or overdefining relation fails the run.
Sketch-local IDs apply within an edit only. After closing and reopening in the
same owned CAD process the verifier rediscovers the only free sketch by feature
type and matches geometry independently of enumeration order and IDs. It checks
actual read-only and non-view-only flags, configuration, transform, health,
update stamp stability and file SHA-256.

Review `report.json`, both trace files, `identity.json`, `admission.json` and
`exit.json` together. Require successful business checks, empty cleanup errors,
zero harness and retained CAD exit codes, and independent worker/launcher success.
Keep failures and partial files in their original directory.

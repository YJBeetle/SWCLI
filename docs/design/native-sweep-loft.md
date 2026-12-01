# Native sweep and loft

## First slice

The candidate targets native SOLIDWORKS 2025 SP5 (33.5.0). Use an empty, writable, single-configuration part with these two independent 2D sketches:

| Role | Frame | Geometry | Selection mark |
| --- | --- | --- | --- |
| Profile | Standard Top origin frame | Full circle, center at the origin, diameter 10 mm | 1 |
| Path | Standard Front origin frame | One line from origin to model (0, 30, 0) mm, drawn in that order | 4 |

Use `sketch list` to get the document-local sketch handles. The operation requires a document ID and current update stamp, and honors the document lease.

```text
swcli feature sweep PROFILE_SKETCH_ID PATH_SKETCH_ID --document DOCUMENT_ID --if-update-stamp STAMP --lease LEASE_ID --json
```

SDK callers use `client.feature.sweep` and MCP callers use `execute` with `operation="feature.sweep"`. Sketch and path identity are checked against the existing document before activation. Immediately before creation the worker verifies their geometry and exact marked selections. It calls `CreateDefinition(swFmSweep)` and `CreateFeature`, and observes both role bindings through `GetDefinition`. SOLIDWORKS's `CircularProfile` switch is false because the cross-section is a separate editable sketch. The command returns the exact created feature handle and measures volume (750π mm³), area (350π mm²), and centroid (0, 15, 0) mm. After entering `CreateFeature`, a failure may leave a changed document even if COM returns no feature. Use the receipt and inspect the part before further writes.

[SOLIDWORKS 2025 swept-boss example](https://help.solidworks.com/2025/english/api/sldworksapi/Insert_Swept-boss_Feature_Example_VB.htm) · [Sweep feature data guide](https://help.solidworks.com/2025/english/api/sldworksapiprogguide/Overview/Sweep_Features_and_SweepFeatureData_Objects.htm?id=1.4.64)

## Scheduled Windows acceptance

1. Confirm the checkout and wheel SHA-256 from the handoff. Install that wheel into a clean Windows venv. In an isolated SOLIDWORKS 2025 SP5 desktop session, create the two sketches above and name them `SweepCircle` and `SweepLine`. Save a fixture as `SweepInput.SLDPRT` and close it. Use one running SOLIDWORKS instance visible through the Running Object Table.
2. Start the candidate daemon from the venv using `swcli daemon start --attach-existing`. For native call evidence set `$env:SWCLI_TRACE_NATIVE_CALLS = '1'` before starting it.
3. Run from the pinned checkout with the venv active. The output directory must be new.

   ```powershell
   python -I scripts/ci/verify-sweep-public.py --fixture C:\swcli-fixtures\SweepInput.SLDPRT --output-dir C:\swcli-evidence\sweep-first
   ```

4. Preserve `modeling.json`, its event journal, the daemon trace and `sweep-output.SLDPRT`. The gate checks invalid sketch, lease, stale-stamp, swapped-role and duplicate refusals. It saves and closes the result, opens it in actual resolved read-only mode and checks the native sweep, both sketch bindings, and mass properties again. On failure, preserve the first native error or call reached and the mutation receipt. The driver uses 45-second daemon requests. Reserve about 10 VM minutes for setup and one attempt, and stop the attempt at 15 minutes if SOLIDWORKS or the read-only definition probe hangs.

## Two-section loft follow-up

Use two ordered, equal 10 mm coaxial circle sketches on parallel planes separated by 30 mm. The documented SOLIDWORKS 2025 loft example uses `InsertProtrusionBlend2` with profiles marked 1, and the 2025 `CreateDefinition` overload list does not include a loft boss. The follow-up should check the installed type library and verify the editable `ILoftFeatureData`, both ordered section identities, and cylindrical mass properties before and after a clean read-only reopen.

[SOLIDWORKS 2025 loft example](https://help.solidworks.com/2025/English/api/sldworksapi/Insert_Protrusion_Blend_Example_VBNET.htm) · [SOLIDWORKS 2025 CreateDefinition](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IFeatureManager~CreateDefinition.html)

## Expanded part modeling candidate

The sweep candidate adds a second directed straight path from the same origin to
model (0, 40, 0) mm. Create a separate `SweepInput40.SLDPRT` using the same named
sketches and a 40 mm line dimension. Run the existing sweep gate with
`--path-length-mm 40` and a fresh output directory. Expected volume, area and
centroid are 1000π mm³, 450π mm² and (0, 20, 0) mm. Retain the 30 mm fixture as a
compatibility control and keep separate reports and saved parts for both lengths.

| Operation | Next bounded candidate | Native fixture and readback |
| --- | --- | --- |
| Revolve | Edit the angle of an existing bounded revolve | Copy the accepted offset-axis part. Read exact feature, axis and angle before and after edit. Compare volume and centroid to the sector and reopen read-only. |
| Sweep | Add one tangent arc path after the straight-path gate passes | Dimension a planar arc with an origin-normal 10 mm circle. Read profile/path bindings and centerline radius, compare volume and centroid, save and reopen read-only. |
| Loft | Add one intermediate circular section | Use three named coaxial sections on parallel planes with a smaller middle section. Read ordered section identities and dimensions, measure the waist and body, save and reopen read-only. |
| Chamfer | Edit one equal-distance width | Copy the accepted box and single-edge chamfer. Read the exact edge, width and angle, measure both setbacks and removed volume, save and reopen read-only. |
| Linear pattern | Change spacing on the accepted single-direction seed | Copy the accepted seed part. Read exact seed, direction, spacing and count, measure instance offsets and body geometry, save and reopen read-only. |

Use separate input copies and output directories for each case. Record the
candidate commit, SOLIDWORKS revision, native feature and dimension readback,
geometry, save receipt, actual read-only reopen, and exit status. Preserve the
original fixture and first failure evidence for a failed attempt.

## Quarter-arc sweep candidate

Use a fresh writable, single-configuration empty part in SOLIDWORKS 2025 SP5.
Keep the same origin-centered 10 mm circle and name it `SweepCircle`. In the
same path frame used for the straight path, create one ordinary arc and name
the sketch `SweepArc`. Constrain its center to (30, 0, 0) mm, start to the
origin, and end to (30, 30, 0) mm. The radius is 30 mm. The 90° path leaves
the origin in +Y. Save and close this fixture. In a second saved and closed
fixture with the same two sketch names, use the complementary 270° arc with
the same reported start, end, and center. The gate requires the complementary
arc to reach the segment-length check. A fixture with reversed endpoint
order fails earlier and does not satisfy this control.

With the candidate wheel installed in the approved native Windows session,
use the staged runner from the pinned checkout. It requires a fresh output
directory for each invocation and an empty SOLIDWORKS process inventory.
Provide the actual installed executable as `$swExe`.

```powershell
python -I scripts/ci/run-sweep-arc-native.py seed --solidworks-exe $swExe --output-dir C:\swcli-evidence\sweep-arc-seeds
python -I scripts/ci/run-sweep-arc-native.py verify --solidworks-exe $swExe --fixture-dir C:\swcli-evidence\sweep-arc-seeds --output-dir C:\swcli-evidence\sweep-arc-staged
```

The seed phase generates both sketches and saves both empty parts. Its report
records native arc geometry and measured length, file hashes, the retained
process identity and native exit. The verify phase validates those hashes,
copies the inputs, and runs the public CLI writes through an owned daemon.
The writer closes the saved part and hands off its feature name, definition
and SHA-256. The supervisor confirms the writer daemon exit and waits for
the retained SOLIDWORKS process handle to signal a clean exit before launching
the reader. The reader uses a new owned SOLIDWORKS instance and an exact
document handle from an explicit resolved read-only open. It checks the saved
feature, both sketch bindings, mass properties, and byte-for-byte artifact
integrity after close. Its native exit also has to be confirmed. Retain both
phase reports and the writer journal, stdout, trace and saved part.

The single-daemon probe remains available for diagnostics in an already
approved session. Its read-only reopen is evidence from that same process:

```powershell
python -I scripts/ci/verify-sweep-public.py --quarter-arc --path-name SweepArc --fixture C:\swcli-fixtures\SweepArc90.SLDPRT --major-arc-fixture C:\swcli-fixtures\SweepArc270.SLDPRT --output-dir C:\swcli-evidence\sweep-arc
```

The complementary arc must fail before mutation. The positive fixture must
produce a named native sweep with the exact sketch bindings, one solid body,
volume 375π² mm³, area 150π² + 50π mm², and centroid approximately
(10.768777710, 19.231222290, 0) mm. The gate checks these properties before
save and after actual resolved read-only reopen, including the reopened arc
geometry and sweep definition. Retain the journal, JSON receipt, trace and
saved part. Run the existing 30/40 mm straight controls in separate directories
when accepting this branch. The arc candidate awaits native execution.

The length check uses [ISketchSegment.GetLength](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ISketchSegment~GetLength.html)
to distinguish two arcs with the same endpoints and center.

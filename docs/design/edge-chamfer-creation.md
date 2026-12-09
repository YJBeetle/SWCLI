# Fixed straight-edge chamfers

SWCLI supports the 2 mm equal-distance and 2.54 mm / 45° angle-distance profiles
on native Windows SOLIDWORKS 33.5.0. Both require the centered 40 × 30 × 10 mm
box with Z=0..10 and the vertical edge at X=20, Y=15. The operation selects the
exact persistent edge with mark 0 and verifies its identity in the native definition.

```text
swcli --session model feature chamfer EDGE_ID --distance-mm 2 --document DOCUMENT_ID --if-update-stamp STAMP --lease LEASE_ID --json
```

Discover the handle with `entity list --kind edge`. Supply the explicit document
ID, update stamp and active lease. The SDK method is `client.feature.chamfer(...)`.
MCP uses `execute` with operation `feature.chamfer` and the same context.

The 2 mm profile reports two native distances, `distance_mm` and
`second_distance_mm`, and produces one solid of 11,980 mm³. The 2.54 mm
profile reports its native width and angle, with tangent propagation enabled,
and produces one solid of 11,967.742 mm³. Both verify a single target, a healthy
rebuild and both bevel boundaries.

Creation leaves the document unsaved. A possible write preserves the first
error and any available native feature evidence, and retires old topology
handles. The operation makes one native creation attempt.

## Windows acceptance

Install the exact candidate wheel and use a dedicated empty native
SOLIDWORKS session on Windows 33.5.0. With the daemon already connected, run
from the matching checkout and use a fresh output directory.

```powershell
python scripts/ci/verify-chamfer.py --phase save --distance-mm 2 --output-dir C:\swcli-evidence\chamfer-save-001 --request-timeout 20
# Stop and confirm exit of the writer CAD process, then start a new empty daemon and CAD host.
python scripts/ci/verify-chamfer.py --phase reopen --distance-mm 2 --writer-directory C:\swcli-evidence\chamfer-save-001 --output-dir C:\swcli-evidence\chamfer-read-001 --request-timeout 20
```

The gate checks an unsupported width, the wrong edge, lease conflict,
stale stamp and stale exact reference. It then verifies the typed creation,
independent bevel plane and volume, saves and closes the scratch part. An independent SOLIDWORKS process
reopens with native OpenDoc7 in resolved mode. It requires the returned
document's actual read-only state and rechecks the feature tree, bevel,
volume and unchanged file SHA-256. Save the JSON, JSONL and SLDPRT as
evidence. Use `--distance-mm 2.54` for the angle-distance regression.
[Windows acceptance results](edge-chamfer-windows-evidence.md).

The method is documented in
[InsertFeatureChamfer](https://help.solidworks.com/2024/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IFeatureManager~InsertFeatureChamfer.html)
and the
[2025 angle-distance example](https://help.solidworks.com/2025/english/api/sldworksapi/Get_Edge_Chamfer_Distances_Example_VBNET.htm).

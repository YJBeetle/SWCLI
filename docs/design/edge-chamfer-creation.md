# Fixed straight-edge angle-distance chamfer

The candidate exposes one native angle-distance chamfer on Windows SOLIDWORKS
33.5.0. Wine and other revisions return a pre-creation refusal. The only
accepted geometry is the centered 40 × 30 × 10 mm box with Z=0..10 and the
vertical edge at X=20, Y=15. The native invocation uses mark 0, width 2.54 mm,
angle 45 degrees and Options=4, which enables tangent propagation. The native
definition must still identify the single original edge.

```text
swcli --session model feature chamfer EDGE_ID --distance-mm 2.54 --document DOCUMENT_ID --if-update-stamp STAMP --lease LEASE_ID --json
```

Discover the exact edge handle using `entity list --kind edge`. Supply the
explicit document ID, update stamp and active lease. The SDK method is
`client.feature.chamfer(...)`. MCP uses `execute` with operation
`feature.chamfer` and the same context. Alternate distances, angle inputs
and distance-distance modes are outside this contract.

Success requires native width and angle readback, a single target, healthy
rebuild, two verified bevel boundaries and one solid of 11967.742 mm³.
Creation leaves the document unsaved. A possible write retains the first
error and any available native feature evidence, and retires old topology
handles. The operation makes one native creation attempt.

## Windows acceptance

Install the exact candidate wheel and use a dedicated empty native
SOLIDWORKS session on Windows 33.5.0. With the daemon already connected, run
from the matching checkout and use a fresh output directory.

```powershell
python scripts/ci/verify-chamfer.py --phase save --output-dir C:\swcli-evidence\chamfer-save-001 --request-timeout 20
# Stop and confirm exit of the writer CAD process, then start a new empty daemon and CAD host.
python scripts/ci/verify-chamfer.py --phase reopen --writer-directory C:\swcli-evidence\chamfer-save-001 --output-dir C:\swcli-evidence\chamfer-read-001 --request-timeout 20
```

The gate checks the legacy 2 mm request, the wrong edge, lease conflict,
stale stamp and stale exact reference. It then verifies the typed creation,
independent bevel plane and volume, saves and closes the scratch part. An independent SOLIDWORKS process
reopens with native OpenDoc7 in resolved mode. It requires the returned
document's actual read-only state and rechecks the feature tree, bevel,
volume and unchanged file SHA-256. Save the JSON, JSONL and SLDPRT as
evidence. The supported native tuple passed an independent private Windows
save and actual read-only reopen. The public gate is a separate acceptance.

The method is documented in
[InsertFeatureChamfer](https://help.solidworks.com/2024/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IFeatureManager~InsertFeatureChamfer.html)
and the
[2025 angle-distance example](https://help.solidworks.com/2025/english/api/sldworksapi/Get_Edge_Chamfer_Distances_Example_VBNET.htm).

# Fixed one-direction linear feature pattern

This candidate accepts the calibrated Windows SOLIDWORKS 33.5.0 part only.
Its fixture is a centered 60 × 30 mm front-plane profile extruded from Z=0
to Z=10 mm. The exact seed is the sole native Cut with a blind hole at
X=Y=0, diameter 4 mm and depth 4 mm. The direction is the exact straight
edge at Y=15, Z=0. Only +X, 10 mm pitch and three total instances are
available. The resulting hole centers are 0, 10 and 20 mm on X.

```text
swcli --session model feature linear-pattern CUT_ID EDGE_ID --pitch-mm 10 --total-instances 3 --document DOC_ID --if-update-stamp STAMP --lease LEASE_ID --json
```

The operation is `feature.linear-pattern` through the schema and MCP
`execute`, and `client.feature.linear_pattern(...)` through the SDK.
It verifies the seed, direction persistent reference, exact native
selection at marks 4 and 1, active configuration and update stamp.
The installed SW2025 private probe confirmed
`CreateDefinition(swFmLPattern=6)` and `CreateFeature`. A Cut may report
display type `ICE`; use the native underlying type, and also verify its
blind definition and independent seed geometry.

After one creation call, the receipt requires an `LPattern` feature,
verified seed and direction references, no second direction or skipped
instances, independent three-hole geometry and a healthy rebuild. A
possible mutation retires old topology handles and preserves the first
error and any registered feature. The operation does not save the part.

## Public Windows gate

Install the candidate wheel in a dedicated Windows environment. Start an
empty, owned native host and run from the matching checkout. Use new output
directories and record the shell exit of each invocation.

```powershell
python scripts/ci/verify-linear-pattern.py --phase save --output-dir C:\swcli-evidence\pattern-write-01 --request-timeout 20
# Confirm the writer CAD process and endpoint have exited. Start a new empty daemon and host.
python scripts/ci/verify-linear-pattern.py --phase reopen --writer-directory C:\swcli-evidence\pattern-write-01 --output-dir C:\swcli-evidence\pattern-read-01 --request-timeout 20
```

The gate checks wrong seed, wrong direction, wrong pitch/count, lease
conflicts and a stale update stamp before the positive request. It requires
unchanged stamp across the refusals, and zero mutation flags for both
target refusals. It then verifies the native feature, exact identities,
geometry and stale old edge handle; saves the scratch part; and confirms
an independent reader sees actual resolved read-only mode, the same
feature tree, three holes, a single solid of 18000 − 48π mm³, and matching
file bytes after close. Archive both JSON/JSONL receipts, native part and
process exit evidence.

The private Windows run passed save and independent actual read-only
reopen for this fixture. The initial probe stopped before insertion when
it treated the display type ICE as the seed kind. Its first-failure
journal is separately retained in the candidate evidence alongside the
private native digest manifest. Public Windows acceptance is pending.

[Official pattern feature data mapping](https://help.solidworks.com/2025/english/api/sldworksapiprogguide/Overview/Pattern_Features_and_their_Feature_Data_Objects.htm?id=2addcab287b54c25b9172129bc9aa23d)

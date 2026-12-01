# Same-source assembly references

`assembly reference-snapshot` and `assembly reference-compare` require an
already-active, saved, clean, actually read-only resolved assembly and source
part on SOLIDWORKS 2025 SP5 (33.5.0). The assembly and external source part
each have one configuration. By default the assembly has exactly two
distinct top-level instances of that same loaded part and referenced
configuration. Each instance
contains one normal solid and the whole shared source has 1–32 faces and
1–32 edges. Both modes require normal, resolved external occurrences and
clean documents outside in-context editing.

```powershell
swcli assembly reference-snapshot --document d-xxxxxx --json > snapshot.json
swcli assembly reference-compare --document d-yyyyyy --reference-file snapshot.json --json
```

The installed SDK uses `client.assembly.reference_snapshot` and
`client.assembly.reference_compare`. MCP exposes both operations through
`capabilities` and `execute`. The selected document accepts an optional
update-stamp guard. The operations issue read-only caller-held references and
do not acquire a write lease or change the active document.

The snapshot stores the canonical assembly and source paths, exact
configuration names, and assembly-context references for both components and
every mapped face and edge. Each current row is ordered by the shared source
part's current member enumeration. The comparator uses exact native component
identity, maps source topology through `IComponent2.GetCorresponding`, and
requires each resolved typed face or edge to match its expected body and
`IEntity.GetComponent` owner. The assembly-context resolver uses the existing
owning-installation type-library binding. The two mappings must agree for
every shared source member. [Instance context mapping](https://help.solidworks.com/2022/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IComponent2~GetCorresponding.html),
[entity owner](https://help.solidworks.com/2023/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IEntity~GetComponent.html)

Each `correspondence` row uses snapshot order. Its `instance` is the current
`instances` index. `faces` and `edges` map snapshot member positions to the
current shared-source positions within that instance. Names and transforms are
observations. Matching uses the raw native reference and exact context.
Assembly and source stamp, scope, edit state, and instance state are checked
again before publishing. A path/configuration mismatch, cross-instance owner,
or unavailable or ambiguous reference fails the full operation. The snapshot
carries no write authority and its scope does not identify file generations at
a reused path. There is no split/merge identity policy in this slice.

## One external subassembly

Use `assembly reference-snapshot --nested` or the SDK option `nested=True`
when the active root has one external subassembly occurrence and that
subassembly has two immediate distinct occurrences of the same source part.
Open the source, subassembly and root resolved and read-only, leaving the
root active. All three saved documents must have one configuration.

```powershell
swcli assembly reference-snapshot --nested --document d-root01 --json > nested-snapshot.json
swcli assembly reference-compare --document d-root02 --reference-file nested-snapshot.json --json
```

The nested token `swasm2.` includes the exact subassembly occurrence reference
in the root document, plus the subassembly path and configuration in
`reference_scope`. Compare reads the token version and checks each leaf's
native parent and the resolved subassembly occurrence before resolving leaf
or member references. Result observations also carry the subassembly's
update stamp. Existing top-level snapshots retain their `swasm1.` form.
Write operations, deeper hierarchies and multiple configurations are outside
the bounded scope.

The private 2026-12-01 Windows proof used scripts from `50a32b0` and the exact
`acfdce8` CI wheel (run `46543491160`, artifact `15437073645`). The two
owned processes both exited normally. The preparation process produced the
four saved fixtures and recorded four actual read-only opens. The independent
proof recorded ten actual read-only opens, six faces and twelve edges per
instance, and rejected the component, face and edge swaps, the byte-identical
root at another path, wrong subassembly and source paths, and native
suppression state `0`. All four fixture hashes matched before and after
proof. The guest-exported originals ZIP SHA-256 is
`391070040459da72c735231f9211bbe79e2ecd5f121a6dc5d411471f2118447f`.
The package's first proof launch stopped at its manifest before starting
SOLIDWORKS. A new extraction of the exact bundle ran the proof using the
same fixture hashes. Installed public CLI/daemon acceptance of the nested
candidate is pending.

## Windows native gate

Install the exact candidate package in the owned Windows proof environment.
Run the targeted launcher in a fresh proof directory.

```powershell
$env:GITHUB_SHA = (git rev-parse HEAD)
python scripts/ci/run-topology-targeted.py --assembly-context --output-dir C:\swcli-proof\same-source-001
```

The gate creates one box part and inserts the same saved source twice with
distinct placements. It checks the actual resolved read-only open receipts in
source-then-assembly order, then compares after closing both documents and
reopening them. It saves independent wrong-instance, wrong-face and wrong-edge
snapshots and expects the exact native ownership rejection on the reopened
assembly. CLI, SDK and MCP compare results, final file digests, and first error
and cleanup receipts remain under the output directory.

The original CI wheel for `37188c3` passed this targeted gate on 2026-12-01.
The native run verified direct `IComponent2` reference round trips, complete
face and edge ownership after a resolved read-only reopen, and all three
same-source swap refusals. Both saved fixture hashes were unchanged. The
[native evidence index](../evidence/topology-references/assembly-context-windows-20261201.json)
records the exact tested wheel, archived native receipts, and both process exit
codes. The run preceded integration and covers the fixture and host listed in
the index.

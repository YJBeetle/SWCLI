# Private one-level nested reference proof

The accepted top-level assembly gate does not exercise an occurrence under a
subassembly. This probe tests that context under SOLIDWORKS 2025 SP5 (33.5.0).
It uses a saved single-configuration root assembly with one external
subassembly occurrence. The referenced subassembly has one configuration
and two distinct immediate occurrences of one external single-configuration
part. The fixture part is a one-solid box with six faces and twelve edges.

The root assembly's top-level census yields the parent occurrence.
`IComponent2.GetChildren` enumerates its immediate leaves, and each leaf's
`GetParent` must match the exact parent in the root context. The probe reads
`GetSuppression2` before dereferencing each occurrence or walking its
children. Resolved states 2 and 3 are accepted. States 0, 1 and 4 retain their
native values in the refusal, while unknown, mismatched-ID and virtual or
SpeedPak states reject the observation. The installed type libraries provide
the function signatures and suppression enum evidence.
[GetChildren](https://help.solidworks.com/2023/English/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.IComponent2~GetChildren.html),
[GetParent](https://help.solidworks.com/2024/English/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.IComponent2~GetParent.html),
[suppression states](https://help.solidworks.com/2025/english/api/swconst/SolidWorks.Interop.swconst~SolidWorks.Interop.swconst.swComponentSuppressionState_e.html?id=2.10.1.166)

The probe captures the parent's and both leaves' persistent references through
the root assembly's `IModelDocExtension`. For each shared source member it
tests `GetCorresponding` on the root-context leaf and requires the complete
face and edge correspondence, exact body membership, and exact
`IEntity.GetComponent` owner after typed resolution. The same ancestor and
leaf ownership checks run after a close and actual resolved read-only reopen.
Actual paths and exact referenced configurations are checked at all three
document boundaries. Identity comes from the installed native interfaces.
[GetCorresponding](https://help.solidworks.com/2019/English/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.IComponent2~GetCorresponding.html),
[GetComponent](https://help.solidworks.com/2023/english/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.IEntity~GetComponent.html)

## Windows inputs and invocation

Use four saved disposable files with distinct basenames. Prepare them before
starting the read-only proof and close the preparation host.

1. `box.SLDPRT` is one rectangular extrusion in a single configuration.
2. `nested-child.SLDASM` inserts that exact saved part twice at distinct
   positions in the same configuration.
3. `nested-root.SLDASM` inserts the saved child once as an external
   subassembly, with no other top-level occurrences.
4. `nested-suppressed.SLDASM` is a separate saved root with that only
   subassembly occurrence suppressed. Its active configuration name matches
   the positive root. Close it after saving the actual suppression state.

Prepare the exact candidate Python environment with the installed SWCLI
package and point `--swconst` at the SOLIDWORKS installation's library.
Run in the assigned idle Windows Console with a new evidence directory.

```powershell
$env:GITHUB_SHA = (git rev-parse HEAD)
python -I scripts/ci/verify-topology-nested-context.py --source C:\fixtures\box.SLDPRT --subassembly C:\fixtures\nested-child.SLDASM --root C:\fixtures\nested-root.SLDASM --suppressed-root C:\fixtures\nested-suppressed.SLDASM --swconst 'C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\swconst.tlb' --output-dir C:\swcli-proof\nested-context-001
```

The worker opens the part, child, then root and closes the catalog before
reopening them. It exchanges the two leaves' component references and then
one face and one edge independently. Each must fail the native owner check.
It also tests a byte-identical root at another path, deliberately wrong
subassembly and source paths in the stored scope, and the saved suppressed
root. For the suppressed control only the stored root path is adjusted.
Success requires the observed parent suppression state to be exactly 0
before any stored-reference resolution. Fixture hashes and control outcomes
are retained in the report. The worker makes no CAD writes.

The supervisor retains `report.json`, `trace.jsonl`, the full worker stdout
and stderr, and the worker exit receipt. The owned-host harness preserves
the first error and separate cleanup errors. A supervisor timeout does not
confirm CAD cleanup or initiate a retry.

This private diagnostic leaves the shipped CLI, SDK and MCP unchanged.
Deeper assemblies, in-context editing, topology splits/merges and same-path
file-generation replacement are outside the probe. The nested native API
behavior remains pending the assigned Windows window.

# Circular detail native acceptance on Windows

The installed SWCLI at commit `0f866d19d15420c9faa476a94f374c450c05f927` passed one circular-detail case on Console 1 with SOLIDWORKS 2025 revision 33.5.0, Simplified Chinese. The case used the installed GB template, one third-angle A4 sheet, and a 40 × 30 × 10 mm rectangular extrusion. Its front view had scale 2:1.

## Native results and PDF review

- The stale update-stamp request was rejected. The valid request created one detail from the exact named front view, whose native type was 7. The parent sketch circle had center (20 mm, 15 mm) and radius 5 mm. The child was labeled A and had scale 1:1. Create request `321517e8-e797-48fc-961b-8ee17a6d32b3`. [Acceptance receipt](raw/drawing-detail-0f866d1.json)
- The candidate saved the drawing, closed it, and reopened it as a new document. SOLIDWORKS reported four resolved views and actual read-only mode. The subsequent read returned identical detail and view evidence, with the drawing still clean. The gate verified that the part and drawing hashes remained unchanged between native save and closeout. [Saved drawing](detail-fixture.SLDDRW) · [Referenced part](detail-fixture.SLDPRT)
- Visual review of the exported page confirmed that the parent circle A surrounds the top-right corner and that the separate detail shows the corresponding clipped corner with an A label and explicit 1:1 scale. [Original PDF](detail-fixture.PDF) · [Reviewed page render](detail-fixture-sheet.png)
- After the gate, the document catalog was empty. The test daemon stopped, SOLIDWORKS exited, and the VM returned to stopped with Pause idle on. [Final document catalog](final-documents.json) · [Daemon exit receipt](stop.json)

## First-error chain

| Candidate | First unexpected failure | Mutation | Receipt |
| --- | --- | --- | --- |
| `bf94582` | The front view had the expected name and identity rotation. The type-6-only guard rejected it before reporting the native numeric type. | Unattempted | [Original receipt](raw/drawing-detail-bf94582.json) |
| `7ccabd5` | The candidate observed type 7 and passed the parent-view guard. The active-sketch guard then rejected the ordinary sheet sketch. | Unattempted | [Original receipt](raw/drawing-detail-7ccabd5.json) |
| `17cb000` | Native creation produced the expected circle and scale. The placement assertion directly compared the view origin with the requested circle center. | Attempted, child observed | [Original receipt](raw/drawing-detail-17cb000.json) |
| `0f866d1` | The placement check projected the circle center in the native 1:1 front frame and used a 0.2 mm per-axis tolerance. The gate and PDF review passed. | One verified creation | [Original receipt](raw/drawing-detail-0f866d1.json) |

Each attempt used a fresh guest directory. The native and PDF fixtures are copied byte-for-byte from the successful run. The initial failed-run fixtures and native-call logs remain in the corresponding local candidate evidence directories. [SHA-256 manifest](SHA256SUMS)

## Integration provenance

Integration merge `fb488c4d7f36493d1be2f7eb186bd9068a86388f` has fixed-distance candidate `6d26efb746e9615064282a3d03f23a0cbec2a970` and native-accepted detail `0f866d19d15420c9faa476a94f374c450c05f927` as parents. The distance candidate descends from the BOM-bearing commit `fc057d05458dd06a522a1e10185a77d367c34eff`. Remote `main` advanced to `6d26efb` before submission of the integration candidate.

Git comparisons verified byte identity against the tested detail commit for the native detail host, its standard-view and layout helpers, and the detail gate with its two imported gate scripts. Integration combines the CLI, daemon and schemas and regenerates the SDK. This evidence applies to the original installed native candidate. The integration commit is checked separately by portable CI.

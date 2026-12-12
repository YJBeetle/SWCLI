# Public modeling and sheet navigation on Windows

[Run 48975371637](https://github.com/YJBeetle/SWCLI/actions/runs/48975371637)
tested commit `70ee250540f7d082125b65bdcf2a051fe5d55940` on Windows with
SOLIDWORKS 2025 SP5 (33.5.0). The only change from integration commit
`ec019bbdb7674325264a57eb0835282b3150ccbf` was a temporary workflow step
and its artifact upload. All 205 package files in the wheel matched the
integration checkout. The cases used generated documents only.

| Case | Observations after native verification |
| --- | --- |
| [Through-hole center](circle-position.md) | CLI created X and Y dimensions at (4, 5) mm. SDK moved X to 8 and MCP moved Y to 7. After saving and reopening read-only, all three recovered (8, 7) and Ø6 mm. The solid centroid was (−0.193044, −0.168914, 5) mm. A stale stamp, edge contact at X = 17 and a read-only edit were rejected. |
| [Horizontal capsule](../design/mixed-contour-sketch.md) | CLI created the profile for a 10 mm boss, SDK for a 5 mm blind cut, and MCP for a translated, smaller boss. Reopened volumes were 2785.398163, 10607.300918 and 1242.743339 mm³ respectively. All three reopened with zero API errors and warnings. The stale request created no segments. |
| [Drawing sheets](../design/assembly-drawing-next.md) | The fixture retained Sheet1, 定位-2, Review-3 in order. CLI switched from 定位-2 to Review-3, MCP requested the already active sheet, SDK restored 定位-2. Wrong stamp and wrong current sheet were refused. The file digest stayed unchanged. |
| Private concentric controls | Two assemblies used the same cylinder file. Signed axis dot products were +1 and −1 and radial offsets were zero. After closing and reopening, the original face and mate references resolved again. The stale stamp and swapped component controls were rejected. No public anti-aligned concentric operation is enabled. |

The three public probes used separate hidden daemons. Matched begin/end
records showed four dimension writes, twelve segment creations and two sheet
activations for the corresponding request IDs. Each daemon and its held CAD
process exited naturally with code 0. Both fixture harnesses and their CAD
processes also exited 0. Reopens occurred in the same CAD process per case.

## Evidence

- Native cases archive 16618241586 SHA-256 `93a70d458e5201d44f98df413b6dd55b5f15d05f9926978defebb63903121247`
- Distribution archive 16617416026 SHA-256 `4bfa9a6012a7c71f3ec34bcca1d00826b1fc1d9f2b389005e94dd80a05024de2`
- Installed wheel SHA-256 `2c5bb7bf9638371abadf0894e6d7fb92acbb40f457f9c9a4b327a6e19ee0b5db`

Check the ZIP digests before extracting. Compare results.txt with each
report.json, the fixture exit.json files, CLI exit and response files, SDK
responses, MCP text and structured content, daemon.stderr native events and
the saved file digests. The [earlier private run](next-native-2026-12-12.md)
documents initial calibration separately.

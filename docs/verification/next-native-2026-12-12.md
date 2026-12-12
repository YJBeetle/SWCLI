# Windows x64 candidate checks, 2026-12-12

[Run 48961870504](https://github.com/YJBeetle/SWCLI/actions/runs/48961870504)
tested a59d68afc0d40fc8f7b33f314c5cdfca1eea062b on hosted Windows
with SOLIDWORKS 2025 SP5 (33.5.0). The four checks ran serially on new
documents before the regular visible and hidden suites. All four retained CAD
process handles recorded exit 0. The temporary dispatch step is excluded from
integration. The candidate wheel uses the development checkout's existing
version number. It does not replace the v0.2.10 release.

| Check | Observed result |
| --- | --- |
| verify-circle-position.py | A 6 mm through-hole moved from (4,5) to (8,5) to (8,7) mm. Reopening read-only recovered both driving coordinates and the diameter. The final volume was 11717.256661 mm³. |
| verify-next-native.py --generate contour | Two lines and two semicircles formed a closed front-plane profile. A 10 mm extrusion measured 2785.398163 mm³ before and after read-only reopen. |
| verify-next-native.py --generate drawing | One sheet and three sheets retained their order. The second sheet 定位-2 stayed active. The observer rejected writable documents and stale stamps. |
| verify-cli-batch.py | The installed CLI added and saved a property. An intentional value conflict stopped step 3. Three requests reached the daemon, step 4 stayed unsent, and a read-only reopen recovered the saved value. The batch command returned 1 as expected and the verifier returned 0. |

The circle, contour and sheet probes are private. Only the batch command
extends the public CLI. Reopens used the same CAD process. These checks do
not cover arbitrary sketch edits, existing customer drawings, assembly mate
changes or background sheet selection.

[First run 48959362159](https://github.com/YJBeetle/SWCLI/actions/runs/48959362159)
rejected the three-sheet fixture because it was already modified at read-only
open. Rebuilding each generated sheet before saving yielded a clean reopen.
The original guard remains in place. No source file was resaved to clear a flag.

## Evidence

- Native archive 16615745100 SHA-256 `e5ee3394b467a7ad87ad4745dea7b55e8e2686f7acdac9616b3bfe9266d2deac`
- Distribution archive 16611438617 SHA-256 `08e5c0e18207b51d75481f32b961c220c66c59f9d3823b9765fbbff0f4c86c9b`
- Installed candidate wheel SHA-256 `aae20976ed486a68300a1c45fd9fabefea34d7bf2d82a9a2f8ac777c4d2f0137`

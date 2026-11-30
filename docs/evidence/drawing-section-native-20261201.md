# Straight A-A drawing section on SOLIDWORKS 2025

The installed CLI at `5bf2798b148398409cc6f1d18ecb886f677d527f` passed the Windows gate on Console 1 with SOLIDWORKS 2025 revision 33.5.0, Simplified Chinese. The fixture was one 40 × 30 × 10 mm rectangular extrusion on an A4 third-angle sheet using the installed GB template. The scope was one full vertical section of its exact named front view.

## Native results

- The stale stamp request was refused. The valid request `af5680ea-8717-4d8c-9d21-830be22ddf9a` created one section, bound to the exact parent and referenced configuration. The parent's `GetSectionLineInfo2` recorded one line and one segment with endpoints (0, −20, 0) and (0, +20, 0) mm. The independent `IDrSection.GetLineInfo` returned 12 numbers, including both outer endpoints and two intermediate endpoints. The section was centered at (222.75, 157.5) mm on the sheet at 2:1.
- Native Save As completed. Request `2d77f2a1-f740-4a9e-ae50-2c8d809839bf` opened a new document handle and reported four resolved views, actual read-only mode, and a clean document. Read request `36c45ae4-641d-4a23-9102-ee1f5e8b3243` returned matching geometry, both raw line arrays, and parent and source binding. The drawing stayed clean, and the gate verified unchanged native file bytes through closeout.
- Manual PDF review of the rendered page confirmed two A labels and two right-facing arrows on the vertical cut, plus a separate A-A rectangle filled with diagonal section hatching. The GB template renders the cut indication as two end segments outside the front view.
- The final catalog was empty, the daemon and SOLIDWORKS exited, and Windows was returned stopped with Pause idle on.

## First-error chain

| Candidate | First unexpected failure | Native state |
| --- | --- | --- |
| `313091f730df5b8cda0bf0a48992c1c95c57b5cc` | `Select4` rejected a null selection parameter with `DISP_E_TYPEMISMATCH`, request `d4dab12e-8b52-42d3-817c-f9c4953ecf62`. | Line created and endpoints verified. Section creation had yet to run. |
| `1b34d339a809c9ec36414f444e9dc8000b36b1a6` | The two-vertex check misread the native line array, request `40f0b6e9-f414-4109-9812-0a0b6aac95bc`. | Section created using native selection data. Parent binding and placement were observed. |
| `5bf2798b148398409cc6f1d18ecb886f677d527f` | Gate and manual PDF review passed. The final candidate derives the segment endpoints from the parent view and preserves both native arrays. | One verified section, saved and reopened read-only. |

Each attempt used a fresh guest directory. The first attempt used the wheel from [GitHub Actions run 46530960784](https://github.com/YJBeetle/SWCLI/actions/runs/46530960784), SHA-256 `439755e6662951c4998696e0be1db82f23ee1499db287cc43acce42abcf1af15`. The passing attempt used the locally built wheel, SHA-256 `5e78d8f7ec9c7f2ebd630f952ffa6d15d13a21edbf7e6d50e140eaa9e7399ee6`. Both were hash-verified in the guest.

## Local evidence index

Files are retained in the local SWCLI worktree evidence directories `drawing-section-candidate-<revision>/windows-native/`. Each directory contains its fixture, gate receipt, event journal, native trace and closeout records. The repository records the checksums and summary.

| Revision | Relative path | SHA-256 |
| --- | --- | --- |
| `313091f` | `case-01/drawing-section.json` | `ec8051325fad8abd419728a5eccf445ca42642d1112d99486acb211c21a6dd70` |
| `313091f` | `case-01/section-fixture.SLDPRT` | `1e7ee3489db9051c735097360da4f6961d2cf8d1c3d2e125c55b66f2d2683fdd` |
| `1b34d33` | `case-01/drawing-section.json` | `97e505833559d7080c6aaf07b07b5ea504856c49c154c50311e695b6c6cdbc56` |
| `1b34d33` | `case-01/section-fixture.SLDPRT` | `137b77e05544063b0f5c6adb905ba3f001fb8502cdec18d233c17a48e97975ae` |
| `5bf2798` | `case-01/drawing-section.json` | `1d08e2d7699d7def1ad0f8647f997189c56cee2e141c3afea74b293461237ec3` |
| `5bf2798` | `case-01/section-fixture.SLDPRT` | `dd30e5b6b070f0cb72d371980c6660f5e9bff149498dcf370166595af815ebbf` |
| `5bf2798` | `case-01/section-fixture.SLDDRW` | `bc20d7a55e4afe5039ea3b8815518b4640c48c5a92b60ab6c3da254c8a321c80` |
| `5bf2798` | `case-01/section-fixture.PDF` | `3b98d00a1619fc33846a7f3633da8d7b01dc9b9bdb8c0a5f2955ec1e0e602474` |
| `5bf2798` | `section-fixture-sheet.png` | `e8235f61fa403f16082ad1b3b65bb0294233f4afcd43ea856abed78d91f49f96` |

The integration uses `31ad1bc80e4694fd0144f23470f0c001e18ddae0` as the main baseline. Its drawing host, section gate and their shared drawing helpers match the passing native candidate byte-for-byte. Existing BOM host and gate files match the baseline byte-for-byte. The existing circular detail remains the default case of the shared gate.

# Circular drawing detail first slice

The write operation is `drawing.detail-create`. It takes an explicit drawing ID, live lease, update stamp, sheet name, exact parent view name, absolute Windows source model path, exact referenced configuration and one uppercase callout letter. It accepts a circle in the activated parent sketch frame and a circle-center position in sheet coordinates, both in millimeters. The initial scope is one A4 sheet with three verified standard views, a standard front parent, one circular detail and 1:1 detail scale. The placement check allows 0.2 mm per sheet axis against the transformed circle center. The operation leaves the drawing dirty for a separate native save.

The read operation is `drawing.detail`. It takes the same drawing, sheet, parent, source path, configuration and letter selectors plus an update stamp. It observes the detail without activating the drawing or requesting a write lease. Its evidence includes the native detail circle profile in parent sketch meters and the child view scale, outline, transform and placement in sheet meters.

Both operations are available through the matching typed CLI commands and generated SDK methods. MCP discovers them through `capabilities` and invokes them through `execute`. A failed write can report that native mutation was attempted and may have changed the drawing. Use the first error and observed views to inspect that drawing before choosing whether to save or discard it.

[SOLIDWORKS 2025 circular detail API example](https://help.solidworks.com/2025/english/api/sldworksapi/Create_Detail_Circle_and_Detail_View_Example_VB.htm)

## Windows acceptance

Run on an already-started, idle SOLIDWORKS 2025 daemon with an empty document catalog. Use a fresh output directory that the Python runner and Windows daemon both can access. Install the candidate SWCLI in the runner's Python environment and run from the candidate source tree. Supply the calibrated A4 drawing template.

```powershell
python scripts/ci/verify-drawing-detail.py --output-dir C:\acceptance\drawing-detail-01 --drawing-template C:\fixtures\A4-ISO.drwdot --cli-command C:\tools\sw-cli.exe --endpoint 127.0.0.1:18495
```

Use the daemon's actual endpoint if it differs. For a mapped output directory, set `--host-output-dir` to the Windows view of the same path. Budget approximately 5–10 minutes on a warm Windows VM, including the PDF check. The gate performs one create attempt, with a 30-second default request timeout and checkpoints in `drawing-detail.json`.

Keep the JSON, SLDPRT, SLDDRW and PDF. The gate verifies a stale stamp rejection before the valid write, the circle profile and child binding, native save, a fresh handle from explicit `--mode resolved --read-only` with native resolved and read-only observations and a clean document, the same drawing detail on reopen and unchanged source/drawing file hashes after the read-only phase. The automated PDF stage validates the export artifact. For independent visual acceptance, verify in the PDF that the parent callout A surrounds the upper-right corner of the rectangular fixture and that the 1:1 detail shows the clipped corner at the empty sheet location with the corresponding A label. Attach the PDF or a screenshot and record the outcome with the JSON. On failure, capture the first failed event and its native trace before doing further diagnosis.

## Parent type follow-up

On SOLIDWORKS 2025 revision 33.5.0, candidate `bf94582` created the three standard views and correctly rejected a stale stamp. The valid-stamp attempt resolved the front view by exact name and recorded its identity orientation but failed the `IView.Type == 6` check before native mutation. The failed receipt did not report the numeric type.

The revised guard accepts standard and named model views as described by `swDrawingViewTypes_e`. It also requires the native base-view query to return no parent, and still checks the exact source, configuration, front transform, and standard layout before mutation. Create and read receipts include the observed parent type. Acceptance compares it after the explicit read-only reopen.

[SOLIDWORKS 2025 drawing view types](https://help.solidworks.com/2025/english/api/swconst/SolidWorks.Interop.swconst~SolidWorks.Interop.swconst.swDrawingViewTypes_e.html?id=2.10.1.311) · [SOLIDWORKS base-view API example](https://help.solidworks.com/2022/english/api/sldworksapi/get_base_views_example_vb.htm)

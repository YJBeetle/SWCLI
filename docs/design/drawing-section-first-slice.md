# Straight A-A drawing section candidate

`drawing section-create` adds one A-A section to the exact standard front view of a saved, clean part on a single A4 drawing sheet. The drawing must have a verified three-view standard layout. Specify the sheet, parent name, absolute model path, referenced configuration, drawing handle, current update stamp and active lease. `--parent-sketch-line-y-mm START_Y END_Y` sets the endpoints of the vertical line at parent sketch X=0. Its endpoints must straddle the origin and extend beyond the parent outline after applying the parent view transform. `--position-mm X Y` specifies the requested center in sheet millimeters.

The worker selects only the newly created line before calling `CreateSectionViewAt5` for a full, unaligned cut. It verifies both directions of the native parent-child binding, the source identity, a single vertical section line, side-facing orientation and an in-sheet, non-overlapping outline. The initial placement check allows 0.2 mm per sheet axis on the section outline center. `drawing section` reads the child and native line vertices with explicit drawing, sheet, parent, source, configuration, label and stamp. The six native XYZ values come from the sole segment in the parent view’s `GetSectionLineInfo2` array. The Windows PDF review verifies where those vertices render on the parent. Partial modification receipts survive worker postflight failures. A separate native save is required.

[SOLIDWORKS 2025 section example](https://help.solidworks.com/2025/english/api/sldworksapi/Create_Section_View_and_Get_Some_Data_Example_VBNET.htm) · [Section options](https://help.solidworks.com/2025/english/api/swconst/SolidWorks.Interop.swconst~SolidWorks.Interop.swconst.swCreateSectionViewAtOptions_e.html?id=2.10.1.209) · [Selection and placement contract](https://help.solidworks.com/2023/English/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.IDrawingDoc~CreateSectionViewAt5.html)

## Windows acceptance

Run on a clean SOLIDWORKS 2025 daemon using CLI and daemon from the same candidate. Use the calibrated A4 template and a fresh output directory.

```powershell
python scripts/ci/verify-drawing-detail.py --derived-view section --output-dir C:\acceptance\section-01 --drawing-template "C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\data\templates\gb.drwdot" --cli-command C:\tools\swcli.exe --endpoint 127.0.0.1:18495
```

The gate creates a 40 × 30 × 10 mm extrusion, inserts standard views, checks the stale stamp refusal, and creates one section from a vertical line at X=0 between Y=-20 mm and Y=+20 mm in the parent sketch. It saves the drawing and checks a fresh resolved, actually read-only reopen and equal native section evidence. It exports the PDF and verifies source and drawing bytes through closeout.

Retain `drawing-section.json`, the event journal, SLDPRT, SLDDRW and PDF. Review the PDF independently for two A markers and section arrows on the front view, a single center cut through the part, and the separate A-A section with a hatched rectangular cut face. The automated gate checks the PDF artifact format. Keep the first failing receipt and native-call trace if any stage fails. Estimated runtime is 5–10 minutes on a warm Windows VM including visual review. Native execution and PDF review are pending.

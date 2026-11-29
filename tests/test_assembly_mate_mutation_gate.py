"""Portable checks for the synthetic edit/delete ticket and analytic faces."""
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from swcli import cli

CI = Path(__file__).resolve().parents[1] / "scripts" / "ci"
spec = importlib.util.spec_from_file_location("assembly_mate_mutation_gate", CI / "verify-assembly-mates-public.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
mutation = gate.mutation


class AssemblyMateMutationGateTests(unittest.TestCase):
    def test_recipe_pin_refuses_a_different_hole_offset(self):
        with TemporaryDirectory() as tmp:
            packet = Path(tmp)
            file = packet/"packet.json"
            data = dict(case="edit-concentric", fixtures={}, configuration="generated", admission_only=False,
                        write_authorized=True, budgets_seconds=dict(native=600,group=1800,outer=1840),
                        files={},fixture_recipe=mutation.RECIPE)
            file.write_text(json.dumps(data))
            args = SimpleNamespace(case="edit-concentric", packet=packet, packet_sha=gate.digest(file))
            self.assertEqual(gate.plan(args), data)
            file.write_text(json.dumps(dict(data,fixture_recipe=dict(mutation.RECIPE,hole_centers_x_mm=[0,3]))))
            args.packet_sha = gate.digest(file)
            with self.assertRaisesRegex(RuntimeError,"recipe differs"):
                gate.plan(args)

    def test_distinct_analytic_targets_and_strict_source_flags(self):
        source = "fixture.SLDPRT"
        shape = []
        for i,z in enumerate((0,10)):
            shape.append(dict(index=i,exact_native_owner=True,geometry=dict(surface_kind="plane",
                surface_geometry=dict(plane=dict(point_mm=[0,0,z],surface_normal=[0,0,1])))))
        for i,(x,r) in enumerate(((0,8),(-3,1.25),(3,1.25)),2):
            shape.append(dict(index=i,exact_native_owner=True,geometry=dict(surface_kind="cylinder",
                surface_geometry=dict(cylinder=dict(radius_mm=r,axis_point_mm=[x,0,0],axis_direction=[0,0,1])))))
        census = dict(components=[dict(fixed=fixed,faces=shape,source_state=dict(
            path=source,readonly=True,modified=False,view_only=False)) for fixed in (True,False)])
        self.assertEqual(mutation._target_faces(census,source,"coincident",False),[0,0])
        self.assertEqual(mutation._target_faces(census,source,"coincident",True),[1,1])
        self.assertEqual(mutation._target_faces(census,source,"concentric",False),[3,3])
        self.assertEqual(mutation._target_faces(census,source,"concentric",True),[3,4])
        census["components"][0]["source_state"]["readonly"]=False
        with self.assertRaisesRegex(RuntimeError,"readonly"):
            mutation._target_faces(census,source,"concentric",True)

    def test_generated_part_recipe_uses_public_cli_arguments(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/mutation.SOURCE
            parser = cli.build_parser()
            doc = dict(document_id="d-000000")
            calls = []
            def route(label, argv, *, expected, operation, wire):
                self.assertEqual(cli._typed_operation(parser.parse_args([*argv, "--json"])),
                                 (operation, wire["parameters"], True, wire["document_id"],
                                  wire["expected_update_stamp"], wire["lease_id"]))
                calls.append(operation)
                if operation == "document.save-as":
                    path.write_bytes(b"synthetic")
                return dict(document=doc, sketch=dict(sketch_id="s-000000"),
                            api_saved=True,save_errors=0,save_warnings=0)
            run = SimpleNamespace(cli=route,close=lambda label, document: self.assertEqual(document,doc))
            mutation._make_source(run,path)
            self.assertEqual(calls.count("sketch.circle"),3)
            self.assertEqual(calls.count("feature.cut-extrude"),2)
            self.assertEqual(calls.count("document.save-as"),1)

    def test_original_trace_rejects_delete_on_wrong_request(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            report=dict(case="delete-concentric", requests={label:label for label in (
                "recipe-part-save","recipe-assembly-save","baseline-create-coincident","baseline-create-concentric",
                "baseline-save-coincident","baseline-save-concentric","wrong-mate","wrong-stamp","stale-snapshot",
                "mutate","mutation-targets","list-reopened","save-mutation")})
            calls = []
            def put(stage,call,*labels):
                calls.extend(dict(event="swcli.native-call",stage=stage,call=call,request_id=label,phase=phase)
                             for label in labels for phase in ("begin","end"))
            baseline=("baseline-create-coincident","baseline-create-concentric")
            put("native-save-as","IModelDocExtension.SaveAs3","recipe-part-save","recipe-assembly-save")
            put("assembly-mates","CreateMateData",*baseline)
            put("assembly-mates","CreateMate",*baseline)
            put("assembly-mate-mutation","IFeature.Select2","mutate")
            put("assembly-mate-mutation","Assembly.ActiveDoc-IsSame(target)","mutate")
            put("assembly-mate-mutation","IModelDocExtension.DeleteSelection2","mutate")
            put("assembly-mates","EditRebuild3",*baseline,"mutate")
            put("document-save","ModelDoc2.Save3","baseline-save-coincident","baseline-save-concentric","save-mutation")
            trace=root/"daemon.stderr"
            trace.write_text("".join(json.dumps(row)+"\n" for row in calls))
            self.assertEqual(mutation.audit_trace(root,report)["mutation_calls"],1)
            trace.write_text("".join(json.dumps(row)+"\n" for row in calls
                                     if row["call"]!="Assembly.ActiveDoc-IsSame(target)"))
            with self.assertRaisesRegex(RuntimeError,"active identity"):
                mutation.audit_trace(root,report)
            for row in calls:
                if row["call"]=="IModelDocExtension.DeleteSelection2":
                    row["request_id"]="wrong-mate"
            trace.write_text("".join(json.dumps(row)+"\n" for row in calls))
            with self.assertRaisesRegex(RuntimeError,"unexpected write"):
                mutation.audit_trace(root,report)

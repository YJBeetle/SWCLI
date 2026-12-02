"""Portable tests for isolated GB fixture wiring; no CAD or template mutation."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('annotation_fixture_preparer',ROOT/'scripts/ci/prepare-annotation-fixtures.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)

class StandardsFixtureTemplates(unittest.TestCase):
    def run_creation(self, kind, explicit):
        creator='create_part_windows_with_handle' if kind=='part' else 'create_assembly_windows_with_handle'
        seen=[];case={};app=object()
        def create(**kwargs):
            seen.append(kwargs)
            return {'ok':True,'template':{'path':str(explicit) if explicit else 'fallback'}}, object()
        options={'part_template':explicit if kind=='part' else None,
                 'assembly_template':explicit if kind=='assembly' else None}
        with patch.object(fixture,creator,side_effect=create), patch.object(fixture,'_com_value',side_effect=RuntimeError('stop after creation')):
            with self.assertRaisesRegex(RuntimeError,'stop after creation'):
                fixture.prepare_case(app,Path('/unused'),None,None,None,lambda label,fn:fn(),case,{}, {},
                                     profile_kind=kind,drawing_template=Path('/gb.drwdot'),**options)
        return seen[0],case,app
    def test_existing_default_model_creation_is_unchanged(self):
        for kind in ('part','assembly'):
            with self.subTest(kind=kind):
                args,case,app=self.run_creation(kind,None)
                self.assertEqual(args,{'app':app});self.assertNotIn('explicit_template',case)
    def test_each_exact_model_template_is_passed_and_recorded(self):
        for kind in ('part','assembly'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as d:
                selected=Path(d)/('gb_part.prtdot' if kind=='part' else 'gb_assembly.asmdot')
                args,case,app=self.run_creation(kind,selected)
                self.assertEqual(args,{'app':app,'template':str(selected)})
                self.assertEqual(case['explicit_template'],str(selected))
    def test_mismatched_template_retains_document_and_creation_for_cleanup(self):
        for kind in ('part','assembly'):
            with self.subTest(kind=kind):
                app=object();case={};live={};document=object()
                made={'ok':True,'template':{'path':'other'}}
                creator='create_part_windows_with_handle' if kind=='part' else 'create_assembly_windows_with_handle'
                options={'part_template':Path('/gb.prtdot') if kind=='part' else None,
                         'assembly_template':Path('/gb.asmdot') if kind=='assembly' else None}
                with patch.object(fixture,creator,return_value=(made,document)):
                    with self.assertRaisesRegex(Exception,'explicit standard fixture template differs'):
                        fixture.prepare_case(app,Path('/unused'),None,None,None,lambda label,fn:fn(),case,{},live,
                                             profile_kind=kind,drawing_template=Path('/gb.drwdot'),**options)
                self.assertIs(live['document'],document)
                self.assertIs(case['creation'],made)
                self.assertEqual(case['explicit_template'],str(options[kind+'_template']))
                self.assertFalse(case['success'])
    def test_standards_alone_receives_optional_alternate_directory(self):
        script=(ROOT/'scripts/ci/windows/smoke-solidworks.ps1').read_text()
        self.assertIn('$preferenceProfile -eq "standards" -and $StandardsFixtureDirectory',script)
        self.assertIn('--fixture-dir $preferenceFixtures --native-trace $daemonStderr',script)
        self.assertIn('--fixture-dir $AnnotationFixtureDirectory --native-trace $daemonStderr',script)
        workflow=(ROOT/'.github/workflows/ci.yml').read_text()
        self.assertIn('gate_support/document_property_templates.py',workflow)
        self.assertIn('--drawing-template $templates.drawing --part-template $templates.part --assembly-template $templates.assembly',workflow)
        self.assertIn('-StandardsFixtureDirectory "$env:SWCLI_SMOKE_ROOT\\standards-gb-fixtures"',workflow)

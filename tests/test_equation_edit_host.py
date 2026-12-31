import math
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock, patch

from swcli.hosts import windows_equation_edit as host


class EquationHostTests(unittest.TestCase):
    def setUp(self):
        self.config = "默认"
        self.old = '"1周长" = "D1@草图" * Pi'
        self.new = '"1周长" = "D2@草图" * Pi'
        self.data = dict(name="1周长", expected=self.old, expression=self.new,
                         configuration=self.config, expected_value=16*math.pi)
        self.rows = [dict(index=0, expression=self.old, value=10*math.pi,
                          configuration_option=2, global_variable=True)]
        self.setter = Mock(side_effect=self.update)
        self.manager = Obj(_oleobj_=Obj(InvokeTypes=self.setter), EvaluateAll=-1,
                           LinkToFile=False, GetDisabledEquationCount=0)
        self.doc = d = Obj(GetType=2, GetConfigurationNames=[self.config], GetUpdateStamp=1,
            GetSaveFlag=False, IsOpenedReadOnly=False, IsOpenedViewOnly=False, GetEditTargetComponent=None,
            GetPathName="test.sldasm", GetEquationMgr=self.manager, EditRebuild3=Mock(spec=[], return_value=True),
            ConfigurationManager=Obj(ActiveConfiguration=Obj(Name=self.config)),
            Extension=Obj(GetUserPreferenceInteger=lambda *_: 0),
            SketchManager=Obj(ActiveSketch=None), SelectionManager=Obj(GetSelectedObjectCount2=lambda _: 0),
            FeatureByName=lambda _: Obj(GetTypeName2="ProfileFeature", IsRolledBack=False),
            Parameter=lambda k: Obj(GetType=0, SystemValue=0.016, FullName=k+"@test"))
        d.GetEditTarget = d
        entry = Obj(document=d)
        self.ctx = Obj(entry=entry, app=Obj(IsSame=lambda a,b:int(a is b)), session_id="s",
                       document_id="d", lease_id="l", operation="document.set-equation", expected_update_stamp=1,
                       documents=Obj(resolve=lambda *a,**k:entry, is_active=lambda _:True, require_lease=lambda *a,**k:1))
        for key, replacement in (
            ("equations", lambda _: [dict(row) for row in self.rows]),
            ("_running_command", lambda _: dict(ui_active=False)),
            ("_healthy", lambda *_: None),
        ):
            manager = patch.object(host, key, replacement)
            manager.start()
            self.addCleanup(manager.stop)

    def update(self, *args):
        self.assertEqual(args[-2:], (0, self.new))
        self.rows[0].update(expression=self.new, value=16*math.pi)
        self.doc.GetUpdateStamp += 1
        self.doc.GetSaveFlag = True

    def test_replace(self):
        result = host.execute(self.ctx, self.data)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["before_equations"][0]["expression"], self.old)
        self.setter.assert_called_once()
        self.doc.EditRebuild3.assert_called_once_with()

    def test_refreshed_dispatch_still_requires_bidirectional_identity(self):
        self.ctx.operation = "document.equations"
        proxy = Obj(**vars(self.doc))
        def refresh(*args, **kwargs):
            self.ctx.entry.document = proxy
            return self.ctx.entry
        self.ctx.documents.resolve = refresh
        self.ctx.app.IsSame = lambda a, b: int(a is self.doc or a is b)
        self.assertFalse(host.execute(self.ctx, {})["ok"])
        self.ctx.entry.document = self.doc
        self.ctx.app.IsSame = lambda a, b: 1
        result = host.execute(self.ctx, {})
        self.assertTrue(result["ok"], result)

    def test_read_only(self):
        self.ctx.operation = "document.equations"
        self.doc.IsOpenedReadOnly = True
        result = host.execute(self.ctx, {})
        self.assertEqual(result["equations"], self.rows)
        self.setter.assert_not_called()

    def test_wrong_reference_and_conflict(self):
        for changes in (dict(expected="other"), dict(configuration="alt"), dict(expected_value=50),
                        dict(expression='"1周长" = "1周长" + 1')):
            self.assertFalse(host.execute(self.ctx, dict(self.data, **changes))["attempted"])
        for attr, value in (("GetEditTargetComponent", Obj(IsRoot=False)), ("IsOpenedReadOnly",True),
                            ("GetSaveFlag",True), ("GetConfigurationNames",["默认","alt"]),
                            ("GetUpdateStamp",2), ("Parameter",lambda _:None)):
            with patch.object(self.doc, attr, value):
                self.assertFalse(host.execute(self.ctx, self.data)["attempted"])
        self.rows.append(dict(self.rows[0], index=1, expression='"L" = "1周长"'))
        self.assertFalse(host.execute(self.ctx, self.data)["attempted"])
        self.setter.assert_not_called()

    def test_after_write_failure_is_uncertain(self):
        for attr, value in (("EvaluateAll",0), ("EvaluateAll",True)):
            with patch.object(self.manager, attr, value):
                result = host.execute(self.ctx, self.data)
                self.assertFalse(result["ok"])
                self.assertTrue(result["may_have_changed"], result)
                self.doc.GetSaveFlag = False
                self.doc.GetUpdateStamp = 1
                self.rows[0].update(expression=self.old, value=10*math.pi)
        self.doc.EditRebuild3.assert_not_called()

    def test_rebuild_failure(self):
        self.doc.EditRebuild3.return_value = False
        result = host.execute(self.ctx, self.data)
        self.assertFalse(result["ok"])
        self.assertTrue(result["attempted"])
        self.setter.assert_called_once()

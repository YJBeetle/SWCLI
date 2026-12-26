from types import SimpleNamespace as NS
from unittest import TestCase, mock

from swcli.hosts import windows_drawing_dimension as host


class Trial(TestCase):
    def setUp(self):
        for name, fn in (("_dispatch", lambda obj: obj), ("_get", getattr),
                         ("_same", lambda app, a, b: a is b)):
            patch = mock.patch.object(host, name, side_effect=fn)
            patch.start()
            self.addCleanup(patch.stop)
        self.edge, self.mapped = object(), object()
        self.part = NS(Extension=NS(GetCorrespondingEntity2=lambda obj: self.edge))
        self.count = 0
        self.view = NS(ReferencedDocument=self.part,
                       GetVisibleComponents=[NS(GetModelDoc2=self.part)],
                       GetVisibleEntities2=lambda c, k: [self.mapped],
                       GetCorrespondingEntity=lambda e: self.mapped,
                       SelectEntity=lambda e, a: self.select())
        self.manager = NS(GetSelectedObjectCount2=lambda mark: self.count,
                          GetSelectedObjectType3=lambda i, mark: 1,
                          GetSelectedObjectsDrawingView2=lambda i, mark: self.view,
                          GetSelectedObject6=lambda i, mark: self.mapped)
        self.display = NS(GetDimension2=lambda i: NS(SystemValue=.01), GetOverride=False,
                          GetAnnotation=NS(GetPosition=[.134, .091, 0.], GetAttachedEntities3=[self.mapped]))
        self.create = mock.Mock(return_value=self.display)
        self.drawing = NS(SelectionManager=self.manager, IsOpenedReadOnly=False,
                          ClearSelection2=lambda all_: setattr(self, "count", 0),
                          AddHorizontalDimension2=self.create)
        self.app = NS(GetUserPreferenceToggle=lambda k: False, Visible=False, RevisionNumber="33.5.0",
                      ActiveDoc=self.drawing, GetDocumentCount=2)
        self.receipt = {}

    def select(self):
        self.count = 1
        return True

    def write(self):
        return host._trial_horizontal_dimension(self.app, self.drawing, self.part,
                                                self.view, self.edge, self.receipt,
                                                insertion=(.137, .091, 0.), length=.01)

    def test_one_call_only(self):
        self.assertIs(self.write(), self.display)
        self.assertEqual(self.count, 0)
        self.assertTrue(self.receipt["attached"])
        with self.assertRaises(RuntimeError):
            self.write()
        self.create.assert_called_once_with(.137, .091, 0.)

    def test_prompt_enabled(self):
        self.app.GetUserPreferenceToggle = lambda k: True
        with self.assertRaises(RuntimeError):
            self.write()
        self.create.assert_not_called()

    def test_unowned_selection_left_alone(self):
        self.count = 2
        with self.assertRaises(RuntimeError):
            self.write()
        self.assertEqual(self.count, 2)
        self.create.assert_not_called()

    def test_wrong_view(self):
        self.manager.GetSelectedObjectsDrawingView2 = lambda i, m: object()
        with self.assertRaises(RuntimeError):
            self.write()
        self.assertEqual(self.count, 0)
        self.create.assert_not_called()

    def test_ambiguous_attachment(self):
        self.display.GetAnnotation.GetAttachedEntities3.append(object())
        with self.assertRaises(RuntimeError):
            self.write()
        self.assertTrue(self.receipt["creation_returned"])
        self.assertTrue(self.receipt["may_have_changed"])

    def test_preserves_first_error(self):
        self.create.side_effect = ValueError("unknown write")
        self.drawing.ClearSelection2 = mock.Mock(side_effect=RuntimeError("cleanup"))
        with self.assertRaisesRegex(ValueError, "unknown write"):
            self.write()
        self.assertEqual(self.receipt["cleanup_error"], "cleanup")
        self.assertTrue(self.receipt["attempted"])
        self.assertFalse(self.receipt["creation_returned"])

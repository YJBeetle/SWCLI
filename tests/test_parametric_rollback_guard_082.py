"""Rollback cleanup must not write after ownership is lost."""
from types import SimpleNamespace
from unittest import TestCase, mock

from swcli.hosts import windows_parametric_edits as edits
from swcli.parametric_edits import VARIABLES


class RollbackCleanupGuard(TestCase):
    def exercise(self, failure):
        fm = mock.Mock()
        fm.EditRollback.return_value = True
        doc = SimpleNamespace(GetType=1, IsOpenedReadOnly=False, IsOpenedViewOnly=False,
            SketchManager=SimpleNamespace(ActiveSketch=None), SelectionManager=mock.Mock(),
            FeatureManager=fm, GetEquationMgr=SimpleNamespace(GetDisabledEquationCount=0, LinkToFile=False))
        doc.SelectionManager.GetSelectedObjectCount2.return_value = 0
        entry = SimpleNamespace(document=doc)
        registry = mock.Mock()
        registry.resolve.return_value = entry
        registry.require_lease.return_value = object()
        registry.is_active.return_value = True
        registry.active_lease.return_value = {"lease_id": "l", "session_id": "s"}
        ctx = SimpleNamespace(app=object(), documents=registry, operation=VARIABLES, entry=entry,
            session_id='s', document_id='d', expected_update_stamp=8, lease_id='l')
        change = dict(name='width', expected='"width"=16', value=20)
        plan = dict(configuration='A', scope='all-configurations', changes=[change], restore_before_feature='Sketch')
        feature = dict(name='Sketch', kind='3DProfileFeature', index=0, rolled_back=True, suppressed=False)
        row = dict(expression=change['expected'], value=16, global_variable=True, configuration_option=2)
        start = dict(configuration='A', update_stamp=8, first_rolled_back_index=0, scope='rolled_back',
                     features=[feature], equations=[row])
        end = dict(start, scope='tree_end', first_rolled_back_index=None,
                   features=[dict(feature, rolled_back=False)])
        replies = [dict(ok=True, parametric=f, diagnostics=dict(truncated=False)) for f in (start, end, start)]
        def blocked(*args):
            if failure == 'foreign': registry.active_lease.return_value = {'lease_id': 'other', 'session_id': 'other'}
            if failure == 'other_session': registry.active_lease.return_value = {'lease_id': 'l', 'session_id': 'other'}
            if failure == 'inactive': registry.is_active.return_value = False
            if failure == 'expired': registry.active_lease.return_value = None
            if failure == 'binding': registry.resolve.return_value = object()
            raise ValueError('original preflight failure')
        with mock.patch.object(edits, 'state', return_value=('A', 8, False)), \
             mock.patch.object(edits, 'diagnose_active_windows_document', side_effect=replies), \
             mock.patch.object(edits, '_variable_curve_preflight', side_effect=blocked):
            result = edits.edit(ctx, plan)
        return result, fm

    def test_lost_ownership_never_restores(self):
        for failure in ('foreign', 'other_session', 'binding', 'inactive'):
            with self.subTest(failure=failure):
                result, fm = self.exercise(failure)
                self.assertFalse(result['ok'])
                self.assertTrue(result['attempted'] and result['may_have_changed'])
                self.assertFalse(result['restored'])
                self.assertEqual(result['error']['message'], 'original preflight failure')
                self.assertTrue(result['cleanup_errors'])
                self.assertEqual(fm.EditRollback.call_count, 1)

    def test_owned_or_expired_without_new_holder_still_restores(self):
        for failure in ('none', 'expired'):
            with self.subTest(failure=failure):
                result, fm = self.exercise(failure)
                self.assertFalse(result['ok'])
                self.assertTrue(result['restored'])
                self.assertFalse(result['cleanup_errors'])
                self.assertEqual(fm.EditRollback.call_count, 2)

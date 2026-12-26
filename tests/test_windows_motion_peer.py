import unittest
from types import SimpleNamespace
from unittest import mock

from swcli.hosts import windows_motion_peer as peer
from swcli.hosts import windows_assembly_motion as motion
from swcli.hosts.windows_assembly_target_observation import AssemblyTargetObservationError


class PeerObservationTests(unittest.TestCase):
    def setUp(self):
        self.fixed, self.moving = object(), object()
        self.states = ({}, {'path': '/fixed.SLDPRT', 'configuration': 'Default'}, {'path': '/moving.SLDPRT', 'configuration': 'Default'})
        self.items = [SimpleNamespace(native=SimpleNamespace(name=n), source=src,
                         facts={'name': n, 'fixed': i == 0, 'state': self.states[1 if i == 0 else 2],
                                'path': self.states[1 if i == 0 else 2]['path'], 'pose': [1]*16})
                      for i, (n, src) in enumerate((('fixed', self.fixed), ('moving', self.moving), ('peer', self.moving)))]
        self.names = ['fixed', 'moving', 'peer']
        self.patches = [
            mock.patch.object(peer.pose.mates, '_component', side_effect=lambda x: x),
            mock.patch.object(peer.pose.mates, '_mate_features', return_value=([], [])),
            mock.patch.object(peer.pose.mates, 'same', side_effect=lambda a, x, y: x is y),
            mock.patch.object(peer.pose.mates, 'read', side_effect=self.read),
            mock.patch.object(peer.pose.pose.profiles, 'rigid'),
            mock.patch.object(peer.pose, '_component_inputs', side_effect=self.inputs),
        ]
        for p in self.patches:
            p.start(); self.addCleanup(p.stop)

    def read(self, obj, name, *args):
        if name == 'GetComponents': return self.items
        if name == 'GetComponentCount': return len(self.items)
        if name == 'GetMates': return ()
        if name == 'IsSpeedPak': return False
        raise AssertionError(name)

    def inputs(self, app, native, name, max_faces):
        item = next(i for i in self.items if i.native is native)
        return {'source': item.source, 'state': item.facts['state']}

    def observe(self):
        return peer.observe(None, object(), self.fixed, self.moving, self.names, self.states, 128)

    def test_three_exact_sources_and_placements(self):
        self.assertEqual(self.observe(), self.items)
        self.items[2].facts['reference_sha256'] = 'abc'
        self.assertEqual(peer.placement(self.items[2])['name'], 'peer')
        self.assertEqual(peer.placement(self.items[2])['reference_sha256'], 'abc')

    def test_rejects_missing_extra_duplicate_and_foreign_peer(self):
        for mutate in ('missing', 'extra', 'duplicate', 'foreign', 'fixed_peer'):
            with self.subTest(mutate=mutate):
                original = list(self.items)
                item = self.items[2]
                facts = item.facts.copy(); source = item.source
                try:
                    if mutate == 'missing': self.items.pop()
                    if mutate == 'extra': self.items.append(self.items[0])
                    if mutate == 'duplicate': item.facts['name'] = 'moving'
                    if mutate == 'foreign': item.source = object()
                    if mutate == 'fixed_peer': item.facts['fixed'] = True
                    with self.assertRaises(AssemblyTargetObservationError): self.observe()
                finally:
                    self.items[:] = original; item.facts.clear(); item.facts.update(facts); item.source = source

    def test_rejects_mates_and_speedpak(self):
        for property_name, value in [('GetMates', (object(),)), ('IsSpeedPak', True)]:
            original = self.read
            with self.subTest(property_name=property_name), mock.patch.object(peer.pose.mates, 'read',
                    side_effect=lambda o, n, *a: value if n == property_name else original(o,n,*a)):
                with self.assertRaises(AssemblyTargetObservationError): self.observe()

    def test_rejects_global_mate_inventory(self):
        with mock.patch.object(peer.pose.mates, '_mate_features', return_value=([object()], [])):
            with self.assertRaises(AssemblyTargetObservationError): self.observe()

    def test_exception_rechecks_all_three_and_old_references(self):
        assembly, fixed, moving = object(), self.fixed, self.moving
        states = {assembly: {'update_stamp': 1, 'path': '/assembly.SLDASM'},
                  fixed: dict(self.states[1], update_stamp=2),
                  moving: dict(self.states[2], update_stamp=3)}
        items = self.items
        def source_inputs(app, native, name, limit, *, pairwise_limit):
            item = next(i for i in items if i.native is native)
            return {'source': item.source, 'state': states[item.source], 'source_body': object(), 'source_faces': []}
        census = [SimpleNamespace(body=object())]
        with mock.patch.object(motion, 'require_clean_readonly', side_effect=lambda d: states[d]), \
             mock.patch.object(motion.pose, 'require_active_assembly'), \
             mock.patch.object(motion.pose.mates, '_require_idle_edit'), \
             mock.patch.object(motion.windows_motion_peer, 'observe', return_value=items) as observed, \
             mock.patch.object(motion.pose, '_component_inputs', side_effect=source_inputs), \
             mock.patch.object(motion, 'confirm_enumerated_solid_faces', return_value=census), \
             mock.patch.object(motion.pose, '_check_refs', return_value=('a','b','c')) as refs, \
             mock.patch.object(motion.volume, '_mass', side_effect=RuntimeError('mass failure')):
            with self.assertRaisesRegex(RuntimeError, 'mass failure'):
                motion.scan_solids(None, assembly, fixed, [0], stamp=1, part_stamp=2,
                    moving_part=moving, moving_stamp=3, fixed_component='fixed',
                    moving_component='moving', peer_component='peer')
            self.assertEqual(observed.call_count, 2)
            self.assertEqual(refs.call_count, 2)
            self.assertEqual(refs.call_args.kwargs['previous'], ('a','b','c'))
            self.assertEqual(refs.call_args.args[2], items)

    def test_requires_three_distinct_names(self):
        self.names[2] = 'moving'
        with self.assertRaises(AssemblyTargetObservationError): self.observe()

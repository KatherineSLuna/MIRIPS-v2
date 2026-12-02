"""Fictional chart fixtures, bounded geometry and deterministic visual outputs."""
import unittest
from xml.etree import ElementTree
from app.demo_model import VIEWS, PALETTE, make_scene, validate_fixture


class DemoModelTests(unittest.TestCase):
    def test_fixture_balances_at_each_stage(self):
        self.assertEqual(9,len(validate_fixture()))
        self.assertTrue(all(validate_fixture().values()))

    def test_five_selection_views_are_available_without_candidate_results(self):
        self.assertEqual(5,len(set(VIEWS)))
        self.assertNotIn('Results',VIEWS)
        for name in ('Screening Overview','Exclusion reasons summary',
                     'Records by source','Screening progress by stage','Workflow summary'):
            self.assertIn(name,VIEWS)

    def test_scene_geometry_and_xml_at_supported_widths(self):
        for width in (680,920,1100):
            for view in VIEWS:
                s=make_scene(view,width)
                ElementTree.fromstring(s.svg())
                for item in s.items:
                    if item['kind']=='rect':
                        self.assertGreaterEqual(item['w'],0)
                        self.assertGreaterEqual(item['h'],0)
                        self.assertLessEqual(item['x']+item['w'],width)
                        self.assertLessEqual(item['y']+item['h'],s.height)
                    elif item['kind']=='text':
                        self.assertTrue(0<=item['x']<=width)
                        self.assertLess(item['y']+item['size']*1.35,s.height)

    def test_all_views_are_explicitly_fictional_and_reproducible(self):
        for view in VIEWS:
            scene=make_scene(view)
            self.assertEqual(scene,make_scene(view))
            labels=' '.join(i['text'] for i in scene.items if i['kind']=='text')
            self.assertIn('DEMONSTRATION',labels)
            self.assertIn('FICTIONAL DATA',labels)
            self.assertIn('IBM Plex Sans',scene.svg())

    def test_restrained_palette_only(self):
        self.assertEqual('#5F738C',PALETTE['slate'])
        for view in VIEWS:
            for item in make_scene(view).items:
                for role in ('fill','stroke','colour'):
                    if item.get(role):self.assertIn(item[role],PALETTE.values())

    def test_unknown_view_rejected(self):
        with self.assertRaises(ValueError):make_scene('unlabelled results')

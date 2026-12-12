"""Geometry acceptance tests: containment, spacing, determinism and topology."""
from dataclasses import replace
import math
from pathlib import Path
import random
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "LighteningLattice"))
from lib.engine import Config, Scene, Region, Cancelled, generate, make_domain
from lib import geometry as g
from lib.patterns import PATTERNS, make_cells
from lib.curves import compact_ring, circle_through
from lib.exporters import write_dxf, write_svg, write_report


def rectangle(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def cutter_paths(result):
    return [g.oriented(g.encode(path), index == 0)
            for component in result.holes for index, path in enumerate(component)]


def complex_scene():
    return Scene(
        Region([(0,0),(140,0),(140,90),(90,90),(90,65),(60,65),(60,90),(0,90)],
               [g.decode(g.disk((30,30), 5, 0.01))]),
        avoids=[Region(rectangle(95,35,110,50))],
        avoid_curves=[([(65,10),(75,30),(65,45)], False)],
        avoid_points=[(115,70)],
        ribs=[([(0,65),(60,20),(140,25)], False)])


class EngineAcceptance(unittest.TestCase):
    def setUp(self):
        self.scene = complex_scene()

    def assert_safe(self, result, config, scene):
        cutters = cutter_paths(result)
        safe, _ = make_domain(scene, config)
        outside = g.boolean(cutters, safe, g.pc.CT_DIFFERENCE)
        self.assertLess(abs(g.area(outside)), 0.001)
        self.assertAlmostEqual(g.area(cutters), result.removed_area, places=4)
        self.assertGreater(result.removed_area, 0)
        self.assertLess(result.open_percent, 100)
        # Different cells may not overlap. Nonzero union area equals sum of areas.
        self.assertAlmostEqual(g.area(g.boolean(cutters)), result.removed_area, places=3)
        for component in result.holes:
            self.assertGreaterEqual(g.area([g.oriented(g.encode(p), i == 0)
                                           for i, p in enumerate(component)]), config.min_area-1e-4)

    def test_all_patterns_respect_nonconvex_boundaries_and_protection(self):
        for pattern in PATTERNS:
            with self.subTest(pattern=pattern):
                config = Config(pattern=pattern, pitch=15, angle=17)
                self.assert_safe(generate(self.scene, config), config, self.scene)

    def test_minimum_web_is_preserved(self):
        scene = Scene(Region(rectangle(0,0,80,65)))
        for pattern in PATTERNS[:-1]:
            with self.subTest(pattern=pattern):
                config = Config(pattern=pattern, pitch=15, web=2.0, fillet=0, min_width=0)
                result = generate(scene, config)
                grown = []
                for component in result.holes:
                    paths = [g.oriented(g.encode(p), i == 0) for i, p in enumerate(component)]
                    grown.extend(g.offset(paths, config.web/2 - 0.05, 0.005, True))
                sum_area = g.area(grown)
                self.assertAlmostEqual(sum_area, g.area(g.boolean(grown)), delta=0.01)

    def test_existing_hole_and_keepout_margins(self):
        scene = Scene(Region(rectangle(0,0,90,60), [rectangle(40,20,50,30)]),
                      avoids=[Region(rectangle(10,30,25,45))])
        config = Config(border=4, hole_margin=6, avoid_margin=3, bridge_islands=False)
        result = generate(scene, config)
        cutters = cutter_paths(result)
        for obstacle, margin in ((rectangle(40,20,50,30),6), (rectangle(10,30,25,45),3)):
            forbidden = g.offset([g.oriented(g.encode(obstacle))], margin, 0.001, True)
            self.assertLess(g.area(g.boolean(cutters, forbidden, g.pc.CT_INTERSECTION)), 1e-6)
        for component in result.holes:
            for x, y in component[0]:
                self.assertGreaterEqual(x,4)
                self.assertLessEqual(x,86)
                self.assertGreaterEqual(y,4)
                self.assertLessEqual(y,56)

    def test_target_open_area_and_unreachable_target(self):
        scene = Scene(Region(rectangle(0,0,100,70)))
        result = generate(scene, Config(target_open=30))
        self.assertAlmostEqual(result.open_percent, 30, delta=0.2)
        self.assertLess(result.opening_scale,1)
        impossible = generate(scene, Config(target_open=95))
        self.assertTrue(any("limit" in w for w in impossible.warnings))

    def test_seed_is_reproducible(self):
        config = Config(pattern="voronoi", seed=2026)
        a = generate(self.scene, config)
        b = generate(self.scene, config)
        c = generate(self.scene, replace(config, seed=2027))
        self.assertEqual(a.holes, b.holes)
        self.assertNotEqual(a.holes, c.holes)

    def test_custom_voronoi_sites(self):
        scene = Scene(Region(rectangle(0,0,80,50)), seeds=[(15,10),(65,15),(40,40)])
        config = Config(pattern="voronoi", seed=10, relaxation=4)
        a = generate(scene, config)
        b = generate(scene, replace(config, seed=11, relaxation=0))
        self.assertEqual(a.holes,b.holes)
        self.assertEqual(len(a.holes),3)

    def test_gradient_decreases_open_area_and_preserves_margins(self):
        scene = Scene(Region(rectangle(0,0,90,60)), attractors=[(45,30)])
        base = generate(scene)
        for mode in ("x","y","radial","attractor"):
            with self.subTest(mode=mode):
                config = Config(gradient=mode, gradient_strength=0.6)
                result = generate(scene,config)
                self.assertLess(result.removed_area,base.removed_area)
                self.assert_safe(result,config,scene)

    def test_reinforcement_reduces_open_area(self):
        base = generate(self.scene)
        result = generate(self.scene, Config(reinforcement=3,reinforcement_distance=30))
        self.assertLess(result.removed_area,base.removed_area)

    def test_partial_cells_and_density(self):
        scene = Scene(Region(rectangle(0,0,70,50)))
        whole = generate(scene,Config(partial=False))
        partial = generate(scene)
        dense = generate(scene,Config(density=2))
        self.assertLessEqual(whole.removed_area,partial.removed_area)
        self.assertGreater(len(dense.holes),len(partial.holes))

    def test_bridge_connects_protected_island(self):
        scene = Scene(Region(rectangle(0,0,100,70)), avoids=[Region(rectangle(40,25,60,45))])
        no_bridge = generate(scene,Config(pattern="pocket",bridge_islands=False,fillet=0,min_width=0))
        bridged = generate(scene,Config(pattern="pocket",bridge_islands=True,fillet=0,min_width=0))
        self.assertTrue(any(len(c)>1 for c in no_bridge.holes))
        self.assertTrue(all(len(c)==1 for c in bridged.holes))
        self.assertLess(bridged.removed_area,no_bridge.removed_area)

    def test_patterns_tile_without_overlap(self):
        config = Config(web=0.1)
        for pattern in ("hex","square","diamond","triangle"):
            with self.subTest(pattern=pattern):
                cells = make_cells((0,0,60,50),replace(config,pattern=pattern))
                polygons = [g.oriented(g.encode(cell)) for cell in cells]
                self.assertAlmostEqual(g.area(polygons),g.area(g.boolean(polygons)),delta=0.1)
                cover = g.boolean(polygons,[g.encode(rectangle(0,0,60,50))],g.pc.CT_INTERSECTION)
                self.assertAlmostEqual(g.area(cover),3000,delta=0.01)

    def test_filter_slivers(self):
        result = generate(Scene(Region(rectangle(0,0,90,60))), Config(min_width=3,min_area=12))
        for component in result.holes:
            self.assertTrue(g.offset([g.oriented(g.encode(component[0]))],-1.45))

    def test_count_guard_and_cancellation(self):
        with self.assertRaisesRegex(ValueError,"limit"):
            generate(Scene(Region(rectangle(0,0,1000,1000))),Config(pitch=2))
        def cancel():
            raise Cancelled("cancel")
        with self.assertRaises(Cancelled):
            generate(self.scene,cancel=cancel)

    def test_invalid_parameters_and_empty_regions(self):
        for changes in ({"web":0},{"density":0},{"pitch":float("nan")},{"tolerance":1},
                        {"target_open":100},{"gradient_strength":2},{"aspect":1}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                generate(self.scene,replace(Config(),**changes))
        with self.assertRaises(ValueError):
            generate(Scene(Region(rectangle(0,0,5,5))),Config(border=20))
        with self.assertRaisesRegex(ValueError,"attractor"):
            generate(self.scene,Config(gradient="attractor"))

    def test_randomized_containment_and_no_overlap(self):
        rng = random.Random(42)
        for index in range(24):
            config = Config(pattern=PATTERNS[index%7],pitch=rng.uniform(10,22),
                            web=rng.uniform(0.8,3),angle=rng.uniform(-180,180),
                            offset_x=rng.uniform(-10,10),offset_y=rng.uniform(-10,10),
                            fillet=rng.uniform(0,1.5),seed=index,
                            gradient="x" if index%2 else "none")
            with self.subTest(index=index):
                self.assert_safe(generate(self.scene,config),config,self.scene)


class CurveAndExportAcceptance(unittest.TestCase):
    def test_circle_compacts_to_one_entity(self):
        points = g.decode(g.disk((20,30),10,0.02))
        compacted = compact_ring(points)
        self.assertEqual(len(compacted),1)
        self.assertEqual(compacted[0][0],"circle")
        self.assertAlmostEqual(compacted[0][2],10,delta=0.0001)

    def test_arc_output_stays_closed(self):
        config = Config()
        result = generate(complex_scene(),config)
        before = after = 0
        for component in result.holes:
            for ring in component:
                compacted = compact_ring(ring)
                before += len(ring)
                after += len(compacted)
                if compacted[0][0] == "circle":
                    continue
                self.assertEqual(compacted[0][1],compacted[-1][-1])
                for a,b in zip(compacted,compacted[1:]):
                    self.assertEqual(a[-1],b[1])
        self.assertLess(after,before)

    def test_arbitrary_curve_not_mistaken_for_circle(self):
        points = [(i/2,math.sin(i/4)) for i in range(30)] + [(15,10),(0,10)]
        self.assertNotEqual(compact_ring(points)[0][0],"circle")

    def test_exports_have_correct_units_and_geometry(self):
        import json
        import xml.etree.ElementTree as ET
        config = Config(pattern="circle",fillet=0,min_width=0)
        result = generate(Scene(Region(rectangle(0,0,80,50))),config)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            write_svg(path/'out.svg',result,config)
            write_dxf(path/'out.dxf',result,config)
            write_report(path/'out.json',result,config)
            self.assertTrue(ET.parse(path/'out.svg').getroot().attrib['width'].endswith('mm'))
            text = (path/'out.dxf').read_text()
            self.assertIn('$INSUNITS\n70\n4',text)
            self.assertIn('CIRCLE',text)
            self.assertTrue(text.endswith('0\nEOF\n'))
            report = json.loads((path/'out.json').read_text(encoding='utf-8'))
            self.assertEqual(report['statistics']['holes'],len(result.holes))


if __name__ == '__main__':
    unittest.main()

"""Stored recipes must preserve all geometry necessary for offline regeneration."""
from dataclasses import asdict
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from LighteningLattice import settings
from LighteningLattice.lib.engine import Config,Region,Scene,generate


class RecipeAcceptance(unittest.TestCase):
    def test_preferences_stay_inside_the_addin_directory(self):
        addin_directory = Path(settings.__file__).resolve().parent
        self.assertTrue(settings.SETTINGS.is_relative_to(addin_directory))

    def test_geometry_snapshot_roundtrip(self):
        scene=Scene(Region([(0,0),(100,0),(100,70),(0,70)],
                           [[(20,20),(30,20),(30,30),(20,30)]]),
                    avoids=[Region([(60,30),(70,30),(70,40),(60,40)])],
                    ribs=[([(0,40),(100,40)],False)],attractors=[(20,20)])
        snapshot=json.loads(json.dumps(asdict(scene)))
        restored=settings.scene_from_dict(snapshot)
        config=Config(pattern='voronoi',gradient='attractor')
        self.assertEqual(generate(scene,config).holes,generate(restored,config).holes)

    def test_preset_roundtrip_and_invalid_version(self):
        config=Config(pattern='triangle',pitch=20,web=2.0,target_open=30)
        with tempfile.TemporaryDirectory() as temporary:
            path=Path(temporary)/'preset.json'
            settings.save_preset(path,config)
            self.assertEqual(settings.load_preset(path),config)
            path.write_text('{"schema": 5, "config": {}}',encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'version'):
                settings.load_preset(path)


if __name__=='__main__':
    unittest.main()

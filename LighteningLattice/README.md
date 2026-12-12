# Lightening Lattice

**Jeremy · 1.0.2 · Autodesk Fusion for Windows x64**

Generate closed cutout profiles on a planar face. Choose honeycomb, equilateral triangles, squares, diamonds, staggered round holes, round-end slots, Voronoi, or large ribbed pockets. Preserve borders, existing holes, keepout regions, and reinforcement paths.

![Geometry examples for all eight patterns](examples/pattern-gallery.png)

## Install and run

Open **Utilities → Scripts and Add-Ins** in Fusion. In **Add-Ins**, add the inner [LighteningLattice](LighteningLattice/) folder containing `LighteningLattice.manifest`, then run it. Use **Solid → Lightening Lattice → Lightening Lattice** to reopen the dialog. Finish any active sketch first. A manual run opens the dialog. At Fusion startup the add-in registers its toolbar command.

The package includes Windows x64 pyclipper binaries for Python 3.11–3.14. It can run offline with the Python supplied by Fusion. To copy it to the legacy default AddIns directory, run `Install.ps1` from this folder. It backs up an existing copy before replacing it. Use `-AddInsDirectory` if your Fusion installation uses another location.

## Generate cutouts

1. In **Lattice**, select a planar face, choose a pattern, and set spacing, minimum web thickness, border width, and fillet radius.
2. In **Keepouts / Reinforcement**, select coplanar faces, closed sketch profiles, curves, or points to protect. Use reinforcement paths and local widths for ribs. Enable island connections to add ribs from protected islands to the border.
3. In **Grading / Quality**, vary hole size along X, Y, radially, or near attractors. Set a target open area or filter small holes by width and area. Voronoi supports seeded or fixed sites and up to four relaxation passes.
4. In **Output / Reuse**, choose **Closed Sketch Only**, **Sketch + Through Cut (Both Directions)**, or **Sketch + Depth Cut**. Optionally export DXF, SVG, and settings/statistics JSON.
5. Refresh the wireframe preview and check the calculated open area. Click **Generate**. With sketch-only output, select the resulting hole profiles and extrude them as a cut.

The default cell limit is 4,000 and can be raised to 10,000. Voronoi supports up to 1,200 sites. Native arcs can reduce the number of sketch entities. A lower curve tolerance increases sampling complexity.

| Parameter | Meaning |
| --- | --- |
| Density multiplier | Actual spacing = cell spacing / √multiplier. |
| Minimum web thickness | Lower limit on retained material between adjacent cutouts. Grading and target open area work by shrinking holes. |
| Keepout expansion | Expands a closed region, protects both sides of a curve, or increases a point protection radius. |
| Total local web width | Half is applied to each side of the selected path. For a single-sided border increase, enter twice the wanted local width. |
| Open area | Cutout area divided by the net selected face area, excluding existing holes. It estimates volume reduction for through cuts in a uniform plate. |
| Curve tolerance | Boundary sampling precision, with a safety margin of three times the tolerance applied in the geometry engine. |

## Reuse a sketch recipe

Select a previously generated sketch in **Output / Reuse** and click **Load Sketch Settings and Source Selections**. Its stored geometry snapshot permits regeneration even if some original selections are unavailable. If you have edited the source model, clear the snapshot and reselect the face and keepouts to resample. Regeneration creates a new sketch while keeping the prior one and its downstream references. The add-in stores its last-used settings in `.user/settings.json` inside the add-in folder.

## Validate

Run `python -B -m unittest discover -s tests -v` from this folder. The tests cover polygon geometry, recipes, exports, and simulated Fusion API behavior. From Fusion's **Scripts** tab, add and run [FusionSmokeTest](tools/FusionSmokeTest/) to exercise native sketch and cut generation in a new, unsaved test document. It writes `test-output/host-test.json`.

- [Reference features and acceptance checklist](docs/acceptance.md)
- [Original release verification notes](docs/verification.md)
- [Eight generated example sets](examples/)

The tool works on planar, coplanar inputs. The preview is a wireframe, and the default sketch contains the cutout loops. Shape and selection checks are geometric. Strength or fatigue checks require analysis of the intended part.

The project is [MIT licensed](LICENSE). See the [bundled library notices](LighteningLattice/_vendor/THIRD_PARTY_NOTICES.txt) for pyclipper and Clipper.

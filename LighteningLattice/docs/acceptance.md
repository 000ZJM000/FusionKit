# Reference features and acceptance

The planar lattice implementation uses integer polygon operations and an independent pattern generator. The original release reviewed public descriptions of Hex Infill, Lighten, Voronoi Face Lattice, and Robot Lighten. [Onshape custom features](https://www.onshape.com/en/resource-center/tech-tips/how-to-create-your-own-built-in-cad-features) · [Onshape robotics workflow](https://www.onshape.com/en/blog/how-to-onboard-your-first-robotics-team) · [Voronoi Face Lattice](https://forum.onshape.com/discussion/28597/new-featurescript-voronoi-face-lattice) · [Robot Lighten](https://www.chiefdelphi.com/t/alexs-featurescripts-2026/525430)

| Area | Coverage |
| --- | --- |
| Face and boundary | Nonconvex outlines, existing holes, clipped or full cells, and rotated grids |
| Layout | Eight patterns, seeded and user-defined Voronoi sites, polygon cells with fillets and optional native arcs |
| Protection | Coplanar face, profile, curve, and point keepouts, constructive and local rib paths, and island-to-border connections |
| Quality | Minimum width and area filtering, automatic grading around an attractor, and target open area within thickness limits |
| Results | Planar sketch, optional cut on the selected body, and DXF, SVG, and JSON output |
| Reuse | Presets and saved snapshots. Refresh geometry manually after source edits. |

## Offline checks

Run `python -m unittest discover -s tests -v` in the release folder. Tests cover safe clipping, nonoverlap, protection margins, grid tiling, target open area, deterministic layouts, protected islands, limits, cancellation, arcs, exports, recipes, unit conversion, sketch coverage, and command registration. Fusion API tests use stubs.

## Fusion acceptance checklist

1. Run the included FusionSmokeTest script. Inspect all eight patterns on 120 × 80 × 3 mm plates with both arc settings.
2. Check the border and hole protection widths on a face with holes and a concave outline.
3. Check coplanar sketch keepouts and circular or spline ribs.
4. Compare the preview, sketch, and cut on XY, YZ, sloping faces, and rotated assembly components.
5. Verify that the selected body is the only cut participant, including when neighboring bodies overlap.
6. Save and reopen a design, reload its recipe, and clear the snapshot to resample an edited face.
7. Cancel, undo, and stop or restart the add-in. Check that temporary previews and duplicate command buttons are cleared.

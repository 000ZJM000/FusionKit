# Lightening Lattice V1

**Author:** Jeremy · **Fusion manifest version:** 1.0.2 · **Platform:** Windows x64

Generate lightening cutouts on a planar face in Autodesk Fusion. Use automatic biomimetic branching, fixed geometric patterns, or beams defined by sketch curves and model edges. Generate closed sketches with native arcs and circles, or cut the selected solid directly.

This English edition is based on the December 8, 2026 V1 release checkout. [Upstream source and arc fix](https://github.com/000ZJM000/Fusion-LighteningLattice/commit/7090b038d654b2b22cd5c5ea34226fb2877a6913)

## Generation modes

| Mode | Available patterns |
| --- | --- |
| **Automatic** | Biomimetic Branching (T-Junctions), Organic Voronoi, and Large Ribbed Pocket. Branching is the default. |
| **Fixed Patterns** | Hexagonal Honeycomb, Isogrid, Equilateral Triangles, Square Grid, Diamond Grid, Staggered Round Holes, Round-End Slots, Chevron, Cairo Pentagons, Wave, and Radial Web. |
| **Draw Your Own** | Custom beams along selected sketch curves or model edges, with a configurable beam width. |

## Install and open

1. In Fusion, open **Utilities → Scripts and Add-Ins**. Under **Add-Ins**, add the inner [LighteningLattice](LighteningLattice/) folder containing `LighteningLattice.manifest`.
2. Select **LighteningLattice** and click **Run**. You can enable **Run on Startup** to register the command when Fusion starts.
3. Open a design. If you are editing a sketch, click **Finish Sketch**, then open **Solid → Lightening Lattice → Lightening Lattice**. Running the add-in registers the toolbar command. Open that command to display the parameter dialog.

The package bundles pyclipper 1.4.0 for Fusion's Windows x64 Python 3.11–3.14 runtimes. It works offline with the Python supplied by Fusion.

To copy the add-in to the default Fusion AddIns directory, run `.\Install.ps1` from this folder. The installer copies the complete add-in folder and saves an existing copy under `%APPDATA%\LighteningLattice\backups`. Use `-AddInsDirectory` when Fusion uses a different AddIns directory.

## Generate cutouts

1. On **Lattice**, select a planar face and choose a generation mode. Set the spacing, web thickness, border, and corner style. For **Draw Your Own**, select your sketch curves or model edges and set **Custom Beam Width**.
2. On **Keepouts / Reinforcement**, protect existing holes, coplanar faces, closed sketch profiles, curves, or points. Add circular or rectangular **Custom Keepouts** using offsets from the face center. Set reinforcement paths, locally thickened webs, and optional **Load-Distributing Truss Connections** or **Connect Protected Islands to Border**.
3. On **Grading / Quality**, change hole size along X, Y, a radial direction, or toward an attractor. Set the target open area and minimum hole width or area.
4. On **Output / Reuse**, choose **Closed Sketch Only**, **Sketch + Through Cut (One or Both Directions)**, or **Sketch + Depth Cut**. Leave **Create Native Arcs and Circles** on for analytic arcs and circles. Turn off **Fix Sketch Curves** for faster solving with many holes.
5. Refresh the wireframe preview, review the open-area percentage, and click **Generate**. For sketch-only output, select the cutout profiles and press **E** to extrude them as a cut.

## Reuse and export

Choose a previously generated sketch and click **Load Sketch Settings and Source Selections** to reuse its saved parameters and geometry snapshot. If you changed the underlying design, clear the snapshot and reselect the face and keepouts before generating. You can save and import JSON presets and export DXF, SVG, or a JSON area report after generation.

The open-area percentage is based on the selected planar face. For load-bearing parts, validate strength and manufacturing clearances separately.

## License

Copyright (c) 2026 Jeremy. [MIT License](LICENSE) · [Bundled pyclipper and Clipper notices](LighteningLattice/_vendor/THIRD_PARTY_NOTICES.txt)

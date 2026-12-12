# FusionKit

FusionKit is a collection of five English-language Python tools for Autodesk Fusion. Generate spur and bevel gears, worm drives, synchronous pulley profiles, and planar lightening cutouts.

**Maintainer:** [Jeremy](https://github.com/000ZJM000) · **License:** [MIT](LICENSE)

## Tools

| Tool | Fusion type | Platform | Output |
| --- | --- | --- | --- |
| [Bevel Gear Generator](BevelGearGenerator/) | Script | Windows, macOS | A 90° straight bevel gear pair with adjustable profile shifts, backlash, face width, and root fillets |
| [Spur Gear Generator](SpurGearGenerator/) | Script | Windows, macOS | An involute spur gear profile in the active sketch, with profile shift, backlash, and optional root and tip fillets |
| [Worm Gear Generator](WormGearGenerator/) | Add-in · 1.1.0 | Windows, macOS | ZA or ZN worm and wheel solids, separately or as a 90° assembly |
| [Timing Pulley Generator](TimingPulleyGenerator/) | Add-in · 0.8.0 | Windows, macOS | Closed 2GT, 3GT, 5GT, or HTD pulley sketches |
| [Lightening Lattice](LighteningLattice/) | Add-in · 1.0.2 | Windows x64 | Eight planar cutout patterns with keepouts, reinforcing ribs, sketch or cut output, and DXF, SVG, and JSON export |

The manifest versions shown above come from the selected distributions. The gear scripts do not declare version numbers. Lightening Lattice bundles Windows x64 pyclipper for Fusion's Python 3.11–3.14 runtimes. The other tools use Fusion's Python API and the standard library.

## Install and run

1. From the repository, choose **Code → Download ZIP** and extract it, or clone with `git clone https://github.com/000ZJM000/FusionKit.git`.
2. Open a design in Autodesk Fusion. In the Design workspace, select **Utilities → Scripts and Add-Ins** (`Shift+S`).
3. On **Scripts** or **Add-Ins**, use **+** or the option to add from your device, then select the tool folder that directly contains its `.manifest` and entry-point `.py` file.
4. Select the tool and click **Run**. Add-ins can also be enabled at startup in Fusion.

For Bevel, Spur, Worm, and Timing Pulley, select the correspondingly named folder in the repository root. For Lightening Lattice select the inner [LighteningLattice](LighteningLattice/LighteningLattice/) folder. Keep the manifest, Python files, libraries, and resources together. [Autodesk installation guide](https://www.autodesk.com/support/technical/article/caas/sfdcarticles/sfdcarticles/How-to-install-an-ADD-IN-and-Script-in-Fusion-360.html)

### Update or remove

Stop a running add-in before replacing its files. Keep the new folder name matched to the manifest and entry-point filename, then run it again from **Scripts and Add-Ins**. Use **Stop** and remove the registered entry when uninstalling an add-in. For uninstalling a script, remove the entry from **Scripts**. [Autodesk guide to managing scripts and add-ins](https://help.autodesk.com/cloudhelp/ENU/Fusion-Model/files/SLD-MANAGE-SCRIPTS-ADD-INS.htm)

## Quick start

- **Bevel Gear Generator**. Run from a design and enter the module, tooth counts, face width, and pressure angle. The script creates the pinion and gear in a parent component. Face width must be less than the outer cone distance.
- **Spur Gear Generator**. Create or edit a sketch before running the script. Optionally select a center point, set the profile, and run. Finish the sketch when you are ready to extrude the outline.
- **Worm Gear Generator**. Run it under **Add-Ins** or use **Solid → Create → Worm Gear Generator**. Choose Assembly, Wheel Only, or Worm Only. For a moving assembly, use a design that supports multiple components and check the live results before generating. [Worm Gear Generator guide](WormGearGenerator/README.md)
- **Timing Pulley Generator**. Open **Timing Pulley** from the **Solid** or **Sketch → Create** panel. Select a family, size, and tooth count, then review the result and generate the sketch. The GT model has zero machining clearance and the HTD model uses nominal reference dimensions. [Timing Pulley Generator guide](TimingPulleyGenerator/README.md)
- **Lightening Lattice**. Finish any active sketch, select a planar face and open **Solid → Lightening Lattice → Lightening Lattice**. Choose a pattern, set the border and web thickness, and add any keepouts or reinforcement paths. Use the preview to verify the open area, then generate a sketch or cut. [Lightening Lattice guide](LighteningLattice/README.md)

## Offline tests

Run each command from the corresponding tool folder with Python 3.12. Lightening Lattice tests require Windows x64 and use the bundled pyclipper build.

| Folder | Command |
| --- | --- |
| `WormGearGenerator` | `python -B -m unittest test_math` |
| `TimingPulleyGenerator` | `python -B -m unittest discover -s tests` |
| `LighteningLattice` | `python -B -m unittest discover -s tests` |

These suites cover calculations and simulated Fusion API calls. Fusion's native sketch solver, solids, and physical fit require checks in the intended design and application.

## Issues

Include the tool name, its version, your operating system and Fusion version, the steps and inputs that reproduce the problem, and the English error text. [Open an issue](https://github.com/000ZJM000/FusionKit/issues)

## License and credits

Jeremy maintains FusionKit. Project code and localization are available under the [MIT License](LICENSE). The source Bevel Gear Generator manifest credits R. Marchese. Lightening Lattice includes pyclipper under MIT and embedded Clipper under the Boost Software License. [Bundled third-party notices](LighteningLattice/LighteningLattice/_vendor/THIRD_PARTY_NOTICES.txt)

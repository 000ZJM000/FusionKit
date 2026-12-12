# Worm Gear Generator

**Jeremy · 1.1.0 · Windows and macOS**

Generate cylindrical worms and conjugate worm wheels in Autodesk Fusion using geometry from GB/T 10085-2018 and GB/T 10087-2018. Build either solid on its own or place them on 90° crossed axes. Assembly-capable documents also get revolute joints and a ratio-based motion link.

## Install and use

1. In Fusion, open a design and press **Shift+S**. Select **Add-Ins** and add the `WormGearGenerator` folder containing the manifest.
2. Click **Run** to open the dialog. Use **Solid → Create → Worm Gear Generator** to reopen it.
3. Choose **Assembly**, **Worm Only**, or **Wheel Only**. Select ZA or ZN, helix hand, and loft quality.
4. Enter module, worm starts, wheel teeth, and diameter factor. Specify either profile shift or center distance. Review **Design Checks and Drive Parameters** before generating.
5. For a moving assembly, drag the worm or animate the motion link from the Browser. In a Part design, the add-in positions the solids inside the root component. Assembly or Hybrid designs support separate components and joints.

Keep the folder, manifest, entry-point file, libraries, and resources together.

## Parameters

| Input | Meaning |
| --- | --- |
| Profile | ZA uses a straight axial profile with a standard axial pressure angle of 20°. ZN uses a straight normal profile with a standard normal pressure angle of 20°. |
| Helix hand | Right-hand or left-hand. Changes the wheel gap helix and the motion link direction. |
| Loft quality | Fast, Standard, High, and Ultra use 5, 7, 9, and 11 sections. More sections increase computation time. |
| Module and ratio | Axial module is `m`. Reduction ratio is `z2 / z1`. Recommended worm start counts are 1, 2, 4, and 6. The wheel requires at least 17 teeth. |
| Diameter factor | `q = d1 / m` must exceed 2.4. It affects worm diameter and lead angle. |
| Center distance and shift | `a = 0.5 * m * (q + z2 + 2*x2)`. Enter `x2` to calculate `a`, or give an existing `a` to calculate `x2`. Positive shift can reduce undercut and reduces tip clearance. |
| Worm thread length | The solid is exactly `b1` long and has no shaft extensions. The usable threaded length must cover the wheel throat engagement chord. |
| Wheel face width | The wheel has width `b2` and a solid center. The maximum width depends on the worm outside diameter and start count. |
| Finishing | Normal backlash is split between the worm and wheel. Wheel end chamfer is limited to less than half the face width. Worm tip fillet radius is capped at `0.35*m`. |

The worm is swept from a normal-section cutter, using an exact normal construction for ZN and an equivalent normal-section approximation for ZA. The wheel is lofted from parallel conjugate tooth-space profiles and cut with a circular pattern. The dialog reports geometric checks, theoretical efficiency, and a self-locking estimate. Verify load, lubrication, fit, and backdriving in the intended application.

## Example

Enter `m = 2 mm`, `z1 = 1`, `z2 = 50`, `q = 18`, and a specified center distance of `a = 70 mm`. The solver returns `x2 = +1.0`, with a clearance warning to review.

## Offline validation

Run `python -B -m unittest test_math` in this directory. The 53 tests cover geometry, input limits, loft sections, assembly transforms, helix hand, and design-intent handling.

`worm_math.py` calculates and validates parameters. `worm_builder.py` generates the worm, `gear_builder.py` builds the wheel, `worm_phase.py` computes its assembly phase, and `doc_intent.py` chooses a creation strategy for the current Fusion design.

## 1.1.0

The release corrected the assembly phase for single- and multi-start worms, aligned the narrow wheel blank with the loft boundary, and refined parameter feedback.

[MIT License](LICENSE)

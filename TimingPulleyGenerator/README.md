# Timing Pulley Generator

**Jeremy · 0.8.0 (V2) · Windows and macOS**

Generate a closed timing pulley sketch in Autodesk Fusion. GT uses a theoretical conjugate groove based on the original belt tooth dimensions. HTD provides a nominal reference model.

| Family | Sizes | Model |
| --- | --- | --- |
| GT | 2GT, 3GT, 5GT | Theoretical conjugate grooves with zero machining clearance |
| HTD | 2M, 3M, 5M, 8M, 14M, 20M | Nominal dimensions with tangent lines and arcs |
| Custom HTD | User-specified pitch | Scaled from the 5M reference dimensions |

## Install and generate

1. In Fusion, open **Utilities → Scripts and Add-Ins** (`Shift+S`). Under **Add-Ins**, add the directory with `TimingPulleyGenerator.manifest`, then run it.
2. Open **Timing Pulley** in **Solid → Create** or **Sketch → Create**. Choose the profile family, size, and tooth count.
3. Optionally choose a sketch, face, or construction plane and a center point. The defaults use the active sketch or the XY plane and its origin.
4. Review the dimensions on the **Results** tab and generate the profile. Optional construction geometry includes the pitch, root, and outside circles, nominal groove opening width, and groove centerline.
5. Existing sketches of the same name are kept with an incremented name by default. When replacement is selected, FusionKit removes the prior sketch only after the new profile succeeds. In an existing sketch, only the new curves are fixed.

## GT geometry and sampling

The geometry uses separate 2GT, 3GT, and 5GT belt tooth dimensions from the Gates Unitta catalog (printed pages 46, 50, and 54), together with the rolling-envelope method in the Gates patent. Here 2, 3, and 5 denote pitch in millimeters. GT product generations are separate designations. [Gates Unitta catalog](https://www.unitta.co.jp/data/support/pdf/cat-b02-14/cat-b01-20_P014_087.pdf) · [US4515577A](https://patents.google.com/patent/US4515577A/en)

| Size | Pitch | Root fillet R1 | Flank arc R2 | Tip arc R3 | Land width b | Tooth height h | Pitch line differential |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2GT | 2 | 0.15 | 1.00 | 0.555 | 0.40 | 0.75 | 0.254 |
| 3GT | 3 | 0.25 | 1.52 | 0.850 | 0.61 | 1.14 | 0.381 |
| 5GT | 5 | 0.51 | 2.54 | 1.370 | 1.03 | 1.93 | 0.5715 |

Dimensions in the table are in mm and describe the belt. Pitch diameter is `Dp = p × z / π`, and outside diameter is `Do = Dp − 2 × PLD`. To find the groove, roll the belt pitch line around the pulley pitch circle without slipping and solve the envelope traced by the belt tooth.

With `R = pz/(2π)`, `u = PLD`, and belt boundary `(x(a), d(a))` where d is positive toward the pulley center, the position and envelope condition are:

~~~text
Q(a,t) = Rot(t) · (x(a) + R·t, R − u − d(a))
det(∂Q/∂a, ∂Q/∂t) = 0
t = [−(u+d)·d′/x′ − x] / R
~~~

For a source arc `(cx+r cos a, cd+r sin a)`, `t = [(u+cd) cot a − cx] / R`. The solver trims hidden branches and fits cubic NURBS with analytic endpoint tangents. The error bound combines the theoretical curve-to-chord and spline-to-chord errors. See [gt.py](lib/tpg/gt.py) and [spline.py](lib/tpg/spline.py).

| GT sampling mode | Behavior |
| --- | --- |
| Automatic by Error Limit | Adapts sample count to the requested bound (default 0.001 mm). |
| Fixed Points per Tooth | Uses an odd count between 9 and 513, including both ends and the groove floor, and reports the resulting bound. |

**Smooth GT Curves** is enabled by default. It writes fixed, C2-continuous cubic NURBS within each smooth branch, preserving real branch joins and exact outside arcs. This reduces sketch elements and avoids faceted extrusion walls from sample points. If smooth creation fails, the operation rolls back. Disable the option to use polylines.

The solver rejects profiles with undercut or invalid tip widths. At 12–400 teeth, the original solver sweep rejected 3GT at 12–13 teeth and 5GT at 12–17 teeth. This model omits production tolerances, belt deflection, and installation tension. HTD nominal profiles are provided for dimensional reference.

## Verify offline

~~~powershell
python -B tests/test_geometry.py
python -B tests/test_dryrun.py
python -B -m unittest discover -s tests -p "test_*.py"
~~~

The test suite exercises profile tangency and closure, GT envelope and spline error, numeric inputs, and sketch-writing behavior with Fusion API stubs. See [release notes](CHANGELOG.md) for original checks and [MIT](LICENSE) for licensing.

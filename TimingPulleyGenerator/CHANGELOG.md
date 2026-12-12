# 0.8.0 (V2)

- Added 2GT, 3GT, and 5GT theoretical conjugate grooves using independent Gates Unitta belt dimensions and the rolling-envelope method from US4515577A.
- Added C2-continuous cubic NURBS branches with endpoint tangents and a reported curve error bound. The smooth output keeps the actual branch joins and uses exact outside arcs.
- Added automatic error-controlled sampling and a fixed odd count of 9–513 points per complete groove.
- Batched sketch writes with timeline and computation state restoration. Added generation timing.
- Fixed stale sketch constraints, cleanup after failure, replacement order, center and text offsets, input validation, and CSV export.

The original release checked 407 geometry cases, 159 simulated Fusion API cases, and 49 regression tests. A sweep of 1167 GT size and tooth-count pairs had 1159 valid profiles and 8 expected undercut rejections. Physical belt fit and native Fusion extrusions remain separate verification steps.

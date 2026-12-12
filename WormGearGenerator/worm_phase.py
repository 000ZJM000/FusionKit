"""
worm_phase.py - Worm assembly phase and rotation basis.

Compute the basis directly from a rotation matrix to avoid hand-written signs.

Geometry requirements
--------
The mesh point lies on the line between the wheel center and the worm axis.
    Wheel center = origin, worm axis center = (a, 0, 0). The mesh direction from the worm is -X.
At z=0 in the worm model, the cutter forms a space along local +X (θ=0).
The space centerline is +X and the thread crest is at θ = 180°/z1 + k*360°/z1.

The assembly matrix R must map:
    Thread crest centerline -> global (-1, 0, 0), facing the wheel gap.
    Local Z (worm axis) -> global (0, 1, 0), perpendicular to the wheel axis Z.
    Local Y -> the axis completing the right-handed basis.

The columns of the base assembly rotation R_base = R_X(-90°) give:
    ax (local X -> global) = ( 1,  0,  0), gap facing away from the wheel.
    ay (local Y -> global) = ( 0,  0, -1)
    az (local Z -> global) = ( 0,  1,  0), worm axis perpendicular to wheel axis.
    In this pose, the crest at local -X (θ=180°) faces the wheel along global -X.

Adjust the phase about global +Y, the worm axis, for multiple starts:
    R = R_Y(psi) · R_base
az remains (0, 1, 0) at every spin angle psi.
The columns are orthonormal and the determinant is +1, giving a proper rotation.
"""

import math

# Phase angle ψ (degrees). A single start or an odd number of starts already faces -X in the base pose.
PHASE_DEG = 0.0
PHASE_RAD = 0.0


def _matmul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _rot_x(deg):
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return [[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]]


def _rot_y(deg):
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return [[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]]


def worm_phase_deg(z1=1):
    """Assembly phase ψ in degrees.

    Compute the phase that aligns a crest to the mesh centerline (-X) for z1 starts.
    At z=0 the worm cutter forms the thread space along local +X (θ=0),
    putting the crest at θ_tooth = 180°/z1 + k*360°/z1.
    R_base = R_X(-90°) maps local θ=180° (local -X) to global -X.
    For an odd number of starts (z1=1, 3), a crest is already at 180°. Use psi = 0°.
    For even starts (z1=2, 4, 6), rotate by psi = (180° - θ_tooth) % 360° to align the nearest crest.
    """
    if z1 is None or z1 <= 1:
        return PHASE_DEG
    k = (z1 - 1) // 2
    phi_tooth = (180.0 / z1) + k * (360.0 / z1)
    return (180.0 - phi_tooth) % 360.0


def worm_phase_rad(z1=1):
    """Assembly phase ψ in radians."""
    return math.radians(worm_phase_deg(z1))


def worm_matrix(psi_deg=None, z1=1):
    """Return the assembly rotation matrix R = R_Y(psi) · R_X(-90°).

    Column k is the direction of local axis k in global coordinates.
    The local Z worm axis stays aligned with global +Y for any psi.
    The thread crest points along global -X, toward the wheel gap.
    """
    if psi_deg is None:
        psi_deg = worm_phase_deg(z1)
    elif 0.0 < abs(psi_deg) <= 2 * math.pi + 1e-6:
        # Convert a value passed in radians, such as 3.14159..., to degrees.
        psi_deg = math.degrees(psi_deg)

    r_base = _rot_x(-90.0)
    return _matmul(_rot_y(psi_deg), r_base)


def worm_basis(psi_deg=None, z1=1):
    """Return (ax, ay, az), the local X, Y, and Z axes in global coordinates.

    Read the columns directly from the rotation matrix.
    """
    R = worm_matrix(psi_deg, z1)
    ax = (R[0][0], R[1][0], R[2][0])
    ay = (R[0][1], R[1][1], R[2][1])
    az = (R[0][2], R[1][2], R[2][2])
    return ax, ay, az


def describes_phase(z1=1):
    """Return a short phase description for the dialog."""
    return "Worm assembly phase ψ = {:.1f}°".format(worm_phase_deg(z1))


# -*- coding: utf-8 -*-
"""Index of belt profile families, sizes, and pitches.

Each standard pitch has its own dimensions. Solver references are maintained in
geometry.py for legacy HTD nominal geometry and gt.py for theoretical GT conjugate grooves.
Tooth counts in this table are software input limits. Load and service life depend on the application.
"""

# ---------------------------------------------------------------------------
# Profile family definitions
# ---------------------------------------------------------------------------

# groove_model selects the geometry solver.
GROOVE_HTD = 'htd'            # Legacy HTD nominal model
GROOVE_TRAPEZOIDAL = 'trap'   # Trapezoidal groove (pending)
GROOVE_CURVILINEAR = 'curve'  # Curvilinear groove (pending)

FAMILIES = {
    # ---- Implemented -----------------------------------------------------
    'HTD': {
        'name': 'HTD (Nominal Reference Model)',
        'standard': 'Nominal dimensions for reference. Full standard profile verification is outside this model.',
        'groove_model': GROOVE_HTD,
        'implemented': True,
        'models': ['2M', '3M', '5M', '8M', '14M', '20M'],
    },

    # ---- Declared profile families ---------------------------------------
    'GT': {
        'name': 'GT (2 / 3 / 5 mm Theoretical Conjugate Grooves)',
        'standard': 'Gates Unitta belt dimensions and the US4515577 conjugate method, with zero machining clearance',
        'groove_model': GROOVE_CURVILINEAR,
        'implemented': True,
        'models': ['2GT', '3GT', '5GT'],
    },
    'RPP': {
        'name': 'RPP (Curvilinear, Bando/Carlisle Profile)',
        'standard': 'RPP Plus / RPP Silver',
        'groove_model': GROOVE_CURVILINEAR,
        'implemented': False,
        'models': ['RPP3M', 'RPP5M', 'RPP8M', 'RPP14M'],
    },
    'T': {
        'name': 'T (Trapezoidal Teeth, Metric Pitch)',
        'standard': 'ISO 5296 / DIN 7721',
        'groove_model': GROOVE_TRAPEZOIDAL,
        'implemented': False,
        'models': ['T2.5', 'T5', 'T10', 'T20'],
    },
    'AT': {
        'name': 'AT (Tall Trapezoidal Teeth, Metric Pitch)',
        'standard': 'ISO 5296 / DIN 7721',
        'groove_model': GROOVE_TRAPEZOIDAL,
        'implemented': False,
        'models': ['AT5', 'AT10', 'AT20'],
    },
    'MXL': {
        'name': 'Inch-Pitch Trapezoidal (MXL / XL / L / H / XH / XXH)',
        'standard': 'ISO 5296 / ANSI',
        'groove_model': GROOVE_TRAPEZOIDAL,
        'implemented': False,
        'models': ['MXL', 'XL', 'L', 'H', 'XH', 'XXH'],
    },
}

# ---------------------------------------------------------------------------
# Pitch lookup (mm)
# ---------------------------------------------------------------------------

PITCH_TABLE_MM = {
    # HTD
    '2M': 2.0, '3M': 3.0, '5M': 5.0, '8M': 8.0, '14M': 14.0, '20M': 20.0,
    # GT family
    '2GT': 2.0, '3GT': 3.0, '5GT': 5.0,
    '2MGT': 2.0, '3MGT': 3.0, '5MGT': 5.0, '8MGT': 8.0, '14MGT': 14.0,
    '2MR': 2.0, '3MR': 3.0, '5MR': 5.0, '8MR': 8.0, '14MR': 14.0,
    'GT2-2M': 2.0, 'GT2-3M': 3.0, 'GT2-5M': 5.0,
    'GT3-2M': 2.0, 'GT3-3M': 3.0, 'GT3-5M': 5.0, 'GT3-8M': 8.0, 'GT3-14M': 14.0,
    'GT4-8M': 8.0, 'GT4-14M': 14.0, 'GT5-8M': 8.0, 'GT5-14M': 14.0,
    # RPP
    'RPP3M': 3.0, 'RPP5M': 5.0, 'RPP8M': 8.0, 'RPP14M': 14.0,
    # T / AT
    'T2.5': 2.5, 'T5': 5.0, 'T10': 10.0, 'T20': 20.0,
    'AT5': 5.0, 'AT10': 10.0, 'AT20': 20.0,
    # Inch-pitch sizes
    'MXL': 2.032, 'XL': 5.080, 'L': 9.525, 'H': 12.700,
    'XH': 22.225, 'XXH': 31.750,
}

# ---------------------------------------------------------------------------
# HTD pitch and solver tooth count limits, independent of load rating.
# ---------------------------------------------------------------------------
HTD_MODELS = {
    '2M': {
        'pitch_mm': 2.0,
        'z_min': 10, 'z_max': 200,
        'z_typical': [14, 15, 16, 18, 20, 22, 24, 25, 26, 28, 30, 32, 34,
                      36, 38, 40, 44, 48, 56, 60, 64, 72, 80, 90, 100, 120],
    },
    '3M': {
        'pitch_mm': 3.0,
        'z_min': 10, 'z_max': 200,
        'z_typical': [10, 11, 12, 14, 15, 16, 18, 19, 20, 22, 24, 25, 26,
                      28, 30, 32, 36, 38, 40, 44, 48, 56, 60, 64, 72, 80,
                      90, 100, 120, 144, 168],
    },
    '5M': {
        'pitch_mm': 5.0,
        'z_min': 10, 'z_max': 216,
        'z_typical': [10, 12, 14, 15, 16, 18, 19, 20, 21, 22, 24, 25, 26,
                      27, 28, 30, 32, 34, 36, 38, 40, 42, 44, 45, 48, 50,
                      52, 56, 60, 64, 68, 72, 80, 84, 90, 96, 100, 110,
                      120, 140, 144, 168, 180, 192, 216],
    },
    '8M': {
        'pitch_mm': 8.0,
        'z_min': 10, 'z_max': 192,
        'z_typical': [10, 11, 12, 14, 15, 16, 18, 19, 20, 21, 22, 24, 25,
                      26, 27, 28, 30, 32, 34, 36, 38, 40, 44, 48, 50, 56,
                      60, 64, 72, 80, 84, 90, 96, 100, 112, 120, 128, 144,
                      160, 168, 192],
    },
    '14M': {
        'pitch_mm': 14.0,
        'z_min': 10, 'z_max': 192,
        'z_typical': [14, 19, 20, 21, 22, 24, 25, 26, 28, 30, 32, 34, 36,
                      38, 40, 42, 44, 48, 50, 56, 60, 64, 68, 72, 80, 84,
                      90, 96, 100, 112, 120, 128, 140, 144, 168, 192],
    },
    '20M': {
        'pitch_mm': 20.0,
        'z_min': 14, 'z_max': 160,
        'z_typical': [18, 20, 21, 22, 24, 25, 26, 28, 30, 32, 34, 36, 38,
                      40, 42, 44, 48, 50, 56, 60, 64, 72, 80, 84, 90, 96,
                      100, 112, 120, 140, 144, 160],
    },
}

# Family-to-size lookup
MODEL_TABLE = {
    'HTD': HTD_MODELS,
    # Other families are listed for reference and disabled in the dialog.
    'GT': {mid: {'pitch_mm': pitch, 'z_min': 12, 'z_max': 400}
           for mid, pitch in (('2GT', 2.0), ('3GT', 3.0), ('5GT', 5.0))},
    'RPP': {},
    'T': {},
    'AT': {},
    'MXL': {},
}

# ---------------------------------------------------------------------------
# Lookup functions
# ---------------------------------------------------------------------------


def family_ids():
    """Return the family IDs with supported families first."""
    impl = [k for k, v in FAMILIES.items() if v['implemented']]
    todo = [k for k, v in FAMILIES.items() if not v['implemented']]
    return impl + todo


def family(fid):
    """Return the family definition, or None if it is missing."""
    return FAMILIES.get(fid)


def is_implemented(fid):
    f = FAMILIES.get(fid)
    return bool(f and f['implemented'])


def model_ids(fid):
    """Return sizes for the family."""
    return list(MODEL_TABLE.get(fid, {}).keys())


def model(fid, mid):
    """Return size data, or None if it is missing."""
    return MODEL_TABLE.get(fid, {}).get(mid)


def pitch_mm(mid):
    """Look up the standard pitch in mm. Return None if it is missing."""
    return PITCH_TABLE_MM.get(mid)


def all_model_ids():
    """Return all declared sizes, including unavailable families."""
    out = []
    for fid in FAMILIES:
        out.extend(FAMILIES[fid]['models'])
    return out


def model_family(mid):
    """Look up the family that owns a size."""
    for fid, f in FAMILIES.items():
        if mid in f['models']:
            return fid
    return None


def full_model_name(fid, mid):
    """Format a full size label such as 'HTD 5M'."""
    f = FAMILIES.get(fid)
    if not f:
        return mid
    short = fid
    return '{0} {1}'.format(short, mid)


def belt_width_range_mm(mid):
    """Return typical belt widths in mm for the dialog."""
    table = {
        '2M': (3.0, 15.0),
        '3M': (6.0, 30.0),
        '5M': (9.0, 40.0),
        '8M': (12.0, 85.0),
        '14M': (20.0, 170.0),
        '20M': (30.0, 230.0),
    }
    return table.get(mid)


def describe(mid):
    """Return a short size description for the dialog."""
    fid = model_family(mid)
    p = pitch_mm(mid)
    if fid is None or p is None:
        return 'Unknown Size'
    f = FAMILIES[fid]
    return '{0} | Pitch {1:g} mm | {2}'.format(f['name'], p, f['standard'])

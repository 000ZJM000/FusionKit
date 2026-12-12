"""
doc_intent.py - Classify Fusion design intent.

Fusion design intents differ in how they handle components:

    Part     permits one component in the document.
    Assembly permits multiple child components.
    Hybrid   supports both workflows.

A moving worm gear assembly needs separate wheel and worm components
for the revolute joints. Choose a path after checking design intent:

    1) PART     -> Build and position two solids in the root component without joints.
    2) ASSEMBLY -> Create components. Stop with an error if creation fails.
    3) Others   -> Use the normal generation path.

The Autodesk SDK marks Design.designIntent as a preview feature.
（"may change in future releases. Do not use it in distributed programs."），
If the value is unavailable or unknown, classify it as UNKNOWN
so an API change does not interrupt generation.

TestDocIntent in test_math.py exercises this module without adsk.
"""

# Document intent constants
PART = "PART"
ASSEMBLY = "ASSEMBLY"
HYBRID = "HYBRID"
UNKNOWN = "UNKNOWN"

# Generation strategies
STRATEGY_NORMAL = "NORMAL"                      # Create child components.
STRATEGY_PART_NO_JOINTS = "PART_NO_JOINTS"      # Build in the root component without assembly joints.
STRATEGY_ABORT = "ABORT"                        # Stop and report the error.


def same_intent(a, b) -> bool:
    """Compare two design intent enum values.

    SWIG enum wrappers can differ in how they implement __eq__.
    Try identity, then equality, then compare the last string segment.
    """
    if a is None or b is None:
        return False
    if a is b:
        return True
    try:
        if a == b:
            return True
    except Exception:
        pass
    ta = str(a).rsplit(".", 1)[-1].rstrip(">").split(":")[0].strip().lower()
    tb = str(b).rsplit(".", 1)[-1].rstrip(">").split(":")[0].strip().lower()
    return ta == tb


def read_doc_intent(design):
    """Read design.designIntent. Return None if the property is unavailable."""
    if design is None:
        return None
    try:
        return design.designIntent
    except Exception:
        return None


def classify(design, intent_types=None) -> str:
    """Classify the document as PART, ASSEMBLY, HYBRID, or UNKNOWN.

    :param design: adsk.fusion.Design object
    :param intent_types: adsk.fusion.DesignIntentTypes, or None for UNKNOWN
    """
    if intent_types is None:
        return UNKNOWN

    part = getattr(intent_types, "PartDesignIntentType", None)
    assy = getattr(intent_types, "AssemblyDesignIntentType", None)
    hyb = getattr(intent_types, "HybridDesignIntentType", None)

    intent = read_doc_intent(design)
    if intent is None:
        return UNKNOWN

    if same_intent(intent, part):
        return PART
    if same_intent(intent, assy):
        return ASSEMBLY
    if same_intent(intent, hyb):
        return HYBRID
    return UNKNOWN


def strategy_for(doc_kind: str, is_multi_part: bool) -> str:
    """Choose a strategy for the document intent and required component count.

    :param doc_kind: result from classify()
    :param is_multi_part: whether the operation requires multiple components
                          (True for Assembly, False for Wheel Only or Worm Only).
    """
    if is_multi_part:
        if doc_kind == PART:
            # Use the root component and skip joints in Part designs.
            return STRATEGY_PART_NO_JOINTS
        if doc_kind == ASSEMBLY:
            # An Assembly design should accept child components. If creation fails, let the caller report the error.
            return STRATEGY_NORMAL
        return STRATEGY_NORMAL

    # Single part
    if doc_kind == PART:
        # A Part design also needs a single generated body to use the root component.
        return STRATEGY_PART_NO_JOINTS
    return STRATEGY_NORMAL


def describe(doc_kind: str) -> str:
    """Return the display name for the design intent."""
    return {
        PART: "Part Design",
        ASSEMBLY: "Assembly Design",
        HYBRID: "Hybrid Design",
    }.get(doc_kind, "Unknown Design Intent")

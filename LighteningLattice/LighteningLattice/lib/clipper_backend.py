"""Load the offline, ABI-matched Windows Clipper wheel bundled with the add-in."""
from pathlib import Path
import importlib
import sys


def load_clipper():
    version = f"cp{sys.version_info.major}{sys.version_info.minor}"
    folder = Path(__file__).resolve().parents[1] / "_vendor" / version
    if not folder.is_dir():
        raise RuntimeError(
            f"Missing geometry library for {version} . This package supports Windows x64 with Python 3.11–3.14."
            "Run tools/vendor_deps.py to bundle a wheel that matches your Fusion installation."
        )
    sys.path.insert(0, str(folder))
    try:
        return importlib.import_module("pyclipper")
    except ImportError as exc:
        raise RuntimeError(f"Could not load the Clipper geometry library for {version} :{exc}") from exc
    finally:
        sys.path.remove(str(folder))


pc = load_clipper()

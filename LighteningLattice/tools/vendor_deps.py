"""Fetch pinned, hash-verified PyPI wheels. Runtime use is completely offline."""
import hashlib
import json
from pathlib import Path
import urllib.request
import zipfile
import io

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1.4.0"


def main():
    with urllib.request.urlopen(f"https://pypi.org/pypi/pyclipper/{VERSION}/json") as response:
        metadata = json.load(response)
    records = []
    for abi in ("cp311", "cp312", "cp313", "cp314"):
        wheel = next(item for item in metadata["urls"]
                     if f"-{abi}-{abi}-win_amd64.whl" in item["filename"])
        with urllib.request.urlopen(wheel["url"]) as response:
            data = response.read()
        digest = hashlib.sha256(data).hexdigest()
        if digest != wheel["digests"]["sha256"]:
            raise RuntimeError("Wheel SHA256 does not match PyPI metadata")
        target = ROOT / "LighteningLattice" / "_vendor" / abi
        target.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for name in archive.namelist():
                # Wheels are untrusted archive input; enforce containment.
                path = (target / name).resolve()
                if not path.is_relative_to(target.resolve()):
                    raise RuntimeError(f"Unsafe archive path: {name}")
                if name.endswith("/"):
                    path.mkdir(parents=True, exist_ok=True)
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(archive.read(name))
        records.append({"abi": abi, "filename": wheel["filename"],
                        "sha256": digest, "url": wheel["url"]})
        print(f"Bundled {wheel['filename']} ({len(data):,} bytes)")
    (ROOT / "LighteningLattice" / "_vendor" / "provenance.json").write_text(
        json.dumps({"package": "pyclipper", "version": VERSION, "wheels": records}, indent=2),
        encoding="utf-8")


if __name__ == "__main__":
    main()

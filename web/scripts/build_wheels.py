# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Put the wheels the web app runs in ``web/public/wheels``: life-model, built from this checkout, and Mesa.

The other dependencies come with Pyodide. NetworkX is left out: Mesa does without it, and life-model does not use it. Run it with Python 3.12 or later: ``python web/scripts/build_wheels.py``.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WHEELS = ROOT / "web" / "public" / "wheels"
DOWNLOADED = ("mesa==3.5.5",)


def pip(*args: str) -> None:
    subprocess.run([sys.executable, "-m", "pip", "--disable-pip-version-check", *args], check=True)


def main() -> None:
    shutil.rmtree(WHEELS, ignore_errors=True)
    WHEELS.mkdir(parents=True)
    # setuptools copies whatever an earlier build left here into the wheel, deleted modules included.
    shutil.rmtree(ROOT / "build" / "lib", ignore_errors=True)
    pip("wheel", "--quiet", "--no-deps", "--wheel-dir", str(WHEELS), str(ROOT))
    pip("download", "--quiet", "--no-deps", "--only-binary=:all:", "--dest", str(WHEELS), *DOWNLOADED)
    names = sorted(path.name for path in WHEELS.glob("*.whl"))
    (WHEELS / "manifest.json").write_text(json.dumps({"wheels": names}, indent=2) + "\n", encoding="utf-8")
    print("\n".join(names))


if __name__ == "__main__":
    main()

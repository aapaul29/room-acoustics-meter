"""Build the submission zip of the core C files (guide's checklist):
core/, firmware/App/, firmware/Core/Src/main.c, plus the host test harness;
no Drivers/, no CMSIS-DSP sources, no build output.

Usage:  python tools/make_zip.py      ->  dist/room-acoustics-meter_core.zip
"""
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
INCLUDE = [
    ("core", "**/*.[ch]"),
    ("firmware/App", "**/*.[ch]"),
    ("firmware/Core/Src", "main.c"),
    ("firmware/Core/Inc", "main.h"),
    ("firmware", "CMakeLists.txt"),
    ("host", "*.[ch]"),
    ("host", "CMakeLists.txt"),
    ("host/tests", "*.c"),
]


def main():
    DIST.mkdir(exist_ok=True)
    out = DIST / "room-acoustics-meter_core.zip"
    files = sorted({p for d, pat in INCLUDE for p in (ROOT / d).glob(pat) if p.is_file()})
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, Path("room-acoustics-meter") / p.relative_to(ROOT))
    for p in files:
        print(" ", p.relative_to(ROOT).as_posix())
    print(f"{len(files)} files -> {out.relative_to(ROOT)} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()

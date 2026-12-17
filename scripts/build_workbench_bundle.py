"""Package the Next.js static export for the existing Python Render service."""

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from core.workbench_assets import workbench_entries

root = Path(__file__).resolve().parents[1] / "frontend"
export = root / "out"


def same_assets(first, second):
    """Compare shipped bytes independently of the Python/zlib compressor version."""
    with ZipFile(first) as left, ZipFile(second) as right:
        return sorted(left.namelist()) == sorted(right.namelist()) and all(
            left.read(name) == right.read(name) for name in left.namelist()
        )


def main(*, check=False):
    if not (export / "scanner" / "index.html").is_file():
        raise SystemExit("Build the frontend with npm run build before packaging it.")
    candidate = root / "workbench.tmp.zip"
    try:
        with ZipFile(
            candidate, "w", compression=ZIP_DEFLATED, compresslevel=9
        ) as bundle:
            for path in sorted(export.rglob("*")):
                if path.is_file():
                    entry = ZipInfo(path.relative_to(export).as_posix())
                    bundle.writestr(
                        entry,
                        path.read_bytes(),
                        compress_type=ZIP_DEFLATED,
                        compresslevel=9,
                    )
        with ZipFile(candidate) as bundle:
            workbench_entries(bundle, candidate.stat().st_size)
        if check:
            if not same_assets(candidate, root / "workbench.zip"):
                raise SystemExit(
                    "Rebuilt workbench assets differ from the committed bundle."
                )
            print("Committed workbench assets match the rebuilt export.")
        else:
            candidate.replace(root / "workbench.zip")
    finally:
        candidate.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    main(check=parser.parse_args().check)

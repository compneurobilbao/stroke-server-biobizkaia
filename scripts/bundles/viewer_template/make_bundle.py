#!/usr/bin/env python3
"""Build the reference bundle ``mni152nlin6asym-t1w-2mm`` 1.0.0 (type ``viewer-template``): the
MNI152NLin6Asym T1w template at 2 mm, on exactly the working grid of the lesion masks
(91 x 109 x 91, the TemplateFlow ``res-02`` grid), served by ``GET /api/v1/viewer/template`` as
the background of the read-only viewer (docs/reference-data.md, "The viewer-template bundle").

    python scripts/bundles/viewer_template/make_bundle.py --out WORK/bundle
    python scripts/bundles/viewer_template/make_bundle.py --out WORK/bundle --source FILE
    python scripts/bundles/viewer_template/make_bundle.py --print-checksum [--source FILE]

The image is downloaded from TemplateFlow at a pinned URL (or read from ``--source``, a copy
of the same file) and checked against the pinned size and MD5 (the TemplateFlow git-annex key
of the file, ``MD5E-s<size>--<md5>``, which is also the ETag of the S3 object) and, once filled
in below, the pinned SHA-256. The bundle is written to ``OUT/mni152nlin6asym-t1w-2mm/1.0.0``;
register it with ``scripts/bundles/registry.py register``.

Licence: the template is FSL's MNI152 non-linear 6th generation average, distributed with FSL
under the FSL licence (non-commercial use). The bundle records it as not redistributable:
**never commit it, bake it into an image or put it in a release**; build it on each server.

Needs Python 3.10+, nibabel, numpy and PyYAML (the backend environment has them).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import urllib.request
from pathlib import Path

import nibabel as nib
import numpy as np
import yaml

BUNDLE_ID = "mni152nlin6asym-t1w-2mm"
BUNDLE_VERSION = "1.0.0"
BUNDLE_TYPE = "viewer-template"
SPACE = "MNI152NLin6Asym"
TEMPLATE_FILE = "template.nii.gz"

SOURCE_NAME = "tpl-MNI152NLin6Asym_res-02_T1w.nii.gz"
SOURCE_URL = f"https://templateflow.s3.amazonaws.com/tpl-MNI152NLin6Asym/{SOURCE_NAME}"
# Pinned from the TemplateFlow repository tpl-MNI152NLin6Asym: the file is the git-annex key
# MD5E-s1412252--b28139dd120e83da003d717b5ef51f42.nii.gz, and the S3 object has the same
# size and ETag.
SOURCE_SIZE = 1412252
SOURCE_MD5 = "b28139dd120e83da003d717b5ef51f42"
# TemplateFlow publishes no SHA-256 of this file; this value was computed with
# --print-checksum on the first build, whose size and MD5 matched the pins above.
SOURCE_SHA256: str | None = "2a814da50173599a857d96246dc057d548072bd6dffa499f75724dbad20792b1"

# The platform's working grid (fixtures/io.py MNI2_SHAPE and MNI2_AFFINE).
GRID_SHAPE = (91, 109, 91)
GRID_AFFINE = np.array(
    [[-2, 0, 0, 90], [0, 2, 0, -126], [0, 0, 2, -72], [0, 0, 0, 1]], dtype=np.float64
)

TERMS_URL = "https://fsl.fmrib.ox.ac.uk/fsl/docs/license.html"
CITATION = (
    "Evans AC, Janke AL, Collins DL, Baillet S. Brain templates and atlases. NeuroImage 62, "
    "911-922 (2012). https://doi.org/10.1016/j.neuroimage.2012.01.024. TemplateFlow: "
    "FAIR-sharing of multi-scale, multi-species brain models. Nature Methods 19, 1568-1571 "
    "(2022). https://doi.org/10.1038/s41592-022-01681-2"
)
LICENCE_NOTES = (
    "FSL's MNI152 non-linear 6th generation T1w average (MNI152NLin6Asym), as distributed by "
    "TemplateFlow (tpl-MNI152NLin6Asym, whose template_description.json says 'See LICENSE "
    "file' while the repository has no LICENSE file). The same image is distributed with FSL "
    "under the FSL licence, which allows non-commercial use only. Treated as not "
    "redistributable: install it on each server from the source, never commit it, never put "
    "it in an image, a release tarball or an on-premise installer."
)

README = f"""# {BUNDLE_ID} {BUNDLE_VERSION}

Background image of the read-only viewer (bundle type `{BUNDLE_TYPE}`), served by
`GET /api/v1/viewer/template`.

## Content

- `{TEMPLATE_FILE}`: the TemplateFlow file `{SOURCE_NAME}` (FSL's MNI152 non-linear 6th
  generation T1w average, {SPACE}, 2 mm, 91 x 109 x 91) on the working grid of the platform's
  lesion masks. TemplateFlow stores it with the x axis increasing (RAS, origin x = -90 mm),
  the working grid has it decreasing (x = -2 mm, origin x = 90 mm, as FSL): the voxel array is
  flipped along that axis, which maps every voxel centre to itself (no interpolation, values
  unchanged); `metadata.reoriented` records it.

## Source

{SOURCE_URL}
(size {SOURCE_SIZE} bytes, MD5 {SOURCE_MD5}; SHA-256 in `bundle.yaml` metadata). Built by
`scripts/bundles/viewer_template/make_bundle.py` of the stroke-server repository.

## Licence

{LICENCE_NOTES}

Terms: {TERMS_URL}

## Cite

{CITATION}
"""


def digest(path: Path, algorithm: str) -> str:
    h = hashlib.new(algorithm)
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(dest: Path) -> Path:
    """Download the pinned URL to ``dest`` (no checks here)."""
    request = urllib.request.Request(
        SOURCE_URL, headers={"User-Agent": "bundle-builder"}
    )
    with urllib.request.urlopen(request, timeout=120) as response, open(
        dest, "wb"
    ) as out:
        shutil.copyfileobj(response, out)
    return dest


def check_source(path: Path, sha256_pin: str | None) -> dict:
    """Size, MD5 and (when pinned) SHA-256 of the source; returns the checksums."""
    size = path.stat().st_size
    md5 = digest(path, "md5")
    sha = digest(path, "sha256")
    problems = []
    if size != SOURCE_SIZE:
        problems.append(f"size {size} != pinned {SOURCE_SIZE}")
    if md5 != SOURCE_MD5:
        problems.append(f"MD5 {md5} != pinned {SOURCE_MD5}")
    if sha256_pin and sha != sha256_pin.lower():
        problems.append(f"SHA-256 {sha} != pinned {sha256_pin}")
    if problems:
        raise SystemExit(f"{path}: " + "; ".join(problems))
    return {"size_bytes": size, "md5": md5, "sha256": sha}


def load_on_grid(path: Path) -> tuple[nib.Nifti1Image, bool]:
    """The source on the working grid, and whether its voxel axes had to be flipped.

    Only an exact reordering of the same voxel centres is accepted (axis flips or
    permutations, found with nibabel's orientation tools); anything that would need
    resampling is refused.
    """
    img = nib.load(str(path))
    if img.shape[:3] != GRID_SHAPE and sorted(img.shape[:3]) != sorted(GRID_SHAPE):
        raise SystemExit(f"{path}: shape {img.shape} is not the working grid {GRID_SHAPE}")
    if np.allclose(img.affine, GRID_AFFINE, atol=1e-4) and img.shape[:3] == GRID_SHAPE:
        return img, False
    transform = nib.orientations.ornt_transform(
        nib.orientations.io_orientation(img.affine),
        nib.orientations.io_orientation(GRID_AFFINE),
    )
    reoriented = img.as_reoriented(transform)
    if reoriented.shape[:3] != GRID_SHAPE or not np.allclose(
        reoriented.affine, GRID_AFFINE, atol=1e-4
    ):
        raise SystemExit(f"{path}: affine differs from the working grid:\n{img.affine}")
    return reoriented, True


def check_grid(img: nib.Nifti1Image) -> dict:
    data = np.asarray(img.dataobj, dtype=np.float32)
    return {"min": float(data.min()), "max": float(data.max())}


def write_bundle(
    source: Path,
    out_root: Path,
    checksums: dict,
    value_range: dict,
    image: nib.Nifti1Image | None = None,
) -> Path:
    out = out_root / BUNDLE_ID / BUNDLE_VERSION
    if out.exists():
        raise SystemExit(f"{out} exists; bundle versions are immutable")
    out.mkdir(parents=True)
    if image is None:
        shutil.copyfile(source, out / TEMPLATE_FILE)
    else:
        # reoriented: write the flipped array with the working-grid affine (exact, no resampling)
        nib.save(image, str(out / TEMPLATE_FILE))
    (out / "README.md").write_text(README, encoding="utf-8")
    files = []
    for p in sorted(out.iterdir(), key=lambda q: q.name.encode()):
        files.append(
            {
                "path": p.name,
                "sha256": digest(p, "sha256"),
                "size_bytes": p.stat().st_size,
            }
        )
    lines = "".join(f"{f['sha256']}  {f['path']}\n" for f in files)
    doc = {
        "contract_version": "1.0",
        "kind": "Bundle",
        "id": BUNDLE_ID,
        "version": BUNDLE_VERSION,
        "type": BUNDLE_TYPE,
        "title": "MNI152NLin6Asym T1w template, 2 mm (viewer background)",
        "description": (
            "FSL's MNI152 non-linear 6th generation T1w average at 2 mm on the working grid of "
            "the lesion masks (91 x 109 x 91), from TemplateFlow; the anatomical background of "
            "the read-only viewer when a run has no CT in MNI space."
        ),
        "synthetic": False,
        "licence": {
            "spdx": "LicenseRef-FSL",
            "redistributable": False,
            "terms_url": TERMS_URL,
            "notes": LICENCE_NOTES,
        },
        "citation": CITATION,
        "metadata": {
            "space": SPACE,
            "modality": "T1w",
            "grid_shape": list(GRID_SHAPE),
            "voxel_size_mm": 2.0,
            "template_file": TEMPLATE_FILE,
            "value_min": value_range["min"],
            "value_max": value_range["max"],
            "source_url": SOURCE_URL,
            "source_size_bytes": checksums["size_bytes"],
            "source_md5": checksums["md5"],
            "source_sha256": checksums["sha256"],
            "reoriented": image is not None,
            "built_with": "scripts/bundles/viewer_template/make_bundle.py",
        },
        "content_digest": "sha256:" + hashlib.sha256(lines.encode("utf-8")).hexdigest(),
        "files": files,
    }
    (out / "bundle.yaml").write_text(
        yaml.safe_dump(doc, sort_keys=False, width=100), encoding="utf-8"
    )
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument(
        "--out", type=Path, help="directory under which <id>/<version>/ is written"
    )
    ap.add_argument(
        "--source", type=Path, help=f"local copy of {SOURCE_NAME} (no download)"
    )
    ap.add_argument(
        "--sha256", default=SOURCE_SHA256, help="pinned SHA-256 of the source"
    )
    ap.add_argument(
        "--print-checksum",
        action="store_true",
        help="check size and MD5, print size, MD5 and SHA-256 of the source and stop",
    )
    args = ap.parse_args(argv)
    if not args.print_checksum and args.out is None:
        ap.error("--out is required unless --print-checksum is given")

    with tempfile.TemporaryDirectory() as tmp:
        source = args.source or fetch(Path(tmp) / SOURCE_NAME)
        checksums = check_source(source, None if args.print_checksum else args.sha256)
        if args.print_checksum:
            print(json.dumps({"url": SOURCE_URL, **checksums}, indent=1))
            return 0
        if not args.sha256:
            print(
                "warning: no SHA-256 is pinned (SOURCE_SHA256); size and MD5 were checked, "
                f"SHA-256 recorded as {checksums['sha256']}",
                file=sys.stderr,
            )
        img, flipped = load_on_grid(source)
        value_range = check_grid(img)
        out = write_bundle(
            source, args.out, checksums, value_range, image=img if flipped else None
        )
    print(json.dumps({"bundle": str(out), **checksums}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

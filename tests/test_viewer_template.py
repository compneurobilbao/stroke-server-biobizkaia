"""``GET /api/v1/viewer/template`` (card VIEW-01): the viewer background served from the
``viewer-template`` reference bundle.

Every bundle here is synthetic (a few bytes that stand in for the image); the real template
is never part of the repository.
"""

from __future__ import annotations

import dataclasses
import hashlib
from pathlib import Path

import pytest
import yaml

from app.api.v1.deps import get_orchestration
from app.main import app
from contracts import validate as v
from orchestrator.bundle_resolver import RegistryBundleResolver
from orchestrator.bundles import BundleRegistry, SqlAlchemyStore
from tests.test_api import auth_headers
from tests.test_api_v1 import V1Env, nifti_gz

URL = "/api/v1/viewer/template"


def make_template_bundle(
    dest: Path,
    *,
    version: str = "1.0.0",
    bundle_id: str = "synthetic-viewer-template",
    image: bytes | None = None,
    image_name: str = "template.nii.gz",
) -> Path:
    dest.mkdir(parents=True)
    files = {image_name: image if image is not None else nifti_gz(b"synthetic")}
    files["README.md"] = b"Synthetic viewer template for the tests.\n"
    entries = []
    for rel, data in sorted(files.items()):
        (dest / rel).write_bytes(data)
        entries.append(
            {
                "path": rel,
                "sha256": hashlib.sha256(data).hexdigest(),
                "size_bytes": len(data),
            }
        )
    manifest = {
        "contract_version": "1.0",
        "kind": "Bundle",
        "id": bundle_id,
        "version": version,
        "type": "viewer-template",
        "title": "Synthetic viewer template",
        "synthetic": True,
        "licence": {"spdx": "CC0-1.0", "redistributable": True},
        "metadata": {"space": "MNI152NLin6Asym", "grid_shape": [91, 109, 91]},
        "content_digest": v.bundle_digest(entries),
        "files": entries,
    }
    (dest / "bundle.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    return dest


class Env(V1Env):
    """The v1 environment with a real bundle registry on the test database."""

    def __init__(self, client, tmp_path: Path):
        super().__init__(client)
        self.bundle_root = tmp_path / "bundles"
        self.services = dataclasses.replace(
            self.services,
            bundles=RegistryBundleResolver(self.bundle_root, self.Session),
        )
        app.dependency_overrides[get_orchestration] = lambda: self.services
        self.tmp = tmp_path

    def register(self, **kwargs) -> Path:
        name = f"src-{kwargs.get('bundle_id', 'x')}-{kwargs.get('version', '1.0.0')}"
        source = make_template_bundle(self.tmp / name, **kwargs)
        with self.Session() as session:
            registry = BundleRegistry(self.bundle_root, SqlAlchemyStore(session))
            record = registry.register(source)
        return self.bundle_root / record.storage_path


@pytest.fixture()
def env(client, tmp_path):
    yield Env(client, tmp_path)


def test_requires_authentication(env):
    assert env.client.get(URL).status_code == 401


def test_404_when_no_template_is_registered(env):
    r = env.client.get(URL, headers=env.alice)
    assert r.status_code == 404
    assert r.json()["code"] == "viewer_template_not_found"


def test_streams_the_registered_template_to_every_role(env):
    image = nifti_gz(b"background")
    env.register(image=image)
    for headers in (env.alice, env.admin):
        r = env.client.get(URL, headers=headers)
        assert r.status_code == 200, r.text
        assert r.content == image
        assert r.headers["content-type"] == "application/gzip"
        assert r.headers["x-bundle-id"] == "synthetic-viewer-template"
        assert r.headers["x-bundle-version"] == "1.0.0"


@pytest.mark.parametrize("role", ["reviewer", "coordinator"])
def test_reserved_human_roles_may_read_it(env, role):
    env.register()
    headers, _ = auth_headers(
        env.client, f"{role}@example.org", "secret-pass", role=role
    )
    assert env.client.get(URL, headers=headers).status_code == 200


def test_service_accounts_are_refused(env):
    env.register()
    headers, _ = auth_headers(
        env.client, "svc@example.org", "secret-pass", role="service"
    )
    assert env.client.get(URL, headers=headers).status_code == 403


def test_highest_version_wins_and_withdrawn_is_skipped(env):
    env.register(image=nifti_gz(b"one"))
    two = nifti_gz(b"two")  # gzip stores a time stamp: build the bytes once
    env.register(version="1.1.0", image=two)
    r = env.client.get(URL, headers=env.alice)
    assert r.headers["x-bundle-version"] == "1.1.0"
    assert r.content == two
    with env.Session() as session:
        BundleRegistry(env.bundle_root, SqlAlchemyStore(session)).withdraw(
            "synthetic-viewer-template", "1.1.0"
        )
    r = env.client.get(URL, headers=env.alice)
    assert r.headers["x-bundle-version"] == "1.0.0"


def test_other_bundle_types_are_not_served(env, tmp_path):
    from tests.test_bundles import make_bundle

    source = make_bundle(tmp_path / "other", btype="space-transform")
    with env.Session() as session:
        BundleRegistry(env.bundle_root, SqlAlchemyStore(session)).register(source)
    assert env.client.get(URL, headers=env.alice).status_code == 404


def test_tampered_template_answers_503(env):
    stored = env.register()
    (stored / "template.nii.gz").write_bytes(
        b"x"
    )  # size changes: the quick check fails
    r = env.client.get(URL, headers=env.alice)
    assert r.status_code == 503
    assert r.json()["code"] == "viewer_template_unavailable"


def test_bundle_without_the_image_answers_503(env):
    env.register(image_name="other.nii.gz")
    r = env.client.get(URL, headers=env.alice)
    assert r.status_code == 503
    assert r.json()["code"] == "viewer_template_unavailable"


# ------------------------------------------------- builder (synthetic image, no download)


def _builder():
    import importlib.util

    path = (
        Path(__file__).resolve().parents[1]
        / "scripts/bundles/viewer_template/make_bundle.py"
    )
    spec = importlib.util.spec_from_file_location("viewer_template_builder", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _synthetic_grid_image(path: Path, shape=(91, 109, 91)) -> Path:
    import nibabel as nib
    import numpy as np

    mk = _builder()
    data = np.zeros(shape, np.float32)
    data[30:60, 30:80, 30:60] = 5000.0
    nib.save(nib.Nifti1Image(data, mk.GRID_AFFINE), str(path))
    return path


def test_builder_writes_a_registrable_non_redistributable_bundle(tmp_path, monkeypatch):
    mk = _builder()
    source = _synthetic_grid_image(tmp_path / "synthetic.nii.gz")
    monkeypatch.setattr(mk, "SOURCE_SIZE", source.stat().st_size)
    monkeypatch.setattr(mk, "SOURCE_MD5", mk.digest(source, "md5"))
    sha = mk.digest(source, "sha256")
    assert (
        mk.main(
            ["--source", str(source), "--out", str(tmp_path / "out"), "--sha256", sha]
        )
        == 0
    )

    out = tmp_path / "out" / mk.BUNDLE_ID / mk.BUNDLE_VERSION
    assert (out / "template.nii.gz").read_bytes() == source.read_bytes()
    manifest = yaml.safe_load((out / "bundle.yaml").read_text(encoding="utf-8"))
    assert manifest["type"] == "viewer-template"
    assert manifest["licence"]["redistributable"] is False
    assert manifest["licence"]["spdx"] == "LicenseRef-FSL"
    assert manifest["metadata"]["source_sha256"] == sha
    assert manifest["metadata"]["grid_shape"] == [91, 109, 91]
    record = BundleRegistry(tmp_path / "root").register(out)
    assert record.redistributable is False


def test_builder_refuses_a_wrong_checksum_or_grid(tmp_path, monkeypatch):
    mk = _builder()
    source = _synthetic_grid_image(tmp_path / "synthetic.nii.gz")
    with pytest.raises(SystemExit, match="MD5"):
        mk.main(["--source", str(source), "--out", str(tmp_path / "a")])
    monkeypatch.setattr(mk, "SOURCE_SIZE", source.stat().st_size)
    monkeypatch.setattr(mk, "SOURCE_MD5", mk.digest(source, "md5"))
    with pytest.raises(SystemExit, match="SHA-256"):
        mk.main(
            [
                "--source",
                str(source),
                "--out",
                str(tmp_path / "b"),
                "--sha256",
                "0" * 64,
            ]
        )

    wrong = _synthetic_grid_image(tmp_path / "wrong.nii.gz", shape=(91, 109, 90))
    monkeypatch.setattr(mk, "SOURCE_SIZE", wrong.stat().st_size)
    monkeypatch.setattr(mk, "SOURCE_MD5", mk.digest(wrong, "md5"))
    with pytest.raises(SystemExit, match="working grid"):
        mk.main(
            [
                "--source",
                str(wrong),
                "--out",
                str(tmp_path / "c"),
                "--sha256",
                mk.digest(wrong, "sha256"),
            ]
        )
    assert not (tmp_path / "c").exists()


def test_builder_flips_a_ras_source_onto_the_working_grid_exactly(tmp_path, monkeypatch):
    # TemplateFlow stores the template with x increasing (RAS, origin x = -90 mm); the working
    # grid has x decreasing (origin x = 90 mm). The builder must flip the array, not resample.
    import nibabel as nib
    import numpy as np

    mk = _builder()
    rng = np.random.default_rng(0)
    grid_data = rng.random((91, 109, 91)).astype(np.float32)
    ras_affine = mk.GRID_AFFINE.copy()
    ras_affine[0, 0], ras_affine[0, 3] = 2.0, -90.0
    source = tmp_path / "ras.nii.gz"
    nib.save(nib.Nifti1Image(grid_data[::-1].copy(), ras_affine), str(source))
    monkeypatch.setattr(mk, "SOURCE_SIZE", source.stat().st_size)
    monkeypatch.setattr(mk, "SOURCE_MD5", mk.digest(source, "md5"))
    sha = mk.digest(source, "sha256")
    assert mk.main(["--source", str(source), "--out", str(tmp_path / "out"), "--sha256", sha]) == 0

    out = tmp_path / "out" / mk.BUNDLE_ID / mk.BUNDLE_VERSION
    written = nib.load(str(out / "template.nii.gz"))
    assert written.shape == mk.GRID_SHAPE
    assert np.allclose(written.affine, mk.GRID_AFFINE)
    # same value at the same world coordinate: exact reordering, no interpolation
    assert np.array_equal(np.asarray(written.dataobj, dtype=np.float32), grid_data)
    manifest = yaml.safe_load((out / "bundle.yaml").read_text(encoding="utf-8"))
    assert manifest["metadata"]["reoriented"] is True
    assert manifest["metadata"]["source_sha256"] == sha
    BundleRegistry(tmp_path / "root").register(out)


def test_builder_refuses_a_grid_that_needs_resampling(tmp_path, monkeypatch):
    import nibabel as nib
    import numpy as np

    mk = _builder()
    shifted = mk.GRID_AFFINE.copy()
    shifted[0, 3] += 1.0  # same orientation, voxel centres moved by 1 mm
    source = tmp_path / "shifted.nii.gz"
    nib.save(nib.Nifti1Image(np.zeros((91, 109, 91), np.float32), shifted), str(source))
    monkeypatch.setattr(mk, "SOURCE_SIZE", source.stat().st_size)
    monkeypatch.setattr(mk, "SOURCE_MD5", mk.digest(source, "md5"))
    with pytest.raises(SystemExit, match="working grid"):
        mk.main(
            ["--source", str(source), "--out", str(tmp_path / "o"), "--sha256", mk.digest(source, "sha256")]
        )

"""CITATION.cff and codemeta.json (card FAIR-01): valid, consistent, version in sync.

The files are checked offline against the subset schemas in ``tests/schemas/`` (CFF 1.2.0
and CodeMeta 3.0, the keys this repository uses). Their version must be the platform
version the repository reports: the FastAPI app version in ``backend/app/main.py`` and the
frontend package version, which must agree.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import jsonschema
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = Path(__file__).resolve().parent / "schemas"


def _schema(name: str) -> dict:
    return json.loads((SCHEMAS / name).read_text(encoding="utf-8"))


def citation() -> dict:
    return yaml.safe_load((ROOT / "CITATION.cff").read_text(encoding="utf-8"))


def codemeta() -> dict:
    return json.loads((ROOT / "codemeta.json").read_text(encoding="utf-8"))


def platform_version() -> str:
    main = (ROOT / "backend" / "app" / "main.py").read_text(encoding="utf-8")
    match = re.search(r'^\s*version="([^"]+)"', main, re.MULTILINE)
    assert match, "backend/app/main.py declares no app version"
    package = json.loads((ROOT / "frontend" / "package.json").read_text("utf-8"))
    assert package["version"] == match.group(
        1
    ), "backend/app/main.py and frontend/package.json report different versions"
    return match.group(1)


def _validator(name: str):
    schema = _schema(name)
    cls = jsonschema.validators.validator_for(schema)
    cls.check_schema(schema)
    return cls(schema, format_checker=cls.FORMAT_CHECKER)


def test_citation_cff_is_valid():
    errors = list(
        _validator("citation-cff-1.2.0-subset.schema.json").iter_errors(citation())
    )
    assert not errors, [e.message for e in errors]


def test_codemeta_is_valid():
    errors = list(_validator("codemeta-subset.schema.json").iter_errors(codemeta()))
    assert not errors, [e.message for e in errors]


def test_versions_match_the_platform_version():
    version = platform_version()
    assert str(citation()["version"]) == version
    assert codemeta()["version"] == version


def test_files_agree_and_name_only_the_lab_as_author():
    cff, meta = citation(), codemeta()
    assert [a["name"] for a in cff["authors"]] == [a["name"] for a in meta["author"]]
    assert [a["name"] for a in cff["authors"]] == ["Computational Neuroimaging Lab"]
    assert cff["repository-code"] == meta["codeRepository"]
    assert cff["keywords"] == meta["keywords"]
    for text in ((ROOT / "CITATION.cff").read_text("utf-8"), json.dumps(meta)):
        assert "orcid" not in text.lower()
        assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text), "no e-mail addresses"


def test_licence_is_declared_only_when_the_repository_has_one():
    has_licence = any(
        (ROOT / n).is_file() for n in ("LICENSE", "LICENSE.md", "LICENCE")
    )
    cff, meta = citation(), codemeta()
    assert ("license" in cff) == has_licence
    assert ("license" in meta) == has_licence

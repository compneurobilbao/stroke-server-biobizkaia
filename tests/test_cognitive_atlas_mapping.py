"""COGNET concepts to Cognitive Atlas (card FAIR-01): the optional mapping table is complete
and only maps by exact concept name (docs/fair.md, steps/cognet-stroke/README.md)."""

from __future__ import annotations

import csv
import re
from pathlib import Path

BUNDLE = Path(__file__).resolve().parents[1] / "steps" / "cognet-stroke" / "bundle"
COLUMNS = ["concept", "cognitive_atlas_id", "cognitive_atlas_name", "match", "note"]


def rows(name: str) -> tuple[list[dict], list[str] | None]:
    with (BUNDLE / name).open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        return list(reader), reader.fieldnames


def test_mapping_covers_every_concept_in_order():
    concepts, _ = rows("concepts.tsv")
    mapping, columns = rows("concepts-cognitive-atlas.tsv")
    assert columns == COLUMNS
    assert [r["concept"] for r in mapping] == [r["concept"] for r in concepts]


def test_mapped_rows_are_exact_name_matches_and_unmapped_rows_say_why():
    mapping, _ = rows("concepts-cognitive-atlas.tsv")
    for row in mapping:
        if row["match"] == "exact_name":
            assert re.fullmatch(r"trm_[A-Za-z0-9]+", row["cognitive_atlas_id"]), row
            assert row["cognitive_atlas_name"] == row["concept"].replace("_", " ")
        else:
            assert row["match"] == "none", row
            assert not row["cognitive_atlas_id"] and not row["cognitive_atlas_name"]
            assert row["note"], row

# cognet-stroke: COGNET-STROKE cognitive disconnection profile

Pipeline slot `cognet-profile`. Turns a lesion mask and a functional disconnection map (both on the
2 mm MNI152NLin6Asym working grid) into a cognitive disconnection profile: a score and a
permutation p-value per concept and per domain. Manifest: [`step.yaml`](step.yaml) (contract 1.2).

## Where the code lives

This wrapper is platform code and lives here, not in the author's repository. The
[COGNET-STROKE](https://github.com/compneurobilbao/COGNET-STROKE) repository (MIT) is consumed
**unmodified** at the commit pinned in [`upstream.env`](upstream.env) (the registry entry repeats
it as `source.upstream`; `pipelines/stroke-lnm/registry.py check` keeps the two equal): the
[`Dockerfile`](Dockerfile) copies its `src/cdr.py` byte for byte to
`/opt/upstream/COGNET-STROKE/src/cdr.py`, and the wrapper imports it from there
(`src/cognet_stroke_step/upstream.py`) and calls its `compute_cdr` and `compute_overlap`. Nothing
of the author's analysis environment (concept-map generation, brainsmash, neuromaps, nilearn,
pandas) is in the image: only numpy and nibabel (versions of the author's lock file), matplotlib
for the figure, and the SDK.

## Licence

The wrapper is MIT. The image also contains the author's `src/cdr.py` and the repository's
`LICENSE`: COGNET-STROKE is MIT since commit `64678b11` ("Add MIT License to the project"), which
adds only the licence file on top of `f98dbc8` (`src/cdr.py` unchanged) and is the commit the
wrapper pins. The consent of the co-author is taken as confirmed by the repository owner adding
the licence. Recorded in the registry entry's `licence_review` (`code: MIT`, reviewed). The
published 1.0.0 image predates the licence.

## What it computes

1. Inputs: an empty lesion is rejected (`mask_empty`); infinite values in the map are rejected
   (`disconnection_not_finite`); a map without any defined (non-NaN) value, or without one in any
   parcel, is rejected (`disconnection_map_undefined`); a map that is zero wherever it is defined
   fails QC (`disconnection_map_empty`).
2. The positive part and the magnitude of the negative part of the map, and the lesion, are
   reduced to the parcels of the bundle's parcellation (mean of the defined voxels per parcel; a
   parcel counts as lesioned if any voxel is). NaN voxels stay undefined in both parts (the
   author's workflow turns them into zeros before parcellating; the wrapper does not, so that an
   undefined parcel is not read as "no disconnection"). A parcel without any defined voxel is NaN.
3. For every concept of the bundle: the author's `compute_cdr` (mean inside the concept divided
   by the mean outside, with `nanmean`, so NaN parcels are left out of both means for the concept
   and for every null mask; p = fraction of null masks with a strictly larger value, at least
   1 / n_nulls) for both parts, and the author's `compute_overlap` for the lesion.
4. Around those calls, the wrapper adds: `flag: empty_mask` with a null score and a null p-value
   when the score is undefined (no defined parcel inside or outside the concept; the author's code
   returns NaN with p = 1 / n_nulls there, which would read as the strongest result), and
   `flag: zero_outside_mean` when the defined mean outside the concept is zero (the author's code
   then returns the inside mean). Bonferroni over concepts per measure; a domain's score is the
   mean of its concepts' finite scores, its p-value the smallest concept p-value times their
   number, Bonferroni over domains.
5. Null distributions (the null values are computed with the author's functions, each null
   mask as the concept mask, and must reproduce the author's p-value): when the defined null
   values have no spread, or none is defined, the author's strict rule gives 1 / n_nulls whatever
   the data (for example a map with no positive value: every positive score and every null is 0).
   The wrapper then reports the p-value as `null` (not significant) and the warning
   `degenerate_null_distribution`; 1.0.0 reported such scores as significant. Null maps without a
   defined value stay in the author's denominator and are reported (`undefined_null_maps`);
   scores that no null exceeds but some nulls equal keep the author's 1 / n_nulls and are
   reported (`tied_null_values`, typically a lesion overlap of 1.0). A dedicated profile `flag`
   for these cases needs a schema (contract) change, proposed as a follow-up.
6. Parcels with a defined value on only part of their voxels use the mean of the defined voxels
   and are reported (`parcels_partly_defined`, count and lowest defined share); no minimum
   coverage is applied, since that would be a choice of the method's author.
7. When parcels had no defined value, the profile carries
   `excluded_parcels: {count, fraction, reason: undefined_in_disconnection_map}` (schema
   `contracts/schemas/v1/cognet-profile.schema.json`), the provenance a warning
   `parcels_excluded`, and the figure a footnote. The research report states it.

**Changes from 1.0.0 (1.1.0, minor).** 1.0.0 was built from a `step/` folder of the author's
repository and used its own re-implementation of the CDR. 1.1.0 calls the author's code; on maps
without NaN it gives the same profile (CI compares it with the published 1.0.0 image on the
reference case; only `profile_version` changes, `1.0` to `1.1`, because profiles may now carry
`excluded_parcels`). New: NaN accepted (1.0.0 rejected any NaN with `disconnection_not_finite`,
which now means infinite values only), the error code `disconnection_map_undefined`, the warning
`parcels_excluded`, and a matplotlib-only figure. Ports, parameters and the bundle layout are
unchanged; no error code was removed.

**1.1.1 (patch, contract 1.3, card CITE-01).** The manifest declares contract 1.3 and lists `citations`, the references to cite for this step (the COGNET-STROKE preprint, from the Cite section of the COGNET-STROKE repository; the concept maps are cited through their bundle), which the platform copies into the run record and the research report lists in its "How to cite" section. Code and results are those of 1.1.0. The DOI of the COGNET-STROKE preprint is left out until the authors confirm it: the upstream READMEs show one DOI and link to another (TODO in `step.yaml`).

## Bundle

Type `concept-maps`, mounted at `/ref/concept_maps`; layout and how to build it from the author's
workflow outputs (concept maps and null-map cache) with [`bundle/build_bundle.py`](bundle/build_bundle.py):
[docs/reference-data.md](../../docs/reference-data.md#the-concept-maps-bundle). The parcellation
and therefore the parcel count come from the bundle (the author now uses `firsT_2566`, 2566
parcels); the step fixes none.

### Cognitive Atlas identifiers (optional, not read by the step)

[`bundle/concepts-cognitive-atlas.tsv`](bundle/concepts-cognitive-atlas.tsv) maps the 22
concepts of [`bundle/concepts.tsv`](bundle/concepts.tsv) (labels of Neurosynth LDA topics) to
[Cognitive Atlas](https://www.cognitiveatlas.org/) concept identifiers (`trm_...`). Columns:
`concept`, `cognitive_atlas_id`, `cognitive_atlas_name`, `match`, `note`.

- A concept is mapped only when the Cognitive Atlas has a concept with exactly the same name
  (underscores read as spaces; `match: exact_name`). Identifiers and names were checked against
  the public Cognitive Atlas API (`/api/v-alpha/concept`, 918 concepts) on 2026-11-30.
- 17 concepts are mapped. 5 are left unmapped (`match: none`): `motor`, `eye_movements`,
  `motion_perception`, `tactile_perception` and `facial_perception` have no concept of that name;
  the `note` column names the nearest Cognitive Atlas concepts as candidates for a reviewer, which
  are not used as a mapping because a topic label and a concept with another name need not mean
  the same thing.
- An exact name match says the labels agree, not that the LDA topic measures the concept as the
  Cognitive Atlas defines it.

The step image, its outputs and the `concept-maps` bundle layout are unchanged: `concepts.tsv` in
the bundle keeps exactly two columns. `tests/test_cognitive_atlas_mapping.py` (repository root)
checks that the table lists every concept in order and only maps by exact name. Using the
identifiers in the COGNET profile or the report (for example a `cognitive_atlas_id` per concept)
needs a new step version and is a follow-up.

## Tests and CI

- `tests/test_cognet_stroke.py`: the reference case against an independent naive implementation;
  every score and p-value equal to a direct call of the author's functions; the same numbers as
  1.0.0's implementation on finite vectors; NaN parcels (excluded, reported, and scores equal to
  the naive computation without those parcels), partial NaN parcels, the all-NaN and infinite
  rejections, a bundle with another parcel count, and the other rejections. The tests that need
  the author's code read it from `$COGNET_STROKE_SRC` (`steps/fetch-upstream.sh steps/cognet-stroke DEST`).
- `tests/test_build_bundle.py`: the bundle builder on synthetic workflow outputs.
- Job `cognet-stroke-container` of [`.github/workflows/steps.yml`](../../.github/workflows/steps.yml):
  the tests with the author's code at the pinned commit, the image (size, no analysis packages,
  the author's file byte for byte), the reference test under Docker and Apptainer, NaN and
  rejection cases in the container, and the equivalence with the published 1.0.0 image.

Local image: `docker build -f steps/cognet-stroke/Dockerfile -t cognet-stroke-step:dev .` from the
repository root.

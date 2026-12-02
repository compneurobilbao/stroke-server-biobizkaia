# Read-only viewer (cards F0-32, VIEW-01)

Route `/runs/:runId/view`, opened from the "View images" link of the run page. It shows, in three planes, the artefacts of one run:

| Layer | Source | Rendering |
|---|---|---|
| Background | `ct_mni` (the case CT resampled to MNI152 by the normalisation step); otherwise the MNI152 template served by `GET /api/v1/viewer/template` when the server has one | grey scale, show/hide (on by default), opacity |
| Lesion mask | `lesion_mask_mni` | binary blue overlay (every voxel above 0), show/hide, opacity; no threshold |
| Disconnection map | `fdisconnection_map` | warm overlay, show/hide, opacity, threshold |

There is no editing. A run with neither a lesion mask nor a disconnection map shows a message instead of a canvas.

The lesion mask is binary, so it has no threshold slider: `engine.ts` fixes its display range just above 0 (`BINARY_CAL_MIN`, `BINARY_CAL_MAX`), which draws every voxel above 0 in the full colour and leaves 0 transparent, and hides its colour bar. `setThreshold` ignores binary layers.

## How the images reach NiiVue

`ViewerPage` lists the run artefacts, downloads each layer with the API client (`downloadArtifact`, bearer token in the `Authorization` header) and passes the bytes to NiiVue as in-memory buffers (`NVImage.loadFromUrl({ url: ArrayBuffer, name })`). No URL ever carries a token; the buffers get a name ending in `.nii.gz` or `.nii` according to their gzip magic number so that NiiVue picks the right reader.

`engine.ts` is the only file that imports NiiVue, and it does so with a dynamic `import()`. The route itself is lazy (`React.lazy` in `App.tsx`), so NiiVue is in a separate chunk that is fetched only when a viewer page is opened; the main bundle is unchanged. Tests replace `engine.ts` (jsdom has no WebGL); the Playwright specs run the real engine in Chromium.

## Offline operation

NiiVue is a pinned npm dependency (`@niivue/niivue` 0.69.0, BSD-2-Clause) bundled by Vite. Its colour maps and fonts are compiled into the library; the viewer requests nothing from another origin. Both Playwright projects assert that no request leaves the origin of the application.

## Background template: decision and licence record

The background is chosen in this order:

1. the run's own `ct_mni` artefact (CT mode, once the normalisation step is mounted); the server template is then not requested;
2. otherwise the MNI152 template of the server: `GET /api/v1/viewer/template` (bearer token in the header, like the artefacts) streams `template.nii.gz` of the active, verified reference bundle of type `viewer-template` (docs/reference-data.md, "The viewer-template bundle"); it is loaded as the first layer, below the overlays, and labelled "Background: MNI152 template";
3. when the server has no such bundle (404) or the request fails for any other reason, there is no background: the overlays are drawn on black and the page says so in the user's language (`viewer.noTemplate`). A failed template request never hides the overlays.

The page sets `data-background` (`ct`, `mni` or `none`) on the layout for the tests.

**Licence record.** The template that deployments register is FSL's MNI152 non-linear 6th generation T1w average (MNI152NLin6Asym), 2 mm, from TemplateFlow (`tpl-MNI152NLin6Asym_res-02_T1w.nii.gz`, 1 412 252 bytes, MD5 `b28139dd120e83da003d717b5ef51f42`, as pinned by `scripts/bundles/viewer_template/make_bundle.py`). Its redistribution terms could not be confirmed as open: `template_description.json` of the TemplateFlow repository `tpl-MNI152NLin6Asym` says "See LICENSE file" and that repository has no `LICENSE` file; the same image is distributed with FSL under the FSL licence, which allows non-commercial use only. Therefore:

- the image is **not** in this repository, not in the frontend image and not in any release; nothing under `frontend/public/` is a template;
- each server builds the bundle from the pinned source and registers it locally; the bundle records `licence.spdx: LicenseRef-FSL`, `licence.redistributable: false`, the FSL licence URL, a non-commercial note, the source URL and its checksums;
- the platform is a non-commercial research service, which is the use the FSL licence allows; a deployment that does not accept those terms simply does not register the bundle, and the viewer falls back to the blank background.

The tests never use the real template: the backend tests register a synthetic bundle, Vitest and Playwright serve synthetic bytes.

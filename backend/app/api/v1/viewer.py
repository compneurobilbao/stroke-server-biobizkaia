"""Reference data for the read-only viewer (card VIEW-01).

``GET /viewer/template`` streams the anatomical background image of the viewer: the file
``template.nii.gz`` of the active ``viewer-template`` reference bundle
(docs/reference-data.md, "The viewer-template bundle"). The image is reference data, not case
data, so every human role may read it; it is never part of the repository or of the
frontend image, because the template that deployments register (MNI152NLin6Asym T1w) may not
be redistributed. Without a registered bundle the endpoint answers 404 and the viewer shows
the overlays on a blank background.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse

from app.api.v1.deps import Orchestration, authorize, get_orchestration
from app.api.v1.errors import v1_error
from app.models.user import User
from app.services.auth import get_current_user
from orchestrator.bundles import BundleError, BundleNotFoundError

log = logging.getLogger(__name__)
router = APIRouter(tags=["viewer"])

BUNDLE_TYPE = "viewer-template"
TEMPLATE_FILE = "template.nii.gz"
# One optional requirement: the highest active, verified version of the type is chosen.
REQUIREMENT = {"name": BUNDLE_TYPE, "type": BUNDLE_TYPE, "required": False}


@router.get(
    "/viewer/template",
    response_class=FileResponse,
    responses={
        200: {
            "content": {"application/gzip": {}},
            "description": "The gzipped NIfTI-1 background image. Headers `X-Bundle-Id` "
            "and `X-Bundle-Version` name the bundle it comes from.",
        },
        404: {"description": "No viewer template is registered in this deployment."},
        503: {"description": "The registered template fails verification."},
    },
)
def get_viewer_template(
    current_user: User = Depends(get_current_user),
    orch: Orchestration = Depends(get_orchestration),
) -> FileResponse:
    """Anatomical background of the viewer (bundle type ``viewer-template``): an image on the
    platform's working grid (MNI152NLin6Asym, 2 mm, 91 x 109 x 91). 404 when the deployment
    has none."""
    authorize(current_user, "viewer.template")
    try:
        resolved = orch.bundles.resolve([REQUIREMENT]).get(BUNDLE_TYPE)
    except BundleNotFoundError:
        resolved = None
    except BundleError as exc:
        log.warning("viewer template unavailable: %s", exc)
        raise v1_error(
            503,
            "viewer_template_unavailable",
            "The viewer template fails verification",
        ) from None
    if resolved is None:
        raise v1_error(
            404, "viewer_template_not_found", "No viewer template is registered"
        )
    path = resolved.host_path / TEMPLATE_FILE
    if not path.is_file():
        log.warning(
            "viewer template %s %s has no %s",
            resolved.bundle_id,
            resolved.version,
            TEMPLATE_FILE,
        )
        raise v1_error(
            503,
            "viewer_template_unavailable",
            "The viewer template bundle has no template image",
        )
    return FileResponse(
        path,
        filename=TEMPLATE_FILE,
        media_type="application/gzip",
        headers={
            "X-Bundle-Id": resolved.bundle_id,
            "X-Bundle-Version": resolved.version,
        },
    )

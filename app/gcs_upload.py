from pathlib import Path
from typing import Any, Optional

import streamlit.components.v1 as components

_component = components.declare_component(
    "chitravani_gcs_upload",
    path=str(Path(__file__).parent / "gcs_upload_component"),
)


def render_gcs_upload(
    ticket: Optional[dict[str, Any]],
    disabled: bool,
    status: str,
    resolved_upload_id: Optional[str],
) -> Any:
    return _component(
        ticket=ticket,
        disabled=disabled,
        status=status,
        resolved_upload_id=resolved_upload_id,
        key="gcs_direct_upload",
        default=None,
    )

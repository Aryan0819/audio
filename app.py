import hashlib
import io
import logging
import os
from typing import Any

import streamlit as st
from dotenv import load_dotenv
from PIL import Image

from app.gemini_client import summarize_documents_in_hindi, synthesize_hindi_wav
from app.gcs_storage import (
    GCSConfigurationError,
    GCSOperationError,
    MAX_UPLOAD_ITEMS,
    create_upload_ticket,
    download_and_delete_upload,
    get_gcs_bucket,
    get_upload_pin,
    parse_server_fallback_payload,
    upload_server_fallback,
    verify_upload_pin,
)
from app.gcs_upload import render_gcs_upload
from app.upload_utils import get_upload_mime_type, has_pdf_header

load_dotenv()

logger = logging.getLogger(__name__)

st.set_page_config(
    page_title="ChitraVani — Hindi Image Summary & Audio",
    page_icon="🎧",
    layout="centered",
)


def get_api_key() -> str:
    # Prefer Streamlit Cloud Secrets, fall back to environment/.env.
    try:
        secret_key = st.secrets.get("GEMINI_API_KEY", "")
        if secret_key:
            return str(secret_key)
    except Exception:
        pass
    return os.getenv("GEMINI_API_KEY", "")


def init_state() -> None:
    st.session_state.setdefault("hindi_summary", "")
    st.session_state.setdefault("audio_wav", None)
    st.session_state.setdefault("audio_text", None)
    st.session_state.setdefault("last_file_sig", None)
    st.session_state.setdefault("camera_pages", [])
    st.session_state.setdefault("camera_widget_key", 0)
    st.session_state.setdefault("gcs_uploaded_files", [])
    st.session_state.setdefault("gcs_upload_ticket", None)
    st.session_state.setdefault("gcs_upload_status", "")
    st.session_state.setdefault("last_gcs_upload_event_id", None)
    st.session_state.setdefault("gcs_upload_resolved_id", None)
    st.session_state.setdefault("last_gcs_fallback_upload_id", None)


def handle_gcs_server_fallback(payload: bytes, bucket: Any) -> None:
    try:
        request_id, upload_id, diagnostic, file_bytes = (
            parse_server_fallback_payload(payload)
        )
    except ValueError as exc:
        ticket = st.session_state["gcs_upload_ticket"]
        if ticket is not None:
            st.session_state["gcs_upload_resolved_id"] = ticket["upload_id"]
            st.session_state["gcs_upload_ticket"] = None
        st.session_state["gcs_upload_status"] = str(exc)
        st.error(str(exc))
        st.rerun()

    if upload_id == st.session_state["last_gcs_fallback_upload_id"]:
        return
    st.session_state["last_gcs_fallback_upload_id"] = upload_id

    error_name = str(diagnostic.get("error_name", "Error"))[:100].replace(
        "\r", " "
    ).replace("\n", " ")
    error_message = str(diagnostic.get("message", ""))[:300].replace(
        "\r", " "
    ).replace("\n", " ")
    status_code = diagnostic.get("status", 0)
    if isinstance(status_code, bool) or not isinstance(status_code, int):
        status_code = 0
    online = bool(diagnostic.get("online", False))
    logger.warning(
        "Direct GCS upload failed; trying server fallback "
        "(error=%s, status=%s, online=%s, detail=%s)",
        error_name,
        status_code,
        online,
        error_message,
    )

    ticket = st.session_state["gcs_upload_ticket"]
    if (
        ticket is None
        or request_id != ticket["request_id"]
        or upload_id != ticket["upload_id"]
    ):
        st.session_state["gcs_upload_status"] = (
            "Upload expired. Please select the file again."
        )
        if ticket is not None:
            st.session_state["gcs_upload_resolved_id"] = ticket["upload_id"]
            st.session_state["gcs_upload_ticket"] = None
        st.rerun()

    try:
        fallback_ticket = upload_server_fallback(bucket, ticket, file_bytes)
        data, mime_type = download_and_delete_upload(bucket, fallback_ticket)
    except (GCSOperationError, ValueError) as exc:
        st.session_state["gcs_upload_ticket"] = None
        st.session_state["gcs_upload_resolved_id"] = upload_id
        st.session_state["gcs_upload_status"] = str(exc)
        st.error(str(exc))
        st.rerun()

    st.session_state["gcs_uploaded_files"].append(
        {
            "name": ticket["name"],
            "data": data,
            "mime_type": mime_type,
        }
    )
    st.session_state["gcs_upload_ticket"] = None
    st.session_state["gcs_upload_resolved_id"] = upload_id
    st.session_state["gcs_upload_status"] = (
        f"Uploaded {ticket['name']} successfully using server fallback."
    )
    st.rerun()


def handle_gcs_upload_event(upload_event: Any, bucket: Any, item_count: int) -> None:
    if isinstance(upload_event, (bytes, bytearray, memoryview)):
        handle_gcs_server_fallback(bytes(upload_event), bucket)
        return
    if not isinstance(upload_event, dict):
        return
    event_id = upload_event.get("event_id")
    if not event_id or event_id == st.session_state["last_gcs_upload_event_id"]:
        return

    st.session_state["last_gcs_upload_event_id"] = event_id
    action = upload_event.get("action")
    if action == "request_upload":
        if item_count >= MAX_UPLOAD_ITEMS:
            st.session_state["gcs_upload_status"] = (
                f"You can upload up to {MAX_UPLOAD_ITEMS} items in total."
            )
        else:
            try:
                ticket = create_upload_ticket(
                    bucket=bucket,
                    request_id=upload_event.get("request_id", ""),
                    name=upload_event.get("name", ""),
                    declared_type=upload_event.get("content_type", ""),
                    size=upload_event.get("size", 0),
                )
            except ValueError as exc:
                st.session_state["gcs_upload_status"] = str(exc)
            else:
                st.session_state["gcs_upload_ticket"] = ticket
                st.session_state["gcs_upload_status"] = "Preparing direct upload..."
        st.rerun()

    if action == "upload_complete":
        ticket = st.session_state["gcs_upload_ticket"]
        if (
            ticket is None
            or upload_event.get("request_id") != ticket["request_id"]
            or upload_event.get("upload_id") != ticket["upload_id"]
        ):
            st.session_state["gcs_upload_status"] = (
                "Upload expired. Please select the file again."
            )
            st.session_state["gcs_upload_ticket"] = None
            st.rerun()

        try:
            data, mime_type = download_and_delete_upload(bucket, ticket)
        except (GCSOperationError, ValueError) as exc:
            st.session_state["gcs_upload_ticket"] = None
            st.session_state["gcs_upload_resolved_id"] = ticket["upload_id"]
            st.session_state["gcs_upload_status"] = str(exc)
            st.error(str(exc))
            st.rerun()
        st.session_state["gcs_uploaded_files"].append(
            {
                "name": ticket["name"],
                "data": data,
                "mime_type": mime_type,
            }
        )
        st.session_state["gcs_upload_ticket"] = None
        st.session_state["gcs_upload_resolved_id"] = ticket["upload_id"]
        st.session_state["gcs_upload_status"] = (
            f"Uploaded {ticket['name']} successfully."
        )
        st.rerun()

    if action == "upload_failed":
        ticket = st.session_state["gcs_upload_ticket"]
        if (
            ticket is not None
            and upload_event.get("request_id") == ticket["request_id"]
            and upload_event.get("upload_id") == ticket["upload_id"]
        ):
            st.session_state["gcs_upload_ticket"] = None
            st.session_state["gcs_upload_resolved_id"] = ticket["upload_id"]
        message = str(upload_event.get("message", ""))[:300]
        direct_error_name = str(upload_event.get("direct_error_name", ""))
        direct_error_message = str(
            upload_event.get("direct_error_message", "")
        )[:300]
        direct_status = upload_event.get("direct_status", 0)
        if isinstance(direct_status, bool) or not isinstance(direct_status, int):
            direct_status = 0
        logger.error(
            "Direct and server upload failed "
            "(error=%s, status=%s, online=%s, detail=%s, fallback=%s)",
            direct_error_name[:100],
            direct_status,
            bool(upload_event.get("online", False)),
            direct_error_message.replace("\r", " ").replace("\n", " "),
            message.replace("\r", " ").replace("\n", " "),
        )
        st.session_state["gcs_upload_status"] = (
            "Upload failed after the secure server fallback: "
            f"{message or 'check the connection and bucket CORS settings.'}"
        )
        st.rerun()


def main() -> None:
    init_state()

    st.title("ChitraVani")
    st.caption(
        "Add up to 10 PDF documents or book pages from your gallery or camera for a Hindi summary, "
        "then play or download the Hindi audio."
    )

    with st.sidebar:
        st.header("Settings")
        summary_length = st.selectbox(
            "Summary Length",
            options=["concise", "detailed"],
            format_func=lambda x: "Concise (2–4 sentences)" if x == "concise" else "Detailed",
        )
        voice_name = st.selectbox(
            "TTS Voice",
            options=["Kore", "Puck", "Charon", "Aoede", "Fenrir", "Leda"],
            index=0,
        )
        api_key = get_api_key()
        if api_key:
            st.success("GEMINI_API_KEY detected")
        else:
            st.warning("Add GEMINI_API_KEY to Secrets or .env")

    gallery_tab, camera_tab = st.tabs(["Gallery", "Camera"])
    with gallery_tab:
        st.subheader("Standard upload")
        uploaded_files = st.file_uploader(
            "Choose PDF documents or book-page images",
            type=["pdf", "png", "jpg", "jpeg", "webp"],
            accept_multiple_files=True,
            help="Select up to 10 PDF or image files. Each file can be up to 20 MB.",
            key="gallery_upload",
        )

        st.subheader("Direct mobile upload")
        st.caption(
            "Uploads go directly to your private Google Cloud Storage bucket instead "
            "of through Streamlit."
        )
        st.caption("Upload one file at a time; repeat to add up to 10 items.")
        gcs_bucket = None
        upload_pin = None
        try:
            upload_pin = get_upload_pin(st.secrets)
            gcs_bucket = get_gcs_bucket(st.secrets)
        except GCSConfigurationError as exc:
            st.info(f"Direct upload setup required: {exc}")

        if gcs_bucket is not None:
            upload_pin_input = st.text_input(
                "Direct upload PIN",
                type="password",
                key="gcs_upload_pin_input",
            )
            if upload_pin and verify_upload_pin(upload_pin_input, upload_pin):
                current_item_count = (
                    len(uploaded_files)
                    + len(st.session_state["gcs_uploaded_files"])
                    + len(st.session_state["camera_pages"])
                )
                upload_event = render_gcs_upload(
                    ticket=st.session_state["gcs_upload_ticket"],
                    disabled=current_item_count >= MAX_UPLOAD_ITEMS,
                    status=st.session_state["gcs_upload_status"],
                    resolved_upload_id=st.session_state[
                        "gcs_upload_resolved_id"
                    ],
                )
                handle_gcs_upload_event(
                    upload_event,
                    gcs_bucket,
                    current_item_count,
                )
            else:
                st.caption("Enter the private upload PIN to enable direct upload.")

    with camera_tab:
        camera_page_count = len(st.session_state["camera_pages"])
        total_item_count = (
            len(uploaded_files)
            + len(st.session_state["gcs_uploaded_files"])
            + camera_page_count
        )
        camera_capture = st.camera_input(
            "Take a picture of a book page",
            key=f"camera_capture_{st.session_state['camera_widget_key']}",
            help="Allow camera access when your browser asks.",
            disabled=total_item_count >= MAX_UPLOAD_ITEMS,
        )
        if camera_capture is not None:
            if st.button(
                "Add captured page",
                key=f"add_camera_page_{st.session_state['camera_widget_key']}",
                disabled=total_item_count >= MAX_UPLOAD_ITEMS,
            ):
                st.session_state["camera_pages"].append(
                    {
                        "name": f"Camera page {len(st.session_state['camera_pages']) + 1}",
                        "data": camera_capture.getvalue(),
                        "mime_type": camera_capture.type or "image/jpeg",
                    }
                )
                st.session_state["camera_widget_key"] += 1
                st.rerun()

    st.caption("Items are summarized in this order: gallery selections, then camera pages.")

    page_items = []
    for index, uploaded_file in enumerate(st.session_state["gcs_uploaded_files"]):
        page_items.append(
            {
                "name": uploaded_file["name"],
                "data": uploaded_file["data"],
                "mime_type": uploaded_file["mime_type"],
                "source": "gcs",
                "source_index": index,
            }
        )
    for uploaded_file in uploaded_files:
        data = uploaded_file.getvalue()
        page_items.append(
            {
                "name": uploaded_file.name,
                "data": data,
                "mime_type": get_upload_mime_type(
                    uploaded_file.name,
                    uploaded_file.type,
                    data,
                ),
                "source": "gallery",
            }
        )
    page_items.extend(
        {
            "name": page["name"],
            "data": page["data"],
            "mime_type": page["mime_type"],
            "source": "camera",
        }
        for page in st.session_state["camera_pages"]
    )

    file_sig = tuple(
        (page["source"], page["name"], hashlib.sha256(page["data"]).hexdigest())
        for page in page_items
    )
    if st.session_state["last_file_sig"] != file_sig:
        st.session_state["last_file_sig"] = file_sig
        st.session_state["hindi_summary"] = ""
        st.session_state["audio_wav"] = None
        st.session_state["audio_text"] = None

    st.caption(f"Selected items: {len(page_items)} / 10")
    all_items_valid = True
    document_data = []
    if len(page_items) > MAX_UPLOAD_ITEMS:
        st.error(
            f"Please select no more than {MAX_UPLOAD_ITEMS} PDF or image items in total."
        )
        all_items_valid = False
    else:
        preview_columns = st.columns(min(len(page_items), 3)) if page_items else []
        for index, page in enumerate(page_items):
            if page["mime_type"] == "application/pdf":
                if not has_pdf_header(page["data"]):
                    st.error(f"Could not read {page['name']}: invalid PDF file.")
                    all_items_valid = False
                    continue
                with preview_columns[index % len(preview_columns)]:
                    st.info(f"PDF document\n\n{page['name']}")
            else:
                try:
                    with Image.open(io.BytesIO(page["data"])) as image:
                        image.load()
                        with preview_columns[index % len(preview_columns)]:
                            st.image(
                                image.copy(),
                                caption=page["name"],
                                use_container_width=True,
                            )
                except (OSError, ValueError) as exc:
                    st.error(f"Could not read {page['name']}: {exc}")
                    all_items_valid = False
                    continue
            document_data.append((page["data"], page["mime_type"]))

            if page["source"] == "gcs":
                if st.button("Remove", key=f"remove_gcs_{index}"):
                    del st.session_state["gcs_uploaded_files"][page["source_index"]]
                    st.rerun()
            elif page["source"] == "camera":
                if st.button("Remove", key=f"remove_{index}"):
                    del st.session_state["camera_pages"][
                        index - len(uploaded_files)
                    ]
                    st.rerun()

    if st.button(
        "Summarize PDF/pages in Hindi",
        type="primary",
        use_container_width=True,
        disabled=(
            not document_data
            or len(page_items) > MAX_UPLOAD_ITEMS
            or not all_items_valid
        ),
    ):
        with st.spinner("Analyzing book pages and generating Hindi summary..."):
            try:
                summary = summarize_documents_in_hindi(
                    documents=document_data,
                    length=summary_length,
                    api_key=api_key,
                )
                st.session_state["hindi_summary"] = summary
                st.session_state["audio_wav"] = None
                st.session_state["audio_text"] = None
            except Exception as exc:
                st.error(f"Summarization failed: {exc}")

    st.divider()

    hindi_text = st.text_area(
        "Hindi Summary (Editable before audio generation)",
        key="hindi_summary",
        height=160,
        placeholder="यहाँ छवियों का हिंदी सारांश दिखाई देगा...",
    )
    if st.session_state["audio_text"] != hindi_text:
        st.session_state["audio_wav"] = None
        st.session_state["audio_text"] = None

    col1, col2 = st.columns([1, 1])
    with col1:
        generate_clicked = st.button(
            "Generate Hindi Audio",
            disabled=not bool(hindi_text.strip()),
            use_container_width=True,
        )

    if generate_clicked:
        with st.spinner("Synthesizing Hindi WAV audio..."):
            try:
                wav_bytes = synthesize_hindi_wav(
                    hindi_text=hindi_text,
                    voice_name=voice_name,
                    api_key=api_key,
                )
                st.session_state["audio_wav"] = wav_bytes
                st.session_state["audio_text"] = hindi_text
            except Exception as exc:
                st.error(f"Audio generation failed: {exc}")

    wav_bytes = st.session_state.get("audio_wav")
    if wav_bytes and st.session_state["audio_text"] == hindi_text:
        st.caption("Hindi audio preview")
        st.audio(wav_bytes, format="audio/wav")
        with col2:
            st.download_button(
                label="Download Hindi Audio (.wav)",
                data=wav_bytes,
                file_name="hindi-image-summary.wav",
                mime="audio/wav",
                use_container_width=True,
            )


if __name__ == "__main__":
    main()

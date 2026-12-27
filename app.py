import hashlib
import io
import os

import streamlit as st
from dotenv import load_dotenv
from PIL import Image

from app.gemini_client import summarize_documents_in_hindi, synthesize_hindi_wav
from app.upload_utils import get_upload_mime_type, has_pdf_header

load_dotenv()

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
        uploaded_files = st.file_uploader(
            "Choose PDF documents or book-page images",
            type=["pdf", "png", "jpg", "jpeg", "webp"],
            accept_multiple_files=True,
            help="Select up to 10 PDF or image files. Each file can be up to 20 MB.",
            key="gallery_upload",
        )

    with camera_tab:
        camera_page_count = len(st.session_state["camera_pages"])
        camera_capture = st.camera_input(
            "Take a picture of a book page",
            key=f"camera_capture_{st.session_state['camera_widget_key']}",
            help="Allow camera access when your browser asks.",
            disabled=len(uploaded_files) + camera_page_count >= 10,
        )
        if camera_capture is not None:
            if st.button(
                "Add captured page",
                key=f"add_camera_page_{st.session_state['camera_widget_key']}",
                disabled=len(uploaded_files) + camera_page_count >= 10,
            ):
                st.session_state["camera_pages"].append(
                    {
                        "name": f"Camera page {camera_page_count + 1}",
                        "data": camera_capture.getvalue(),
                        "mime_type": camera_capture.type or "image/jpeg",
                    }
                )
                st.session_state["camera_widget_key"] += 1
                st.rerun()

    st.caption("Items are summarized in this order: gallery selections, then camera pages.")

    page_items = []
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
    if len(page_items) > 10:
        st.error("Please select no more than 10 PDF or image items in total.")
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

            if page["source"] == "camera":
                if st.button("Remove", key=f"remove_{index}"):
                    del st.session_state["camera_pages"][
                        index - len(uploaded_files)
                    ]
                    st.rerun()

    if st.button(
        "Summarize PDF/pages in Hindi",
        type="primary",
        use_container_width=True,
        disabled=not document_data or len(page_items) > 10 or not all_items_valid,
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

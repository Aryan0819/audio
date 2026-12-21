import base64
import io
import os
from typing import Optional, Sequence, Tuple

from google import genai
from google.genai import types

from app.audio_utils import ensure_wav_bytes

SUMMARY_MODEL = "gemini-3.5-flash-lite"
TTS_MODELS = ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts")


def _get_client(
    api_key: Optional[str] = None,
    api_version: Optional[str] = None,
) -> genai.Client:
    resolved_key = (api_key or os.getenv("GEMINI_API_KEY") or "").strip()
    if not resolved_key:
        raise RuntimeError(
            "GEMINI_API_KEY is missing. Add it to Streamlit Secrets or your local .env file."
        )
    if api_version:
        return genai.Client(
            api_key=resolved_key,
            http_options={"api_version": api_version},
        )
    return genai.Client(api_key=resolved_key)


def summarize_image_in_hindi(
    image_bytes: bytes,
    mime_type: str,
    length: str = "concise",
    api_key: Optional[str] = None,
) -> str:
    """Summarize an uploaded image in Devanagari Hindi."""
    return summarize_images_in_hindi(
        images=[(image_bytes, mime_type)],
        length=length,
        api_key=api_key,
    )


def summarize_images_in_hindi(
    images: Sequence[Tuple[bytes, str]],
    length: str = "concise",
    api_key: Optional[str] = None,
) -> str:
    """Summarize up to ten uploaded images together in Devanagari Hindi."""
    if not images:
        raise ValueError("At least one image is required.")
    if len(images) > 10:
        raise ValueError("You can summarize up to 10 images at a time.")

    client = _get_client(api_key)

    if length == "detailed":
        prompt = (
            "ये पुस्तक के पृष्ठ हैं। सभी पृष्ठों का छपा हुआ पाठ ध्यान से पढ़ें और दिए गए क्रम में "
            "उनके मुख्य विचारों का संयुक्त, विस्तृत और स्पष्ट सारांश हिंदी (देवनागरी) में लिखें। "
            "महत्वपूर्ण तथ्य और उदाहरण शामिल करें। अस्पष्ट पाठ के बारे में अनुमान न लगाएं।"
        )
    else:
        prompt = (
            "ये पुस्तक के पृष्ठ हैं। सभी पृष्ठों का छपा हुआ पाठ पढ़ें और दिए गए क्रम में "
            "मुख्य विचारों का संयुक्त, संक्षिप्त सारांश 2 से 4 वाक्यों में हिंदी (देवनागरी) में लिखें। "
            "अस्पष्ट पाठ के बारे में अनुमान न लगाएं।"
        )

    response = client.models.generate_content(
        model=SUMMARY_MODEL,
        contents=[
            *(
                types.Part.from_bytes(data=image_bytes, mime_type=mime_type)
                for image_bytes, mime_type in images
            ),
            prompt,
        ],
    )

    summary = (response.text or "").strip()
    if not summary:
        raise RuntimeError("Gemini returned an empty Hindi summary.")
    return summary


def synthesize_hindi_wav(
    hindi_text: str,
    voice_name: str = "Kore",
    api_key: Optional[str] = None,
) -> bytes:
    """Convert Hindi text into downloadable audio bytes."""
    cleaned = (hindi_text or "").strip()
    if not cleaned:
        raise ValueError("Hindi summary text cannot be empty.")

    client_v1beta = _get_client(api_key=api_key, api_version="v1beta")
    errors: list[str] = []

    # 1. Try generate_content on v1beta with AUDIO modality + speech_config
    for model_name in TTS_MODELS:
        try:
            response = client_v1beta.models.generate_content(
                model=model_name,
                contents=[f"इस हिंदी पाठ को स्पष्ट और स्वाभाविक हिंदी उच्चारण में पढ़ें: {cleaned}"],
                config=types.GenerateContentConfig(
                    response_modalities=["AUDIO"],
                    speech_config=types.SpeechConfig(
                        voice_config=types.VoiceConfig(
                            prebuilt_voice_config=types.PrebuiltVoiceConfig(
                                voice_name=voice_name
                            )
                        )
                    ),
                ),
            )
            for candidate in response.candidates or []:
                content = getattr(candidate, "content", None)
                for part in getattr(content, "parts", None) or []:
                    inline = getattr(part, "inline_data", None)
                    if inline and getattr(inline, "data", None):
                        raw_data = inline.data
                        audio_bytes = (
                            base64.b64decode(raw_data)
                            if isinstance(raw_data, str)
                            else bytes(raw_data)
                        )
                        return ensure_wav_bytes(
                            audio_bytes, getattr(inline, "mime_type", "")
                        )
        except Exception as exc:
            errors.append(f"generate_content({model_name}): {exc}")

    # 2. Try Interactions API on v1beta
    for model_name in TTS_MODELS:
        try:
            interaction = client_v1beta.interactions.create(
                model=model_name,
                input=cleaned,
                response_format={"type": "audio"},
                generation_config={"speech_config": [{"voice": voice_name}]},
            )
            for step in getattr(interaction, "steps", None) or []:
                content = getattr(step, "content", None)
                if isinstance(content, dict) and content.get("type") == "audio":
                    raw_data = content.get("data")
                    if raw_data:
                        audio_bytes = (
                            base64.b64decode(raw_data)
                            if isinstance(raw_data, str)
                            else bytes(raw_data)
                        )
                        return ensure_wav_bytes(
                            audio_bytes, content.get("mime_type", "")
                        )
        except Exception as exc:
            errors.append(f"interactions({model_name}): {exc}")

    # 3. Fallback to gTTS (MP3) if installed in requirements.txt
    try:
        from gtts import gTTS

        buf = io.BytesIO()
        gTTS(text=cleaned, lang="hi").write_to_fp(buf)
        return buf.getvalue()
    except Exception as exc:
        errors.append(f"gTTS: {exc}")

    raise RuntimeError("TTS failed -> " + " | ".join(errors))

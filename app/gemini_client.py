import base64
import os
from typing import Optional, Sequence, Tuple

from google import genai
from google.genai import types

from app.audio_utils import ensure_wav_bytes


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
            http_options=types.HttpOptions(api_version=api_version),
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
            "ये पुस्तक के पृष्ठ हैं। हर पृष्ठ का छपा हुआ पाठ ध्यान से पढ़ें और दिए गए क्रम में "
            "हर पृष्ठ के लिए अलग से 1 से 3 संक्षिप्त पंक्तियों में मुख्य विचारों का सारांश "
            "हिंदी (देवनागरी) में लिखें। पृष्ठों को क्रमांक सहित दिखाएं। महत्वपूर्ण तथ्य शामिल "
            "करें और अस्पष्ट पाठ के बारे में अनुमान न लगाएं।"
        )
    else:
        prompt = (
            "ये पुस्तक के पृष्ठ हैं। सभी पृष्ठों का छपा हुआ पाठ पढ़ें और दिए गए क्रम में "
            "मुख्य विचारों का संयुक्त, संक्षिप्त सारांश 2 से 4 वाक्यों में हिंदी (देवनागरी) में लिखें। "
            "अस्पष्ट पाठ के बारे में अनुमान न लगाएं।"
        )

    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=[
            *(types.Part.from_bytes(data=image_bytes, mime_type=mime_type)
              for image_bytes, mime_type in images),
            prompt,
        ],
    )

    summary = (response.text or "").strip()
    if not summary:
        raise RuntimeError("Gemini returned an empty Hindi summary.")
    return summary


def summarize_documents_in_hindi(
    documents: Sequence[Tuple[bytes, str]],
    length: str = "concise",
    api_key: Optional[str] = None,
) -> str:
    """Summarize uploaded images and PDF documents together in Devanagari Hindi."""
    if not documents:
        raise ValueError("At least one image or PDF is required.")
    if len(documents) > 10:
        raise ValueError("You can summarize up to 10 items at a time.")

    client = _get_client(api_key)

    if length == "detailed":
        prompt = (
            "ये सामग्री पुस्तक के पृष्ठों और PDF दस्तावेज़ों में दी गई है। हर PDF के "
            "अंदरूनी पृष्ठों सहित सभी पृष्ठों का पाठ ध्यान से पढ़ें। दिए गए क्रम में हर "
            "पृष्ठ के लिए अलग से 1 से 3 संक्षिप्त पंक्तियों में मुख्य विचारों का सारांश "
            "हिंदी (देवनागरी) में लिखें और पृष्ठ क्रमांक दिखाएं। महत्वपूर्ण तथ्य शामिल करें; "
            "अस्पष्ट पाठ के बारे में अनुमान न लगाएं।"
        )
    else:
        prompt = (
            "ये सामग्री पुस्तक के पृष्ठों और PDF दस्तावेज़ों में दी गई है। "
            "सभी PDF और पृष्ठों का पाठ पढ़ें और मुख्य विचारों का संयुक्त, "
            "संक्षिप्त सारांश 2 से 4 वाक्यों में हिंदी (देवनागरी) में लिखें। "
            "अस्पष्ट पाठ के बारे में अनुमान न लगाएं।"
        )

    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=[
            *(types.Part.from_bytes(data=data, mime_type=mime_type)
              for data, mime_type in documents),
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
    """Convert Hindi text into downloadable WAV audio bytes using Gemini TTS."""
    cleaned = (hindi_text or "").strip()
    if not cleaned:
        raise ValueError("Hindi summary text cannot be empty.")

    client = _get_client(api_key, api_version="v1beta")

    response = client.models.generate_content(
        model="gemini-2.5-flash-preview-tts",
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

    candidates = response.candidates or []
    for candidate in candidates:
        content = getattr(candidate, "content", None)
        parts = getattr(content, "parts", None) or []
        for part in parts:
            inline = getattr(part, "inline_data", None)
            if inline and getattr(inline, "data", None):
                raw_data = inline.data
                if isinstance(raw_data, str):
                    audio_bytes = base64.b64decode(raw_data)
                else:
                    audio_bytes = bytes(raw_data)
                return ensure_wav_bytes(audio_bytes, getattr(inline, "mime_type", ""))

    raise RuntimeError("Gemini TTS did not return any audio data.")

import io
import struct
import wave


def pcm_to_wav_bytes(
    pcm_data: bytes,
    sample_rate: int = 24000,
    channels: int = 1,
    sample_width: int = 2,
) -> bytes:
    """Wrap raw PCM audio bytes in a standard RIFF/WAVE container."""
    if not pcm_data:
        raise ValueError("PCM audio data is empty.")

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        wav_file.setnchannels(channels)
        wav_file.setsampwidth(sample_width)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm_data)

    return buf.getvalue()


def ensure_wav_bytes(audio_bytes: bytes, mime_type: str = "") -> bytes:
    """Return WAV bytes whether the model already returned WAV or raw PCM."""
    if not audio_bytes:
        raise ValueError("No audio bytes received.")

    normalized = (mime_type or "").lower()
    if audio_bytes[:4] == b"RIFF" or "wav" in normalized:
        return audio_bytes

    # Gemini TTS commonly returns raw linear PCM (e.g., audio/L16;rate=24000).
    sample_rate = 24000
    if "rate=" in normalized:
        try:
            rate_part = normalized.split("rate=", 1)[1].split(";", 1)[0]
            sample_rate = int(rate_part)
        except ValueError:
            sample_rate = 24000

    # Align to 16-bit mono frame boundary if needed.
    if len(audio_bytes) % 2 == 1:
        audio_bytes = audio_bytes[:-1]

    try:
        return pcm_to_wav_bytes(audio_bytes, sample_rate=sample_rate)
    except struct.error:
        return audio_bytes
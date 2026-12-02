"""Voicemail to text with OpenAI's transcription model.

The audio is sent to OpenAI once and then dropped: only the transcript is stored. The
transcript then goes through the same item extraction as pasted notes.
"""

from __future__ import annotations

AUDIO_TYPES = {
    "audio/mpeg": "mp3", "audio/mp3": "mp3", "audio/mp4": "m4a", "audio/x-m4a": "m4a", "audio/m4a": "m4a",
    "audio/aac": "m4a", "audio/wav": "wav", "audio/x-wav": "wav", "audio/wave": "wav", "audio/webm": "webm",
    "audio/ogg": "ogg", "audio/flac": "flac", "audio/amr": "amr", "audio/3gpp": "3gp",
}
MAX_AUDIO_BYTES = 25 * 1024 * 1024    # the API's own limit


class TranscriptionError(Exception):
    """Why the voicemail could not be read, in words fit to show the person."""


async def transcribe(audio: bytes, *, filename: str, content_type: str, api_key: str, model: str) -> str:
    from openai import AsyncOpenAI, OpenAIError

    if not audio:
        raise TranscriptionError("The file is empty.")
    if len(audio) > MAX_AUDIO_BYTES:
        raise TranscriptionError("The file is over 25 MB.")
    ext = AUDIO_TYPES.get(content_type.split(";")[0].strip().lower())
    if ext is None:
        raise TranscriptionError("That is not an audio file this app can read (mp3, m4a, wav, webm, ogg, flac).")
    client = AsyncOpenAI(api_key=api_key, timeout=120, max_retries=1)
    try:
        result = await client.audio.transcriptions.create(
            model=model, file=(f"voicemail.{ext}", audio, content_type), response_format="text")
    except OpenAIError as exc:
        raise TranscriptionError(f"Transcription failed ({type(exc).__name__}).") from exc
    text = result if isinstance(result, str) else getattr(result, "text", "")
    text = (text or "").strip()
    if not text:
        raise TranscriptionError("No speech was found in the recording.")
    return text[:20000]

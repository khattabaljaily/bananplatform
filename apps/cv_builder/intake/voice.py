"""
Speech-to-text for the smart start (voice notes). Provider-agnostic: any OpenAI-compatible
/audio/transcriptions endpoint (OpenAI Whisper, Groq Whisper…), chosen with settings.STT_PROVIDER.
Audio is processed in memory only – it is never written to disk or kept.
"""
from django.utils.translation import gettext
import logging
from pathlib import Path

import requests
from django.conf import settings

from apps.credits.usage import record_usage

logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = {'.webm', '.ogg', '.oga', '.mp4', '.m4a', '.mp3', '.wav', '.mpeg', '.mpga'}
MAX_BYTES = 8 * 1024 * 1024
MAX_SECONDS = 180           # hard ceiling on what we agree to pay for per recording (see credits/limits.py)
DURATION_TOLERANCE = 5      # seconds of slack for container rounding
MIN_TEXT_CHARS = 25
_TIMEOUT = 90


def provider():
    """(url, model) of the configured provider, or None when voice is disabled."""
    cfg = getattr(settings, 'STT_PROVIDERS', {}).get(getattr(settings, 'STT_PROVIDER', ''))
    if not cfg or not getattr(settings, 'STT_API_KEY', ''):
        return None
    return cfg['url'], cfg['model']


def is_enabled() -> bool:
    return provider() is not None


def validate_upload(name: str, size: int) -> str | None:
    if Path(name or '').suffix.lower() not in ALLOWED_EXTENSIONS:
        return 'Unsupported audio format.'
    if size <= 0:
        return 'The recording is empty.'
    if size > MAX_BYTES:
        return 'The recording is too large.'
    return None


def measure_seconds(audio: bytes) -> float | None:
    """
    Duration of an audio file, measured locally from its packets (no decoding, no network).
    Browser recordings (MediaRecorder webm) carry no duration header, so packets are summed.
    Returns None when the file cannot be parsed – callers must refuse it (fail closed).
    """
    try:
        import io
        import av
        with av.open(io.BytesIO(audio)) as container:
            stream = container.streams.audio[0]
            total = 0.0
            for packet in container.demux(stream):
                if packet.duration and packet.time_base:
                    total += float(packet.duration * packet.time_base)
            if total <= 0 and container.duration:
                total = container.duration / 1_000_000
            return total or None
    except Exception:
        logger.warning('Could not measure audio duration', exc_info=True)
        return None


def transcribe(audio: bytes, filename: str, language: str = '') -> dict:
    """
    Returns {'ok': True, 'text': str, 'seconds': float} or {'ok': False, 'error': str}.
    `language` is an ISO-639-1 hint ('ar', 'en'); empty = auto-detect (better for mixed speech).
    """
    cfg = provider()
    if not cfg:
        return {'ok': False, 'error': gettext('Voice input is not available right now.')}
    url, model = cfg
    seconds_local = measure_seconds(audio)
    if seconds_local is None:
        return {'ok': False, 'error': gettext('Could not read this recording. Please record again.')}
    if seconds_local > MAX_SECONDS + DURATION_TOLERANCE:
        return {'ok': False, 'error': gettext('The recording is too long (maximum 3 minutes).')}
    data = {'model': model, 'response_format': 'verbose_json', 'temperature': '0'}
    if language in ('ar', 'en'):
        data['language'] = language
    try:
        resp = requests.post(
            url, headers={'Authorization': f'Bearer {settings.STT_API_KEY}'},
            files={'file': (filename, audio)}, data=data, timeout=_TIMEOUT,
        )
        resp.raise_for_status()
        body = resp.json()
        text = (body.get('text') or '').strip()
        seconds = float(body.get('duration') or 0)
    except requests.Timeout:
        record_usage(model, None, success=False)
        return {'ok': False, 'error': gettext('The speech service timed out. Please try again.')}
    except Exception:
        logger.exception('Speech-to-text call failed')
        record_usage(model, None, success=False)
        return {'ok': False, 'error': gettext('Could not process the recording. Please try again.')}
    record_usage(model, None, success=True, audio_seconds=seconds)
    if seconds > MAX_SECONDS:
        return {'ok': False, 'error': gettext('The recording is too long (maximum 3 minutes).')}
    return {'ok': True, 'text': text, 'seconds': seconds}

"""The settings of this app for the client of enjaz-docai-api (enjaz_docai.api_client: send the file or text, wait for
the job, take its files, wipe it). Used when settings.DOCAI_MODE == 'api' (see docai_bridge.api_run)."""
from django.conf import settings
from enjaz_docai.api_client import ApiClient, ApiError  # noqa: F401  (ApiError: what callers catch)


def enabled() -> bool:
    return getattr(settings, 'DOCAI_MODE', 'library') == 'api'


def client() -> ApiClient:
    api = getattr(settings, 'DOCAI_API', None) or {}
    return ApiClient(api.get('URL', ''), api.get('KEY', ''), poll_seconds=settings.DOCAI_POLL_SECONDS,
                     timeout_seconds=settings.DOCAI_JOB_TIMEOUT_SECONDS)


def run(option: str, file_name: str, raw: bytes | None, text: str | None = None, **fields):
    """Run one job to the end: (job, {file name: bytes}), every file of the job (a designed Word comes with its preview)."""
    return client().run(option, file_name, raw, text, **fields)

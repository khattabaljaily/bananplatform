"""The client of enjaz-docai-api: the service that runs the document AI (translate, summarize, Word, OCR) for every
Enjaz app. This app keeps its users, wallet, charging and stored results; the API only does the work and says what it
cost. A job: send the file (or the text), wait for it, take the result, tell the API to wipe it (it would anyway after
24 hours).

Used when settings.DOCAI_MODE == 'api' (see docai_bridge.api_run). Never logs document text."""
import logging
import time

import requests
from django.conf import settings

logger = logging.getLogger(__name__)
CONNECT_TIMEOUT = 10
SUBMIT_TIMEOUT = 15 * 60          # a development API without a queue runs the job inside this request


class ApiError(Exception):
    """The API could not be reached or refused. `code` is the API's error code, or 'network' / 'timeout' / 'config'."""

    def __init__(self, message, code='error'):
        super().__init__(message)
        self.code = code


def enabled() -> bool:
    return getattr(settings, 'DOCAI_MODE', 'library') == 'api'


def _config():
    api = getattr(settings, 'DOCAI_API', None) or {}
    url, key = api.get('URL', ''), api.get('KEY', '')
    if not (url and key):
        raise ApiError('enjaz-docai-api is not configured.', 'config')
    return url.rstrip('/'), key


def _call(method, path, *, timeout=60, **kwargs):
    url, key = _config()
    try:
        response = requests.request(method, f'{url}{path}', headers={'Authorization': f'Bearer {key}'},
                                    timeout=(CONNECT_TIMEOUT, timeout), **kwargs)
    except requests.RequestException as exc:
        raise ApiError(f'enjaz-docai-api could not be reached: {type(exc).__name__}', 'network') from exc
    if response.status_code >= 400:
        try:
            error = response.json()['error']
        except (ValueError, KeyError, TypeError):
            error = {'code': 'http_%d' % response.status_code, 'message': 'The API refused the request.'}
        raise ApiError(error.get('message', ''), error.get('code', 'error'))
    return response


def submit(option: str, file_name: str, raw: bytes | None, text: str | None = None, **fields) -> dict:
    """Start a job on a file, or on `text` (translate and summarize only). `fields`: target_language, source_language,
    length, disclaimer. Returns the job as the API says it."""
    data = {'option': option, **{k: v for k, v in fields.items() if v}}
    if text is not None:
        return _call('POST', '/v1/jobs', timeout=SUBMIT_TIMEOUT, json={**data, 'text': text}).json()
    return _call('POST', '/v1/jobs', timeout=SUBMIT_TIMEOUT, data=data, files={'file': (file_name, raw)}).json()


def wait(job: dict) -> dict:
    """Poll until the job is done or failed (or the time is up). Returns the final job."""
    deadline = time.monotonic() + settings.DOCAI_JOB_TIMEOUT_SECONDS
    while job['status'] in ('queued', 'running'):
        if time.monotonic() > deadline:
            raise ApiError('The job took too long.', 'timeout')
        time.sleep(settings.DOCAI_POLL_SECONDS)
        job = _call('GET', f'/v1/jobs/{job["id"]}').json()
    return job


def download(job_id: str, name: str) -> bytes:
    return _call('GET', f'/v1/jobs/{job_id}/files/{name}', timeout=120).content


def delete(job_id: str) -> None:
    try:
        _call('DELETE', f'/v1/jobs/{job_id}')
    except ApiError:
        logger.warning('Could not delete job %s; the API wipes it after 24 hours', job_id)


def run(option: str, file_name: str, raw: bytes | None, text: str | None = None, **fields):
    """Run one job to the end. Returns (job, {file name: bytes}); the files of a finished job are downloaded and the job
    is wiped from the API whatever happens. Raises ApiError."""
    job = submit(option, file_name, raw, text, **fields)
    try:
        job = wait(job)
        files = {}
        if job['status'] == 'done':
            files = {f['name']: download(job['id'], f['name']) for f in job.get('files', [])}
        return job, files
    finally:
        delete(job['id'])

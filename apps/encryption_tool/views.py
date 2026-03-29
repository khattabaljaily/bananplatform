import json

from django.contrib import messages
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.csrf import csrf_failure as default_csrf_failure

from .cipher import decode, decode_file, encode, encode_file
from .models import EncryptedNote, TranslationLog


def api_csrf_failure(request, reason=''):
	wants_json = (
		request.headers.get('X-Requested-With') == 'XMLHttpRequest'
		or 'application/json' in request.headers.get('Accept', '')
		or '/api/' in request.path
	)

	if wants_json:
		return JsonResponse(
			{
				'result': '',
				'success': False,
				'error': _('Security verification failed. Please refresh the page and try again.'),
			},
			status=403,
		)

	return default_csrf_failure(request, reason=reason)


def home(request):
	return render(request, 'encryption_tool/home.html')


def translate(request):
	result = ''
	input_text = ''
	direction = 'encode'
	error = ''
	secret_key = ''

	if request.method == 'POST':
		input_text = request.POST.get('text', '').strip()
		direction = request.POST.get('direction', 'encode')
		secret_key = request.POST.get('secret_key', '').strip()

		if input_text:
			try:
				if not secret_key:
					raise ValueError('Secret key is required')

				if direction == 'encode':
					result = encode(input_text, secret_key=secret_key)
				else:
					result = decode(input_text, secret_key=secret_key)

				TranslationLog.objects.create(
					user=request.user,
					original_text=input_text,
					translated_text=result,
					direction=direction
				)
			except Exception as exc:
				error = _('Translation failed: %(error)s') % {'error': str(exc)}

	return render(request, 'encryption_tool/translate.html', {
		'result': result,
		'input_text': input_text,
		'direction': direction,
		'error': error,
		'secret_key': secret_key,
	})


def api_translate(request):
	if request.method == 'POST':
		try:
			data = json.loads(request.body)
			text = str(data.get('text', '')).strip()
			direction = data.get('direction', 'encode')
			secret_key = str(data.get('secret_key', '')).strip()
			no_save = data.get('no_save', False)

			if direction not in ('encode', 'decode'):
				direction = 'encode'

			if not text:
				return JsonResponse({'result': '', 'success': True})

			if not secret_key:
				return JsonResponse({'result': '', 'success': False, 'error': 'Secret key is required'})

			if direction == 'encode':
				result = encode(text, secret_key=secret_key)
			else:
				result = decode(text, secret_key=secret_key)

			if not no_save:
				TranslationLog.objects.create(
					user=request.user,
					original_text=text,
					translated_text=result,
					direction=direction
				)

			return JsonResponse({'result': result, 'success': True})
		except Exception as exc:
			return JsonResponse({'result': '', 'success': False, 'error': str(exc)})

	return JsonResponse({'error': 'Method not allowed'}, status=405)


def learn(request):
	return render(request, 'encryption_tool/learn.html')


def practice(request):
	return render(request, 'encryption_tool/practice.html')


def history(request):
	logs = TranslationLog.objects.filter(user=request.user)[:50]
	return render(request, 'encryption_tool/history.html', {'logs': logs})


def clear_history(request):
	if request.method == 'POST':
		TranslationLog.objects.filter(user=request.user).delete()
		return JsonResponse({'success': True})
	return JsonResponse({'error': 'Method not allowed'}, status=405)


def process_file(request):
	if request.method == 'POST':
		try:
			uploaded_file = request.FILES.get('file')
			secret_key = request.POST.get('secret_key', '').strip()
			action = request.POST.get('action', 'encrypt')

			if not uploaded_file:
				return JsonResponse({'error': 'No file uploaded'}, status=400)

			if not secret_key:
				return JsonResponse({'error': 'Secret key required'}, status=400)

			file_content = uploaded_file.read()

			if action == 'encrypt':
				encrypted_content = encode_file(file_content, secret_key)
				response = HttpResponse(encrypted_content, content_type='application/octet-stream')
				response['Content-Disposition'] = f'attachment; filename="{uploaded_file.name}.encryption tool"'
			elif action == 'decrypt':
				decrypted_content = decode_file(file_content, secret_key)
				original_name = uploaded_file.name
				if original_name.endswith('.encryption tool'):
					original_name = original_name[:-16]

				response = HttpResponse(decrypted_content, content_type='application/octet-stream')
				response['Content-Disposition'] = f'attachment; filename="{original_name}"'
			else:
				return JsonResponse({'error': 'Invalid action'}, status=400)

			return response

		except Exception as exc:
			return JsonResponse({'error': str(exc)}, status=400)

	return JsonResponse({'error': 'Method not allowed'}, status=405)


_NOTES_KEY_SESSION = 'encryption_tool_notes_master_key'


def _notes_categories():
	return [
		(EncryptedNote.CATEGORY_PERSONAL, _('Personal')),
		(EncryptedNote.CATEGORY_WORK, _('Work')),
		(EncryptedNote.CATEGORY_IDEAS, _('Ideas')),
	]


def _note_category_label(category_value):
	return dict(_notes_categories()).get(category_value, category_value)


def notes(request):
	"""Page shell — all data operations handled by API endpoints below."""
	has_master_key = bool(request.session.get(_NOTES_KEY_SESSION, ''))
	return render(request, 'encryption_tool/notes.html', {
		'categories': _notes_categories(),
		'has_master_key': has_master_key,
	})


# ── Notes API ─────────────────────────────────────────────────────────────

def api_notes_list(request):
	category_filter = request.GET.get('category', '').strip()
	notes_qs = EncryptedNote.objects.filter(user=request.user)
	if category_filter in dict(EncryptedNote.CATEGORY_CHOICES):
		notes_qs = notes_qs.filter(category=category_filter)
	notes_qs = notes_qs.order_by('-updated_at')
	data = [
		{
			'id': n.id,
			'category': n.category,
			'category_display': _note_category_label(n.category),
			'key_hint': n.key_hint,
			'updated_at': n.updated_at.strftime('%Y-%m-%d %H:%M'),
		}
		for n in notes_qs
	]
	return JsonResponse({'success': True, 'notes': data})


def api_notes_set_key(request):
	if request.method != 'POST':
		return JsonResponse({'error': 'Method not allowed'}, status=405)
	try:
		data = json.loads(request.body)
		key = data.get('master_key', '').strip()
		if not key:
			return JsonResponse({'success': False, 'error': _('Master key is required.')})
		request.session[_NOTES_KEY_SESSION] = key
		return JsonResponse({'success': True})
	except Exception as exc:
		return JsonResponse({'success': False, 'error': str(exc)})


def api_notes_clear_key(request):
	if request.method != 'POST':
		return JsonResponse({'error': 'Method not allowed'}, status=405)
	request.session.pop(_NOTES_KEY_SESSION, None)
	return JsonResponse({'success': True})


def api_notes_create(request):
	if request.method != 'POST':
		return JsonResponse({'error': 'Method not allowed'}, status=405)
	try:
		data = json.loads(request.body)
		title = data.get('title', '').strip()
		category = data.get('category', EncryptedNote.CATEGORY_PERSONAL).strip()
		key_hint = data.get('key_hint', '').strip()
		content = data.get('content', '').strip()
		master_key = request.session.get(_NOTES_KEY_SESSION, '')

		if not title or not content:
			return JsonResponse({'success': False, 'error': _('Title and note content are required.')})
		if not master_key:
			return JsonResponse({'success': False, 'error': _('Master key is required.')})
		if category not in dict(EncryptedNote.CATEGORY_CHOICES):
			return JsonResponse({'success': False, 'error': _('Invalid category selected.')})

		payload = json.dumps({'t': title, 'c': content}, ensure_ascii=False)
		encrypted_content = encode(payload, secret_key=master_key)
		note = EncryptedNote.objects.create(
			user=request.user,
			title='',
			category=category,
			key_hint=key_hint,
			encrypted_content=encrypted_content,
		)
		return JsonResponse({'success': True, 'note': {
			'id': note.id,
			'category': note.category,
			'category_display': _note_category_label(note.category),
			'key_hint': note.key_hint,
			'updated_at': note.updated_at.strftime('%Y-%m-%d %H:%M'),
		}})
	except Exception as exc:
		return JsonResponse({'success': False, 'error': str(exc)})


def api_notes_decrypt(request):
	if request.method != 'POST':
		return JsonResponse({'error': 'Method not allowed'}, status=405)
	try:
		data = json.loads(request.body)
		note_id = data.get('note_id')
		master_key = request.session.get(_NOTES_KEY_SESSION, '')
		if not master_key:
			return JsonResponse({'success': False, 'error': _('Master key is required to decrypt notes.')})

		note = get_object_or_404(EncryptedNote, id=note_id, user=request.user)
		raw = decode(note.encrypted_content, secret_key=master_key)

		# Support both new JSON format {"t":…,"c":…} and old plain-text format.
		try:
			payload = json.loads(raw)
			title = payload.get('t', '')
			content = payload.get('c', raw)
		except (json.JSONDecodeError, AttributeError):
			title = note.title or ''
			content = raw

		return JsonResponse({'success': True, 'title': title, 'content': content})
	except Exception as exc:
		return JsonResponse({'success': False, 'error': str(exc)})


def api_notes_delete(request):
	if request.method != 'POST':
		return JsonResponse({'error': 'Method not allowed'}, status=405)
	try:
		data = json.loads(request.body)
		note_id = data.get('note_id')
		note = get_object_or_404(EncryptedNote, id=note_id, user=request.user)
		note.delete()
		return JsonResponse({'success': True})
	except Exception as exc:
		return JsonResponse({'success': False, 'error': str(exc)})

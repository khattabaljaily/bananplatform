import json
from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse, HttpResponse
from django.views.decorators.http import require_POST, require_http_methods
from django.utils import timezone
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib import messages
from django.db.models import Q
from django.db import IntegrityError
from django.utils.translation import gettext as _
from django.views.csrf import csrf_failure as default_csrf_failure

from .cipher import encode, decode, encode_file, decode_file, hash_key, verify_key
from .models import TranslationLog, ChatUser, ChatMessage, ChatPairKey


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


def _resolve_peer_user(current_user, peer_display_id):
    if not peer_display_id or not peer_display_id.isdigit() or len(peer_display_id) != 5:
        return None
    return ChatUser.objects.filter(display_id=peer_display_id).exclude(id=current_user.id).first()


def _get_or_create_pair_key(user, peer_user):
    user_one, user_two = ChatPairKey.normalize_pair(user, peer_user)

    pair_key = ChatPairKey.objects.filter(user_one=user_one, user_two=user_two).first()
    if pair_key:
        if not pair_key.current_key:
            pair_key.current_key = ChatPairKey.generate_key()
            pair_key.save(update_fields=['current_key', 'updated_at'])
        return pair_key

    legacy_pair = ChatPairKey.objects.filter(user_one=user_two, user_two=user_one).first()
    if legacy_pair:
        if not legacy_pair.current_key:
            legacy_pair.current_key = ChatPairKey.generate_key()

        legacy_pair.user_one = user_one
        legacy_pair.user_two = user_two
        try:
            legacy_pair.save(update_fields=['user_one', 'user_two', 'current_key', 'updated_at'])
            return legacy_pair
        except IntegrityError:
            existing = ChatPairKey.objects.filter(user_one=user_one, user_two=user_two).first()
            if existing:
                return existing

    return ChatPairKey.objects.create(
        user_one=user_one,
        user_two=user_two,
        current_key=ChatPairKey.generate_key()
    )


def _get_pair_key(user, peer_user):
    user_one_id, user_two_id = sorted([user.id, peer_user.id])
    pair_key = ChatPairKey.objects.filter(user_one_id=user_one_id, user_two_id=user_two_id).first()
    if pair_key:
        return pair_key

    return ChatPairKey.objects.filter(user_one_id=user_two_id, user_two_id=user_one_id).first()


def home(request):
    return render(request, 'translator/home.html')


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
                    original_text=input_text,
                    translated_text=result,
                    direction=direction
                )
            except Exception as e:
                error = _('Translation failed: %(error)s') % {'error': str(e)}

    return render(request, 'translator/translate.html', {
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
                    original_text=text,
                    translated_text=result,
                    direction=direction
                )

            return JsonResponse({'result': result, 'success': True})
        except Exception as e:
            return JsonResponse({'result': '', 'success': False, 'error': str(e)})

    return JsonResponse({'error': 'Method not allowed'}, status=405)


def learn(request):
    return render(request, 'translator/learn.html')


def practice(request):
    return render(request, 'translator/practice.html')


def history(request):
    logs = TranslationLog.objects.all()[:50]
    return render(request, 'translator/history.html', {'logs': logs})


def clear_history(request):
    if request.method == 'POST':
        TranslationLog.objects.all().delete()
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
                response['Content-Disposition'] = f'attachment; filename="{uploaded_file.name}.rimaz"'
            elif action == 'decrypt':
                decrypted_content = decode_file(file_content, secret_key)
                original_name = uploaded_file.name
                if original_name.endswith('.rimaz'):
                    original_name = original_name[:-6]
                
                response = HttpResponse(decrypted_content, content_type='application/octet-stream')
                response['Content-Disposition'] = f'attachment; filename="{original_name}"'
            else:
                return JsonResponse({'error': 'Invalid action'}, status=400)

            return response

        except Exception as e:
            return JsonResponse({'error': str(e)}, status=400)

    return JsonResponse({'error': 'Method not allowed'}, status=405)


def chat_register(request):
    """صفحة تسجيل مستخدم جديد"""
    error = ''
    success = ''
    
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        secret_key = request.POST.get('secret_key', '').strip()
        
        if not username or not secret_key:
            error = 'username_and_key_required'
        elif len(username) < 3:
            error = 'username_too_short'
        elif len(secret_key) < 6:
            error = 'key_too_short'
        elif ChatUser.objects.filter(username=username).exists():
            error = 'username_exists'
        else:
            try:
                display_id = ChatUser.generate_display_id()
                key_hash = hash_key(secret_key)
                
                user = ChatUser.objects.create(
                    username=username,
                    display_id=display_id,
                    key_hash=key_hash
                )
                
                request.session['chat_user_id'] = user.id
                return redirect('translator:chat_room')
                
            except Exception as e:
                error = f'registration_error: {str(e)}'
    
    return render(request, 'translator/chat_register.html', {'error': error, 'success': success})


def chat_login(request):
    """صفحة تسجيل الدخول"""
    error = ''
    
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        secret_key = request.POST.get('secret_key', '').strip()
        
        if not username or not secret_key:
            error = 'username_and_key_required'
        else:
            try:
                user = ChatUser.objects.get(username=username)
                if verify_key(secret_key, user.key_hash):
                    request.session['chat_user_id'] = user.id
                    user.last_seen = timezone.now()
                    user.save()
                    return redirect('translator:chat_room')
                else:
                    error = 'invalid_credentials'
            except ChatUser.DoesNotExist:
                error = 'invalid_credentials'
    
    return render(request, 'translator/chat_login.html', {'error': error})


def chat_logout(request):
    """تسجيل الخروج"""
    if 'chat_user_id' in request.session:
        del request.session['chat_user_id']
    return redirect('translator:chat_login')


def chat_room(request):
    """غرفة الدردشة الرئيسية"""
    user_id = request.session.get('chat_user_id')
    if not user_id:
        return redirect('translator:chat_login')
    
    try:
        user = ChatUser.objects.get(id=user_id)
        user.last_seen = timezone.now()
        user.save()
    except ChatUser.DoesNotExist:
        del request.session['chat_user_id']
        return redirect('translator:chat_login')

    selected_user = None
    chat_pair_key = ''
    peer_number = request.GET.get('peer', '').strip()
    peer_error = ''

    if peer_number:
        if not peer_number.isdigit() or len(peer_number) != 5:
            peer_error = 'invalid_user_number'
        else:
            selected_user = _resolve_peer_user(user, peer_number)
            if not selected_user:
                peer_error = 'user_number_not_found'
            else:
                pair_key = _get_or_create_pair_key(user, selected_user)
                chat_pair_key = pair_key.current_key
    
    return render(request, 'translator/chat_room.html', {
        'user': user,
        'selected_user': selected_user,
        'peer_number': peer_number,
        'peer_error': peer_error,
        'chat_pair_key': chat_pair_key,
    })


@require_POST
def chat_send_message(request):
    """API لإرسال رسالة"""
    user_id = request.session.get('chat_user_id')
    if not user_id:
        return JsonResponse({'error': 'not_authenticated'}, status=401)
    
    try:
        user = ChatUser.objects.get(id=user_id)
        data = json.loads(request.body)
        content = data.get('message', '').strip()
        recipient_display_id = str(data.get('recipient_display_id', '')).strip()
        
        if not content:
            return JsonResponse({'error': 'empty_message'}, status=400)

        if not recipient_display_id:
            return JsonResponse({'error': 'recipient_required'}, status=400)

        if not recipient_display_id.isdigit() or len(recipient_display_id) != 5:
            return JsonResponse({'error': 'recipient_invalid'}, status=400)

        if recipient_display_id == user.display_id:
            return JsonResponse({'error': 'invalid_recipient'}, status=400)

        try:
            recipient = ChatUser.objects.get(display_id=recipient_display_id)
        except ChatUser.DoesNotExist:
            return JsonResponse({'error': 'recipient_not_found'}, status=404)

        pair_key = _get_or_create_pair_key(user, recipient)
        if content.startswith('RZ2.'):
            try:
                decode(content, secret_key=pair_key.current_key)
                encrypted_content = content
            except Exception:
                return JsonResponse({'error': 'invalid_encrypted_payload'}, status=400)
        else:
            encrypted_content = encode(content, secret_key=pair_key.current_key)
        
        message = ChatMessage.objects.create(
            sender=user,
            recipient=recipient,
            content=encrypted_content,
            is_encrypted=True
        )
        
        return JsonResponse({
            'success': True,
            'message': {
                'id': message.id,
                'sender': str(user),
                'content': content,
                'is_encrypted': message.is_encrypted,
                'created_at': message.created_at.isoformat()
            }
        })
        
    except ChatUser.DoesNotExist:
        return JsonResponse({'error': 'user_not_found'}, status=404)
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@require_http_methods(["GET", "POST"])
def chat_get_messages(request):
    """API لاستقبال الرسائل"""
    user_id = request.session.get('chat_user_id')
    if not user_id:
        return JsonResponse({'error': 'not_authenticated'}, status=401)
    
    try:
        current_user = ChatUser.objects.get(id=user_id)

        if request.method == 'POST':
            payload = json.loads(request.body or '{}')
            since_id = int(payload.get('since', 0))
            peer_display_id = str(payload.get('peer_display_id', '')).strip()
        else:
            since_id = int(request.GET.get('since', 0))
            peer_display_id = str(request.GET.get('peer_display_id', '')).strip()

        if not peer_display_id:
            return JsonResponse({'error': 'peer_required'}, status=400)

        if not peer_display_id.isdigit() or len(peer_display_id) != 5:
            return JsonResponse({'error': 'peer_invalid'}, status=400)

        try:
            peer_user = ChatUser.objects.get(display_id=peer_display_id)
        except ChatUser.DoesNotExist:
            return JsonResponse({'error': 'peer_not_found'}, status=404)

        if peer_user.id == current_user.id:
            return JsonResponse({'error': 'invalid_peer'}, status=400)

        pair_key_obj = _get_pair_key(current_user, peer_user)
        current_pair_key = pair_key_obj.current_key if pair_key_obj else ''

        messages = ChatMessage.objects.filter(
            id__gt=since_id
        ).filter(
            Q(sender_id=user_id, recipient_id=peer_user.id) |
            Q(sender_id=peer_user.id, recipient_id=user_id)
        ).select_related('sender')[:50]
        
        messages_data = []
        for msg in messages:
            original_content = msg.content
            message_is_encrypted = msg.is_encrypted

            if not message_is_encrypted and current_pair_key:
                try:
                    msg.content = encode(original_content, secret_key=current_pair_key)
                    msg.is_encrypted = True
                    msg.save(update_fields=['content', 'is_encrypted'])
                    message_is_encrypted = True
                except Exception:
                    pass

            content = msg.content if message_is_encrypted else original_content

            messages_data.append({
                'id': msg.id,
                'sender': str(msg.sender),
                'sender_username': msg.sender.username,
                'sender_display_id': msg.sender.display_id,
                'content': content,
                'is_encrypted': message_is_encrypted,
                'created_at': msg.created_at.isoformat()
            })
        
        return JsonResponse({
            'success': True,
            'messages': messages_data,
            'chat_key': current_pair_key
        })
        
    except ChatUser.DoesNotExist:
        return JsonResponse({'error': 'user_not_found'}, status=404)
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@require_POST
def chat_clear_messages(request):
    """API لمسح سجل المحادثة مع مستخدم محدد"""
    user_id = request.session.get('chat_user_id')
    if not user_id:
        return JsonResponse({'error': 'not_authenticated'}, status=401)

    try:
        current_user = ChatUser.objects.get(id=user_id)
        payload = json.loads(request.body or '{}')
        peer_display_id = str(payload.get('peer_display_id', '')).strip()

        if not peer_display_id:
            return JsonResponse({'error': 'peer_required'}, status=400)

        if not peer_display_id.isdigit() or len(peer_display_id) != 5:
            return JsonResponse({'error': 'peer_invalid'}, status=400)

        try:
            peer_user = ChatUser.objects.get(display_id=peer_display_id)
        except ChatUser.DoesNotExist:
            return JsonResponse({'error': 'peer_not_found'}, status=404)

        if peer_user.id == current_user.id:
            return JsonResponse({'error': 'invalid_peer'}, status=400)

        deleted_count, _ = ChatMessage.objects.filter(
            Q(sender_id=current_user.id, recipient_id=peer_user.id) |
            Q(sender_id=peer_user.id, recipient_id=current_user.id)
        ).delete()

        return JsonResponse({'success': True, 'deleted': deleted_count})

    except ChatUser.DoesNotExist:
        return JsonResponse({'error': 'user_not_found'}, status=404)
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@staff_member_required
def admin_reset_user_key(request, user_id):
    """Admin view لإعادة تعيين مفتاح المستخدم"""
    user = get_object_or_404(ChatUser, id=user_id)
    
    if request.method == 'POST':
        new_key = request.POST.get('new_key', 'RimazChat2026')
        user.key_hash = hash_key(new_key)
        user.save()
        
        messages.success(request, f'تم إعادة تعيين المفتاح للمستخدم {user} إلى: {new_key}')
        return redirect('admin:translator_chatuser_changelist')
    
    return render(request, 'admin/reset_user_key.html', {'user': user})


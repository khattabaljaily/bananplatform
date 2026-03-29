import json
from datetime import date

from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.utils.translation import gettext as _

from .models import SmartTask


def _safe_int(value, default=0, minimum=None, maximum=None):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    if minimum is not None:
        parsed = max(minimum, parsed)
    if maximum is not None:
        parsed = min(maximum, parsed)
    return parsed


def _parse_due_date(raw_value):
    if not raw_value:
        return None
    try:
        return date.fromisoformat(raw_value)
    except (TypeError, ValueError):
        return None


def _task_priority_score(task):
    today = timezone.localdate()
    score = (task.importance * 3) + (task.urgency * 3)

    if task.status == SmartTask.STATUS_PROGRESS:
        score += 2
    if task.status == SmartTask.STATUS_DONE:
        score -= 8

    if task.due_date:
        delta = (task.due_date - today).days
        if delta < 0:
            score += 10
        elif delta == 0:
            score += 8
        elif delta <= 2:
            score += 5

    if task.progress >= 80 and task.status != SmartTask.STATUS_DONE:
        score += 3

    return max(score, 0)


def _task_energy_label(energy):
    labels = {
        SmartTask.ENERGY_LOW: _('Low'),
        SmartTask.ENERGY_MEDIUM: _('Medium'),
        SmartTask.ENERGY_HIGH: _('High'),
    }
    return labels.get(energy, energy)


def _task_status_label(status):
    labels = {
        SmartTask.STATUS_TODO: _('To Do'),
        SmartTask.STATUS_PROGRESS: _('In Progress'),
        SmartTask.STATUS_DONE: _('Done'),
    }
    return labels.get(status, status)


def _task_to_dict(task):
    priority_score = _task_priority_score(task)
    return {
        'id': task.id,
        'title': task.title,
        'description': task.description,
        'status': task.status,
        'status_display': _task_status_label(task.status),
        'importance': task.importance,
        'urgency': task.urgency,
        'energy': task.energy,
        'energy_display': _task_energy_label(task.energy),
        'progress': task.progress,
        'estimated_minutes': task.estimated_minutes,
        'actual_minutes': task.actual_minutes,
        'due_date': task.due_date.isoformat() if task.due_date else '',
        'is_recurring': task.is_recurring,
        'recurrence_rule': task.recurrence_rule,
        'priority_score': priority_score,
        'created_at': task.created_at.strftime('%Y-%m-%d %H:%M'),
        'updated_at': task.updated_at.strftime('%Y-%m-%d %H:%M'),
    }


def home(request):
    return render(request, 'todo/home.html')


def api_todo_list(request):
    tasks = list(SmartTask.objects.filter(user=request.user))
    tasks.sort(key=lambda item: (_task_priority_score(item), item.updated_at), reverse=True)

    serialized = [_task_to_dict(task) for task in tasks]
    total = len(serialized)
    completed = len([item for item in serialized if item['status'] == SmartTask.STATUS_DONE])
    in_progress = len([item for item in serialized if item['status'] == SmartTask.STATUS_PROGRESS])
    overdue = len([
        item for item in serialized
        if item['due_date'] and item['status'] != SmartTask.STATUS_DONE and date.fromisoformat(item['due_date']) < timezone.localdate()
    ])

    return JsonResponse({
        'success': True,
        'tasks': serialized,
        'stats': {
            'total': total,
            'completed': completed,
            'in_progress': in_progress,
            'overdue': overdue,
        },
    })


def api_todo_create(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed'}, status=405)

    try:
        data = json.loads(request.body)
        title = str(data.get('title', '')).strip()
        if not title:
            return JsonResponse({'success': False, 'error': _('Task title is required.')})

        task = SmartTask.objects.create(
            user=request.user,
            title=title,
            description=str(data.get('description', '')).strip(),
            status=SmartTask.STATUS_TODO,
            importance=_safe_int(data.get('importance', 3), default=3, minimum=1, maximum=5),
            urgency=_safe_int(data.get('urgency', 3), default=3, minimum=1, maximum=5),
            energy=data.get('energy', SmartTask.ENERGY_MEDIUM) if data.get('energy') in dict(SmartTask.ENERGY_CHOICES) else SmartTask.ENERGY_MEDIUM,
            progress=0,
            estimated_minutes=_safe_int(data.get('estimated_minutes', 30), default=30, minimum=5, maximum=1440),
            actual_minutes=0,
            due_date=_parse_due_date(data.get('due_date', '')),
            is_recurring=bool(data.get('is_recurring', False)),
            recurrence_rule=str(data.get('recurrence_rule', '')).strip(),
        )
        return JsonResponse({'success': True, 'task': _task_to_dict(task)})
    except Exception as exc:
        return JsonResponse({'success': False, 'error': str(exc)})


def api_todo_update(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed'}, status=405)

    try:
        data = json.loads(request.body)
        task = get_object_or_404(SmartTask, id=data.get('task_id'), user=request.user)

        title = data.get('title')
        if title is not None:
            task.title = str(title).strip() or task.title

        description = data.get('description')
        if description is not None:
            task.description = str(description).strip()

        status = data.get('status')
        if status in dict(SmartTask.STATUS_CHOICES):
            task.status = status
            if status == SmartTask.STATUS_DONE:
                task.progress = 100
                task.completed_at = timezone.now()
            elif task.completed_at:
                task.completed_at = None

        if 'importance' in data:
            task.importance = _safe_int(data.get('importance'), default=task.importance, minimum=1, maximum=5)

        if 'urgency' in data:
            task.urgency = _safe_int(data.get('urgency'), default=task.urgency, minimum=1, maximum=5)

        energy = data.get('energy')
        if energy in dict(SmartTask.ENERGY_CHOICES):
            task.energy = energy

        if 'progress' in data and task.status != SmartTask.STATUS_DONE:
            task.progress = _safe_int(data.get('progress'), default=task.progress, minimum=0, maximum=100)

        if 'estimated_minutes' in data:
            task.estimated_minutes = _safe_int(data.get('estimated_minutes'), default=task.estimated_minutes, minimum=5, maximum=1440)

        if 'actual_minutes' in data:
            task.actual_minutes = _safe_int(data.get('actual_minutes'), default=task.actual_minutes, minimum=0, maximum=100000)

        if 'due_date' in data:
            task.due_date = _parse_due_date(data.get('due_date'))

        if 'is_recurring' in data:
            task.is_recurring = bool(data.get('is_recurring'))

        if 'recurrence_rule' in data:
            task.recurrence_rule = str(data.get('recurrence_rule', '')).strip()

        task.save()
        return JsonResponse({'success': True, 'task': _task_to_dict(task)})
    except Exception as exc:
        return JsonResponse({'success': False, 'error': str(exc)})


def api_todo_delete(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed'}, status=405)

    try:
        data = json.loads(request.body)
        task = get_object_or_404(SmartTask, id=data.get('task_id'), user=request.user)
        task.delete()
        return JsonResponse({'success': True})
    except Exception as exc:
        return JsonResponse({'success': False, 'error': str(exc)})

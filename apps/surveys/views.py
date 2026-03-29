from collections import Counter

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Max
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _

from .models import Survey, SurveyAnswer, SurveyChoice, SurveyQuestion, SurveyResponse


QUESTION_TYPE_LABELS = {
    SurveyQuestion.TYPE_TEXT: _('Short text'),
    SurveyQuestion.TYPE_LONG_TEXT: _('Long text'),
    SurveyQuestion.TYPE_SINGLE: _('Single choice'),
    SurveyQuestion.TYPE_MULTIPLE: _('Multiple choice'),
    SurveyQuestion.TYPE_RATING: _('Rating'),
    SurveyQuestion.TYPE_BOOLEAN: _('Yes / No'),
}


@login_required
def home(request):
    if request.method == 'POST':
        title = request.POST.get('title', '').strip()
        description = request.POST.get('description', '').strip()
        is_active = request.POST.get('is_active') == 'on'
        allow_anonymous = request.POST.get('allow_anonymous') == 'on'

        if title:
            survey = Survey.objects.create(
                user=request.user,
                title=title,
                description=description,
                is_active=is_active,
                allow_anonymous=allow_anonymous,
            )
            return redirect('surveys:builder', survey_id=survey.id)

    surveys = (
        Survey.objects.filter(user=request.user)
        .annotate(question_count=Count('questions', distinct=True), response_count=Count('responses', distinct=True))
        .order_by('-updated_at')
    )
    return render(request, 'surveys/home.html', {'surveys': surveys})


@login_required
def builder(request, survey_id):
    survey = get_object_or_404(Survey, id=survey_id, user=request.user)

    if request.method == 'POST':
        action = request.POST.get('action', '').strip()

        if action == 'update_survey':
            title = request.POST.get('title', '').strip()
            if title:
                survey.title = title
            survey.description = request.POST.get('description', '').strip()
            survey.is_active = request.POST.get('is_active') == 'on'
            survey.allow_anonymous = request.POST.get('allow_anonymous') == 'on'
            survey.save()
            return redirect('surveys:builder', survey_id=survey.id)

        if action == 'delete_survey':
            survey.delete()
            return redirect('surveys:home')

        if action == 'add_question':
            prompt = request.POST.get('prompt', '').strip()
            question_type = request.POST.get('question_type', SurveyQuestion.TYPE_TEXT)
            help_text = request.POST.get('help_text', '').strip()
            is_required = request.POST.get('is_required') == 'on'
            next_order = (survey.questions.aggregate(max_order=Max('sort_order')).get('max_order') or 0) + 1

            if prompt and question_type in dict(SurveyQuestion.TYPE_CHOICES):
                SurveyQuestion.objects.create(
                    survey=survey,
                    prompt=prompt,
                    help_text=help_text,
                    question_type=question_type,
                    is_required=is_required,
                    sort_order=next_order,
                )
            return redirect('surveys:builder', survey_id=survey.id)

        if action == 'delete_question':
            question = get_object_or_404(SurveyQuestion, id=request.POST.get('question_id'), survey=survey)
            question.delete()
            return redirect('surveys:builder', survey_id=survey.id)

        if action == 'move_question':
            question = get_object_or_404(SurveyQuestion, id=request.POST.get('question_id'), survey=survey)
            direction = request.POST.get('direction')
            siblings = list(survey.questions.order_by('sort_order', 'id'))
            index = next((i for i, item in enumerate(siblings) if item.id == question.id), None)
            if index is not None:
                swap_index = index - 1 if direction == 'up' else index + 1
                if 0 <= swap_index < len(siblings):
                    other = siblings[swap_index]
                    question.sort_order, other.sort_order = other.sort_order, question.sort_order
                    question.save(update_fields=['sort_order'])
                    other.save(update_fields=['sort_order'])
            return redirect('surveys:builder', survey_id=survey.id)

        if action == 'add_choice':
            question = get_object_or_404(SurveyQuestion, id=request.POST.get('question_id'), survey=survey)
            if question.question_type not in {SurveyQuestion.TYPE_SINGLE, SurveyQuestion.TYPE_MULTIPLE}:
                return redirect('surveys:builder', survey_id=survey.id)
            text = request.POST.get('choice_text', '').strip()
            next_order = (question.choices.aggregate(max_order=Max('sort_order')).get('max_order') or 0) + 1
            if text:
                SurveyChoice.objects.create(question=question, text=text, sort_order=next_order)
            return redirect('surveys:builder', survey_id=survey.id)

        if action == 'delete_choice':
            choice = get_object_or_404(SurveyChoice, id=request.POST.get('choice_id'), question__survey=survey)
            choice.delete()
            return redirect('surveys:builder', survey_id=survey.id)

    questions = survey.questions.prefetch_related('choices').all()
    for question in questions:
        question.type_label = QUESTION_TYPE_LABELS.get(question.question_type, question.get_question_type_display())

    public_url = request.build_absolute_uri(reverse('surveys:take', args=[survey.public_slug]))
    latest_responses = survey.responses.select_related('submitted_by').order_by('-created_at')[:8]

    context = {
        'survey': survey,
        'questions': questions,
        'public_url': public_url,
        'question_type_labels': QUESTION_TYPE_LABELS,
        'latest_responses': latest_responses,
    }
    return render(request, 'surveys/builder.html', context)


def take_survey(request, slug):
    survey = get_object_or_404(Survey.objects.prefetch_related('questions__choices'), public_slug=slug, is_active=True)

    if request.user.is_anonymous and not survey.allow_anonymous:
        raise Http404

    questions = list(survey.questions.all())
    errors = {}
    submitted = False

    if request.method == 'POST':
        respondent_name = request.POST.get('respondent_name', '').strip()
        respondent_email = request.POST.get('respondent_email', '').strip()
        collected_answers = []

        for question in questions:
            field_name = f'question_{question.id}'
            value = ''
            selected = []

            if question.question_type == SurveyQuestion.TYPE_MULTIPLE:
                raw_values = request.POST.getlist(field_name)
                valid_ids = {str(choice.id) for choice in question.choices.all()}
                selected = [item for item in raw_values if item in valid_ids]
                if question.is_required and not selected:
                    errors[question.id] = _('This question is required.')
            elif question.question_type in {SurveyQuestion.TYPE_SINGLE, SurveyQuestion.TYPE_RATING, SurveyQuestion.TYPE_BOOLEAN}:
                value = request.POST.get(field_name, '').strip()
                if question.is_required and not value:
                    errors[question.id] = _('This question is required.')
                if question.question_type == SurveyQuestion.TYPE_SINGLE and value:
                    if not question.choices.filter(id=value).exists():
                        errors[question.id] = _('Please choose a valid option.')
                elif question.question_type == SurveyQuestion.TYPE_RATING and value:
                    if value not in {'1', '2', '3', '4', '5'}:
                        errors[question.id] = _('Please choose a valid rating.')
                elif question.question_type == SurveyQuestion.TYPE_BOOLEAN and value:
                    if value not in {'yes', 'no'}:
                        errors[question.id] = _('Please choose yes or no.')
            else:
                value = request.POST.get(field_name, '').strip()
                if question.is_required and not value:
                    errors[question.id] = _('This question is required.')

            collected_answers.append((question, value, selected))

        if not errors:
            response = SurveyResponse.objects.create(
                survey=survey,
                submitted_by=request.user if request.user.is_authenticated else None,
                respondent_name=respondent_name,
                respondent_email=respondent_email,
            )
            SurveyAnswer.objects.bulk_create([
                SurveyAnswer(
                    response=response,
                    question=question,
                    text_answer=value,
                    selected_choices=selected,
                )
                for question, value, selected in collected_answers
            ])
            submitted = True

    for question in questions:
        question.form_error = errors.get(question.id, '')

    context = {
        'survey': survey,
        'questions': questions,
        'errors': errors,
        'submitted': submitted,
        'question_type_labels': QUESTION_TYPE_LABELS,
    }
    return render(request, 'surveys/take.html', context)


@login_required
def results(request, survey_id):
    survey = get_object_or_404(Survey.objects.prefetch_related('questions__choices', 'responses__answers'), id=survey_id, user=request.user)
    summaries = []

    for question in survey.questions.all():
        answers = [answer for response in survey.responses.all() for answer in response.answers.all() if answer.question_id == question.id]
        summary = {
            'question': question,
            'type_label': QUESTION_TYPE_LABELS.get(question.question_type, question.question_type),
            'answer_count': len(answers),
            'show_average': False,
            'average': 0,
            'items': [],
        }

        if question.question_type in {SurveyQuestion.TYPE_SINGLE, SurveyQuestion.TYPE_MULTIPLE}:
            counts = Counter()
            for answer in answers:
                for selected in answer.selected_choices:
                    counts[str(selected)] += 1
            for choice in question.choices.all():
                summary['items'].append({
                    'label': choice.text,
                    'count': counts.get(str(choice.id), 0),
                })
        elif question.question_type == SurveyQuestion.TYPE_RATING:
            values = [int(answer.text_answer) for answer in answers if str(answer.text_answer).isdigit()]
            average = round(sum(values) / len(values), 2) if values else 0
            summary['show_average'] = True
            summary['average'] = average
            summary['items'] = [{'label': str(index), 'count': values.count(index)} for index in range(1, 6)]
        elif question.question_type == SurveyQuestion.TYPE_BOOLEAN:
            yes_count = len([answer for answer in answers if answer.text_answer == 'yes'])
            no_count = len([answer for answer in answers if answer.text_answer == 'no'])
            summary['items'] = [
                {'label': _('Yes'), 'count': yes_count},
                {'label': _('No'), 'count': no_count},
            ]
        else:
            summary['items'] = [
                {'label': answer.text_answer, 'count': None}
                for answer in answers[:12]
                if answer.text_answer
            ]

        summaries.append(summary)

    context = {
        'survey': survey,
        'response_count': survey.responses.count(),
        'summaries': summaries,
    }
    return render(request, 'surveys/results.html', context)

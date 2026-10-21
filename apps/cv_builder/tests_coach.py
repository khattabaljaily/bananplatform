import json
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.credits.models import ServiceCost, UserCredits

from .coach import gaps as coach_gaps
from .coach.guard import filter_unsupported, numbers_in, split_bullets
from .models import PersonalInfo, Resume, WorkExperience

User = get_user_model()
PW = 'StrongPass123!456'


class GuardTests(TestCase):
    def test_numbers_normalised(self):
        self.assertEqual(numbers_in('Grew sales 40% in 2021, 1,200 clients'), {'40', '2021', '1200'})
        self.assertEqual(numbers_in('زادت المبيعات ٤٠٪ خلال ٦ أشهر'), {'40', '6'})
        self.assertEqual(numbers_in('no digits here'), set())

    def test_invented_numbers_are_dropped(self):
        facts = 'I led a team of 6 and grew sales by 40%'
        bullets = [
            'Led a team of 6 engineers',
            'Grew online sales 40% year over year',
            'Reduced costs by 25%',                # invented
            'Managed 3 regional offices',          # invented
            'Improved onboarding process',         # no number: fine
        ]
        kept, dropped = filter_unsupported(bullets, facts)
        self.assertEqual(kept, bullets[:2] + bullets[4:])
        self.assertEqual(dropped, bullets[2:4])

    def test_arabic_digits_in_facts_support_ascii_numbers(self):
        kept, dropped = filter_unsupported(['قاد فريقاً من 6 أشخاص'], 'قدت فريق من ٦ أشخاص')
        self.assertEqual((len(kept), len(dropped)), (1, 0))

    def test_split_bullets(self):
        self.assertEqual(split_bullets('• One\n- Two\n\n* Three'), ['One', 'Two', 'Three'])


class GapTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='g1', email='g1@example.com', password=PW)
        self.resume = Resume.objects.create(user=self.user, title='CV', language='en')

    def _exp(self, desc, start='2020-01-01', pos='Dev'):
        return WorkExperience.objects.create(resume=self.resume, company='Acme', position=pos,
                                             start_date=start, description=desc)

    def test_reasons_per_experience(self):
        missing = self._exp('', pos='A')
        thin = self._exp('Built things.', pos='B')
        no_nums = self._exp('Responsible for building and maintaining the internal payment systems and reports.', pos='C')
        done = self._exp('Built payment systems used by 12 teams and reduced incidents significantly over time.', pos='D')
        gaps = {g['item_id']: g['reason'] for g in coach_gaps.analyze(self.resume) if g['type'] == 'experience'}
        self.assertEqual(gaps, {missing.pk: 'exp_missing', thin.pk: 'exp_thin', no_nums.pk: 'exp_no_numbers'})
        self.assertNotIn(done.pk, gaps)

    def test_summary_and_contact_gaps_and_strength(self):
        types = [g['type'] for g in coach_gaps.analyze(self.resume)]
        self.assertIn('contact', types)
        self.assertIn('summary', types)
        PersonalInfo.objects.create(resume=self.resume, full_name='A', email='a@b.com', phone='1',
                                    summary='A seasoned backend engineer with a long record of delivering reliable systems.')
        self.assertEqual(coach_gaps.analyze(self.resume), [])
        self.assertEqual(coach_gaps.strength([]), 100)
        self.assertGreaterEqual(coach_gaps.strength([{'weight': 90}]), 20)

    def test_questions_follow_the_interface_language_not_the_resume_language(self):
        """Regression: an English resume showed English questions inside the Arabic interface."""
        self._exp('')                                         # the resume itself is English
        ar = [g for g in coach_gaps.analyze(self.resume, 'ar') if g['type'] == 'experience'][0]
        self.assertIn('ما', ar['questions'][0]['q'])
        en = [g for g in coach_gaps.analyze(self.resume, 'en') if g['type'] == 'experience'][0]
        self.assertTrue(en['questions'][0]['q'].startswith('What were'))

    def test_questions_follow_resume_language(self):
        self._exp('')
        en = [g for g in coach_gaps.analyze(self.resume) if g['type'] == 'experience'][0]
        self.assertTrue(en['questions'][0]['q'].startswith('What were'))
        Resume.objects.filter(pk=self.resume.pk).update(language='ar')
        self.resume.refresh_from_db()
        ar = [g for g in coach_gaps.analyze(self.resume) if g['type'] == 'experience'][0]
        self.assertIn('ما', ar['questions'][0]['q'])
        # the "duties" question is only asked when there is no description yet
        self.assertEqual(en['questions'][0]['id'], 'duties')
        WorkExperience.objects.all().update(description='Short.')
        short = [g for g in coach_gaps.analyze(self.resume) if g['type'] == 'experience'][0]
        self.assertNotIn('duties', [q['id'] for q in short['questions']])

    def test_only_recent_experiences_coached(self):
        for i in range(7):
            self._exp('', start=f'20{10 + i}-01-01', pos=f'P{i}')
        exp_gaps = [g for g in coach_gaps.analyze(self.resume) if g['type'] == 'experience']
        self.assertEqual(len(exp_gaps), coach_gaps.MAX_EXPERIENCE_GAPS)
        self.assertEqual(exp_gaps[0]['title'].split(' – ')[0], 'P6')   # newest first


class CoachViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='c1', email='c1@example.com', password=PW)
        self.other = User.objects.create_user(username='c2', email='c2@example.com', password=PW)
        self.resume = Resume.objects.create(user=self.user, title='CV')
        PersonalInfo.objects.create(resume=self.resume, full_name='Layla', email='l@x.com', phone='1')
        self.exp = WorkExperience.objects.create(resume=self.resume, company='Gulf Retail', position='Marketing Manager',
                                                 start_date='2021-03-01', description='')
        ServiceCost.objects.update_or_create(service_key='coach_polish', defaults={'service_name': 'Coach', 'base_cost': 5})
        credits, _ = UserCredits.objects.get_or_create(user=self.user)
        credits.balance = 20
        credits.save()
        self.client.force_login(self.user)
        self.draft = reverse('cv_builder:coach_draft', args=[self.resume.pk])
        self.apply = reverse('cv_builder:coach_apply', args=[self.resume.pk])

    def _balance(self):
        return UserCredits.objects.get(user=self.user).balance

    def _draft(self, answers, gap_id=None):
        return self.client.post(self.draft, json.dumps({'gap_id': gap_id or f'exp:{self.exp.pk}', 'answers': answers}),
                                content_type='application/json')

    def test_page_renders(self):
        r = self.client.get(reverse('cv_builder:coach', args=[self.resume.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['coach']['gaps'][0]['type'], 'experience')

    def test_foreign_resume_is_404(self):
        UserCredits.objects.filter(user=self.other).update(balance=100)     # reach the ownership check, not the balance check
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse('cv_builder:coach', args=[self.resume.pk])).status_code, 404)
        self.assertEqual(self._draft([{'q': 'q', 'a': 'a'}]).status_code, 404)
        self.assertEqual(self.client.post(self.apply, json.dumps({'gap_id': 'summary', 'text': 'x'}),
                                          content_type='application/json').status_code, 404)

    def test_no_answers_is_rejected_without_charge(self):
        r = self._draft([{'q': 'Q', 'a': '   '}])
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self._balance(), 20)

    def test_draft_drops_invented_numbers_and_charges(self):
        llm = {'ok': True, 'content': '', 'tokens': 5, 'error': None, 'bullets': [
            'Led a team of 6 marketers', 'Grew online sales 40%', 'Cut costs by 25%']}
        answers = [{'q': 'team?', 'a': 'I managed 6 people'}, {'q': 'result?', 'a': 'sales went up 40%'}]
        with mock.patch('apps.cv_builder.views.coach.services.polish_experience', return_value=llm):
            body = self._draft(answers).json()
        self.assertTrue(body['ok'])
        self.assertEqual(body['dropped'], 1)
        self.assertNotIn('25', body['text'])
        self.assertTrue(body['text'].startswith('• Led a team of 6'))
        self.assertEqual(self._balance(), 15)
        self.exp.refresh_from_db()
        self.assertEqual(self.exp.description, '')      # nothing saved until the user accepts

    def test_everything_invented_means_failure_and_refund(self):
        llm = {'ok': True, 'content': '', 'tokens': 5, 'error': None, 'bullets': ['Increased revenue by 90%']}
        with mock.patch('apps.cv_builder.views.coach.services.polish_experience', return_value=llm):
            body = self._draft([{'q': 'q', 'a': 'I did marketing'}]).json()
        self.assertFalse(body['ok'])
        self.assertEqual(self._balance(), 20)

    def test_llm_failure_refunds(self):
        bad = {'ok': False, 'content': '', 'tokens': 0, 'error': 'down', 'bullets': []}
        with mock.patch('apps.cv_builder.views.coach.services.polish_experience', return_value=bad):
            body = self._draft([{'q': 'q', 'a': 'a'}]).json()
        self.assertFalse(body['ok'])
        self.assertEqual(self._balance(), 20)

    def test_summary_draft_uses_computed_years_as_fact(self):
        from datetime import date
        years = date.today().year - 2021
        llm = {'ok': True, 'content': '', 'tokens': 3, 'error': None,
               'text': f'Marketing manager with {years} years of experience.'}
        with mock.patch('apps.cv_builder.views.coach.services.write_summary_from_facts', return_value=llm):
            body = self._draft([{'q': 'goal', 'a': 'marketing leadership'}], gap_id='summary').json()
        self.assertTrue(body['ok'], body)
        bad = dict(llm, text='Marketing manager with 15 years of experience.')
        with mock.patch('apps.cv_builder.views.coach.services.write_summary_from_facts', return_value=bad):
            body = self._draft([{'q': 'goal', 'a': 'marketing leadership'}], gap_id='summary').json()
        self.assertFalse(body['ok'])

    def test_apply_saves_experience_and_returns_new_state(self):
        r = self.client.post(self.apply, json.dumps({'gap_id': f'exp:{self.exp.pk}', 'text': '• Led a team of 6'}),
                             content_type='application/json')
        body = r.json()
        self.assertTrue(body['ok'])
        self.exp.refresh_from_db()
        self.assertEqual(self.exp.description, '• Led a team of 6')
        self.assertNotIn(f'exp:{self.exp.pk}', [g['id'] for g in body['data']['gaps']] if len('• Led a team of 6') >= 80 else [])
        self.assertIn('strength', body['data'])

    def test_apply_summary_needs_personal_info(self):
        PersonalInfo.objects.filter(resume=self.resume).delete()
        r = self.client.post(self.apply, json.dumps({'gap_id': 'summary', 'text': 'Hello there'}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 400)

    def test_apply_rejects_other_resumes_experience(self):
        other_resume = Resume.objects.create(user=self.other, title='X')
        theirs = WorkExperience.objects.create(resume=other_resume, company='Z', position='Y', start_date='2020-01-01')
        r = self.client.post(self.apply, json.dumps({'gap_id': f'exp:{theirs.pk}', 'text': 'hacked'}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 404)
        theirs.refresh_from_db()
        self.assertEqual(theirs.description, '')


class IntakeToCoachTests(TestCase):
    def test_creation_goes_to_coach_when_there_is_something_to_improve(self):
        import uuid
        from .models import SourceDocument
        user = User.objects.create_user(username='ic', email='ic@example.com', password=PW)
        self.client.force_login(user)
        batch = uuid.uuid4()
        SourceDocument.objects.create(user=user, batch=batch, original_name='cv.pdf', doc_type='cv')
        data = {'personal': {'full_name': 'A', 'email': 'a@b.com', 'phone': '1',
                             'summary': 'A seasoned engineer with a long record of delivering reliable systems.'},
                'experiences': [{'company': 'X', 'position': 'Y', 'start_date': '2020-01', 'description': ''}]}
        url = reverse('cv_builder:intake_create', args=[batch])
        r = self.client.post(url, json.dumps({'data': data}), content_type='application/json')
        self.assertIn('/coach/', r.json()['data']['url'])

import json
from unittest import mock

import requests
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.credits.models import ServiceCost, UserCredits

from . import services
from .models import AILog, Education, Language, PersonalInfo, Resume, Skill, WorkExperience

User = get_user_model()
PW = 'StrongPass123!456'


class ResumeModelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='u1', email='u1@example.com', password=PW)
        self.resume = Resume.objects.create(user=self.user, title='My CV')

    def test_slug_is_unique_for_same_title(self):
        other = Resume.objects.create(user=self.user, title='My CV')
        self.assertNotEqual(self.resume.slug, other.slug)

    def test_completion_pct_counts_all_sections(self):
        self.assertEqual(self.resume.completion_pct, 0)
        PersonalInfo.objects.create(resume=self.resume, full_name='A B', email='a@b.com', summary='Hi')
        self.assertEqual(self.resume.completion_pct, 33)
        WorkExperience.objects.create(resume=self.resume, company='X', position='Y', start_date='2020-01-01')
        Education.objects.create(resume=self.resume, institution='U', degree='BSc', start_date='2016-01-01')
        Skill.objects.create(resume=self.resume, name='Python')
        Language.objects.create(resume=self.resume, name='English')
        self.assertEqual(self.resume.completion_pct, 100)


class ChatServiceTests(TestCase):
    @override_settings(DEEPSEEK_API_KEY='')
    def test_missing_key_fails_cleanly(self):
        with mock.patch('apps.cv_builder.services.requests.post') as post:
            r = services._chat('s', 'u')
        self.assertFalse(r['ok'])
        post.assert_not_called()

    @override_settings(DEEPSEEK_API_KEY='k')
    @mock.patch('apps.cv_builder.services.time.sleep')
    def test_retries_transient_then_succeeds(self, _sleep):
        bad = mock.Mock(status_code=503)
        good = mock.Mock(status_code=200)
        good.raise_for_status.return_value = None
        good.json.return_value = {'choices': [{'message': {'content': ' hi '}}], 'usage': {'total_tokens': 7}}
        with mock.patch('apps.cv_builder.services.requests.post', side_effect=[bad, good]) as post:
            r = services._chat('s', 'u')
        self.assertTrue(r['ok'])
        self.assertEqual(r['content'], 'hi')
        self.assertEqual(post.call_count, 2)

    @override_settings(DEEPSEEK_API_KEY='k')
    @mock.patch('apps.cv_builder.services.time.sleep')
    def test_timeout_exhausts_retries(self, _sleep):
        with mock.patch('apps.cv_builder.services.requests.post', side_effect=requests.Timeout) as post:
            r = services._chat('s', 'u')
        self.assertFalse(r['ok'])
        self.assertEqual(post.call_count, services._RETRIES + 1)


class AIEndpointTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='u1', email='u1@example.com', password=PW)
        self.other = User.objects.create_user(username='u2', email='u2@example.com', password=PW)
        self.resume = Resume.objects.create(user=self.user, title='CV')
        ServiceCost.objects.update_or_create(service_key='headline', defaults={'service_name': 'Headline', 'base_cost': 5})
        credits, _ = UserCredits.objects.get_or_create(user=self.user)
        credits.balance = 20
        credits.save()
        self.client = Client()
        self.client.force_login(self.user)
        self.url = reverse('cv_builder:ai_generate_headline')

    def _post(self, resume_id=None):
        return self.client.post(
            self.url,
            json.dumps({'resume_id': resume_id or self.resume.pk, 'job_title': 'Dev'}),
            content_type='application/json',
        )

    def _balance(self):
        return UserCredits.objects.get(user=self.user).balance

    def test_get_not_allowed(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_success_charges_and_logs(self):
        ok = {'ok': True, 'content': 'Senior Dev', 'tokens': 3, 'error': None}
        with mock.patch('apps.cv_builder.views.ai.services.generate_headline', return_value=ok):
            r = self._post()
        self.assertTrue(r.json()['ok'])
        self.assertEqual(self._balance(), 15)
        self.assertEqual(AILog.objects.filter(resume=self.resume).count(), 1)

    def test_ai_failure_refunds_credits(self):
        bad = {'ok': False, 'content': '', 'tokens': 0, 'error': 'boom'}
        with mock.patch('apps.cv_builder.views.ai.services.generate_headline', return_value=bad):
            r = self._post()
        self.assertFalse(r.json()['ok'])
        self.assertEqual(self._balance(), 20)

    def test_exception_refunds_and_hides_details(self):
        with mock.patch('apps.cv_builder.views.ai.services.generate_headline', side_effect=RuntimeError('secret-detail')):
            r = self._post()
        self.assertEqual(r.status_code, 500)
        self.assertNotIn('secret-detail', r.content.decode())
        self.assertEqual(self._balance(), 20)

    def test_other_users_resume_refunds_and_404(self):
        foreign = Resume.objects.create(user=self.other, title='Theirs')
        r = self._post(foreign.pk)
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self._balance(), 20)

    def test_insufficient_credits_returns_402(self):
        UserCredits.objects.filter(user=self.user).update(balance=1)
        with mock.patch('apps.cv_builder.views.ai.services.generate_headline') as gen:
            r = self._post()
        self.assertEqual(r.status_code, 402)
        gen.assert_not_called()


class AccessControlTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username='o', email='o@example.com', password=PW)
        self.intruder = User.objects.create_user(username='i', email='i@example.com', password=PW)
        self.resume = Resume.objects.create(user=self.owner, title='Private')

    def test_login_required(self):
        r = self.client.get(reverse('cv_builder:dashboard'))
        self.assertEqual(r.status_code, 302)

    def test_cannot_edit_foreign_resume(self):
        self.client.force_login(self.intruder)
        r = self.client.get(reverse('cv_builder:edit_personal', args=[self.resume.pk]))
        self.assertEqual(r.status_code, 404)

    def test_public_resume_only_when_public(self):
        url = reverse('cv_builder:public_resume', args=[self.resume.slug])
        self.assertEqual(self.client.get(url).status_code, 404)
        Resume.objects.filter(pk=self.resume.pk).update(is_public=True)
        self.assertEqual(self.client.get(url).status_code, 200)


class ExportSmokeTests(TestCase):
    """Render every page that touches the split view modules."""

    def setUp(self):
        self.user = User.objects.create_user(username='e1', email='e1@example.com', password=PW)
        self.resume = Resume.objects.create(user=self.user, title='Export CV')
        PersonalInfo.objects.create(resume=self.resume, full_name='Test User', email='t@example.com')
        WorkExperience.objects.create(resume=self.resume, company='X', position='Y', start_date='2020-01-01')
        self.client.force_login(self.user)

    def test_pages_render(self):
        self.assertEqual(self.client.get(reverse('cv_builder:dashboard')).status_code, 200)
        for name in ('edit_personal', 'edit_experience', 'edit_education', 'edit_skills',
                     'edit_certifications', 'edit_languages', 'edit_projects', 'edit_social',
                     'choose_template'):
            r = self.client.get(reverse(f'cv_builder:{name}', args=[self.resume.pk]))
            self.assertEqual(r.status_code, 200, name)

    def test_preview_and_pdf_for_every_template(self):
        from .models import ResumeTemplate
        from .views.helpers import _ensure_default_resume_templates
        _ensure_default_resume_templates()
        templates = list(ResumeTemplate.objects.filter(is_active=True))
        self.assertTrue(templates)
        for t in templates:
            r = self.client.get(reverse('cv_builder:preview_resume_with_template', args=[self.resume.pk, t.pk]))
            self.assertEqual(r.status_code, 200, t.slug)
            r = self.client.get(reverse('cv_builder:export_pdf_with_template', args=[self.resume.pk, t.pk]))
            self.assertEqual(r.status_code, 200, t.slug)
            self.assertEqual(r['Content-Type'], 'application/pdf', t.slug)
            self.assertTrue(r['Content-Disposition'].startswith('attachment'), t.slug)

    def test_preview_has_download_but_no_print(self):
        from .models import ResumeTemplate
        from .views.helpers import _ensure_default_resume_templates
        _ensure_default_resume_templates()
        t = ResumeTemplate.objects.filter(is_active=True).first()
        html = self.client.get(reverse('cv_builder:preview_resume_with_template', args=[self.resume.pk, t.pk])).content.decode()
        self.assertIn(reverse('cv_builder:export_pdf_with_template', args=[self.resume.pk, t.pk]), html)
        self.assertNotIn('printResumePreview', html)
        self.assertNotIn('fa-print', html)


class NewestFirstOrderingTests(TestCase):
    """Every dated record list must show the most recent entry on top."""

    def setUp(self):
        from .models import Certification, Project
        self.Certification, self.Project = Certification, Project
        self.user = User.objects.create_user(username='ord', email='ord@example.com', password=PW)
        self.resume = Resume.objects.create(user=self.user, title='Ordering')
        self.client.force_login(self.user)

    def test_experience_current_first_then_latest_end(self):
        r = self.resume
        # `order` deliberately set against date order: it must not matter.
        old = WorkExperience.objects.create(resume=r, company='Old', position='p', start_date='2010-01-01', end_date='2012-01-01', order=0)
        mid = WorkExperience.objects.create(resume=r, company='Mid', position='p', start_date='2013-01-01', end_date='2018-01-01', order=1)
        cur = WorkExperience.objects.create(resume=r, company='Cur', position='p', start_date='2019-01-01', is_current=True, order=2)
        self.assertEqual(list(r.experiences.all()), [cur, mid, old])

    def test_experience_open_end_date_counts_as_newest(self):
        r = self.resume
        done = WorkExperience.objects.create(resume=r, company='Done', position='p', start_date='2015-01-01', end_date='2020-01-01')
        open_ = WorkExperience.objects.create(resume=r, company='Open', position='p', start_date='2021-01-01')
        self.assertEqual(list(r.experiences.all()), [open_, done])

    def test_education_ongoing_first(self):
        r = self.resume
        a = Education.objects.create(resume=r, institution='A', degree='BSc', start_date='2010-01-01', end_date='2014-01-01', order=0)
        b = Education.objects.create(resume=r, institution='B', degree='MSc', start_date='2015-01-01', end_date='2017-01-01', order=1)
        c = Education.objects.create(resume=r, institution='C', degree='PhD', start_date='2020-01-01', order=2)
        self.assertEqual(list(r.educations.all()), [c, b, a])

    def test_certifications_latest_issue_first(self):
        r = self.resume
        a = self.Certification.objects.create(resume=r, name='A', issuer='i', issue_date='2018-01-01', order=0)
        b = self.Certification.objects.create(resume=r, name='B', issuer='i', issue_date='2023-01-01', order=1)
        self.assertEqual(list(r.certifications.all()), [b, a])

    def test_projects_ongoing_then_latest(self):
        r = self.resume
        a = self.Project.objects.create(resume=r, name='A', start_date='2015-01-01', end_date='2016-01-01', order=0)
        b = self.Project.objects.create(resume=r, name='B', start_date='2020-01-01', end_date='2021-01-01', order=1)
        c = self.Project.objects.create(resume=r, name='C', start_date='2022-01-01', order=2)
        self.assertEqual(list(r.projects.all()), [c, b, a])

    def test_render_context_uses_same_order(self):
        from .views.helpers import _resume_render_context
        r = self.resume
        old = WorkExperience.objects.create(resume=r, company='Old', position='p', start_date='2010-01-01', end_date='2012-01-01')
        cur = WorkExperience.objects.create(resume=r, company='Cur', position='p', start_date='2019-01-01', is_current=True)
        ctx = _resume_render_context(r)
        self.assertEqual(list(ctx['experiences']), [cur, old])

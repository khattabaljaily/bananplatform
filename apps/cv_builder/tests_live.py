from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from .models import Education, PersonalInfo, Resume, ResumeTemplate, WorkExperience
from .views.helpers import _ensure_default_resume_templates

User = get_user_model()
PW = 'StrongPass123!456'


class LivePreviewTests(TestCase):
    def setUp(self):
        _ensure_default_resume_templates()
        self.user = User.objects.create_user(username='lp', email='lp@example.com', password=PW)
        self.other = User.objects.create_user(username='lp2', email='lp2@example.com', password=PW)
        self.resume = Resume.objects.create(user=self.user, title='CV')
        PersonalInfo.objects.create(resume=self.resume, full_name='Saved Name', email='a@b.com')
        self.old = WorkExperience.objects.create(resume=self.resume, company='OldCo', position='Dev',
                                                 start_date='2015-01-01', end_date='2017-01-01')
        self.client.force_login(self.user)
        self.url = reverse('cv_builder:preview_live', args=[self.resume.pk])

    def _post(self, data, **kw):
        return self.client.post(self.url, data, **kw)

    def _exp(self, **over):
        d = {'section': 'experience', 'company': 'NewCo', 'position': 'Lead', 'location': '',
             'start_date': '2022-01-01', 'end_date': '', 'is_current': 'on', 'description': 'Led things'}
        d.update(over)
        return d

    def test_new_unsaved_item_shows_on_top_and_is_not_saved(self):
        r = self._post(self._exp())
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('NewCo', html)
        self.assertLess(html.index('NewCo'), html.index('OldCo'))     # current job first, like the real render
        self.assertEqual(WorkExperience.objects.filter(resume=self.resume).count(), 1)
        self.assertFalse(WorkExperience.objects.filter(company='NewCo').exists())

    def test_editing_existing_item_does_not_change_it(self):
        r = self._post(self._exp(item_id=self.old.pk, company='Renamed', is_current='', end_date='2017-01-01',
                                 start_date='2015-01-01'))
        self.assertIn('Renamed', r.content.decode())
        self.old.refresh_from_db()
        self.assertEqual(self.old.company, 'OldCo')

    def test_personal_name_preview_not_persisted(self):
        r = self._post({'section': 'personal', 'full_name': 'Typing In Progress', 'email': 'a@b.com'})
        self.assertIn('Typing In Progress', r.content.decode())
        self.assertEqual(PersonalInfo.objects.get(resume=self.resume).full_name, 'Saved Name')

    def test_uploaded_files_are_ignored(self):
        photo = SimpleUploadedFile('p.png', b'\x89PNG\r\n\x1a\n' + b'0' * 50, content_type='image/png')
        r = self._post({'section': 'personal', 'full_name': 'X', 'photo': photo})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(PersonalInfo.objects.get(resume=self.resume).photo)

    def test_invalid_form_returns_422_and_changes_nothing(self):
        r = self._post(self._exp(company='', position=''))
        self.assertEqual(r.status_code, 422)
        self.assertEqual(WorkExperience.objects.count(), 1)

    def test_education_section_works_too(self):
        r = self._post({'section': 'education', 'institution': 'Typed Uni', 'degree': 'MSc', 'field': 'CS',
                        'start_date': '2019-09-01', 'end_date': '', 'grade': '', 'description': ''})
        self.assertIn('Typed Uni', r.content.decode())
        self.assertEqual(Education.objects.count(), 0)

    def test_bad_section_and_method(self):
        self.assertEqual(self._post({'section': 'nope'}).status_code, 400)
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_other_users_resume_is_404(self):
        self.client.force_login(self.other)
        self.assertEqual(self._post(self._exp()).status_code, 404)

    def test_uses_chosen_template(self):
        t = ResumeTemplate.objects.filter(slug='classic').first() or ResumeTemplate.objects.last()
        Resume.objects.filter(pk=self.resume.pk).update(template=t)
        self.assertEqual(self._post(self._exp()).status_code, 200)

    def test_editor_pages_contain_the_pane(self):
        for name in ('edit_personal', 'edit_experience', 'edit_education', 'edit_skills', 'edit_certifications',
                     'edit_languages', 'edit_projects', 'edit_social'):
            html = self.client.get(reverse(f'cv_builder:{name}', args=[self.resume.pk])).content.decode()
            self.assertIn('id="live-pane"', html, name)
            self.assertIn(self.url, html, name)

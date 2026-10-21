import json
import uuid
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from apps.credits.models import AIUsage, ServiceCost, UserCredits

from .intake import apply as intake_apply
from .intake.merge import merge_documents, norm_date
from .intake.passport import looks_like_passport, parse_mrz
from .models import Resume, SourceDocument

User = get_user_model()
PW = 'StrongPass123!456'

ICAO_MRZ = (
    "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<\n"
    "L898902C36UTO7408122F1204159ZE184226B<<<<<10"
)

CV_DATA = {
    'title': 'Dev CV', 'target_job_title': 'Backend Developer',
    'personal': {'full_name': 'Anna Maria Eriksson', 'email': 'anna@example.com', 'summary': 'Backend dev'},
    'experiences': [{'company': 'Acme', 'position': 'Developer', 'start_date': '2020-03', 'end_date': '2023-01',
                     'description': 'Built APIs'}],
    'educations': [{'institution': 'Uni A', 'degree': 'BSc', 'start_date': '2010', 'end_date': '2014'}],
    'skills': [{'name': 'Python', 'category': 'technical', 'level': 4}],
    'languages': [{'name': 'English', 'level': 'native'}],
}
CERT_DATA = {
    'educations': [{'institution': 'Uni A', 'degree': 'BSc', 'start_date': '2011-09', 'end_date': '2014-06', 'grade': 'A'}],
    'certifications': [{'name': 'AWS Practitioner', 'issuer': 'Amazon', 'issue_date': '2022-05'}],
}


class PassportTests(TestCase):
    def test_parses_icao_specimen_locally(self):
        mrz = parse_mrz("PASSPORT\n" + ICAO_MRZ)
        self.assertEqual(mrz['full_name'], 'Anna Maria Eriksson')
        self.assertEqual(mrz['birth_date'], '1974-08-12')
        self.assertTrue(mrz['checks_ok'])
        self.assertNotIn('passport_number', mrz)
        self.assertNotIn('L898902C3', json.dumps(mrz))

    def test_detection(self):
        self.assertTrue(looks_like_passport(ICAO_MRZ))
        self.assertTrue(looks_like_passport('REPUBLIC PASSPORT SURNAME GIVEN NAMES', from_image=True))
        self.assertFalse(looks_like_passport('REPUBLIC PASSPORT SURNAME GIVEN NAMES'))        # a text file is not a passport photo
        long_cv = 'Senior engineer with 10 years of experience. ' * 60 + 'Passport no. 12345'
        self.assertFalse(looks_like_passport(long_cv))
        self.assertFalse(looks_like_passport(long_cv, from_image=True))


class MergeTests(TestCase):
    def test_norm_date(self):
        self.assertEqual(norm_date('2020-03-15'), ('2020-03', False))
        self.assertEqual(norm_date('2020'), ('2020-01', True))
        self.assertEqual(norm_date(None), (None, False))
        self.assertEqual(norm_date('present'), (None, False))
        self.assertEqual(norm_date('garbage'), (None, False))

    def test_duplicates_merge_and_conflicts_reported(self):
        merged = merge_documents([
            {'id': 2, 'doc_type': 'academic', 'data': CERT_DATA},
            {'id': 1, 'doc_type': 'cv', 'data': CV_DATA},
        ])
        self.assertEqual(len(merged['educations']), 1)
        edu = merged['educations'][0]
        self.assertEqual(edu['_sources'], [1, 2])          # CV has priority, both recorded
        self.assertEqual(edu['grade'], 'A')                # filled from the certificate
        self.assertEqual(edu['start_date'], '2010-01')     # CV value wins ...
        self.assertEqual(edu['end_date'], '2014-06')       # precise date beats the CV's year-only 2014
        fields = {(c['section'], c['field']) for c in merged['conflicts']}
        self.assertIn(('educations', 'start_date'), fields)  # ... and the clash is reported
        self.assertEqual(len(merged['certifications']), 1)

    def test_missing_dates_are_flagged_not_invented(self):
        merged = merge_documents([{'id': 1, 'doc_type': 'cv', 'data': {
            'personal': {'full_name': 'X'},
            'experiences': [{'company': 'A', 'position': 'B'}],
        }}])
        exp = merged['experiences'][0]
        self.assertIsNone(exp.get('start_date'))
        self.assertIn('missing_start_date', exp['_flags'])

    def test_year_only_is_flagged_approximate(self):
        merged = merge_documents([{'id': 1, 'doc_type': 'cv', 'data': CV_DATA}])
        self.assertIn('approx_start_date', merged['educations'][0]['_flags'])

    def test_passport_name_conflict_and_fill(self):
        ident = {'identity': {'full_name': 'Ana Maria Erikson', 'nationality': 'Swedish'}}
        merged = merge_documents([
            {'id': 1, 'doc_type': 'cv', 'data': CV_DATA},
            {'id': 9, 'doc_type': 'passport', 'data': ident},
        ])
        names = [c for c in merged['conflicts'] if c['field'] == 'full_name']
        self.assertEqual(len(names), 1)
        self.assertEqual(names[0]['options'][1].get('note'), 'passport')
        only = merge_documents([{'id': 9, 'doc_type': 'passport', 'data': ident}])
        self.assertEqual(only['personal']['full_name'], 'Ana Maria Erikson')


class DedupeTests(TestCase):
    def test_degree_levels(self):
        from .intake.merge import degree_level
        self.assertEqual(degree_level('BA'), 'bachelor')
        self.assertEqual(degree_level('Bachelor of Business Administration'), 'bachelor')
        self.assertEqual(degree_level('بكالوريوس علوم الحاسوب'), 'bachelor')
        self.assertEqual(degree_level('MSc Computer Science'), 'master')
        self.assertEqual(degree_level('Master of Arts'), 'master')
        self.assertEqual(degree_level('Higher Diploma'), 'diploma')
        self.assertEqual(degree_level('Something else'), '')

    def test_same_degree_worded_differently_is_one_item_with_best_data(self):
        cv = {'educations': [{'institution': 'University of Khartoum', 'degree': 'BA',
                              'field': 'Business Administration', 'start_date': '2014', 'end_date': '2018'}]}
        cert = {'educations': [{'institution': 'University of Khartoum',
                                'degree': 'Bachelor of Business Administration',
                                'end_date': '2018-07', 'grade': 'Second Class Honours'}]}
        merged = merge_documents([
            {'id': 1, 'doc_type': 'cv', 'data': cv}, {'id': 2, 'doc_type': 'academic', 'data': cert},
        ])
        self.assertEqual(len(merged['educations']), 1)
        edu = merged['educations'][0]
        self.assertEqual(edu['end_date'], '2018-07')            # precise beats year-only
        self.assertNotIn('approx_end_date', edu['_flags'])
        self.assertEqual(edu['start_date'], '2014-01')           # still only a year -> still flagged
        self.assertIn('approx_start_date', edu['_flags'])
        self.assertEqual(edu['grade'], 'Second Class Honours')
        self.assertEqual(edu['degree'], 'Bachelor of Business Administration')
        self.assertEqual(edu['_sources'], [1, 2])
        self.assertEqual(edu['field'], '')                       # already part of the degree name
        self.assertFalse([c for c in merged['conflicts'] if c['section'] == 'educations'])

    def test_missing_date_flag_cleared_when_other_document_supplies_it(self):
        a = {'experiences': [{'company': 'A', 'position': 'B'}]}
        b = {'experiences': [{'company': 'A', 'position': 'B', 'start_date': '2019-05'}]}
        merged = merge_documents([{'id': 1, 'doc_type': 'cv', 'data': a}, {'id': 2, 'doc_type': 'linkedin', 'data': b}])
        exp = merged['experiences'][0]
        self.assertEqual(exp['start_date'], '2019-05')
        self.assertNotIn('missing_start_date', exp['_flags'])

    def test_genuine_date_conflict_still_reported(self):
        a = {'experiences': [{'company': 'A', 'position': 'B', 'start_date': '2019-05'}]}
        b = {'experiences': [{'company': 'A', 'position': 'B', 'start_date': '2020-02'}]}
        merged = merge_documents([{'id': 1, 'doc_type': 'cv', 'data': a}, {'id': 2, 'doc_type': 'linkedin', 'data': b}])
        self.assertEqual([c['field'] for c in merged['conflicts']], ['start_date'])


class TitleTests(TestCase):
    def test_title_comes_only_from_cv_or_linkedin(self):
        merged = merge_documents([
            {'id': 1, 'doc_type': 'course', 'data': {'title': 'Certificate of Completion'}},
            {'id': 2, 'doc_type': 'cv', 'data': {'title': 'Marketing CV', 'target_job_title': 'Marketing Manager'}},
        ])
        self.assertEqual((merged['title'], merged['target_job_title']), ('Marketing CV', 'Marketing Manager'))
        only_cert = merge_documents([{'id': 1, 'doc_type': 'course', 'data': {'title': 'Certificate of Completion'}}])
        self.assertEqual(only_cert['title'], '')


class ApplyTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='ap', email='ap@example.com', password=PW)
        self.doc = SourceDocument.objects.create(user=self.user, original_name='cv.pdf', doc_type='cv')

    def _data(self):
        d = merge_documents([{'id': self.doc.pk, 'doc_type': 'cv', 'data': CV_DATA}])
        d.pop('conflicts'); d.pop('identity')
        return d

    def test_valid_data_builds_resume_with_provenance(self):
        data = self._data()
        self.assertEqual(intake_apply.validate(data), {})
        resume = intake_apply.build_resume(self.user, data, 'en')
        exp = resume.experiences.get()
        self.assertEqual((exp.origin, exp.source_id), ('document', self.doc.pk))
        self.assertEqual(str(exp.start_date), '2020-03-01')
        self.assertEqual(resume.personal_info.full_name, 'Anna Maria Eriksson')
        self.doc.refresh_from_db()
        self.assertEqual((self.doc.resume_id, self.doc.status), (resume.pk, 'applied'))

    def test_missing_required_dates_block_creation(self):
        data = self._data()
        data['experiences'][0]['start_date'] = ''
        errors = intake_apply.validate(data)
        self.assertIn('experiences.0.start_date', errors)

    def test_end_before_start_rejected(self):
        data = self._data()
        data['experiences'][0]['end_date'] = '2019-01'
        self.assertIn('experiences.0.end_date', intake_apply.validate(data))

    def test_excluded_items_are_skipped_and_not_validated(self):
        data = self._data()
        data['experiences'][0]['start_date'] = ''
        data['experiences'][0]['_excluded'] = True
        self.assertEqual(intake_apply.validate(data), {})
        resume = intake_apply.build_resume(self.user, data, 'ar')
        self.assertEqual(resume.experiences.count(), 0)
        self.assertEqual(resume.language, 'ar')

    def test_foreign_source_ids_are_ignored(self):
        other = User.objects.create_user(username='ot', email='ot@example.com', password=PW)
        foreign = SourceDocument.objects.create(user=other, original_name='x.pdf')
        data = self._data()
        data['experiences'][0]['_sources'] = [foreign.pk]
        resume = intake_apply.build_resume(self.user, data, 'en')
        exp = resume.experiences.get()
        self.assertEqual((exp.origin, exp.source_id), ('manual', None))
        foreign.refresh_from_db()
        self.assertIsNone(foreign.resume_id)


def _jpeg():
    import io
    from PIL import Image
    buf = io.BytesIO(); Image.new('RGB', (400, 300), (230, 230, 230)).save(buf, 'JPEG'); return buf.getvalue()


class IntakeViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='iv', email='iv@example.com', password=PW)
        ServiceCost.objects.update_or_create(service_key='intake_doc', defaults={'service_name': 'Doc', 'base_cost': 10})
        credits, _ = UserCredits.objects.get_or_create(user=self.user)
        credits.balance = 50
        credits.save()
        self.client.force_login(self.user)
        self.batch = uuid.uuid4()
        self.url = reverse('cv_builder:intake_upload')

    def _balance(self):
        return UserCredits.objects.get(user=self.user).balance

    def _post(self, **extra):
        data = {'batch': str(self.batch), 'consent': '1', **extra}
        return self.client.post(self.url, data)

    def _file(self, name='cv.pdf', content=b'%PDF-1.4 fake'):
        return SimpleUploadedFile(name, content, content_type='application/pdf')

    def test_pages_render(self):
        self.assertEqual(self.client.get(reverse('cv_builder:start')).status_code, 200)
        self.assertEqual(self.client.get(reverse('cv_builder:dashboard')).status_code, 200)

    def test_requires_consent(self):
        r = self.client.post(self.url, {'batch': str(self.batch), 'text': 'hello'})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self._balance(), 50)

    def test_rejects_bad_file_type_without_charge(self):
        r = self._post(file=self._file('virus.exe'))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self._balance(), 50)

    def test_upload_pasted_text_extracts_and_charges(self):
        ok = {'ok': True, 'doc_type': 'cv', 'data': CV_DATA, 'content': '', 'tokens': 10, 'error': None}
        with mock.patch('apps.cv_builder.views.intake.services.extract_document', return_value=ok):
            r = self._post(text='Anna Maria Eriksson, backend developer ...')
        body = r.json()
        self.assertTrue(body['ok'])
        self.assertEqual(body['doc']['type'], 'cv')
        self.assertEqual(body['doc']['counts']['experiences'], 1)
        doc = SourceDocument.objects.get()
        self.assertEqual((doc.user, doc.batch, doc.doc_type), (self.user, self.batch, 'cv'))
        self.assertEqual(self._balance(), 38)                # intake_doc floor is 12 points

    def test_file_upload_stores_original_for_retention(self):
        import fitz
        pdf = fitz.open(); pdf.new_page().insert_text((72, 72), 'Bachelor of Business Administration ' * 12); data = pdf.tobytes()
        ok = {'ok': True, 'doc_type': 'academic', 'data': CERT_DATA, 'content': '', 'tokens': 1, 'error': None}
        with mock.patch('apps.cv_builder.views.intake.services.extract_document', return_value=ok):
            body = self._post(file=self._file('diploma.pdf', content=data)).json()
        self.assertTrue(body['ok'], body)
        doc = SourceDocument.objects.get()
        self.assertTrue(doc.file)
        self.assertIn('Bachelor', doc.extracted_text)
        doc.purge_file()

    def test_llm_failure_refunds(self):
        bad = {'ok': False, 'doc_type': 'other', 'data': {}, 'content': '', 'tokens': 0, 'error': 'boom'}
        with mock.patch('apps.cv_builder.views.intake.services.extract_document', return_value=bad):
            body = self._post(text='some text').json()
        self.assertFalse(body['ok'])
        self.assertEqual(self._balance(), 50)
        self.assertEqual(SourceDocument.objects.count(), 0)

    def test_passport_is_local_free_and_never_reaches_llm(self):
        with mock.patch('apps.cv_builder.views.intake.services.extract_document') as llm, \
             mock.patch('apps.credits.llm.requests.post') as http:
            body = self._post(text="PASSPORT\n" + ICAO_MRZ).json()
        llm.assert_not_called()
        http.assert_not_called()
        self.assertTrue(body['ok'])
        self.assertTrue(body['free'])
        self.assertEqual(body['doc']['identity'], 'Anna Maria Eriksson')
        self.assertEqual(self._balance(), 50)
        doc = SourceDocument.objects.get()
        self.assertEqual(doc.doc_type, 'passport')
        self.assertFalse(doc.file)
        self.assertEqual(doc.extracted_text, '')
        self.assertNotIn('L898902C3', json.dumps(doc.extracted_data))
        self.assertEqual(AIUsage.objects.count(), 0)

    def test_unreadable_mrz_falls_back_to_ai_which_keeps_only_general_details(self):
        """A passport whose MRZ cannot be parsed locally is read by the AI; only name/nationality/birth/gender are kept."""
        ai = {'ok': True, 'doc_type': 'passport', 'error': None, 'data': {'identity': {
            'full_name': 'KHATTAB ALJAILY', 'nationality': 'Sudanese', 'birth_date': '1990-05-17', 'gender': 'male',
            'passport_number': 'P1234567', 'expiry_date': '2030-01-01'}}}
        UserCredits.objects.filter(user=self.user).update(balance=5000)
        with mock.patch('apps.cv_builder.views.intake.extract.ocr_quick', return_value='REPUBLIC PASSPORT blurry'), \
             mock.patch('apps.cv_builder.views.intake.vision.is_enabled', return_value=True), \
             mock.patch('apps.cv_builder.views.intake.vision.read_document', return_value=ai):
            body = self._post(file=SimpleUploadedFile('p.jpg', _jpeg(), content_type='image/jpeg')).json()
        self.assertTrue(body['ok'], body)
        self.assertFalse(body['free'])
        doc = SourceDocument.objects.get()
        self.assertEqual(doc.doc_type, 'passport')
        self.assertFalse(doc.file)
        identity = doc.extracted_data['identity']
        self.assertEqual((identity['full_name'], identity['gender'], identity['birth_date']), ('KHATTAB ALJAILY', 'male', '1990-05-17'))
        self.assertIsInstance(identity['age'], int)
        self.assertNotIn('P1234567', json.dumps(doc.extracted_data))
        self.assertNotIn('expiry_date', identity)
        self.assertLess(self._balance(), 5000)                   # an AI read is charged

    def test_sanitize_identity_whitelists_and_normalises(self):
        from apps.cv_builder.services import sanitize_identity
        out = sanitize_identity({'full_name': ' A B ', 'gender': 'F', 'birth_date': '12/05/1990', 'id_number': '1', 'extra': 'x'})
        self.assertEqual(out, {'full_name': 'A B', 'gender': 'female'})
        self.assertEqual(sanitize_identity(None), {})

    def test_batch_limit(self):
        for i in range(8):
            SourceDocument.objects.create(user=self.user, batch=self.batch, original_name=f'{i}.pdf')
        self.assertEqual(self._post(text='more').status_code, 400)

    def test_review_and_create_flow(self):
        doc = SourceDocument.objects.create(
            user=self.user, batch=self.batch, original_name='cv.pdf', doc_type='cv', extracted_data=CV_DATA)
        r = self.client.get(reverse('cv_builder:intake_review', args=[self.batch]))
        self.assertEqual(r.status_code, 200)
        merged = r.context['merged']
        merged = {k: v for k, v in merged.items() if k not in ('conflicts', 'identity')}
        create = reverse('cv_builder:intake_create', args=[self.batch])
        # missing date -> 422 with a field error
        bad = json.loads(json.dumps(merged))
        bad['experiences'][0]['start_date'] = ''
        r = self.client.post(create, json.dumps({'data': bad, 'language': 'en'}), content_type='application/json')
        self.assertEqual(r.status_code, 422)
        self.assertIn('experiences.0.start_date', r.json()['errors'])
        self.assertEqual(Resume.objects.count(), 0)
        # fixed -> created
        r = self.client.post(create, json.dumps({'data': merged, 'language': 'en'}), content_type='application/json')
        self.assertTrue(r.json()['ok'])
        resume = Resume.objects.get()
        self.assertEqual(resume.user, self.user)
        self.assertEqual(resume.experiences.get().source_id, doc.pk)
        self.assertIn(f'/{resume.pk}/coach/', r.json()['data']['url'])  # weak descriptions -> coach first
        self.assertEqual(self._balance(), 50)  # creating is free

    def test_other_users_batch_is_invisible(self):
        other = User.objects.create_user(username='o2', email='o2@example.com', password=PW)
        SourceDocument.objects.create(user=other, batch=self.batch, original_name='x.pdf', extracted_data=CV_DATA)
        r = self.client.get(reverse('cv_builder:intake_review', args=[self.batch]))
        self.assertEqual(r.status_code, 302)
        create = reverse('cv_builder:intake_create', args=[self.batch])
        r = self.client.post(create, json.dumps({'data': {}}), content_type='application/json')
        self.assertEqual(r.status_code, 404)

    def test_remove_document(self):
        doc = SourceDocument.objects.create(user=self.user, batch=self.batch, original_name='a.pdf')
        r = self.client.post(reverse('cv_builder:intake_remove', args=[doc.pk]))
        self.assertTrue(r.json()['ok'])
        self.assertEqual(SourceDocument.objects.count(), 0)
        other = User.objects.create_user(username='o3', email='o3@example.com', password=PW)
        theirs = SourceDocument.objects.create(user=other, original_name='b.pdf')
        self.assertEqual(self.client.post(reverse('cv_builder:intake_remove', args=[theirs.pk])).status_code, 404)

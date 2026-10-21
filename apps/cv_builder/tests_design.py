import itertools
import json
from unittest import mock

from django.contrib.auth import get_user_model
from django.template.loader import render_to_string
from django.test import TestCase
from django.urls import reverse

from apps.credits.models import ServiceCost, UserCredits

from . import design as D
from .models import Education, Language, PersonalInfo, Resume, ResumeTemplate, Skill, WorkExperience
from .views.helpers import _ensure_default_resume_templates, _resume_render_context

User = get_user_model()
PW = 'StrongPass123!456'


class DesignRulesTests(TestCase):
    def test_every_palette_is_readable(self):
        for name, p in D.PALETTES.items():
            self.assertGreaterEqual(D.contrast('#ffffff', p['primary']), 7, f'{name}: white on primary (band/pill)')
            self.assertGreaterEqual(D.contrast(p['tint'], D.TEXT_COLOR), 7, f'{name}: text on tint (sidebar)')
        self.assertGreaterEqual(D.contrast('#ffffff', D.MUTED_COLOR), 4.5)

    def test_category_pools_only_use_valid_options(self):
        for cat, spec in D.CATEGORIES.items():
            for key in ('palette', 'font', 'layout', 'header', 'headings', 'skills'):
                self.assertTrue(set(spec[key]) <= set(D.OPTIONS[key]), f'{cat}.{key}')

    def test_profession_category_english_and_arabic(self):
        cases = {'Senior Software Engineer': 'tech', 'مبرمج ويب': 'tech', 'Graphic Designer': 'creative',
                 'مصمم جرافيك': 'creative', 'محامي': 'professional', 'Nurse': 'health', 'معلمة': 'education',
                 'Sales Manager': 'business', 'مهندس مدني': 'engineering', 'Chef': 'default'}
        for title, expected in cases.items():
            self.assertEqual(D.profession_category(title), expected, title)

    def test_random_design_is_stable_valid_and_in_profession_pool(self):
        for cat in list(D.CATEGORIES) + ['default']:
            for seed in range(25):
                d = D.random_design(seed, cat)
                self.assertEqual(d, D.random_design(seed, cat))
                for k, v in d.items():
                    self.assertIn(v, D.OPTIONS[k])
                if cat != 'default':
                    self.assertIn(d['palette'], D.CATEGORIES[cat]['palette'])
        self.assertNotEqual(D.random_design(1, 'tech'), D.random_design(2, 'tech') | {'x': 1})

    def test_keep_pins_chosen_fields(self):
        d = D.random_design('zz', 'creative', keep={'palette': 'ink', 'bogus': 'x', 'font': 'nonexistent'})
        self.assertEqual(d['palette'], 'ink')
        self.assertIn(d['font'], D.OPTIONS['font'])

    def test_clean_whitelists(self):
        self.assertEqual(D.clean({'palette': 'plum', 'layout': 'weird', 'evil': 'x', 'density': 'tight'}),
                         {'palette': 'plum', 'density': 'tight'})
        self.assertEqual(D.clean('not a dict'), {})

    def test_parse_ai_choice(self):
        raw = 'Sure! {"palette": "Navy", "font": "serif", "layout": "single ", "header": "plain", "bogus": "1"} done'
        self.assertEqual(D.parse_ai_choice(raw), {'palette': 'navy', 'font': 'serif', 'layout': 'single', 'header': 'plain'})
        self.assertEqual(D.parse_ai_choice('no json'), {})


class RenderTests(TestCase):
    def setUp(self):
        _ensure_default_resume_templates()
        self.user = User.objects.create_user(username='r1', email='r1@example.com', password=PW)
        self.smart = ResumeTemplate.objects.get(slug='smart')
        self.resume = Resume.objects.create(user=self.user, title='CV', target_job_title='Marketing Manager')
        PersonalInfo.objects.create(resume=self.resume, full_name='Layla Hassan', headline='Marketing Manager',
                                    email='l@example.com', phone='+974 555', location='Doha', website='https://l.example',
                                    summary='Experienced marketer.')
        WorkExperience.objects.create(resume=self.resume, company='Gulf Retail', position='Manager',
                                      start_date='2021-03-01', is_current=True, description='• Led a team of 6')
        WorkExperience.objects.create(resume=self.resume, company='Sahara', position='Specialist',
                                      start_date='2018-01-01', end_date='2021-01-01')
        Education.objects.create(resume=self.resume, institution='Uni', degree='BA', field='Business',
                                 start_date='2014-09-01', end_date='2018-06-01')
        for n, lvl in (('SEO', 4), ('Ads', 3), ('Leadership', 5)):
            Skill.objects.create(resume=self.resume, name=n, level=lvl)
        Language.objects.create(resume=self.resume, name='Arabic', level='native')

    def _html(self, design, lang='en', for_pdf=False):
        Resume.objects.filter(pk=self.resume.pk).update(design=design, language=lang)
        self.resume.refresh_from_db()
        ctx = _resume_render_context(self.resume, self.smart)
        ctx.update({'for_pdf': for_pdf, 'site_qr': ''})
        return render_to_string('cv_builder/pdf_templates/engine.html', ctx)

    def test_smart_template_is_registered_first(self):
        self.assertEqual(ResumeTemplate.objects.filter(is_active=True).order_by('order', 'pk').first().slug, 'smart')

    def test_all_structure_combinations_render_in_both_languages(self):
        combos = itertools.product(D.OPTIONS['layout'], D.OPTIONS['header'], D.OPTIONS['headings'], D.OPTIONS['skills'])
        for layout, header, headings, skills in combos:
            for lang in ('en', 'ar'):
                html = self._html({'layout': layout, 'header': header, 'headings': headings, 'skills': skills}, lang)
                self.assertIn('Layla Hassan', html)
                self.assertIn(f'dir="{"rtl" if lang == "ar" else "ltr"}"', html)
                self.assertIn(f'l-{layout}', html)

    def test_sample_designs_produce_valid_pdfs_in_both_languages(self):
        from weasyprint import HTML
        from .views.export import _make_url_fetcher
        for i, cat in enumerate(list(D.CATEGORIES) + ['default']):
            for lang in ('en', 'ar'):
                html = self._html(D.random_design(i, cat), lang, for_pdf=True)
                pdf = HTML(string=html, base_url='http://testserver/', url_fetcher=_make_url_fetcher()).write_pdf()
                self.assertTrue(pdf.startswith(b'%PDF'), (cat, lang))

    def test_automatic_design_avoids_level_bars_when_every_skill_has_the_same_level(self):
        Skill.objects.filter(resume=self.resume).update(level=3)
        d = D.resolve(self.resume)                                          # no saved choice: the automatic design is corrected
        self.assertNotIn(d['skills'], ('dots', 'bars'))

    def test_an_explicit_skills_choice_is_respected_even_with_equal_levels(self):
        """Regression: picking Dots/Bars snapped back to Tags whenever all skills shared a level."""
        Skill.objects.filter(resume=self.resume).update(level=3)
        for style, marker in (('bars', 'bar-fill'), ('dots', 'class="dot'), ('outline', 'chip-o'), ('columns', 'sk-cols')):
            self.assertIn(marker, self._html({'skills': style}), style)

    def test_levels_shown_when_user_set_different_levels(self):
        html = self._html({'skills': 'bars'})
        self.assertIn('bar-fill', html)

    def test_arabic_caps_heading_has_no_letter_spacing_rule_for_arabic(self):
        html = self._html({'headings': 'caps'}, 'ar')
        self.assertIn('html[dir="rtl"] .hd-caps .sh { text-transform: none; letter-spacing: 0', html)

    def test_new_fonts_header_and_headings_render(self):
        self.assertIn("'Almarai'", self._html({'font': 'almarai'}).split('body.eng, body.eng *')[1][:80])
        self.assertIn("'IBM Plex Sans Arabic'", self._html({'font': 'plex'}).split('body.eng, body.eng *')[1][:80])
        html = self._html({'header': 'split', 'headings': 'tint', 'photo': 'square'})
        self.assertIn('class="hdr-contact"', html)
        self.assertEqual(html.count('class="contact"'), 0)               # contact lives in the right cell, not under the name

    def test_font_follows_design(self):
        self.assertIn("'Amiri'", self._html({'font': 'serif'}).split('body.eng, body.eng *')[1][:80])
        self.assertIn("'Tajawal'", self._html({'font': 'geo'}).split('body.eng, body.eng *')[1][:80])

    def test_default_design_is_stable_per_resume(self):
        a = self._html({})
        b = self._html({})
        self.assertEqual(a, b)
        other = Resume.objects.create(user=self.user, title='Other', target_job_title='Marketing Manager')
        self.assertNotEqual(D.resolve(other)['palette'] + D.resolve(other)['layout'] + D.resolve(other)['header'],
                            D.resolve(self.resume)['palette'] + D.resolve(self.resume)['layout'] + D.resolve(self.resume)['header'])


class CustomColourTests(TestCase):
    def test_clean_accepts_only_well_formed_hex_colours(self):
        self.assertEqual(D.clean({'custom_primary': '#ABCDEF', 'custom_accent': 'red', 'palette': 'plum'}),
                         {'palette': 'plum', 'custom_primary': '#abcdef'})
        self.assertEqual(D.clean({'custom_primary': 'url(javascript:1)'}), {})

    def test_custom_palette_is_always_readable(self):
        for hexc in ('#ffff00', '#ffffff', '#00ffcc', '#000000', '#ff69b4', '#808080'):
            p = D.custom_palette(hexc, hexc, D.PALETTES['ocean'])
            self.assertGreaterEqual(D.contrast('#ffffff', p['primary']), 7, hexc)
            self.assertGreaterEqual(D.contrast('#ffffff', p['accent']), 3, hexc)
            self.assertGreaterEqual(D.contrast(p['tint'], D.TEXT_COLOR), 7, hexc)


class DesignEndpointTests(TestCase):
    def setUp(self):
        _ensure_default_resume_templates()
        self.user = User.objects.create_user(username='e1', email='e1@example.com', password=PW)
        self.other = User.objects.create_user(username='e2', email='e2@example.com', password=PW)
        self.resume = Resume.objects.create(user=self.user, title='CV', target_job_title='Software Engineer')
        PersonalInfo.objects.create(resume=self.resume, full_name='Dev One', email='d@e.com')
        WorkExperience.objects.create(resume=self.resume, company='X', position='Dev', start_date='2020-01-01', description='Built it')
        ServiceCost.objects.update_or_create(service_key='design_ai', defaults={'service_name': 'AI design', 'base_cost': 3})
        credits, _ = UserCredits.objects.get_or_create(user=self.user)
        credits.balance = 10
        credits.save()
        self.client.force_login(self.user)
        self.url = lambda name: reverse(f'cv_builder:design_{name}', args=[self.resume.pk])

    def _post(self, name, body=None, user=None):
        return self.client.post(self.url(name), json.dumps(body or {}), content_type='application/json')

    def _balance(self):
        return UserCredits.objects.get(user=self.user).balance

    def test_update_applies_whitelisted_changes_and_keeps_the_rest_stable(self):
        before = D.resolve(self.resume)
        r = self._post('update', {'changes': {'palette': 'plum', 'layout': 'weird'}})
        self.assertTrue(r.json()['ok'])
        self.resume.refresh_from_db()
        after = D.resolve(self.resume)
        self.assertEqual(after['palette'], 'plum')
        for k in ('font', 'header', 'headings', 'layout'):
            self.assertEqual(after[k], before[k], k)

    def test_custom_colours_persist_across_other_changes_and_a_swatch_clears_them(self):
        r = self._post('update', {'changes': {'custom_primary': '#ffcc00', 'custom_accent': '#00aa88'}}).json()
        self.assertTrue(r['ok'])
        self.assertEqual((r['design']['custom_primary'], r['design']['custom_accent']), ('#ffcc00', '#00aa88'))
        r = self._post('update', {'changes': {'layout': 'single'}}).json()                 # an unrelated change keeps them
        self.assertEqual(r['design']['custom_primary'], '#ffcc00')
        self.resume.refresh_from_db()
        self.assertGreaterEqual(D.contrast('#ffffff', D.resolve(self.resume)['colors']['primary']), 7)   # darkened to stay readable
        r = self._post('update', {'changes': {'palette': 'plum'}}).json()                  # choosing a swatch drops them
        self.assertNotIn('custom_primary', r['design'])

    def test_skills_style_choice_sticks(self):
        for style in ('dots', 'bars', 'outline', 'columns', 'chips'):
            self.assertEqual(self._post('update', {'changes': {'skills': style}}).json()['design']['skills'], style)

    def test_update_rejects_garbage(self):
        self.assertEqual(self._post('update', {'changes': {'palette': 'neon'}}).status_code, 400)
        self.assertEqual(self.client.post(self.url('update'), 'not json', content_type='application/json').status_code, 400)

    def test_shuffle_changes_the_look_stays_in_profession_and_is_free(self):
        seen = set()
        for _ in range(6):
            body = self._post('shuffle').json()
            self.assertTrue(body['ok'])
            self.assertIn(body['design']['palette'], D.CATEGORIES['tech']['palette'])
            seen.add(json.dumps(body['design'], sort_keys=True))
        self.assertGreater(len(seen), 1)
        self.assertEqual(self._balance(), 10)

    def test_shuffle_can_pin_fields(self):
        self._post('update', {'changes': {'palette': 'ink'}})
        for _ in range(4):
            self.assertEqual(self._post('shuffle', {'keep': ['palette']}).json()['design']['palette'], 'ink')

    def test_ai_pick_charges_applies_and_ignores_invalid_values(self):
        llm = {'ok': True, 'content': '{"palette": "forest", "font": "serif", "layout": "single", "header": "plain", "headings": "bogus"}',
               'tokens': 5, 'error': None}
        with mock.patch('apps.cv_builder.views.design.services.pick_design', return_value=llm):
            body = self._post('ai').json()
        self.assertTrue(body['ok'])
        self.assertEqual((body['design']['palette'], body['design']['font'], body['design']['layout']), ('forest', 'serif', 'single'))
        self.assertEqual(self._balance(), 7)

    def test_ai_pick_failure_or_junk_refunds(self):
        for llm in ({'ok': False, 'content': '', 'tokens': 0, 'error': 'down'},
                    {'ok': True, 'content': 'I like blue', 'tokens': 1, 'error': None}):
            with mock.patch('apps.cv_builder.views.design.services.pick_design', return_value=llm):
                self.assertFalse(self._post('ai').json()['ok'])
        self.assertEqual(self._balance(), 10)

    def test_fit_small_resume_keeps_roomy_spacing(self):
        body = self._post('fit').json()
        self.assertTrue(body['ok'])
        self.assertTrue(body['fits'])
        self.assertEqual(body['density'], 'normal')

    def test_fit_long_resume_reports_it_cannot(self):
        for i in range(30):
            WorkExperience.objects.create(resume=self.resume, company=f'Co{i}', position=f'Role{i}',
                                          start_date='2010-01-01', end_date='2011-01-01',
                                          description='Did many things for the company. ' * 12)
        body = self._post('fit').json()
        self.assertTrue(body['ok'])
        self.assertFalse(body['fits'])
        self.assertGreater(body['pages'], 1)
        self.resume.refresh_from_db()
        self.assertEqual(D.resolve(self.resume)['density'], 'normal')

    def test_fit_picks_tighter_density_when_needed(self):
        for i in range(7):
            WorkExperience.objects.create(resume=self.resume, company=f'Co{i}', position=f'Role{i}',
                                          start_date='2012-01-01', end_date='2013-01-01',
                                          description='• Did a thing\n• Did another thing\n• And one more thing here')
        with mock.patch('apps.cv_builder.views.design.count_pages', side_effect=[2, 1]) as cp:
            body = self._post('fit').json()
        self.assertEqual((body['fits'], body['density']), (True, 'compact'))
        self.assertEqual([c.args[2] for c in cp.call_args_list], ['normal', 'compact'])

    def test_other_users_resume_is_404_everywhere(self):
        UserCredits.objects.filter(user=self.other).update(balance=100)     # reach the ownership check, not the balance check
        self.client.force_login(self.other)
        for name in ('update', 'shuffle', 'ai', 'fit'):
            self.assertEqual(self._post(name, {'changes': {'palette': 'plum'}}).status_code, 404, name)

    def test_preview_defaults_to_smart_design_and_shows_panel(self):
        r = self.client.get(reverse('cv_builder:preview_resume', args=[self.resume.pk]))
        smart = ResumeTemplate.objects.get(slug='smart')
        self.assertRedirects(r, reverse('cv_builder:preview_resume_with_template', args=[self.resume.pk, smart.pk]))
        html = self.client.get(r['Location']).content.decode()
        self.assertIn('id="design-panel"', html)
        self.assertIn(self.url('shuffle'), html)

    def test_export_defaults_to_smart_design(self):
        r = self.client.get(reverse('cv_builder:export_pdf', args=[self.resume.pk]), follow=True)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'application/pdf')

    def test_only_the_smart_design_remains(self):
        from .views.helpers import _active_resume_templates
        ResumeTemplate.objects.create(name='Old', slug='classic', template_file='classic.html')   # a leftover row must not matter
        slugs = [t.slug for t in _active_resume_templates() if t.slug != 'classic']
        self.assertEqual(slugs, ['smart'])
        self.assertFalse(__import__('os').path.exists('apps/cv_builder/templates/cv_builder/pdf_templates/modern.html'))


class StaticResolutionTests(TestCase):
    def test_hashed_static_urls_resolve_from_static_root(self):
        from django.templatetags.static import static
        from .views.export import _local_resource
        url = static('fonts/tajawal/Tajawal-Regular.ttf')          # hashed under the manifest storage
        res = _local_resource('http://example.com' + url)
        self.assertIsNotNone(res, url)
        self.assertEqual(res['mime_type'], 'font/truetype')
        self.assertGreater(len(res['content']), 10000)

    def test_path_traversal_out_of_static_root_is_refused(self):
        from .views.export import _local_resource
        self.assertIsNone(_local_resource('http://example.com/static/../../../etc/passwd'))


class FetcherTests(TestCase):
    def test_fetcher_serves_bundled_fonts_from_disk(self):
        from django.templatetags.static import static
        from .views.export import _make_url_fetcher
        fetcher = _make_url_fetcher()
        url = 'http://localhost' + static('fonts/amiri/Amiri-Regular.ttf')
        if hasattr(fetcher, 'fetch'):                     # WeasyPrint >= 68
            resp = fetcher.fetch(url)
            data = resp.read()
        else:                                             # old function API returns a dict
            data = fetcher(url)['content']
        self.assertGreater(len(data), 100000)

    def test_pdf_actually_embeds_the_chosen_font(self):
        from weasyprint import HTML
        from django.templatetags.static import static
        from .views.export import _make_url_fetcher
        html = ('<style>@font-face{font-family:Probe;src:url("%s")} body{font-family:Probe}</style><p>Hello</p>'
                % static('fonts/tajawal/Tajawal-Bold.ttf'))
        pdf = HTML(string=html, base_url='http://localhost/', url_fetcher=_make_url_fetcher()).write_pdf()
        import io
        from pypdf import PdfReader
        fonts = PdfReader(io.BytesIO(pdf)).pages[0]['/Resources']['/Font']
        names = [str(fonts[k].get_object()['/BaseFont']) for k in fonts]
        self.assertTrue(any('+Probe' in n for n in names), names)   # the bundled font, not a system fallback
        self.assertFalse(any('DejaVu' in n for n in names), names)

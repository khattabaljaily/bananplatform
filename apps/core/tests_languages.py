import re
from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.urls import reverse
from django.utils import translation
from django.utils.text import capfirst
from django.utils.translation import get_language_info


class LanguagesTests(TestCase):
    """The site speaks the same 16 languages as TakeWing: English is the default, every other language is complete and safe."""
    RTL = {'ar', 'fa'}
    PLACEHOLDER = re.compile(r'%\(\w+\)[sd]|%%|%[sd]|\{\w+\}')

    def codes(self):
        return [code for code, _name in settings.LANGUAGES]

    def test_english_is_the_default_and_all_languages_are_listed(self):
        self.assertEqual(settings.LANGUAGE_CODE, 'en')
        self.assertEqual(self.codes(), ['en', 'ar', 'tr', 'de', 'fr', 'es', 'pt', 'it', 'ru', 'zh-hans',
                                        'ja', 'ko', 'hi', 'id', 'fa', 'am'])

    def test_unknown_browser_language_falls_back_to_english(self):
        self.assertContains(self.client.get('/', HTTP_ACCEPT_LANGUAGE='sw'), '<html lang="en" dir="ltr">')

    def test_every_language_renders_with_the_right_direction(self):
        for code in self.codes():
            response = self.client.get('/', HTTP_ACCEPT_LANGUAGE=code)
            self.assertEqual(response.status_code, 200, code)
            direction = 'rtl' if code in self.RTL else 'ltr'
            self.assertContains(response, f'<html lang="{code}" dir="{direction}">', msg_prefix=code)

    def test_the_picker_lists_every_language_by_its_own_name(self):
        for url in ('/', reverse('accounts:login')):
            response = self.client.get(url)
            for code in self.codes():
                self.assertContains(response, f'name="language" value="{code}"', msg_prefix=url)
                self.assertContains(response, capfirst(get_language_info(code)['name_local']), msg_prefix=url)

    def test_choosing_each_language_switches_the_page(self):
        for code in self.codes():
            response = self.client.post(reverse('set_language'), {'language': code, 'next': '/'}, follow=True)
            self.assertContains(response, f'<html lang="{code}"', msg_prefix=code)

    def test_key_texts_are_translated_in_every_language(self):
        for code in self.codes()[1:]:
            with translation.override(code):
                for text in ('Sign In', 'Pricing', 'Language', 'Close', 'CV Builder', 'Contract Generator',
                             'Insufficient credits'):
                    self.assertNotEqual(translation.gettext(text), text, f'{code}: {text}')

    def entries(self, path):
        """(msgid, [msgstr, ...], fuzzy) for every entry of a .po file, without third-party parsers."""
        unquote = lambda lines: ''.join(re.findall(r'"(.*)"', lines)).replace('\\n', '\n').replace('\\"', '"')
        for block in path.read_text(encoding='utf-8').split('\n\n'):
            msgid = re.search(r'^msgid ((?:".*"\n?)+)', block + '\n', re.M)
            if not msgid or not unquote(msgid.group(1)):
                continue
            strs = re.findall(r'^msgstr(?:\[\d+\])? ((?:".*"\n?)+)', block + '\n', re.M)
            yield unquote(msgid.group(1)), [unquote(m) for m in strs], '#, fuzzy' in block or ', fuzzy' in block

    def test_translation_files_are_complete_and_keep_placeholders(self):
        locale_dir = Path(settings.BASE_DIR) / 'locale'
        for code in self.codes()[1:]:
            path = locale_dir / translation.to_locale(code) / 'LC_MESSAGES' / 'django.po'
            self.assertTrue(path.with_suffix('.mo').exists(), f'{code}: compiled file is missing')
            count = 0
            for msgid, msgstrs, fuzzy in self.entries(path):
                count += 1
                self.assertFalse(fuzzy, f'{code}: fuzzy {msgid!r}')
                self.assertTrue(all(msgstrs), f'{code}: untranslated {msgid!r}')
                if len(msgstrs) == 1:
                    self.assertEqual(sorted(self.PLACEHOLDER.findall(msgstrs[0])),
                                     sorted(self.PLACEHOLDER.findall(msgid)), f'{code}: {msgid!r}')
            self.assertGreater(count, 1000, code)

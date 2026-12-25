from xml.etree import ElementTree

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings


class SearchEngineFilesTests(TestCase):
    """robots.txt and sitemap.xml used to redirect to the login page (2026-12-25)."""

    def _pages(self):
        root = ElementTree.fromstring(self.client.get('/sitemap.xml').content)
        return [loc.text for loc in root.iter('{http://www.sitemaps.org/schemas/sitemap/0.9}loc')]

    def test_robots_is_public_text_and_points_to_the_sitemap(self):
        response = self.client.get('/robots.txt')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response['Content-Type'].startswith('text/plain'))
        self.assertContains(response, 'Sitemap: https://testserver/sitemap.xml')
        self.assertContains(response, 'Disallow: /cv/')

    def test_robots_does_not_reveal_the_admin_address(self):
        self.assertNotContains(self.client.get('/robots.txt'), settings.SECRET_URL_PREFIX)

    def test_every_sitemap_page_opens_without_signing_in_and_is_not_disallowed(self):
        pages = self._pages()
        self.assertIn('https://testserver/', pages)
        self.assertEqual(len(pages), 6)
        rules = [line.split(': ', 1)[1] for line in self.client.get('/robots.txt').content.decode().splitlines()
                 if line.startswith('Disallow: ')]
        for page in pages:
            path = page.removeprefix('https://testserver')
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
                self.assertFalse(any(path.startswith(rule) for rule in rules))

    def test_signed_in_superuser_gets_the_files_too(self):
        self.client.force_login(get_user_model().objects.create_superuser(
            username='admin', email='admin@example.com', password='StrongPass123!456'))
        for path in ('/robots.txt', '/sitemap.xml'):
            self.assertEqual(self.client.get(path).status_code, 200)

    @override_settings(ALLOWED_COUNTRIES=['QA'])
    def test_country_limit_does_not_hide_the_files_from_search_engines(self):
        self.assertEqual(self.client.get('/', HTTP_CF_IPCOUNTRY='US').status_code, 403)       # the limit is on
        for path in ('/robots.txt', '/sitemap.xml'):
            self.assertEqual(self.client.get(path, HTTP_CF_IPCOUNTRY='US').status_code, 200)

    def test_private_pages_still_require_signing_in(self):
        self.assertRedirects(self.client.get('/translate/'), '/auth/login/?next=/translate/')

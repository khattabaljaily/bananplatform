from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from apps.accounts.models import AuditLog


User = get_user_model()


class ActivityCenterTests(TestCase):
	def setUp(self):
		self.client = Client()
		self.admin = User.objects.create_superuser(username='admin', email='admin@example.com', password='StrongPass123!456')
		self.user_a = User.objects.create_user(username='alpha', email='alpha@example.com', password='StrongPass123!456')
		self.user_b = User.objects.create_user(username='bravo', email='bravo@example.com', password='StrongPass123!456')
		self.client.force_login(self.admin)

		AuditLog.objects.create(user=self.user_a, action=AuditLog.LOGIN_SUCCESS, details='Alpha login')
		AuditLog.objects.create(user=self.user_a, action=AuditLog.USER_ACTIVITY, path='/translate/', method='GET', details='View: translator:translate')
		AuditLog.objects.create(user=self.user_b, action=AuditLog.USER_ACTIVITY, path='/summarize/', method='POST', details='View: summarizer:summarize')

	def test_activity_center_lists_users(self):
		response = self.client.get('/dashboard/activity/')

		self.assertEqual(response.status_code, 200)
		self.assertGreaterEqual(len(response.context['activity_users']), 2)

	def test_activity_timeline_shows_selected_user_logs(self):
		response = self.client.get(f'/dashboard/activity/{self.user_a.pk}/')

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.context['timeline_user'].pk, self.user_a.pk)
		self.assertEqual(response.context['timeline_user_logs'][0].user_id, self.user_a.pk)

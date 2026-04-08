from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from .models import AuditLog


User = get_user_model()


class AuditLogFilterTests(TestCase):
	def setUp(self):
		self.client = Client()
		self.admin = User.objects.create_user(username='admin01', password='StrongPass123!456', is_staff=True)
		self.user_a = User.objects.create_user(username='alpha01', password='StrongPass123!456')
		self.user_b = User.objects.create_user(username='bravo01', password='StrongPass123!456')
		self.client.force_login(self.admin)

		AuditLog.objects.create(user=self.user_a, action=AuditLog.LOGIN_SUCCESS, details='A1')
		AuditLog.objects.create(user=self.user_b, action=AuditLog.LOGIN_FAILURE, details='B1')
		AuditLog.objects.create(user=None, action=AuditLog.LOGIN_FAILURE, details='Unknown')

	def test_admin_audit_logs_can_filter_by_user(self):
		response = self.client.get(
			f'/{settings.SECRET_URL_PREFIX}/auth/admin/audit-logs/',
			{'user': str(self.user_a.id)},
		)

		self.assertEqual(response.status_code, 200)
		logs = list(response.context['logs'])
		self.assertEqual(len(logs), 1)
		self.assertEqual(logs[0].user_id, self.user_a.id)

	def test_admin_audit_logs_can_filter_unknown_user(self):
		response = self.client.get(
			f'/{settings.SECRET_URL_PREFIX}/auth/admin/audit-logs/',
			{'user': 'unknown'},
		)

		self.assertEqual(response.status_code, 200)
		logs = list(response.context['logs'])
		self.assertEqual(len(logs), 1)
		self.assertIsNone(logs[0].user)

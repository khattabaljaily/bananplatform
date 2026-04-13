from django.conf import settings
from django.contrib.auth import get_user_model
from django.urls import reverse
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
		response = self.client.get(reverse('accounts:admin_audit_logs'), {'user': str(self.user_a.id)})

		self.assertEqual(response.status_code, 200)
		logs = list(response.context['logs'])
		self.assertEqual(len(logs), 1)
		self.assertEqual(logs[0].user_id, self.user_a.id)

	def test_admin_audit_logs_can_filter_unknown_user(self):
		response = self.client.get(reverse('accounts:admin_audit_logs'), {'user': 'unknown'})

		self.assertEqual(response.status_code, 200)
		logs = list(response.context['logs'])
		self.assertEqual(len(logs), 1)
		self.assertIsNone(logs[0].user)

	def test_authenticated_request_creates_user_activity_log(self):
		self.client.force_login(self.user_a)

		response = self.client.get('/')

		self.assertEqual(response.status_code, 200)
		activity_log = AuditLog.objects.filter(user=self.user_a, action=AuditLog.USER_ACTIVITY).first()
		self.assertIsNotNone(activity_log)
		self.assertEqual(activity_log.path, '/')
		self.assertEqual(activity_log.method, 'GET')

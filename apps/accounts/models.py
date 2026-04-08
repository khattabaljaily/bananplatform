from django.conf import settings
from django.db import models


class AuditLog(models.Model):
	LOGIN_SUCCESS   = 'login_success'
	LOGIN_FAILURE   = 'login_failure'
	LOGIN_LOCKED    = 'login_locked'
	LOGOUT          = 'logout'
	REGISTER        = 'register'
	USER_CREATED    = 'user_created'
	USER_UPDATED    = 'user_updated'
	USER_RESET      = 'user_reset'
	USER_DELETED    = 'user_deleted'
	USER_ACTIVATED  = 'user_activated'
	USER_DEACTIVATED = 'user_deactivated'

	ACTION_CHOICES = [
		(LOGIN_SUCCESS,   'Successful Login'),
		(LOGIN_FAILURE,   'Failed Login'),
		(LOGIN_LOCKED,    'Account Locked'),
		(LOGOUT,          'Logout'),
		(REGISTER,        'Registration'),
		(USER_CREATED,    'User Created'),
		(USER_UPDATED,    'User Updated'),
		(USER_RESET,      'Credentials Reset'),
		(USER_DELETED,    'User Deleted'),
		(USER_ACTIVATED,  'User Activated'),
		(USER_DEACTIVATED,'User Deactivated'),
	]

	user       = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
	action     = models.CharField(max_length=20, choices=ACTION_CHOICES)
	ip_address = models.GenericIPAddressField(null=True, blank=True)
	user_agent = models.TextField(blank=True)
	details    = models.TextField(blank=True)
	timestamp  = models.DateTimeField(auto_now_add=True)

	class Meta:
		app_label = 'accounts'
		ordering = ['-timestamp']

	def __str__(self):
		return f"{self.user.username if self.user else 'System'} - {self.action} - {self.timestamp}"

	def reset_failed_attempts(self):
		self.failed_login_attempts = 0
		self.locked_until = None
		self.save(update_fields=['failed_login_attempts', 'locked_until'])

	def increment_failed_attempts(self):
		self.failed_login_attempts += 1
		if self.failed_login_attempts >= 5:
			self.locked_until = timezone.now() + timezone.timedelta(minutes=30)
		self.save(update_fields=['failed_login_attempts', 'locked_until'])

	def mark_successful_login(self):
		self.failed_login_attempts = 0
		self.locked_until = None
		self.save(update_fields=['failed_login_attempts', 'locked_until'])


class AuditLog(models.Model):
	LOGIN_SUCCESS = 'login_success'
	LOGIN_FAILURE = 'login_failure'
	LOGIN_LOCKED = 'login_locked'
	LOGOUT = 'logout'
	USER_CREATED = 'user_created'
	USER_UPDATED = 'user_updated'
	USER_RESET = 'user_reset'
	USER_DELETED = 'user_deleted'
	USER_ACTIVATED = 'user_activated'
	USER_DEACTIVATED = 'user_deactivated'

	ACTION_CHOICES = [
		(LOGIN_SUCCESS, 'Successful Login'),
		(LOGIN_FAILURE, 'Failed Login'),
		(LOGIN_LOCKED, 'Account Locked'),
		(LOGOUT, 'Logout'),
		(USER_CREATED, 'User Created'),
		(USER_UPDATED, 'User Updated'),
		(USER_RESET, 'Credentials Reset'),
		(USER_DELETED, 'User Deleted'),
		(USER_ACTIVATED, 'User Activated'),
		(USER_DEACTIVATED, 'User Deactivated'),
	]

	user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
	action = models.CharField(max_length=20, choices=ACTION_CHOICES)
	ip_address = models.GenericIPAddressField(null=True, blank=True)
	user_agent = models.TextField(blank=True)
	details = models.TextField(blank=True)
	timestamp = models.DateTimeField(auto_now_add=True)

	class Meta:
		app_label = 'accounts'
		ordering = ['-timestamp']

	def __str__(self):
		return f"{self.user.username if self.user else 'System'} - {self.action} - {self.timestamp}"

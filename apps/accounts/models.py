from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


class AuditLog(models.Model):
	LOGIN_SUCCESS = 'login_success'
	LOGIN_FAILURE = 'login_failure'
	LOGIN_LOCKED = 'login_locked'
	LOGOUT = 'logout'
	USER_ACTIVITY = 'user_activity'
	REGISTER = 'register'
	USER_CREATED = 'user_created'
	USER_UPDATED = 'user_updated'
	USER_RESET = 'user_reset'
	USER_DELETED = 'user_deleted'
	USER_ACTIVATED = 'user_activated'
	USER_DEACTIVATED = 'user_deactivated'

	ACTION_CHOICES = [
		(LOGIN_SUCCESS, _('Successful Login')),
		(LOGIN_FAILURE, _('Failed Login')),
		(LOGIN_LOCKED, _('Account Locked')),
		(LOGOUT, _('Logout')),
		(USER_ACTIVITY, _('User Activity')),
		(REGISTER, _('Registration')),
		(USER_CREATED, _('User Created')),
		(USER_UPDATED, _('User Updated')),
		(USER_RESET, _('Credentials Reset')),
		(USER_DELETED, _('User Deleted')),
		(USER_ACTIVATED, _('User Activated')),
		(USER_DEACTIVATED, _('User Deactivated')),
	]

	user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
	action = models.CharField(max_length=20, choices=ACTION_CHOICES)
	ip_address = models.GenericIPAddressField(null=True, blank=True)
	user_agent = models.TextField(blank=True)
	details = models.TextField(blank=True)
	path = models.CharField(max_length=255, blank=True)
	method = models.CharField(max_length=10, blank=True)
	status_code = models.PositiveSmallIntegerField(null=True, blank=True)
	timestamp = models.DateTimeField(auto_now_add=True)

	class Meta:
		app_label = 'accounts'
		ordering = ['-timestamp']

	def __str__(self):
		return f"{self.user.username if self.user else 'System'} - {self.action} - {self.timestamp}"


class OperatorAccount(models.Model):
	"""The country a user gave at registration (ISO 3166) and the operator that serves them there (enjaz-operators):
	the company named in the footer, its card and the legal pages. Users without a row (registered before) are served
	by the platform's default operator until they give their country."""
	user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='operator_account')
	country = models.CharField(_('country'), max_length=2, blank=True)
	operator = models.CharField(_('operator'), max_length=20)
	# The country the visitor's connection came from at sign-up (Cloudflare's CF-IPCountry), kept as a record next to the declared country.
	signup_ip_country = models.CharField(_('connection country at sign-up'), max_length=2, blank=True)
	# When the user proved the e-mail address with a one-time code (editions that require it: settings.REQUIRE_EMAIL_OTP).
	email_verified_at = models.DateTimeField(_('e-mail verified at'), null=True, blank=True)
	created_at = models.DateTimeField(auto_now_add=True)

	def __str__(self):
		return f'{self.user} · {self.country or "?"} · {self.operator}'


class EmailOTP(models.Model):
	"""A one-time code e-mailed to a user to prove the address. Only a salted hash is stored; it expires, allows a few attempts and
	is replaced by a new one when the user asks again."""
	user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='email_otps')
	code_hash = models.CharField(max_length=64)
	created_at = models.DateTimeField(auto_now_add=True)
	expires_at = models.DateTimeField()
	attempts = models.PositiveSmallIntegerField(default=0)
	used_at = models.DateTimeField(null=True, blank=True)

	class Meta:
		ordering = ['-created_at']

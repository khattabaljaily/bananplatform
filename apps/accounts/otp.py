"""E-mail one-time codes: prove an address before the platform is used (settings.REQUIRE_EMAIL_OTP, Banan's edition).

A 6-digit code is e-mailed (from the operator's mailbox, see PROJECT/mailer.py); only a salted hash is kept. It lasts
settings.OTP_TTL_MINUTES, allows settings.OTP_MAX_ATTEMPTS wrong tries, and at most settings.OTP_MAX_SENDS_PER_HOUR codes are
sent to a user per hour (one every settings.OTP_RESEND_SECONDS). The welcome balance is given after the first verification.
"""
import hashlib
import hmac
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from .models import EmailOTP, OperatorAccount


def required() -> bool:
    return bool(settings.REQUIRE_EMAIL_OTP)


def _hash(user, code: str) -> str:
    return hmac.new(f'{settings.SECRET_KEY}:{user.pk}'.encode(), code.encode(), hashlib.sha256).hexdigest()


def is_verified(user) -> bool:
    if not user.is_authenticated or user.is_superuser or not required():
        return True
    account = OperatorAccount.objects.filter(user=user).only('email_verified_at').first()
    return bool(account and account.email_verified_at)


def seconds_until_resend(user) -> int:
    last = EmailOTP.objects.filter(user=user).first()
    if last is None:
        return 0
    return max(0, int(settings.OTP_RESEND_SECONDS - (timezone.now() - last.created_at).total_seconds()))


def can_send(user) -> bool:
    since = timezone.now() - timedelta(hours=1)
    return (EmailOTP.objects.filter(user=user, created_at__gte=since).count() < settings.OTP_MAX_SENDS_PER_HOUR
            and seconds_until_resend(user) == 0)


def send_code(user, lang: str, brand_name: str) -> bool:
    """Create a fresh code and e-mail it. False when the user asked too often (nothing is sent)."""
    if not can_send(user):
        return False
    code = f'{secrets.randbelow(10 ** 6):06d}'
    EmailOTP.objects.filter(user=user, used_at__isnull=True).update(used_at=timezone.now())      # older codes stop working
    EmailOTP.objects.create(user=user, code_hash=_hash(user, code),
                            expires_at=timezone.now() + timedelta(minutes=settings.OTP_TTL_MINUTES))
    minutes = settings.OTP_TTL_MINUTES
    if lang == 'ar':
        subject = f'{brand_name} - رمز التحقق'
        body = (f'رمز التحقق الخاص بك في {brand_name}: {code}\n\nصالح لمدة {minutes} دقائق. '
                f'لا تشاركه مع أحد. إن لم تطلبه فتجاهل هذه الرسالة.')
    else:
        subject = f'{brand_name} - verification code'
        body = (f'Your {brand_name} verification code: {code}\n\nIt is valid for {minutes} minutes. '
                f'Do not share it with anyone. If you did not ask for it, ignore this message.')
    send_mail(subject, body, None, [user.email], fail_silently=False)
    return True


def check_code(user, code: str) -> str:
    """'ok' (user verified, gift given once) | 'wrong' | 'expired' | 'locked' (too many wrong tries: ask for a new code)."""
    otp = EmailOTP.objects.filter(user=user, used_at__isnull=True).first()
    code = (code or '').strip().replace(' ', '')
    if otp is None or otp.expires_at < timezone.now():
        return 'expired'
    if otp.attempts >= settings.OTP_MAX_ATTEMPTS:
        return 'locked'
    otp.attempts += 1
    if not hmac.compare_digest(otp.code_hash, _hash(user, code)):
        otp.save(update_fields=['attempts'])
        return 'locked' if otp.attempts >= settings.OTP_MAX_ATTEMPTS else 'wrong'
    otp.used_at = timezone.now()
    otp.save(update_fields=['used_at', 'attempts'])
    account, _created = OperatorAccount.objects.get_or_create(user=user, defaults={'country': '', 'operator': 'jovia'})
    account.email_verified_at = timezone.now()
    account.save(update_fields=['email_verified_at'])
    from apps.credits.utils import grant_welcome_gift
    grant_welcome_gift(user)
    return 'ok'


def masked_email(email: str) -> str:
    name, _, domain = email.partition('@')
    return f"{name[:2]}{'*' * max(len(name) - 2, 1)}@{domain}"

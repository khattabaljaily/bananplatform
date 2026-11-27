"""Outgoing email per operator: each operator sends from its own mailboxes (emails.json, kept out of git like secrets.json).

    {"jovia": {"from_name": "ENJAZPLATFORM", "noreply": {"HOST", "PORT", "USER", "PASSWORD"}, "info": {...}, "support": {...}},
     "banan": {"from_name": "Banan Platform", "noreply": {...}, "info": {...}, "support": {...}}}

Without emails.json (or for an operator not in it) mail goes out as before, through secrets.json "EMAIL" (JOVIA's). The operator is
the one of the request (set by OperatorDomainMiddleware), so a password-reset mail on Banan's domain leaves from Banan's
no-reply address. Use `mailbox(key, 'support')` to read any of an operator's mailboxes (e.g. for the contact page).
"""
import json
from contextvars import ContextVar

from django.conf import settings
from django.core.mail.backends.smtp import EmailBackend as SmtpBackend

_operator = ContextVar('mail_operator', default='')


def set_operator(key: str):
    return _operator.set(key or '')


def reset(token):
    _operator.reset(token)


def _all() -> dict:
    try:
        with (settings.BASE_DIR / 'emails.json').open(encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def mailbox(operator_key: str, name: str = 'noreply') -> dict:
    """{'HOST', 'PORT', 'USER', 'PASSWORD'} of one of the operator's mailboxes, or {} when it has none configured."""
    return (_all().get(operator_key) or {}).get(name) or {}


def from_name(operator_key: str) -> str:
    return (_all().get(operator_key) or {}).get('from_name', '')


class OperatorEmailBackend(SmtpBackend):
    """SMTP through the no-reply mailbox of the request's operator; JOVIA's settings.EMAIL_* when it has none."""

    def __init__(self, *args, **kwargs):
        box = mailbox(_operator.get(), 'noreply')
        self.sender = ''
        if box.get('HOST') and box.get('USER'):
            port = int(box.get('PORT', 465))
            # django.core.mail.send_mail passes username=None / password=None explicitly: None means "not given" here too
            for key, value in (('host', box['HOST']), ('port', port), ('username', box['USER']), ('password', box.get('PASSWORD', '')),
                               ('use_ssl', port == 465), ('use_tls', port == 587)):
                if kwargs.get(key) is None:
                    kwargs[key] = value
            self.sender = f"{from_name(_operator.get()) or box['USER']} <{box['USER']}>"
        super().__init__(*args, **kwargs)

    def send_messages(self, email_messages):
        if self.sender:
            for message in email_messages:
                message.from_email = self.sender
        return super().send_messages(email_messages)

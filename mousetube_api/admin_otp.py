"""Second factor of the /admin/ sign-in: a code of an authenticator app (TOTP, RFC 6238).

No table, so the database is not changed: the secret of an account is derived from
ADMIN_OTP_KEY. Off while that key is empty. Adapted from utils/two_factor.py of v1.
"""

import base64
import hashlib
import hmac
import struct
import time
from urllib.parse import quote

from django import forms
from django.conf import settings
from django.contrib.admin.forms import AdminAuthenticationForm
from django.core.cache import cache

STEP = 30  # seconds a code lives
DIGITS = 6
WINDOW = 1  # steps accepted around now: the clock of a phone is never exact
MAX_FAILURES = 5  # wrong codes of one account before it is locked...
LOCK_SECONDS = 15 * 60  # ...for this long


def secret_of(user):
    # shortcut: one key for all, so a lost phone means a new key and everybody enrolling again
    digest = hmac.new(
        settings.ADMIN_OTP_KEY.encode(),
        f"admin-otp:{user.pk}:{user.username}".encode(),
        hashlib.sha256,
    ).digest()
    return base64.b32encode(digest[:20]).decode()


def totp(secret, counter):
    digest = hmac.new(
        base64.b32decode(secret), struct.pack(">Q", counter), hashlib.sha1
    ).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**DIGITS).zfill(DIGITS)


def otpauth_uri(user):
    return (
        f"otpauth://totp/mouseTube:{quote(user.username)}"
        f"?secret={secret_of(user)}&issuer=mouseTube&digits={DIGITS}&period={STEP}"
    )


def verify(user, given):
    """True for a code of the last minute or so, once. Too many wrong ones lock the account."""
    # shortcut: kept in the memory of the one gunicorn worker, a shared cache if it gets more
    failures = f"admin-otp-failures:{user.pk}"
    if cache.get(failures, 0) >= MAX_FAILURES:
        return False
    given = (given or "").replace(" ", "").encode()
    now = int(time.time() // STEP)
    secret = secret_of(user)
    for counter in range(now - WINDOW, now + WINDOW + 1):
        right = hmac.compare_digest(totp(secret, counter).encode(), given)
        used = f"admin-otp-used:{user.pk}:{counter}"
        if right and cache.add(used, 1, STEP * (2 * WINDOW + 1)):
            cache.delete(failures)
            return True
    cache.add(failures, 0, LOCK_SECONDS)
    cache.incr(failures)
    return False


class OTPAuthenticationForm(AdminAuthenticationForm):
    otp = forms.CharField(
        label="Authentication code",
        max_length=10,
        required=False,
        widget=forms.TextInput(
            attrs={"autocomplete": "one-time-code", "inputmode": "numeric"}
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not settings.ADMIN_OTP_KEY:
            del self.fields["otp"]

    def clean(self):
        data = super().clean()
        wrong = (
            settings.ADMIN_OTP_KEY
            and self.user_cache
            and not verify(self.user_cache, data.get("otp"))
        )
        if (
            wrong
        ):  # the message of a wrong password: it does not say the password was right
            raise self.get_invalid_login_error()
        return data

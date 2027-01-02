"""Email verification helpers (P6-S-06).

Tokens are signed (django.core.signing, SECRET_KEY) and timestamped;
they carry only the user id and the email address they were issued for,
so changing the account email invalidates outstanding links. No token
is stored in the database.
"""
import logging

from django.conf import settings
from django.contrib.auth.models import User
from django.core import signing
from django.core.mail import send_mail
from django.urls import reverse
from django.utils import timezone

logger = logging.getLogger(__name__)
_SALT = "nexora-email-verify"


def email_delivery_configured():
    """True only when real mail can be delivered (SMTP + credentials),
    or a test/locmem backend is active. Console backend never counts."""
    backend = getattr(settings, "EMAIL_BACKEND", "") or ""
    if backend.endswith("locmem.EmailBackend"):
        return True
    return bool(getattr(settings, "EMAIL_CONFIGURED", False))


def verification_required():
    return bool(getattr(settings, "EMAIL_VERIFICATION_REQUIRED", False))


def is_verified(user):
    profile = getattr(user, "profile", None)
    # Users without a profile row predate verification: grandfathered.
    return True if profile is None else bool(profile.email_verified)


def make_verification_token(user):
    return signing.dumps({"uid": user.pk, "email": user.email}, salt=_SALT)


def parse_verification_token(token):
    """Return the User for a valid, unexpired token, else None."""
    try:
        data = signing.loads(
            token, salt=_SALT,
            max_age=getattr(settings, "EMAIL_VERIFICATION_MAX_AGE", 3 * 24 * 3600))
    except signing.BadSignature:
        return None
    user = User.objects.filter(pk=data.get("uid")).first()
    if user is None or user.email != data.get("email"):
        return None
    return user


def send_verification_email(request, user):
    """Send the verification link. Returns True only if handed to a real
    (or locmem) backend; logs and returns False when email is not
    configured instead of pretending."""
    if not user.email:
        return False
    if not email_delivery_configured() and not settings.DEBUG:
        logger.warning(
            "Email verification for user id=%s not sent: SMTP is not "
            "configured (EMAIL_HOST/EMAIL_HOST_USER/EMAIL_HOST_PASSWORD).",
            user.pk)
        return False
    url = request.build_absolute_uri(
        reverse("verify_email", args=[make_verification_token(user)]))
    sent = send_mail(
        "Verify your NEXORA CRM email address",
        "Welcome to NEXORA CRM.\n\n"
        "Please confirm this email address by opening the link below "
        "and pressing the confirm button:\n\n%s\n\n"
        "The link expires in 3 days. If you did not create a NEXORA "
        "account, you can ignore this email." % url,
        settings.DEFAULT_FROM_EMAIL, [user.email], fail_silently=True)
    return bool(sent)


def mark_verified(user):
    from .models import Profile
    profile, _ = Profile.objects.get_or_create(user=user)
    profile.email_verified = True
    profile.email_verified_at = timezone.now()
    profile.save(update_fields=["email_verified", "email_verified_at"])
    return profile

"""P6-S-06: email verification + honest SMTP behaviour."""
import os
import subprocess
import sys

from django.contrib.auth.models import User
from django.core import mail, signing
from django.test import TestCase, override_settings
from django.urls import reverse

from . import emailing
from .models import Profile

LOCMEM = "django.core.mail.backends.locmem.EmailBackend"
CONSOLE = "django.core.mail.backends.console.EmailBackend"
SMTP = "django.core.mail.backends.smtp.EmailBackend"
STRONG = "Str0ng-Passw0rd-99"


def _register(client, username="newuser", email="new@example.com"):
    return client.post(reverse("register"), {
        "username": username, "email": email, "first_name": "New",
        "last_name": "User", "password": STRONG, "company": "Acme"})


@override_settings(EMAIL_BACKEND=LOCMEM, EMAIL_CONFIGURED=True,
                   EMAIL_VERIFICATION_REQUIRED=True)
class VerificationFlowTests(TestCase):
    def test_register_sends_verification_and_does_not_auto_login(self):
        r = _register(self.client)
        self.assertRedirects(r, reverse("verify_email_sent"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("/verify-email/", mail.outbox[0].body)
        user = User.objects.get(username="newuser")
        self.assertFalse(user.profile.email_verified)
        # Not logged in: dashboard redirects to login.
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 302)

    def test_unverified_user_cannot_login_until_verified(self):
        _register(self.client)
        r = self.client.post(reverse("login"),
                             {"username": "newuser", "password": STRONG})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "verify your email")
        user = User.objects.get(username="newuser")
        token = emailing.make_verification_token(user)
        # GET must not burn the link (prefetch/scanners).
        self.assertEqual(self.client.get(
            reverse("verify_email", args=[token])).status_code, 200)
        self.assertFalse(User.objects.get(username="newuser").profile.email_verified)
        r = self.client.post(reverse("verify_email", args=[token]))
        self.assertRedirects(r, reverse("login"))
        user.refresh_from_db()
        self.assertTrue(user.profile.email_verified)
        self.assertIsNotNone(user.profile.email_verified_at)
        r = self.client.post(reverse("login"),
                             {"username": "newuser", "password": STRONG})
        self.assertRedirects(r, reverse("dashboard"))

    def test_tampered_and_expired_tokens_rejected(self):
        user = User.objects.create_user("tok", "tok@example.com", STRONG)
        Profile.objects.create(user=user)
        token = emailing.make_verification_token(user)
        bad = token[:-3] + "xxx"
        self.assertEqual(self.client.post(
            reverse("verify_email", args=[bad])).status_code, 400)
        with override_settings(EMAIL_VERIFICATION_MAX_AGE=-1):
            self.assertIsNone(emailing.parse_verification_token(token))
        # Email change invalidates outstanding tokens.
        user.email = "other@example.com"; user.save()
        self.assertIsNone(emailing.parse_verification_token(token))

    def test_resend_is_generic_and_rate_limited(self):
        _register(self.client)
        mail.outbox.clear()
        r = self.client.post(reverse("verify_email_resend"),
                             {"identity": "new@example.com"})
        self.assertRedirects(r, reverse("login"))
        self.assertEqual(len(mail.outbox), 1)
        # Unknown identity: same generic response, no mail, no leak.
        r = self.client.post(reverse("verify_email_resend"),
                             {"identity": "ghost@example.com"})
        self.assertRedirects(r, reverse("login"))
        self.assertEqual(len(mail.outbox), 1)
        with override_settings(RATE_LIMITS={"verify_resend": (1, 3600)}):
            self.client.post(reverse("verify_email_resend"),
                             {"identity": "new@example.com"})
            r = self.client.post(reverse("verify_email_resend"),
                                 {"identity": "new@example.com"})
            self.assertEqual(r.status_code, 429)

    def test_grandfathered_verified_user_logs_in(self):
        user = User.objects.create_user("owner", "owner@example.com", STRONG)
        Profile.objects.create(user=user, email_verified=True)
        r = self.client.post(reverse("login"),
                             {"username": "owner", "password": STRONG})
        # Redirect to dashboard (403 there without a membership is the
        # permission layer, not a login failure).
        self.assertRedirects(r, reverse("dashboard"),
                             fetch_redirect_response=False)

    def test_password_reset_email_queued_via_locmem(self):
        User.objects.create_user("resetme", "reset@example.com", STRONG)
        r = self.client.post(reverse("password_reset"),
                             {"email": "reset@example.com"})
        self.assertRedirects(r, reverse("password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("/reset/", mail.outbox[0].body)


@override_settings(EMAIL_BACKEND=CONSOLE, EMAIL_CONFIGURED=False,
                   EMAIL_VERIFICATION_REQUIRED=False, DEBUG=False)
class NoSmtpHonestyTests(TestCase):
    def test_password_reset_unavailable_not_pretended(self):
        User.objects.create_user("locked", "locked@example.com", STRONG)
        r = self.client.get(reverse("password_reset"))
        self.assertEqual(r.status_code, 503)
        self.assertContains(r, "not configured", status_code=503)
        r = self.client.post(reverse("password_reset"),
                             {"email": "locked@example.com"})
        self.assertEqual(r.status_code, 503)
        self.assertEqual(len(mail.outbox), 0)

    def test_register_without_smtp_not_locked_out_but_unverified(self):
        r = _register(self.client, "nosmtp", "nosmtp@example.com")
        self.assertRedirects(r, reverse("dashboard"))
        self.assertFalse(User.objects.get(username="nosmtp").profile.email_verified)


class SmtpEnvParsingTests(TestCase):
    """Settings import in a subprocess with a controlled environment."""
    def _import_settings(self, env):
        base = {k: v for k, v in os.environ.items()
                if not k.startswith("EMAIL_") and k not in ("DEBUG",)}
        base.update({"SECRET_KEY": "x" * 40, "ALLOWED_HOSTS": "example.com",
                     "DJANGO_SETTINGS_MODULE": "config.settings"})
        base.update(env)
        code = ("from django.conf import settings; "
                "print(settings.EMAIL_BACKEND); "
                "print(settings.EMAIL_CONFIGURED); "
                "print(settings.EMAIL_VERIFICATION_REQUIRED); "
                "print(settings.EMAIL_PORT, settings.EMAIL_USE_TLS)")
        return subprocess.run([sys.executable, "-c", code],
                              cwd=os.path.dirname(os.path.dirname(
                                  os.path.abspath(__file__))),
                              env=base, capture_output=True, text=True)

    def test_smtp_env_selects_smtp_and_requires_verification(self):
        r = self._import_settings({
            "EMAIL_HOST": "smtp.example.com", "EMAIL_PORT": "465",
            "EMAIL_HOST_USER": "u@example.com", "EMAIL_HOST_PASSWORD": "app-pw",
            "EMAIL_USE_TLS": "false"})
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.strip().splitlines()
        self.assertTrue(lines[0].endswith("smtp.EmailBackend"))
        self.assertEqual(lines[1:3], ["True", "True"])
        self.assertEqual(lines[3], "465 False")

    def test_no_smtp_env_console_and_not_configured(self):
        r = self._import_settings({})
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.strip().splitlines()
        self.assertTrue(lines[0].endswith("console.EmailBackend"))
        self.assertEqual(lines[1:3], ["False", "False"])

    def test_smtp_backend_without_credentials_fails_closed(self):
        r = self._import_settings({"EMAIL_BACKEND": SMTP})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("EMAIL_HOST", r.stderr)

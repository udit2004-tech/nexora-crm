"""Phase 6F.1 / F-02: EMAIL_USE_TLS and EMAIL_USE_SSL mutual exclusion.

Tests the actual settings initialization path in an isolated subprocess
with a controlled environment (dummy non-secret values only). The check
has no test exemption, so subprocess import is the honest way to test it.
"""
import os
import subprocess
import sys

from django.test import SimpleTestCase


class SmtpTlsSslMutualExclusionTests(SimpleTestCase):
    def _import_settings(self, env):
        base = {k: v for k, v in os.environ.items()
                if not k.startswith("EMAIL_") and k != "DEBUG"}
        base.update({"SECRET_KEY": "x" * 40, "ALLOWED_HOSTS": "example.com",
                     "DJANGO_SETTINGS_MODULE": "config.settings"})
        base.update(env)
        code = ("from django.conf import settings; "
                "print(settings.EMAIL_USE_TLS, settings.EMAIL_USE_SSL)")
        return subprocess.run(
            [sys.executable, "-c", code],
            cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            env=base, capture_output=True, text=True)

    def test_tls_only_loads(self):
        r = self._import_settings(
            {"EMAIL_USE_TLS": "true", "EMAIL_USE_SSL": "false"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "True False")

    def test_ssl_only_loads(self):
        r = self._import_settings(
            {"EMAIL_USE_TLS": "false", "EMAIL_USE_SSL": "true"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "False True")

    def test_both_enabled_is_startup_error(self):
        r = self._import_settings(
            {"EMAIL_USE_TLS": "true", "EMAIL_USE_SSL": "true",
             "EMAIL_HOST": "smtp.example.com",
             "EMAIL_HOST_USER": "u@example.com",
             "EMAIL_HOST_PASSWORD": "dummy-not-a-secret"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ImproperlyConfigured", r.stderr)
        self.assertIn("mutually exclusive", r.stderr)
        # Error must never expose credential values.
        self.assertNotIn("dummy-not-a-secret", r.stderr)
        self.assertNotIn("u@example.com", r.stderr)

    def test_neither_enabled_loads(self):
        r = self._import_settings(
            {"EMAIL_USE_TLS": "false", "EMAIL_USE_SSL": "false"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "False False")

    def test_both_unset_preserves_defaults(self):
        r = self._import_settings({})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "True False")

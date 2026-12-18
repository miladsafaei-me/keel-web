"""Tests for keel_web.antispam, the anti-spam gate for public forms.

Run: DJANGO_SETTINGS_MODULE=tests.settings python -m django test tests.test_antispam
"""
import time
from unittest import mock

from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.test import RequestFactory, SimpleTestCase, override_settings

from keel_web import antispam
from keel_web.antispam import SpamRejection


def keel_web_with(**config):
    merged = dict(getattr(settings, "KEEL_WEB", {}))
    merged["antispam"] = config
    return override_settings(KEEL_WEB=merged)


class Base(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def assertRejects(self, field, fn, *args, **kwargs):
        with self.assertRaises(SpamRejection) as ctx:
            fn(*args, **kwargs)
        self.assertEqual(ctx.exception.field, field)
        return ctx.exception


class TokenAndTimeTests(Base):
    def test_a_fresh_token_passes(self):
        antispam.check_form_token(antispam.issue_form_token())

    def test_missing_tampered_and_stale_tokens_fail(self):
        self.assertRejects("__all__", antispam.check_form_token, "")
        self.assertRejects("__all__", antispam.check_form_token, antispam.issue_form_token() + "x")
        old = signing.dumps({"ts": 0}, salt=antispam.FORM_TOKEN_SALT)
        with mock.patch("django.core.signing.time.time", return_value=time.time() + 4 * 3600):
            self.assertRejects("__all__", antispam.check_form_token, old)

    def test_honeypot(self):
        antispam.check_honeypot("")
        antispam.check_honeypot(None)
        self.assertRejects("__all__", antispam.check_honeypot, "http://spam")

    def test_fill_time(self):
        self.assertRejects("__all__", antispam.check_min_fill_time, "200")
        antispam.check_min_fill_time("4000")
        antispam.check_min_fill_time(None)
        antispam.check_min_fill_time("garbage")

    def test_contact_email_appears_only_when_set(self):
        exc = self.assertRejects("__all__", antispam.check_form_token, "")
        self.assertNotIn("email us", exc.message)
        with keel_web_with(contact_email="desk@example.com"):
            exc = self.assertRejects("__all__", antispam.check_form_token, "")
        self.assertIn("desk@example.com", exc.message)


class CaptchaTests(Base):
    def test_right_answer_passes_and_wrong_fails(self):
        c = antispam.issue_math_challenge()
        answer = c["a"] + c["b"] if c["op"] == "+" else c["a"] - c["b"]
        self.assertGreaterEqual(answer, 0)
        antispam.check_math_captcha(str(answer), c["token"])
        self.assertRejects("captcha", antispam.check_math_captcha, str(answer + 1), c["token"])
        self.assertRejects("captcha", antispam.check_math_captcha, "abc", c["token"])
        self.assertRejects("captcha", antispam.check_math_captcha, str(answer), "")

    def test_the_image_draws_and_the_answer_is_not_in_the_payload(self):
        c = antispam.build_challenge()
        self.assertTrue(c["image"].startswith("data:image/png;base64,"))
        self.assertEqual((c["img_w"], c["img_h"]), (168, 50))
        self.assertNotIn("n", c)

    def test_issue_bundle(self):
        bundle = antispam.issue()
        antispam.check_form_token(bundle["form_token"])
        self.assertIn("token", bundle["captcha"])
        self.assertIsNone(antispam.issue(captcha=False)["captcha"])


class RateLimitTests(Base):
    def test_ip_limit_and_scopes_are_apart(self):
        for _ in range(3):
            antispam.check_rate_limits("contact", "1.2.3.4")
        self.assertRejects("__all__", antispam.check_rate_limits, "contact", "1.2.3.4")
        antispam.check_rate_limits("comment", "1.2.3.4")

    def test_email_limit_names_the_email_field(self):
        limits = {"ip_limit": (99, 60)}
        for _ in range(3):
            antispam.check_rate_limits("contact", "5.5.5.5", "A@x.com", **limits)
        self.assertRejects("email", antispam.check_rate_limits, "contact", "5.5.5.5", "a@x.com", **limits)

    def test_global_limit_from_settings(self):
        with keel_web_with(global_limit=(2, 60), ip_limit=(99, 60)):
            antispam.check_rate_limits("contact", "1.1.1.1")
            antispam.check_rate_limits("contact", "2.2.2.2")
            self.assertRejects("__all__", antispam.check_rate_limits, "contact", "3.3.3.3")


class EmailTests(Base):
    def test_disposable_domain(self):
        self.assertRejects("email", antispam.check_email_provider, "x@mailinator.com")
        with keel_web_with(extra_disposable_domains=("burner.test",)):
            self.assertRejects("email", antispam.check_email_provider, "x@burner.test")

    def test_domain_without_mail_server(self):
        with mock.patch.object(antispam, "_resolve_accepts_mail", return_value=False) as resolve:
            self.assertRejects("email", antispam.check_email_provider, "x@nowhere.test")
            self.assertRejects("email", antispam.check_email_provider, "y@nowhere.test")
        self.assertEqual(resolve.call_count, 1)

    def test_good_domain(self):
        with mock.patch.object(antispam, "_resolve_accepts_mail", return_value=True):
            antispam.check_email_provider("x@example.org")


class ClientIpTests(Base):
    def test_trusted_header_then_remote_addr(self):
        rf = RequestFactory()
        req = rf.get("/", HTTP_CF_CONNECTING_IP="9.9.9.9, 10.0.0.1", REMOTE_ADDR="10.0.0.1")
        self.assertEqual(antispam.client_ip(req), "9.9.9.9")
        with keel_web_with(client_ip_header=None):
            self.assertEqual(antispam.client_ip(req), "10.0.0.1")
        self.assertEqual(antispam.client_ip(rf.get("/", REMOTE_ADDR="10.0.0.2")), "10.0.0.2")


class CheckSubmissionTests(Base):
    def valid(self, **overrides):
        c = antispam.issue_math_challenge()
        answer = c["a"] + c["b"] if c["op"] == "+" else c["a"] - c["b"]
        data = dict(
            scope="comment", ip="7.7.7.7", email="", honeypot="",
            form_token=antispam.issue_form_token(), elapsed="5000",
            captcha_answer=str(answer), captcha_token=c["token"],
        )
        data.update(overrides)
        return data

    def test_a_clean_submission_passes(self):
        antispam.check_submission(**self.valid())

    def test_each_layer_trips(self):
        self.assertRejects("__all__", antispam.check_submission, **self.valid(honeypot="x"))
        self.assertRejects("__all__", antispam.check_submission, **self.valid(form_token=""))
        self.assertRejects("__all__", antispam.check_submission, **self.valid(elapsed="10"))
        self.assertRejects("captcha", antispam.check_submission, **self.valid(captcha_answer="99"))
        self.assertRejects("email", antispam.check_submission, **self.valid(email="x@yopmail.com"))

    def test_captcha_can_be_off(self):
        antispam.check_submission(**self.valid(captcha=False, captcha_answer="", captcha_token=""))

    def test_a_bad_captcha_spends_no_rate_counter(self):
        for _ in range(5):
            with self.assertRaises(SpamRejection):
                antispam.check_submission(**self.valid(captcha_answer="99"))
        antispam.check_submission(**self.valid())


class CaptchaFontTests(Base):
    def test_digits_are_drawn_large_without_system_fonts(self):
        """A slim image with no fonts must not fall back to the few-pixel bitmap font."""
        with mock.patch.object(antispam, "CAPTCHA_FONT_CANDIDATES", ("/nonexistent/font.ttf",)):
            font = antispam._load_font(64)
        left, top, right, bottom = font.getbbox("8")
        self.assertGreater(bottom - top, 30)

    def test_a_missing_configured_font_falls_through(self):
        with override_settings(KEEL_WEB={"antispam": {"captcha_font": "/nonexistent/brand.woff2"}}):
            self.assertIsNotNone(antispam.render_math_captcha_image(3, 4, "+"))

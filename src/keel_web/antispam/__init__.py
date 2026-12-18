"""The anti-spam gate for public forms: contact, sign-up, comments and reviews.

Moved from SignalBots ``core/services/antispam.py`` (2026-12-18) so every site runs
one copy. Each check raises :class:`SpamRejection` with a message for the person,
and the field it belongs to (``"__all__"`` for a form-level message):

- A1 honeypot: a hidden field people never see and bots fill.
- A2 fill time: milliseconds from the form becoming usable to submit, measured
  in the browser, so page prefetch or an edge cache cannot skew it.
- A3 form token: a signed token page script moves into the form, so a client
  that runs no script never sends it. Its signature bounds age and tampering.
- A4 math captcha: a one-digit sum drawn as an image, its answer carried only in
  a signed token, so the check needs no server state.
- B1, B2, B3 rate limits per client IP, per email and for the whole scope.
- D1 throwaway email domains, D2 a domain with no mail server.

Nothing here is a Django app and nothing needs ``INSTALLED_APPS``. The host keeps
its own markup, field names and view. It calls :func:`issue` when it renders the
form (or from a JSON endpoint, for a page served from a cache) and
:func:`check_submission` when the form comes back. Settings:
``KEEL_WEB["antispam"]`` (see ``keel_web/config.py``).
"""

from __future__ import annotations

import base64
import io
import random
import time

from django.core import signing
from django.core.cache import cache

from keel_web.config import antispam_setting

from .disposable import DISPOSABLE_DOMAINS

FORM_TOKEN_SALT = "keel_web.antispam.form_token"
CAPTCHA_SALT = "keel_web.antispam.math_captcha"

# Displayed (CSS) size of the captcha image; drawn at twice this for sharp screens.
CAPTCHA_IMG_W = 168
CAPTCHA_IMG_H = 50

# Font files at fixed paths on the Debian-based images. A missing font falls back
# to Pillow's bitmap default, so the image never fails the page.
CAPTCHA_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/liberation-sans/LiberationSans-Bold.ttf",
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
    "DejaVuSans-Bold.ttf",
    "DejaVuSans.ttf",
)


class SpamRejection(Exception):
    """A submission the gate refused.

    ``field`` names the form field the message belongs to, ``"__all__"`` for a
    message about the whole form.
    """

    def __init__(self, field: str, message: str):
        self.field = field
        self.message = message
        super().__init__(message)


def _reach_us() -> str:
    """The sentence that names the site's address, or nothing when none is set."""
    email = antispam_setting("contact_email")
    return f" You can also email us at {email}." if email else ""


def client_ip(request) -> str:
    """The client's IP: the trusted proxy header when configured, else REMOTE_ADDR."""
    header = antispam_setting("client_ip_header")
    if header:
        value = (request.META.get(header) or "").strip()
        if value:
            return value.split(",")[0].strip()
    return (request.META.get("REMOTE_ADDR") or "").strip()


def issue_form_token() -> str:
    """A3: a signed token holding the render time, moved into the form by script."""
    return signing.dumps({"ts": int(time.time())}, salt=FORM_TOKEN_SALT)


def issue_math_challenge() -> dict:
    """A4: a one-digit sum and a signed token holding its answer.

    Returns ``{"a", "b", "op", "token"}``. A difference is ordered so it is never
    negative. The answer reaches the page only inside the signature.
    """
    a = random.randint(1, 9)
    b = random.randint(1, 9)
    if random.random() < 0.5:
        op, answer = "+", a + b
    else:
        if b > a:
            a, b = b, a
        op, answer = "-", a - b
    token = signing.dumps({"n": answer, "ts": int(time.time())}, salt=CAPTCHA_SALT)
    return {"a": a, "b": b, "op": op, "token": token}


def _load_font(size: int):
    """The host's ``captcha_font`` first, then the system fonts, then Pillow's own scalable font.

    A slim image ships no system fonts, and Pillow's old bitmap default is a few
    pixels high, so the last resort asks for the scalable default at ``size``.
    """
    from PIL import ImageFont

    configured = antispam_setting("captcha_font")
    for path in ((str(configured),) if configured else ()) + CAPTCHA_FONT_CANDIDATES:
        try:
            font = ImageFont.truetype(path, size)
        except OSError:
            continue
        _set_bold(font)
        return font
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow before 10.1 has no scalable default
        return ImageFont.load_default()


def _set_bold(font) -> None:
    """Draw a variable font (a brand woff2, say) at weight 700 instead of its default, often Thin."""
    try:
        axes = font.get_variation_axes()
    except Exception:  # noqa: BLE001 - not a variable font, or FreeType without variation support
        return
    values = []
    for axis in axes:
        name = axis.get("name")
        name = name.decode("ascii", "ignore") if isinstance(name, bytes) else str(name)
        if name.lower() == "weight":
            values.append(max(axis["minimum"], min(axis["maximum"], 700)))
        else:
            values.append(axis["default"])
    try:
        font.set_variation_by_axes(values)
    except Exception:  # noqa: BLE001 - keep the default instance
        return


def render_math_captcha_image(a: int, b: int, op: str) -> str | None:
    """Draw the sum as a PNG ``data:`` URI, or return None if drawing fails.

    The digits exist only as pixels, so a scraper finds no text to read. Slight
    rotation, jitter and faint noise leave them plain for a person. The answer is
    never drawn. On None the host shows the sum as text instead.
    """
    try:
        from PIL import Image, ImageDraw

        colors = antispam_setting("captcha_colors")
        scale = 2
        w, h = CAPTCHA_IMG_W * scale, CAPTCHA_IMG_H * scale
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        base = ImageDraw.Draw(img)
        base.rounded_rectangle(
            [0, 0, w - 1, h - 1],
            radius=int(h * 0.2),
            fill=tuple(colors["panel"]),
            outline=tuple(colors["border"]),
            width=scale,
        )
        noise = tuple(colors["noise"])[:3]
        for _ in range(int(w * h * 0.006)):
            base.point(
                (random.randint(3, w - 4), random.randint(3, h - 4)),
                fill=(*noise, random.randint(10, 38)),
            )

        display_op = "−" if op == "-" else "+"
        glyphs = (
            (str(a), tuple(colors["digit"])),
            (display_op, tuple(colors["operator"])),
            (str(b), tuple(colors["digit"])),
            ("=", tuple(colors["operator"])),
        )
        font = _load_font(int(h * 0.64))
        margin = w * 0.07
        slot = (w - 2 * margin) / len(glyphs)
        for idx, (ch, color) in enumerate(glyphs):
            cx = margin + slot * (idx + 0.5)
            tile = Image.new("RGBA", (int(slot * 1.25), h), (0, 0, 0, 0))
            td = ImageDraw.Draw(tile)
            bbox = td.textbbox((0, 0), ch, font=font)
            gw, gh = bbox[2] - bbox[0], bbox[3] - bbox[1]
            tx = (tile.width - gw) / 2 - bbox[0]
            ty = (tile.height - gh) / 2 - bbox[1] + random.uniform(-h * 0.04, h * 0.04)
            td.text((tx, ty), ch, font=font, fill=color)
            tile = tile.rotate(random.uniform(-10, 10), resample=Image.BICUBIC, expand=True)
            img.alpha_composite(tile, (int(cx - tile.width / 2), int((h - tile.height) / 2)))

        for _ in range(2):
            base.line(
                [(0, random.randint(0, h)), (w, random.randint(0, h))],
                fill=tuple(colors["stroke"]),
                width=scale,
            )

        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return None


def build_challenge() -> dict:
    """The full A4 payload for a template: operands, operator, token, image, size."""
    challenge = issue_math_challenge()
    challenge["image"] = render_math_captcha_image(challenge["a"], challenge["b"], challenge["op"])
    challenge["img_w"] = CAPTCHA_IMG_W
    challenge["img_h"] = CAPTCHA_IMG_H
    return challenge


def issue(captcha: bool = True) -> dict:
    """Everything one form needs: ``{"form_token", "captcha"}``.

    Call it when rendering the form. A page served from a cache calls it from a
    small JSON endpoint instead, since a cached token and sum would go stale.
    ``captcha=False`` leaves the sum out (``"captcha": None``).
    """
    return {"form_token": issue_form_token(), "captcha": build_challenge() if captcha else None}


def check_honeypot(value) -> None:
    """A1: the hidden field must come back empty."""
    if (value or "").strip():
        raise SpamRejection(
            "__all__",
            "Your submission couldn't be processed. Please reload the page and try again.",
        )


def check_form_token(token) -> None:
    """A3: the signed token must be present, untouched and not stale.

    Only the maximum age is checked here. The minimum fill time is A2, measured in
    the browser, because the server render time can sit right before the submit
    when a page was prefetched.
    """
    if not token:
        raise SpamRejection(
            "__all__",
            "We couldn't verify your browser. Please enable JavaScript, reload the page and "
            "send the form again." + _reach_us(),
        )
    try:
        signing.loads(token, salt=FORM_TOKEN_SALT, max_age=antispam_setting("form_max_age"))
    except signing.SignatureExpired:
        raise SpamRejection(
            "__all__", "This form has been open too long. Please reload the page and send it again."
        )
    except signing.BadSignature:
        raise SpamRejection("__all__", "We couldn't verify this form. Please reload the page and try again.")


def check_min_fill_time(elapsed_raw) -> None:
    """A2: refuse a form sent faster than a person could fill it.

    A missing or unreadable value is skipped: A3 already proves script ran, and
    an old cached page may not send the field.
    """
    try:
        elapsed = int(elapsed_raw)
    except (TypeError, ValueError):
        return
    if 0 <= elapsed < antispam_setting("min_fill_ms"):
        raise SpamRejection("__all__", "That was a little too quick. Please take a moment and submit again.")


def check_math_captcha(answer_raw, token) -> None:
    """A4: the answer must equal the one signed into the token."""
    if not token:
        raise SpamRejection(
            "captcha", "Please reload the page and answer the quick math check to confirm you're human."
        )
    try:
        data = signing.loads(token, salt=CAPTCHA_SALT, max_age=antispam_setting("form_max_age"))
    except signing.SignatureExpired:
        raise SpamRejection(
            "captcha", "This form has been open too long. Please reload the page and answer the math check again."
        )
    except signing.BadSignature:
        raise SpamRejection("captcha", "We couldn't verify the math check. Please reload the page and try again.")
    try:
        submitted = int(str(answer_raw).strip())
    except (TypeError, ValueError):
        raise SpamRejection("captcha", "Please enter the answer to the math question as a number.")
    if submitted != data.get("n"):
        raise SpamRejection(
            "captcha", "That answer isn't quite right. Please solve the math question and try again."
        )


def _hit(key: str, limit: int, window: int) -> bool:
    """Count one hit in a fixed window; True while the count is within ``limit``."""
    if cache.add(key, 1, window):
        return True
    try:
        count = cache.incr(key)
    except ValueError:
        cache.add(key, 1, window)
        return True
    return count <= limit


def rate_limit_global(scope: str, limit: int, window: int, message: str) -> None:
    """B3: one cap for everyone in ``scope``. Never put one on sign-in: it locks everyone out."""
    if not _hit(f"keel:as:{scope}:global", limit, window):
        raise SpamRejection("__all__", message)


def rate_limit_ip(scope: str, ip: str, limit: int, window: int, message: str, field: str = "__all__") -> None:
    """B1: a cap per client IP within ``scope``."""
    if ip and not _hit(f"keel:as:{scope}:ip:{ip}", limit, window):
        raise SpamRejection(field, message)


def rate_limit_identifier(
    scope: str, identifier: str, limit: int, window: int, message: str, field: str = "__all__"
) -> None:
    """B2: a cap per email or sign-in name within ``scope``."""
    if identifier and not _hit(f"keel:as:{scope}:id:{identifier.lower()}", limit, window):
        raise SpamRejection(field, message)


def check_rate_limits(scope: str, ip: str, email: str = "", *, ip_limit=None, email_limit=None,
                      global_limit=None) -> None:
    """B3, then B1, then B2, with the configured limits unless the call passes its own.

    Each limit is a ``(count, window seconds)`` pair. ``scope`` keeps the counters
    of one form (``"contact"``, ``"comment"``) apart from another's.
    """
    g_count, g_window = global_limit or antispam_setting("global_limit")
    i_count, i_window = ip_limit or antispam_setting("ip_limit")
    e_count, e_window = email_limit or antispam_setting("email_limit")
    rate_limit_global(
        scope, g_count, g_window,
        "We're receiving an unusually high number of messages right now. Please try again shortly."
        + _reach_us(),
    )
    rate_limit_ip(
        scope, ip, i_count, i_window,
        "You've sent several messages in a short time. Please wait a few minutes before sending another."
        + _reach_us(),
    )
    rate_limit_identifier(
        scope, email, e_count, e_window,
        "We've already received a few messages from this email recently. Please wait a little while "
        "before sending another.",
        field="email",
    )


def is_disposable(domain: str) -> bool:
    """True for a known throwaway email provider."""
    domain = domain.lower().strip(".")
    return domain in DISPOSABLE_DOMAINS or domain in set(antispam_setting("extra_disposable_domains"))


def check_email_provider(email: str) -> None:
    """D1 throwaway domains, then D2 a domain with no mail server.

    Expects an address that already passed syntax validation.
    """
    domain = email.rsplit("@", 1)[-1].lower().strip(".")
    if not domain:
        return
    if is_disposable(domain):
        raise SpamRejection(
            "email",
            "Please use a permanent email address: disposable or temporary email addresses aren't accepted.",
        )
    if not domain_accepts_mail(domain):
        raise SpamRejection(
            "email",
            "We couldn't find a mail server for that email's domain. Please double-check your email address.",
        )


def domain_accepts_mail(domain: str) -> bool:
    """True if the domain has an MX record, or an A or AAAA record as RFC 5321 allows.

    Fails open on any DNS error, so a flaky lookup never blocks a real person.
    The verdict is cached per domain.
    """
    key = f"keel:as:mx:{domain}"
    cached = cache.get(key)
    if cached is not None:
        return cached == "ok"
    ok = _resolve_accepts_mail(domain)
    cache.set(key, "ok" if ok else "bad", antispam_setting("mx_cache_seconds"))
    return ok


def _resolve_accepts_mail(domain: str) -> bool:
    try:
        import dns.exception  # noqa: F401
        import dns.resolver
    except ImportError:
        return True

    resolver = dns.resolver.Resolver()
    resolver.timeout = 4.0
    resolver.lifetime = 4.0
    try:
        if len(resolver.resolve(domain, "MX")) > 0:
            return True
    except (dns.resolver.NoAnswer, dns.resolver.NXDOMAIN):
        pass
    except Exception:
        return True
    for record_type in ("A", "AAAA"):
        try:
            resolver.resolve(domain, record_type)
            return True
        except (dns.resolver.NoAnswer, dns.resolver.NXDOMAIN):
            continue
        except Exception:
            return True
    return False


def check_submission(
    *,
    scope: str,
    ip: str,
    email: str = "",
    honeypot=None,
    form_token=None,
    elapsed=None,
    captcha_answer=None,
    captcha_token=None,
    captcha: bool = True,
    check_email: bool = True,
    **limits,
) -> None:
    """Run the whole gate in order and raise the first :class:`SpamRejection`.

    Order: A1, A3, A2, A4, the rate limits, then D1 and D2 when ``email`` is
    given. The cheap checks run before any counter is spent. ``limits`` passes
    ``ip_limit``, ``email_limit`` or ``global_limit`` on to
    :func:`check_rate_limits`.
    """
    check_honeypot(honeypot)
    check_form_token(form_token)
    check_min_fill_time(elapsed)
    if captcha:
        check_math_captcha(captcha_answer, captcha_token)
    check_rate_limits(scope, ip, email, **limits)
    if email and check_email:
        check_email_provider(email)


__all__ = [
    "CAPTCHA_IMG_H",
    "CAPTCHA_IMG_W",
    "SpamRejection",
    "build_challenge",
    "check_email_provider",
    "check_form_token",
    "check_honeypot",
    "check_math_captcha",
    "check_min_fill_time",
    "check_rate_limits",
    "check_submission",
    "client_ip",
    "domain_accepts_mail",
    "is_disposable",
    "issue",
    "issue_form_token",
    "issue_math_challenge",
    "rate_limit_global",
    "rate_limit_identifier",
    "rate_limit_ip",
    "render_math_captcha_image",
]

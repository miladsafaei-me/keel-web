"""Host configuration surface for keel-web.

A consuming project configures keel-web through a ``KEEL_WEB`` settings dict.
Every key is optional; the defaults make the package usable standalone. Anything
that reached into SignalBots domain code in the original source is exposed here
as a hook (a dotted path to a host callable) so keel-web itself stays
domain-neutral.

    KEEL_WEB = {
        # Group whose members (plus superusers) may reach the content-CMS shell
        # and switch into the staff panel.
        "content_editor_group": "Content Editor",
        # Named URL a denied staff request is redirected to (authenticated but
        # not permitted). Falls back to LOGIN_URL for anonymous requests.
        "permission_denied_redirect": "home",
        # Restrict the account-status email-verify banner + resend flow to this
        # path prefix (so the EmailAddress lookup never runs on public pages).
        "client_path_prefix": "/client/",
        # DB table for the concrete User model. Point at an existing table (e.g.
        # "users_user") to adopt keel-web's User into a project that already has
        # one, with only a state-level AlterModelTable migration.
        "user_db_table": "keel_web_auth_user",
        # Optional dotted path to a host callable invoked after a gated signup
        # (a signup that carried a ``signup_src`` product key). Signature:
        # ``hook(*, user, product_key, request) -> None``. Best-effort; any
        # failure is swallowed so it can never break the signup itself.
        "signup_lead_hook": None,
        # Client-panel sidebar navigation. A dotted path to either a tuple of
        # NavSection (see client/navigation.py) or a zero-arg callable returning
        # one. Default: empty nav — the host supplies its own product nav.
        "client_nav": None,
        # Optional dotted path to ``fn(request) -> dict`` merged into the context
        # of every client-panel view — where the host injects panel-wide extras
        # (e.g. an activation banner, a support-bot URL) that keel-web must not
        # hardcode. Default: none.
        "client_base_context_hook": None,
        # Branding used by the transactional-email chrome. ``brand_name`` and the
        # logo path also read from top-level BRAND_NAME / SITE_BASE_URL settings.
        "email_logo_static": "img/email/logo.png",

        # Manifest-static storage tuning (see storage.py).
        "static_skip_hash_prefixes": ("client/tailwind/",),
        "static_minify_skip_substrings": (
            ".min.css", ".min.js", "/vendor/", "admin/",
        ),

        # AI image-generation resolvers. Each is a dotted path to a host callable
        # so the API key / endpoint / prompt come from the host's own settings or
        # a DB-backed AiSetting resolver rather than being hardcoded here.
        "image_gen": {
            "api_key_hook": None,        # () -> str        (default: settings.GEMINI_API_KEY)
            "hero_url_hook": None,       # () -> str        (default: built from model setting)
            "inline_url_hook": None,     # () -> str
            "aspect_ratio_hook": None,   # () -> "16:9"|"4:3"|"1:1"
            "hero_system_instruction_hook": None,   # () -> str
            "inline_system_instruction_hook": None, # () -> str
        },

        # Edge-cacheability for anonymous GET/HEAD of public pages. See
        # keel_web/cache.py for the full story. Off by default: no consumer's
        # behaviour changes just from upgrading the package.
        "anonymous_page_cache": {
            "enabled": False,
            # Path prefixes that legitimately need a real session or a
            # personalised response (own auth/admin/client areas by default;
            # add a host's own forum/account paths on top of these).
            "exempt_prefixes": ("/admin", "/accounts", "/client"),
            "browser_max_age": 300,   # Cache-Control max-age (seconds)
            "edge_max_age": 3600,     # Cache-Control s-maxage (seconds)
            # Cache-Control stale-while-revalidate (seconds), or None to omit it.
            # Lets an edge serve its copy while it refetches in the background.
            "stale_while_revalidate": None,
            # Vary header field names to strip, e.g. ("Accept-Language",) on a
            # site that serves exactly one language from every URL. Opt-in
            # only — never drop a field a site's URLs genuinely vary on.
            "vary_drop": (),
            # Drop a CSRF cookie from an otherwise-eligible response. Off by
            # default: a page with a real POST form needs that cookie. The
            # better fix for a page that only ever renders {% csrf_token %} in
            # a GET-only form (a header search box, say) is usually to stop
            # rendering the token there, not to strip the cookie here.
            "drop_csrf_cookie": False,
        },
        # Keep /api/ endpoints to the site's own pages; see keel_web/api_guard.py.
        # Off by default.
        "api_guard": {
            "enabled": False,
            # Path prefixes the guard covers.
            "prefixes": ("/api/",),
            # Origins, e.g. ("https://partner.example",), whose pages may call a
            # guarded endpoint from a browser.
            "trusted_origins": (),
            # Bearer tokens that grant any caller access. Read them from the
            # environment; never commit one.
            "access_tokens": (),
            # The X-Robots-Tag value every guarded response carries.
            "robots": "noindex",
        },
        # Answer 451 to visitors from countries the site does not serve; see
        # keel_web/geo_block.py. Off by default.
        "geo_block": {
            "enabled": False,
            # ISO 3166-1 alpha-2 codes to refuse.
            "countries": (),
            # META key of the header naming the visitor's country, and of the
            # one carrying the visitor's IP (Cloudflare's, by default).
            "country_header": "HTTP_CF_IPCOUNTRY",
            "client_ip_header": "HTTP_CF_CONNECTING_IP",
            # Path prefixes answered from any country (plain startswith).
            "exempt_prefixes": ("/admin", "/accounts"),
            # Signed-in staff are served from any country.
            "exempt_staff": True,
            # Search-engine crawlers proven by reverse-then-forward DNS are served.
            "exempt_verified_crawlers": True,
            # (user-agent token, (DNS domain, ...)) pairs; lower-case tokens.
            "verified_crawlers": DEFAULT_VERIFIED_CRAWLERS,
            # True only when the same countries are also blocked at the edge;
            # otherwise every let-through response is kept out of shared caches.
            "shared_cache": False,
            # Browser max-age given to a response that had no Cache-Control.
            "browser_max_age": 0,
            # Template for the 451 page (context: country_code); None uses a
            # minimal built-in page.
            "template": None,
        },
        # The stock Django admin drawn in the staff-panel look; see
        # keel_web/admin_theme/. Every key is optional.
        "admin_theme": {
            "brand_name": None,           # None: admin.site.site_header
            "tagline": "",
            "logo": None,                 # static path; None draws initials
            "logo_round": False,
            "favicon": None,
            "stylesheets": (),            # host fonts + token overrides
            "model_icons": {},            # {"app.model" or "app": icon name}
            "nav_links": (),              # ({"label", "url", "icon"}, ...)
            "login_title": "Sign in",
            "login_text": "Enter your username and password to reach the panel.",
            "default_theme": "auto",      # "auto" | "light" | "dark"
        },
    }
"""
from __future__ import annotations

from django.conf import settings
from django.utils.module_loading import import_string

# Crawlers whose own documentation says to verify them by reverse DNS on these domains.
DEFAULT_VERIFIED_CRAWLERS = (
    ("googlebot", ("googlebot.com", "google.com")),
    ("google-inspectiontool", ("googlebot.com", "google.com")),
    ("googleother", ("googlebot.com", "google.com")),
    ("bingbot", ("search.msn.com",)),
    ("msnbot", ("search.msn.com",)),
    ("applebot", ("applebot.apple.com",)),
    ("yandex", ("yandex.ru", "yandex.net", "yandex.com")),
    ("baiduspider", ("baidu.com", "baidu.jp")),
)

_DEFAULTS = {
    "content_editor_group": "Content Editor",
    "permission_denied_redirect": "home",
    "client_path_prefix": "/client/",
    "user_db_table": "keel_web_auth_user",
    "signup_lead_hook": None,
    "client_nav": None,
    "client_base_context_hook": None,
    "email_logo_static": "img/email/logo.png",
    "static_skip_hash_prefixes": ("client/tailwind/", "keel_web_client/tailwind/"),
    "static_minify_skip_substrings": (
        ".min.css",
        ".min.js",
        "/vendor/",
        "client/css/",
        "client/tailwind/",
        "admin/",
        "unfold/",
    ),
    "image_gen": {
        "api_key_hook": None,
        "hero_url_hook": None,
        "inline_url_hook": None,
        "aspect_ratio_hook": None,
        "hero_system_instruction_hook": None,
        "inline_system_instruction_hook": None,
    },
    "anonymous_page_cache": {
        "enabled": False,
        "exempt_prefixes": ("/admin", "/accounts", "/client"),
        "browser_max_age": 300,
        "edge_max_age": 3600,
        "stale_while_revalidate": None,
        "vary_drop": (),
        "drop_csrf_cookie": False,
    },
    "api_guard": {
        "enabled": False,
        "prefixes": ("/api/",),
        "trusted_origins": (),
        "access_tokens": (),
        "robots": "noindex",
    },
    "geo_block": {
        "enabled": False,
        "countries": (),
        "country_header": "HTTP_CF_IPCOUNTRY",
        "client_ip_header": "HTTP_CF_CONNECTING_IP",
        "exempt_prefixes": ("/admin", "/accounts"),
        "exempt_staff": True,
        "exempt_verified_crawlers": True,
        "verified_crawlers": DEFAULT_VERIFIED_CRAWLERS,
        "shared_cache": False,
        "browser_max_age": 0,
        "template": None,
    },
    # keel_web.antispam: the anti-spam gate for public forms (contact, sign-up,
    # comments). See README.md, "Anti-spam gate".
    "antispam": {
        # Address named in the messages that tell a blocked person how else to reach
        # the site. Empty leaves that sentence out.
        "contact_email": "",
        # META key of the real client IP set by a trusted proxy (Cloudflare's
        # CF-Connecting-IP). None reads REMOTE_ADDR only.
        "client_ip_header": "HTTP_CF_CONNECTING_IP",
        # A form older than this needs a reload (seconds); also the captcha's life.
        "form_max_age": 60 * 60 * 3,
        # A form sent faster than this (client-measured ms) is treated as a bot.
        "min_fill_ms": 1500,
        # Default limits per scope: (count, window seconds). A call may pass its own.
        "ip_limit": (3, 600),
        "email_limit": (3, 3600),
        "global_limit": (60, 3600),
        # How long a domain's mail-server verdict is cached (seconds).
        "mx_cache_seconds": 60 * 60 * 24,
        # Extra throwaway email domains on top of the package list.
        "extra_disposable_domains": (),
        # A font file for the captcha digits (TrueType, OpenType or WOFF2; a variable font is drawn at weight 700).
        # None tries the system fonts, then Pillow's own scalable font.
        "captcha_font": None,
        # Colours of the captcha image, RGBA tuples. The image is drawn on its own
        # opaque panel, so one PNG reads in both colour themes.
        "captcha_colors": {
            "panel": (14, 20, 40, 255),
            "border": (96, 165, 250, 70),
            "digit": (233, 239, 248, 255),
            "operator": (122, 179, 255, 255),
            "noise": (120, 140, 170),
            "stroke": (150, 170, 205, 48),
        },
    },
    # keel_web.frontend: CSS bundles, the Font Awesome subset and responsive media
    # images. See README.md, "Front-end delivery".
    "frontend": {
        # Link built bundles and the icon subset. Off: every source is linked on its
        # own and the stock Font Awesome is used, so an unbuilt tree still renders.
        "enabled": False,
        # A directory a staticfiles finder serves; the build writes under it.
        "output_dir": None,
        "bundle_dir": "keel_frontend",
        # Bundle name -> ordered static paths.
        "css_bundles": {},
        "icons": {
            # Static path of the stock Font Awesome stylesheet; None skips the subset.
            "css": None,
            # Directories scanned for fa-* tokens, and directory names skipped.
            "scan_roots": (),
            "skip_dirs": None,
        },
        "media_variants": {"dir": "_v", "quality": 82, "max_age": 31536000, "max_bytes_per_pixel": None, "min_quality": 40, "soften_radius": 0, "source_hook": None},
        # Class or id names (a trailing "*" makes a prefix) that only script adds, kept by the inline CSS purge.
        "purge_safelist": (),
        # Class prefixes of components hidden at first paint (a drawer, a search panel): their rules load later,
        # with the hover and focus rules (css_bundle_inline defer_states).
        "defer_classes": (),
    },
    # keel_web.admin_theme: the staff-panel look for the stock Django admin. See
    # README.md, "Admin theme".
    "admin_theme": {
        # Name in the sidebar, the login page and the tab title. None uses
        # admin.site.site_header.
        "brand_name": None,
        # One short line under the name in the sidebar and on the login panel.
        "tagline": "",
        # Static path of the logo shown beside the name; None draws the initials.
        "logo": None,
        # Draw the logo as a circle (a portrait or an avatar).
        "logo_round": False,
        # Static path of the tab icon.
        "favicon": None,
        # Static paths of host stylesheets loaded after the theme: fonts and the
        # token overrides that give the panel the host's colours and type.
        "stylesheets": (),
        # Icon names (keel_icons) per "app_label.model_name" or per "app_label".
        "model_icons": {},
        # Extra sidebar links under Dashboard: ({"label", "url", "icon"}, ...),
        # where url is a path or a URL name.
        "nav_links": (),
        # Login page copy.
        "login_title": "Sign in",
        "login_text": "Enter your username and password to reach the panel.",
        # "auto" follows the system; "light" or "dark" fixes the first visit.
        "default_theme": "auto",
        # True draws every Django admin page inside the staff panel's own chrome
        # (keel_web.admin_shell): its sidebar (KEEL_WEB["admin_shell"]["nav"]), its
        # top bar, its stylesheets and its light/dark switch, so the panel has one
        # layout whichever package drew the page. The admin's own sidebar, top bar
        # and theme switch step aside. Needs keel_web.admin_shell and
        # keel_web.client in INSTALLED_APPS.
        "panel_shell": False,
    },
    "admin_shell": {
        "brand_name": "",
        "logo": None,
        "logo_round": False,
        "favicon": None,
        "stylesheet": "keel_web_client/css/client.css",
        "stylesheets": (),
        "home_url": "admin_shell:dashboard",
        "logout_url": "account_logout",
        "profile_url": "client:profile",
        "client_url": "client:dashboard",
        "site_url": "/",
        "nav": None,
        "dashboard_cards": (),
        "dashboard_panels": (),
        "login_title": "Sign in",
        "login_text": "Enter your username and password to reach the panel.",
        "signup": False,
        "join_title": "Join",
        "join_text": "Sign in, or create an account.",
        "signup_per_hour": 5,
    },
}


def frontend_setting(key):
    """Return ``KEEL_WEB["frontend"][key]``, a nested dict merged over its defaults."""
    configured = getattr(settings, "KEEL_WEB", {}).get("frontend", {}) or {}
    default = _DEFAULTS["frontend"][key]
    value = configured.get(key, default)
    if isinstance(default, dict) and isinstance(value, dict) and value is not default:
        return {**default, **value}
    return value


def antispam_setting(key):
    """Return ``KEEL_WEB["antispam"][key]``, a nested dict merged over its defaults."""
    configured = getattr(settings, "KEEL_WEB", {}).get("antispam", {}) or {}
    default = _DEFAULTS["antispam"][key]
    value = configured.get(key, default)
    if isinstance(default, dict) and isinstance(value, dict) and value is not default:
        return {**default, **value}
    return value


def admin_theme_setting(key):
    """Return ``KEEL_WEB["admin_theme"][key]`` or its package default."""
    configured = getattr(settings, "KEEL_WEB", {}).get("admin_theme", {}) or {}
    return configured.get(key, _DEFAULTS["admin_theme"][key])


def web_setting(key):
    """Return ``KEEL_WEB[key]`` or the package default for that key."""
    return getattr(settings, "KEEL_WEB", {}).get(key, _DEFAULTS[key])


def image_gen_setting(key):
    """Return ``KEEL_WEB["image_gen"][key]`` or its package default."""
    configured = getattr(settings, "KEEL_WEB", {}).get("image_gen", {}) or {}
    return configured.get(key, _DEFAULTS["image_gen"][key])


def anonymous_page_cache_setting(key):
    """Return ``KEEL_WEB["anonymous_page_cache"][key]`` or its package default."""
    configured = getattr(settings, "KEEL_WEB", {}).get("anonymous_page_cache", {}) or {}
    return configured.get(key, _DEFAULTS["anonymous_page_cache"][key])


def api_guard_setting(key):
    """Return ``KEEL_WEB["api_guard"][key]`` or its package default."""
    configured = getattr(settings, "KEEL_WEB", {}).get("api_guard", {}) or {}
    return configured.get(key, _DEFAULTS["api_guard"][key])


def geo_block_setting(key):
    """Return ``KEEL_WEB["geo_block"][key]`` or its package default."""
    configured = getattr(settings, "KEEL_WEB", {}).get("geo_block", {}) or {}
    return configured.get(key, _DEFAULTS["geo_block"][key])


def call_hook(dotted, *args, default=None, **kwargs):
    """Resolve a dotted-path hook and call it, returning ``default`` on any failure.

    Hooks are the config-contract seam: the host supplies domain behaviour (a
    lead recorder, an API-key resolver) without keel-web importing host code.
    """
    if not dotted:
        return default
    try:
        return import_string(dotted)(*args, **kwargs)
    except Exception:
        return default


def admin_shell_setting(key):
    """Return ``KEEL_WEB["admin_shell"][key]`` or its package default."""
    configured = getattr(settings, "KEEL_WEB", {}).get("admin_shell", {}) or {}
    return configured.get(key, _DEFAULTS["admin_shell"][key])

"""CSS bundles: one stylesheet request where a page used to link one per file.

Every ``<link rel="stylesheet">`` in ``<head>`` holds the first paint until it lands, and
on a phone connection each one costs a round trip whatever its size. A site that keeps
its CSS authored per concern (tokens, reset, shell, chrome, components, a page sheet)
therefore pays for its own tidiness on every visit. Lighthouse reports it as
"Render-blocking requests".

A host declares its bundles once, in ``KEEL_WEB["frontend"]["css_bundles"]``, as a name
mapped to an ordered list of static paths. ``manage.py build_frontend_assets``
concatenates each into ``<output_dir>/<bundle_dir>/<name>.css`` before ``collectstatic``
hashes it, and ``{% css_bundle "<name>" %}`` links it. The sources stay separate on disk.

**When a bundle is used.** Only with ``KEEL_WEB["frontend"]["enabled"]`` on and the
bundle file present. Otherwise the tag links each source on its own, exactly as the
page did before, so a local run, the test runner and a build that skipped the step all
still render a styled page. Hosts normally turn it on only in an image that ran the
build.

**Relative ``url()`` targets** are rewritten from each source's directory to the
bundle's, so fonts and images keep resolving and the manifest storage still hashes
them. Absolute paths, full URLs and ``data:`` URIs are left as written.

**Minified.** A built bundle has its comments and needless whitespace removed
(``minify_css``), which Lighthouse otherwise reports as "Minify CSS". Strings are never
touched, and no space next to a parenthesis is removed (``and (`` in a media query
needs it).

**Inlined (``{% css_bundle_inline %}``).** Even one stylesheet holds the first paint for a
round trip, and Lighthouse's "Render-blocking requests" and "Network dependency tree"
report it. A small site can write the built bundle into a ``<style>`` element instead;
``inline_css`` gives its text with every relative ``url()`` turned into the hashed static
URL, so the fonts it names still resolve from the page.
"""

from __future__ import annotations

import posixpath
import re
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles import finders
from django.templatetags.static import static
from django.core.exceptions import ImproperlyConfigured

from ..config import frontend_setting

_URL_RE = re.compile(r"""url\(\s*(?P<quote>['"]?)(?P<target>[^'")]+)(?P=quote)\s*\)""")
_ABSOLUTE = ("data:", "http://", "https://", "//", "/", "#")


def declared() -> dict[str, tuple[str, ...]]:
    return {name: tuple(paths) for name, paths in (frontend_setting("css_bundles") or {}).items()}


def sources(name: str) -> tuple[str, ...]:
    bundles = declared()
    if name not in bundles:
        raise KeyError(f"unknown CSS bundle {name!r}: declare it in KEEL_WEB['frontend']['css_bundles']")
    return bundles[name]


def static_path(name: str) -> str:
    return f"{frontend_setting('bundle_dir')}/{name}.css"


def later_path(name: str) -> str:
    """The bundle's interaction rules (hover, focus, press), written beside it for ``defer_states``."""
    return f"{frontend_setting('bundle_dir')}/{name}.later.css"


def output_root() -> Path | None:
    configured = frontend_setting("output_dir")
    return Path(configured) if configured else None


def is_generated(path: str) -> bool:
    """A static path this package writes itself (a bundle, or the icon subset)."""
    return path.startswith(f"{frontend_setting('bundle_dir')}/")


def is_built(name: str) -> bool:
    root = output_root()
    return bool(root and (root / static_path(name)).is_file())


def use_bundle(name: str) -> bool:
    return bool(frontend_setting("enabled")) and is_built(name)


def find_source(path: str) -> Path | None:
    root = output_root()
    if root and is_generated(path) and (root / path).is_file():
        return root / path
    found = finders.find(path)
    return Path(found) if found else None


def missing_sources() -> list[str]:
    """``bundle: path`` for every declared source that does not resolve.

    Generated paths are skipped: they only exist once the build has run.
    """
    return [
        f"{name}: {path}"
        for name, paths in declared().items()
        for path in paths
        if not is_generated(path) and find_source(path) is None
    ]


def rebase_urls(css: str, source_path: str, bundle_path: str) -> str:
    source_dir = posixpath.dirname(source_path)
    bundle_dir = posixpath.dirname(bundle_path)

    def replace(match: re.Match[str]) -> str:
        target = match.group("target").strip()
        if target.startswith(_ABSOLUTE):
            return match.group(0)
        resolved = posixpath.normpath(posixpath.join(source_dir, target))
        return f"url('{posixpath.relpath(resolved, bundle_dir)}')"

    return _URL_RE.sub(replace, css)


_STRING_OR_COMMENT = re.compile(r"""("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|/\*.*?\*/""", re.S)
_STRING = re.compile(r"""("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')""", re.S)


def _squeeze(text: str) -> str:
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s*([{};,>])\s*", r"\1", text)
    text = re.sub(r":\s+", ":", text)
    return text.replace(";}", "}")


def minify_css(css: str) -> str:
    """``css`` without comments or needless whitespace; strings are kept exactly."""
    css = _STRING_OR_COMMENT.sub(lambda m: m.group(1) or "", css)
    parts = _STRING.split(css)
    return "".join(part if i % 2 else _squeeze(part) for i, part in enumerate(parts)).strip() + "\n"


def render(name: str) -> str:
    parts, missing = [], []
    for path in sources(name):
        found = find_source(path)
        if found is None:
            missing.append(path)
            continue
        css = found.read_text(encoding="utf-8")
        parts.append(rebase_urls(css, path, static_path(name)))
    if missing:
        raise FileNotFoundError(f"CSS bundle {name!r}: sources not found: {', '.join(missing)}")
    return minify_css("\n".join(parts))


_INLINE: dict[str, str] = {}


def absolute_urls(css: str, path: str) -> str:
    """``css``, read from the static file ``path``, with each relative ``url()`` turned into its hashed static URL
    and every ``</`` escaped, ready for a ``<style>`` element."""
    base_dir = posixpath.dirname(path)

    def absolute(match: re.Match[str]) -> str:
        target = match.group("target").strip()
        if target.startswith(_ABSOLUTE):
            return match.group(0)
        cut = min((i for i in (target.find("?"), target.find("#")) if i >= 0), default=len(target))
        resolved = posixpath.normpath(posixpath.join(base_dir, target[:cut]))
        try:
            url = static(resolved)
        except ValueError:
            # Not in the manifest (a file collectstatic never saw): the plain static URL still resolves.
            url = settings.STATIC_URL + resolved
        return f"url('{url}{target[cut:]}')"

    # A "</style" inside the text would end the element early.
    return _URL_RE.sub(absolute, css).replace("</", "<\\/")


def inline_css(name: str, first_only: bool = False) -> str:
    """The built bundle's text for a ``<style>`` element: each relative ``url()`` becomes its hashed static URL.
    With ``first_only`` the interaction rules (``purge.split_states``) are left out: they load from ``later_path``.
    Read once per process outside DEBUG."""
    key = f"{name}:{first_only}"
    if key in _INLINE and not settings.DEBUG:
        return _INLINE[key]
    path = static_path(name)
    css = (output_root() / path).read_text(encoding="utf-8")
    if first_only:
        from .purge import split_states

        css = split_states(css)[0]
    css = absolute_urls(css, path)
    _INLINE[key] = css
    return css


def inline_static_css(paths: tuple[str, ...] | list[str]) -> str:
    """Several static stylesheets (``path`` as given to ``{% static %}``) as one minified text for a ``<style>``
    element, in the order given, each relative ``url()`` made absolute. Read once per process outside DEBUG.
    A path no finder knows raises ``FileNotFoundError``."""
    key = "static:" + "|".join(paths)
    if key in _INLINE and not settings.DEBUG:
        return _INLINE[key]
    parts = []
    for path in paths:
        found = find_source(path)
        if found is None:
            raise FileNotFoundError(f"inline_static_styles: no static file {path!r}")
        parts.append(absolute_urls(found.read_text(encoding="utf-8"), path))
    css = minify_css("\n".join(parts)).strip()
    _INLINE[key] = css
    return css


def build_all() -> list[tuple[str, int]]:
    """Write every declared bundle; remove bundle files no longer declared."""
    root = output_root()
    if root is None:
        raise ImproperlyConfigured("KEEL_WEB['frontend']['output_dir'] must name a static directory to build into.")
    out = root / frontend_setting("bundle_dir")
    out.mkdir(parents=True, exist_ok=True)
    written = []
    from .purge import split_states

    for name in declared():
        css = render(name)
        (out / f"{name}.css").write_text(css, encoding="utf-8")
        (out / f"{name}.later.css").write_text(split_states(css)[1] + "\n", encoding="utf-8")
        written.append((name, len(css.encode("utf-8"))))
    keep = {f"{name}.css" for name in declared()} | {f"{name}.later.css" for name in declared()}
    for stale in out.glob("*.css"):
        if stale.name not in keep:
            stale.unlink()
    return written

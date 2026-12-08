"""Trim an inlined stylesheet to the rules the page can use.

**Why.** ``{% css_bundle_inline %}`` writes a whole bundle into every page, and one bundle serves many page types,
so most of its rules match nothing on a given page. Lighthouse counts an inline ``<style>`` at its full text size
and reports "Reduce unused CSS" once that dead weight passes 10 KB. ``PurgeInlineCssMiddleware`` rewrites each
``<style data-keel-purge>`` of an HTML response to the rules whose selectors can match the page.

**The test is deliberately loose.** A selector is kept when every class, id and element name it *requires* appears somewhere
in the page's markup (``html`` and ``body`` always count as present). Attribute selectors, pseudo-classes and
pseudo-elements are never required. Inside ``:is()`` and ``:where()`` one alternative must fit; nothing inside
``:not()`` or ``:has()`` is required. So a hover
rule, a dark-theme rule keyed on an attribute value or an ``[aria-expanded="true"]`` state all stay; only a rule for
a component that is not on the page goes. A class that only script adds is never in the markup: list it in
``KEEL_WEB["frontend"]["purge_safelist"]`` (a class or id name, or a prefix ending in ``*``).

``@media``, ``@supports``, ``@layer`` and ``@container`` blocks are trimmed inside and dropped when empty. Every
other at-rule (``@font-face``, ``@keyframes``, ``@property``, ``@import``) is kept as written.

Expects minified CSS (what ``bundles.render`` writes): no comments.
"""

from __future__ import annotations

import re

from django.utils.functional import cached_property

from ..config import frontend_setting

_STYLE = re.compile(r"<style data-keel-purge>(.*?)</style>", re.S)
_CLASS_ATTR = re.compile(r"""\bclass\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.I)
_ID_ATTR = re.compile(r"""\bid\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.I)
_FUNCTIONAL = re.compile(r":(?:not|is|where|has|matches|-webkit-any|-moz-any)\(")
_NAME = re.compile(r"([.#])((?:-?[_a-zA-Z -￿]|\\.)(?:[-_a-zA-Z0-9 -￿]|\\.)*)")
_GROUPING = ("@media", "@supports", "@layer", "@container")
_TAG_OPEN = re.compile(r"<([a-zA-Z][a-zA-Z0-9-]*)")
_SELECTOR_TAG = re.compile(r"(?:^|[\s>+~])([a-zA-Z][a-zA-Z0-9-]*)")
_ALWAYS_TAGS = {"html", "body", "head"}
_STATES = (":hover", ":focus", ":active")


class _Page:
    def __init__(self, html: str, safelist):
        self.html = html
        self.exact = {name for name in safelist if not name.endswith("*")}
        self.prefixes = tuple(name[:-1] for name in safelist if name.endswith("*"))

    @cached_property
    def classes(self) -> set[str]:
        found = set()
        for match in _CLASS_ATTR.finditer(self.html):
            found.update((match.group(1) or match.group(2) or "").split())
        return found

    @cached_property
    def tags(self) -> set[str]:
        return {name.lower() for name in _TAG_OPEN.findall(self.html)}

    @cached_property
    def ids(self) -> set[str]:
        return {(m.group(1) or m.group(2) or "").strip() for m in _ID_ATTR.finditer(self.html)}

    def has(self, kind: str, name: str) -> bool:
        if name in self.exact or (self.prefixes and name.startswith(self.prefixes)):
            return True
        return name in (self.classes if kind == "." else self.ids)


def _strip_functional(selector: str) -> str:
    """The selector without the contents of any functional pseudo-class."""
    out, i = [], 0
    while True:
        match = _FUNCTIONAL.search(selector, i)
        if not match:
            out.append(selector[i:])
            return "".join(out)
        out.append(selector[i:match.start()])
        depth, j = 1, match.end()
        while j < len(selector) and depth:
            depth += {"(": 1, ")": -1}.get(selector[j], 0)
            j += 1
        i = j


def _strip_attributes(selector: str) -> str:
    return re.sub(r"\[[^\]]*\]", "", selector)


def _split_selectors(text: str) -> list[str]:
    parts, depth, start = [], 0, 0
    for i, char in enumerate(text):
        if char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    return parts


_ANY_OF = re.compile(r":(?:is|where|matches|-webkit-any|-moz-any)\(")


def _alternatives_fit(selector: str, page: _Page) -> bool:
    """Every ``:is()``/``:where()`` list in ``selector`` has at least one alternative that can match the page."""
    for match in _ANY_OF.finditer(selector):
        depth, j = 1, match.end()
        while j < len(selector) and depth:
            depth += {"(": 1, ")": -1}.get(selector[j], 0)
            j += 1
        inner = selector[match.end():j - 1]
        if not any(_selector_fits(option, page) for option in _split_selectors(inner)):
            return False
    return True


def _selector_fits(selector: str, page: _Page) -> bool:
    if not _alternatives_fit(selector, page):
        return False
    bare = _strip_attributes(_strip_functional(selector)).strip()
    if not all(page.has(kind, name.replace("\\", "")) for kind, name in _NAME.findall(bare)):
        return False
    return all(tag.lower() in page.tags or tag.lower() in _ALWAYS_TAGS for tag in _SELECTOR_TAG.findall(bare))


def _block_end(css: str, open_brace: int) -> int:
    """Index just past the ``}`` that closes the ``{`` at ``open_brace``; strings are skipped."""
    depth, i, quote = 0, open_brace, ""
    while i < len(css):
        char = css[i]
        if quote:
            if char == "\\":
                i += 1
            elif char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return len(css)


def _purge(css: str, page: _Page) -> str:
    out, i = [], 0
    while i < len(css):
        brace = css.find("{", i)
        semicolon = css.find(";", i)
        if brace < 0:
            out.append(css[i:])
            break
        if css[i] == "@" and 0 <= semicolon < brace:
            out.append(css[i:semicolon + 1])  # @import, @charset, @layer a,b;
            i = semicolon + 1
            continue
        prelude = css[i:brace]
        end = _block_end(css, brace)
        body = css[brace + 1:end - 1]
        if prelude.startswith(_GROUPING):
            inner = _purge(body, page)
            if inner.strip():
                out.append(f"{prelude}{{{inner}}}")
        elif prelude.startswith("@"):
            out.append(css[i:end])
        else:
            kept = [s for s in _split_selectors(prelude) if _selector_fits(s, page)]
            if kept:
                out.append(f"{','.join(kept)}{{{body}}}")
        i = end
    return "".join(out)


def _is_state(selector: str) -> bool:
    return any(state in selector for state in _STATES)


def _is_deferred(selector: str, prefixes: tuple[str, ...]) -> bool:
    """The selector styles a component hidden at first paint (its class starts with one of ``prefixes``)."""
    if not prefixes:
        return False
    return any(kind == "." and name.startswith(prefixes) for kind, name in _NAME.findall(_strip_functional(selector)))


def _split(css: str, prefixes: tuple[str, ...] = ()) -> tuple[str, str]:
    now, later, i = [], [], 0
    while i < len(css):
        brace = css.find("{", i)
        semicolon = css.find(";", i)
        if brace < 0:
            now.append(css[i:])
            break
        if css[i] == "@" and 0 <= semicolon < brace:
            now.append(css[i:semicolon + 1])
            i = semicolon + 1
            continue
        prelude = css[i:brace]
        end = _block_end(css, brace)
        body = css[brace + 1:end - 1]
        if prelude.replace(" ", "").startswith("@media(hover:hover)"):
            later.append(css[i:end])
        elif prelude.startswith(_GROUPING):
            inner_now, inner_later = _split(body, prefixes)
            if inner_now.strip():
                now.append(f"{prelude}{{{inner_now}}}")
            if inner_later.strip():
                later.append(f"{prelude}{{{inner_later}}}")
        elif not prelude.startswith("@") and all(
            _is_state(s) or _is_deferred(s, prefixes) for s in _split_selectors(prelude)
        ):
            later.append(css[i:end])
        else:
            now.append(css[i:end])
        i = end
    return "".join(now), "".join(later)


def split_states(css: str) -> tuple[str, str]:
    """``(first, later)``: the rules a page needs for its first paint, and those that only apply once a reader
    hovers, focuses or presses something (every selector of the rule names ``:hover``, ``:focus*`` or ``:active``,
    or the rule sits in ``@media (hover:hover)``). The second part can load after the page has rendered.

    ``KEEL_WEB["frontend"]["defer_classes"]`` names class prefixes of components that are hidden until a reader opens
    them (a menu drawer, a search panel): rules for those go to the later part too."""
    return _split(css.strip(), tuple(frontend_setting("defer_classes") or ()))


def purge_css(css: str, html: str, safelist=()) -> str:
    """``css`` reduced to the rules whose selectors can match ``html`` (see the module docstring)."""
    return _purge(css.strip(), _Page(html, tuple(safelist)))


def purge_html(html: str) -> str:
    """``html`` with each ``<style data-keel-purge>`` trimmed to the rules the rest of the page can use."""
    if "<style data-keel-purge>" not in html:
        return html
    markup = _STYLE.sub("", html)
    safelist = frontend_setting("purge_safelist") or ()
    return _STYLE.sub(lambda m: f"<style data-keel-purge>{purge_css(m.group(1), markup, safelist)}</style>", html)


class PurgeInlineCssMiddleware:
    """Trim every ``<style data-keel-purge>`` of an HTML response (``{% css_bundle_inline name purge=True %}``).

    Sits inside any page cache, so a stored page is stored trimmed and the work is done once per render."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if (
            not getattr(response, "streaming", False)
            and response.get("Content-Type", "").startswith("text/html")
            and not response.get("Content-Encoding")
        ):
            text = response.content.decode(response.charset or "utf-8")
            if "<style data-keel-purge>" in text:
                response.content = purge_html(text).encode(response.charset or "utf-8")
                if response.has_header("Content-Length"):
                    response["Content-Length"] = str(len(response.content))
        return response

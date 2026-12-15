"""Template tags for keel_web.frontend.

    {% load keel_frontend %}
    {% css_bundle "site" %}                      one <link>, or one per source when unbuilt
    {% css_bundle_inline "site" %}               the built bundle in a <style>, else the links above
    {% css_bundle_inline "site" purge=True %}    the same, trimmed per page by PurgeInlineCssMiddleware
    {% inline_static_script "site/theme.js" %}   a small static script written into the page
    {% inline_static_styles paths %}             static stylesheets written into one <style>
    {% icon_font_preload %}                      preload for the solid icon font in use
    {% media_img url 48 48 class="logo" alt="" %}  <img> with WebP src + 1x/2x srcset
"""

from __future__ import annotations

import posixpath

from django import template
from django.conf import settings
from django.contrib.staticfiles import finders
from django.templatetags.static import static
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from ...config import frontend_setting
from .. import bundles, icons, images

register = template.Library()


def _link(href: str) -> str:
    return format_html('<link rel="stylesheet" href="{}">', href)


def _icon_subset_path(filename: str) -> str:
    return f"{frontend_setting('bundle_dir')}/{icons.SUBSET_DIR}/{filename}"


def _subset_ready(path: str) -> bool:
    return bool(frontend_setting("enabled")) and bundles.find_source(path) is not None


@register.simple_tag
def css_bundle(name):
    """The stylesheet link(s) for bundle ``name``; see ``keel_web.frontend.bundles``."""
    try:
        paths = bundles.sources(name)
    except KeyError as exc:
        raise template.TemplateSyntaxError(str(exc)) from exc
    if bundles.use_bundle(name):
        return _link(static(bundles.static_path(name)))
    links = []
    for path in paths:
        if path == _icon_subset_path(icons.SUBSET_CSS) and not _subset_ready(path):
            path = frontend_setting("icons").get("css")
            if not path:
                continue
        links.append(_link(static(path)))
    return mark_safe("\n".join(links))


@register.simple_tag
def css_bundle_inline(name, purge=False, defer_states=False):
    """The built bundle ``name`` written into a ``<style>`` element, so the first paint waits for no stylesheet
    request; the ``<link>`` tags of ``css_bundle`` when the bundle is not built.

    ``purge=True`` marks the element for ``keel_web.frontend.purge.PurgeInlineCssMiddleware``, which trims it to the
    rules the page can use. ``defer_states=True`` leaves the hover, focus and press rules out of it and links them
    as ``<link rel="stylesheet" media="print" data-keel-deferred>``: a host script sets ``media="all"`` once the page
    has loaded (``document.querySelectorAll("link[data-keel-deferred]")``)."""
    if not bundles.use_bundle(name):
        return css_bundle(name)
    opening = "<style data-keel-purge>" if purge else "<style>"
    html = format_html("{}{}</style>", mark_safe(opening), mark_safe(bundles.inline_css(name, first_only=defer_states)))
    if defer_states:
        html += format_html(
            '<link rel="stylesheet" href="{}" media="print" data-keel-deferred>', static(bundles.later_path(name))
        )
    return html


_SCRIPTS: dict[str, str] = {}


@register.simple_tag
def inline_static_script(path):
    """A small static script (a theme switch that must run before the first paint, say) written into a ``<script>``
    element, so it costs no render-blocking request. Read once per process outside DEBUG."""
    if path not in _SCRIPTS or settings.DEBUG:
        found = finders.find(path)
        if not found:
            raise template.TemplateSyntaxError(f"inline_static_script: no static file {path!r}")
        with open(found, encoding="utf-8") as handle:
            _SCRIPTS[path] = handle.read().strip().replace("</", "<\\/")
    return format_html("<script>{}</script>", mark_safe(_SCRIPTS[path]))


@register.simple_tag
def inline_static_styles(*paths):
    """Static stylesheets written into one ``<style>`` element, in the order given, so a page that needs a few
    small sheets on top of its bundle (the components one article draws, say) waits for no request. Takes paths or
    one list of paths; writes nothing for none. Read once per process outside DEBUG."""
    if len(paths) == 1 and isinstance(paths[0], (list, tuple)):
        paths = tuple(paths[0])
    if not paths:
        return ""
    try:
        css = bundles.inline_static_css(paths)
    except FileNotFoundError as exc:
        raise template.TemplateSyntaxError(str(exc)) from exc
    return format_html("<style>{}</style>", mark_safe(css))


@register.simple_tag
def icon_font_preload(stem="fa-solid-900"):
    """Preload the icon font the first screen draws with: the subset when built, else stock."""
    subset = _icon_subset_path(f"{stem}.subset.woff2")
    if _subset_ready(subset):
        href = static(subset)
    else:
        stock = frontend_setting("icons").get("css")
        if not stock:
            return ""
        href = static(posixpath.normpath(posixpath.join(posixpath.dirname(stock), "../webfonts", f"{stem}.woff2")))
    return format_html('<link rel="preload" href="{}" as="font" type="font/woff2" crossorigin>', href)


@register.simple_tag
def media_img(src, width, height, **attrs):
    """An ``<img>`` drawn in a ``width`` x ``height`` box, with WebP variants for media files.

    Every other keyword becomes an attribute: ``True`` writes a bare attribute, ``False``
    and ``None`` write nothing, and ``data_*``/``aria_*`` names are written with hyphens.
    """
    ordered = {"class": attrs.pop("class", None)}
    ordered.update(images.img_attrs(src or "", width, height))
    for key, value in attrs.items():
        name = key.replace("_", "-") if key.startswith(("data_", "aria_")) else key
        ordered[name] = value
    parts = []
    for key, value in ordered.items():
        if value is None or value is False:
            continue
        parts.append(format_html(" {}", key) if value is True else format_html(' {}="{}"', key, value))
    return format_html("<img{}>", mark_safe("".join(parts)))

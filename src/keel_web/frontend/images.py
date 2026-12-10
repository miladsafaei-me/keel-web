"""Responsive WebP variants of media images, made once and cached for a year.

A logo uploaded at 512 px and drawn in a 48 px box costs every visitor the difference,
and a PNG costs more than the same pixels as WebP. Lighthouse reports both under
"Improve image delivery". ``{% media_img %}`` fixes it at the one place an ``<img>`` is
written: given the box it will be drawn in, it serves a WebP at that width and at twice
that width (``srcset`` 1x/2x), keeping the ``width``/``height`` that reserve the box.

**Where variants live.** Beside the source, under a ``_v/`` directory, named
``<stem>.<signature>.<width>w.webp``. The signature is taken from the source's size and
modification time, so replacing a file produces new names and a variant can be served
with an immutable one-year lifetime (``cache_control_for``). A variant is made on first
use and written atomically, so two workers rendering the same page cannot leave half a
file. No upscaling: a source narrower than the requested width keeps its own width.

**Byte budget.** With ``max_bytes_per_pixel`` set in ``media_variants``, a variant is encoded at the
configured quality only when it fits; a heavier one is encoded at a lower quality, never below ``min_quality``
and, when even that is too heavy, softened by a slight blur up to ``soften_radius`` (``_fitting_encoding``). The
budget, the floor and the radius are part of the signature, so changing any of them renames every variant.

**Ratio crops.** ``crop_variant_url(url, width, ratio)`` cuts the largest centred
``ratio`` box out of the source and serves it at ``width`` (``<stem>.<signature>.<w>x<h>.webp``),
for the 16:9, 4:3 and 1:1 images an article's structured data names. It never upscales either:
a source too small for ``width`` gives the crop at the size the source allows.

**Source hook.** ``media_variants["source_hook"]``, a dotted path to ``hook(source: Path)``, lets a host make a
variant from another file than the one the URL names and finish it after the crop: it returns ``(path, finish)``,
where ``finish(frame) -> frame`` runs on the cropped and resized frame (or is None), or None to leave the source as
it is. A host that stamps its logo on generated pictures uses it to cut every crop from the clean picture and stamp
the crop, so no crop cuts the logo in half. The hook's ``version`` attribute, when it has one, is part of the
signature, so a new stamp renames every variant it touches.

**What passes through untouched.** Anything that is not a raster file under
``MEDIA_ROOT``: a static asset, an SVG, an external URL, a missing file, or a path that
resolves outside the media root. Those keep their own ``src`` and get no ``srcset``.
"""

from __future__ import annotations

import hashlib
import html as html_lib
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from django.conf import settings

from ..config import frontend_setting

RASTER_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp"})
DENSITIES = (1, 2)


def _source(url: str) -> tuple[Path, Path] | None:
    media_url = settings.MEDIA_URL or ""
    path = urlsplit(url or "").path
    if not media_url or not path.startswith(media_url):
        return None
    root = Path(settings.MEDIA_ROOT).resolve()
    candidate = (root / unquote(path[len(media_url):])).resolve()
    if root not in candidate.parents or candidate.suffix.lower() not in RASTER_SUFFIXES:
        return None
    return (root, candidate) if candidate.is_file() else None


def _target(url: str, suffix: str):
    """(media root, source, variant path, quality) for a media raster, else None."""
    found = _source(url)
    if found is None:
        return None
    root, source = found
    conf = frontend_setting("media_variants")
    stat = source.stat()
    budget = conf.get("max_bytes_per_pixel")
    key = f"{stat.st_size}:{stat.st_mtime_ns}:{conf['quality']}"
    if budget:
        key += f":{budget}:{conf.get('min_quality', 40)}:{conf.get('soften_radius', 0)}"
    hook = _source_hook()
    if hook is not None:
        key += f":hook:{getattr(hook, 'version', '')}"
    signature = hashlib.sha1(key.encode()).hexdigest()[:10]
    return root, source, source.parent / conf["dir"] / f"{source.stem}.{signature}.{suffix}.webp", conf["quality"]


def variant_url(url: str, width: int) -> str | None:
    found = _target(url, f"{width}w")
    if found is None:
        return None
    root, source, target, quality = found
    if not target.is_file() and not _render(source, target, width, quality):
        return None
    return settings.MEDIA_URL + quote(target.relative_to(root).as_posix())


def crop_size(source_size: tuple[int, int], width: int, ratio: tuple[int, int]) -> tuple[int, int]:
    """The size of the ``ratio`` crop at ``width``, or smaller when the source cannot fill it."""
    rw, rh = ratio
    box_w = min(source_size[0], source_size[1] * rw // rh)
    out_w = min(width, box_w)
    return out_w, max(1, round(out_w * rh / rw))


def crop_variant_url(url: str, width: int, ratio: tuple[int, int]) -> dict | None:
    """``{"url", "width", "height"}`` of a centred ``ratio`` crop at ``width``, made once; None for a non-media URL."""
    found = _target(url, f"{width}w{ratio[0]}x{ratio[1]}")
    if found is None:
        return None
    root, source, target, quality = found
    if not target.is_file() and not _render(source, target, width, quality, ratio=ratio):
        return None
    try:
        from PIL import Image

        with Image.open(target) as image:
            size = image.size
    except Exception:
        return None
    return {"url": settings.MEDIA_URL + quote(target.relative_to(root).as_posix()), "width": size[0], "height": size[1]}


def _source_hook():
    path = frontend_setting("media_variants").get("source_hook")
    if not path:
        return None
    from django.utils.module_loading import import_string

    return import_string(path) if isinstance(path, str) else path


def _render(source: Path, target: Path, width: int, quality: int, ratio: tuple[int, int] | None = None) -> bool:
    tmp = None
    try:
        from PIL import Image

        finish = None
        hook = _source_hook()
        swap = hook(source) if hook is not None else None
        if swap:
            source, finish = swap
        with Image.open(source) as image:
            image.load()
            has_alpha = image.mode in ("RGBA", "LA", "P") or "transparency" in image.info
            frame = image.convert("RGBA" if has_alpha else "RGB")
        if ratio:
            rw, rh = ratio
            box_w = min(frame.width, frame.height * rw // rh)
            box_h = min(frame.height, round(box_w * rh / rw))
            left, top = (frame.width - box_w) // 2, (frame.height - box_h) // 2
            frame = frame.crop((left, top, left + box_w, top + box_h))
        if frame.width > width:
            frame = frame.resize((width, max(1, round(frame.height * width / frame.width))), Image.LANCZOS)
        if finish is not None:
            frame = finish(frame)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
        os.close(fd)
        frame, quality = _fitting_encoding(frame, quality)
        frame.save(tmp, "WEBP", quality=quality, method=6)
        # mkstemp creates the file owner-only (0600). A variant is a public file that the web server (nginx, a
        # different user) reads straight from MEDIA_ROOT, so it gets the mode an upload gets.
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)
        return True
    except Exception:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)
        return False


def _fitting_encoding(frame, quality: int):
    """``(frame, quality)`` to write: ``frame`` at ``quality``, or a lighter encoding that fits the byte budget.

    With ``media_variants["max_bytes_per_pixel"]`` set, a detailed photo that would come out heavier than that many
    bytes per pixel is tried again in steps of ten, down to ``min_quality``. Lighthouse's "Improve image delivery"
    flags a WebP above about 0.17 bytes per pixel. A grainy photo (sensor noise, bokeh) can stay over budget even at
    the floor; it is then softened by a Gaussian blur of up to ``soften_radius`` pixels, which removes the grain the
    encoder spends its bytes on, and the quality ladder runs again from the top. The trials use the fast encoder;
    the file is then written with the slow one, which only comes out smaller.
    """
    conf = frontend_setting("media_variants")
    budget = conf.get("max_bytes_per_pixel")
    if not budget:
        return frame, quality
    import io

    from PIL import ImageFilter

    limit = budget * frame.width * frame.height
    floor = conf.get("min_quality", 40)
    radius = conf.get("soften_radius", 0)
    softenings = [0] + ([radius / 2, radius] if radius else [])
    candidate = (frame, floor)
    for blur in softenings:
        source = frame.filter(ImageFilter.GaussianBlur(blur)) if blur else frame
        step = quality
        while True:
            buffer = io.BytesIO()
            source.save(buffer, "WEBP", quality=step, method=2)
            candidate = (source, step)
            if buffer.tell() <= limit:
                return candidate
            if step <= floor:
                break
            step = max(floor, step - 10)
    return candidate


def img_attrs(url: str, width, height) -> dict:
    """``src``/``srcset``/``width``/``height`` for an image drawn in a ``width`` box."""
    attrs = {"src": url, "width": width, "height": height}
    try:
        box = int(width)
    except (TypeError, ValueError):
        return attrs
    variants = [(density, variant_url(url, box * density)) for density in DENSITIES]
    if all(found for _, found in variants):
        attrs["src"] = variants[0][1]
        attrs["srcset"] = ", ".join(f"{found} {density}x" for density, found in variants)
    return attrs


def is_variant(path: str) -> bool:
    return f"/{frontend_setting('media_variants')['dir']}/" in f"/{path.lstrip('/')}"


def cache_control_for(path: str, default: str) -> str:
    """An immutable year for a variant (its name changes with its source), else ``default``."""
    if is_variant(path):
        return f"public, max-age={frontend_setting('media_variants')['max_age']}, immutable"
    return default


_IMG_TAG = re.compile(r"<img\b([^>]*?)\s*/?>", re.IGNORECASE)
_ATTR = re.compile(r'([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*("[^"]*"|\'[^\']*\')')


def _source_size(url: str) -> tuple[int, int] | None:
    found = _source(url)
    if found is None:
        return None
    try:
        from PIL import Image

        with Image.open(found[1]) as image:
            return image.size
    except Exception:
        return None


def sized_images_html(body: str, box_width: int) -> str:
    """Every ``<img>`` of a rendered body made layout-stable and light.

    A body picture written by an editor or a pipeline has no ``width``/``height``, so the text
    under it jumps when it loads (CLS), and it downloads at full size. For each media raster this
    adds the source's ``width``/``height`` (the box ratio), a WebP ``srcset`` at ``box_width`` and
    twice it, ``loading="lazy"`` and ``decoding="async"``. Attributes already present win; any
    other image passes through with only the lazy loading added.
    """
    def fix(match: re.Match) -> str:
        raw = match.group(1)
        attrs = {name.lower(): html_lib.unescape(value[1:-1]) for name, value in _ATTR.findall(raw)}
        src = attrs.get("src", "")
        extra: dict[str, str] = {}
        size = _source_size(src) if src else None
        if size and "width" not in attrs and "height" not in attrs:
            extra["width"], extra["height"] = str(size[0]), str(size[1])
        if size and "srcset" not in attrs:
            box = min(box_width, size[0])
            variants = [(density, variant_url(src, box * density)) for density in DENSITIES]
            if all(found for _, found in variants):
                extra["src"] = variants[0][1]
                extra["srcset"] = ", ".join(f"{found} {density}x" for density, found in variants)
        attrs.setdefault("loading", "lazy")
        attrs.setdefault("decoding", "async")
        attrs.update(extra)
        attrs.setdefault("alt", "")
        return "<img " + " ".join(f'{name}="{html_lib.escape(value, quote=True)}"' for name, value in attrs.items()) + ">"

    return _IMG_TAG.sub(fix, body or "")

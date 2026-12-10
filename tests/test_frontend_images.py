"""Tests for keel_web.frontend.images and {% media_img %}.

Run: DJANGO_SETTINGS_MODULE=tests.settings python -m django test tests.test_frontend_images
"""
import os
import tempfile
from pathlib import Path

from django.template import Context, Template
from django.test import SimpleTestCase, override_settings
from PIL import Image

from keel_web.frontend import images


class MediaImageTests(SimpleTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.logo = self.root / "logos" / "brand.png"
        self.logo.parent.mkdir()
        Image.new("RGBA", (512, 512), (200, 30, 30, 255)).save(self.logo)
        override = override_settings(MEDIA_ROOT=str(self.root), MEDIA_URL="/media/")
        override.enable()
        self.addCleanup(override.disable)

    def file_for(self, url):
        return self.root / url.removeprefix("/media/")

    def test_a_media_image_gets_webp_at_one_and_two_times_its_box(self):
        attrs = images.img_attrs("/media/logos/brand.png", 48, 48)
        self.assertTrue(attrs["src"].endswith(".48w.webp"))
        one, two = [part.split()[0] for part in attrs["srcset"].split(", ")]
        self.assertTrue(two.endswith(".96w.webp"))
        with Image.open(self.file_for(one)) as small, Image.open(self.file_for(two)) as large:
            self.assertEqual((small.size, large.size), ((48, 48), (96, 96)))

    def test_a_small_source_is_never_upscaled(self):
        Image.new("RGB", (64, 64)).save(self.logo)
        attrs = images.img_attrs("/media/logos/brand.png", 48, 48)
        with Image.open(self.file_for(attrs["srcset"].split(", ")[1].split()[0])) as image:
            self.assertEqual(image.size, (64, 64))

    def test_replacing_the_source_gives_the_variant_a_new_name(self):
        first = images.variant_url("/media/logos/brand.png", 48)
        Image.new("RGB", (300, 300)).save(self.logo)
        os.utime(self.logo, ns=(1, 1))
        self.assertNotEqual(first, images.variant_url("/media/logos/brand.png", 48))

    def test_anything_that_is_not_a_media_raster_passes_through(self):
        for url in ("/static/logo.png", "https://example.com/a.png", "/media/logos/gone.png",
                    "/media/../outside.png", "/media/logos/mark.svg"):
            with self.subTest(url=url):
                self.assertEqual(images.img_attrs(url, 48, 48), {"src": url, "width": 48, "height": 48})

    def test_the_tag_writes_the_box_and_the_attributes_it_was_given(self):
        html = Template(
            '{% load keel_frontend %}{% media_img url 48 48 class="logo" alt="" loading="lazy" data_f="logo" hidden=hide %}'
        ).render(Context({"url": "/media/logos/brand.png", "hide": False}))
        self.assertTrue(html.startswith('<img class="logo" src="/media/logos/_v/brand.'))
        for part in ('srcset="', 'width="48"', 'height="48"', 'alt=""', 'loading="lazy"', 'data-f="logo"'):
            self.assertIn(part, html)
        self.assertNotIn(" hidden", html)

    def test_a_ratio_crop_is_centred_at_its_width_and_never_upscaled(self):
        photo = self.root / "news" / "lead.jpg"
        photo.parent.mkdir()
        Image.new("RGB", (1600, 900), (10, 20, 30)).save(photo)
        wide = images.crop_variant_url("/media/news/lead.jpg", 1200, (16, 9))
        four = images.crop_variant_url("/media/news/lead.jpg", 1200, (4, 3))
        square = images.crop_variant_url("/media/news/lead.jpg", 1200, (1, 1))
        self.assertEqual([(c["width"], c["height"]) for c in (wide, four, square)], [(1200, 675), (1200, 900), (900, 900)])
        with Image.open(self.file_for(square["url"])) as image:
            self.assertEqual(image.size, (900, 900))
        self.assertIsNone(images.crop_variant_url("https://example.com/a.jpg", 1200, (1, 1)))

    def test_body_images_get_their_box_lazy_loading_and_variants(self):
        photo = self.root / "news" / "chart.jpg"
        photo.parent.mkdir()
        Image.new("RGB", (1600, 900)).save(photo)
        body = '<p>Text</p><img src="/media/news/chart.jpg" alt="A chart"><img src="https://example.com/x.png">'
        out = images.sized_images_html(body, 800)
        self.assertIn('width="1600" height="900"', out)
        self.assertIn('loading="lazy"', out)
        self.assertIn(".800w.webp 1x", out)
        self.assertIn('alt="A chart"', out)
        self.assertIn('<img src="https://example.com/x.png" loading="lazy" decoding="async" alt="">', out)

    def test_a_variant_is_cached_for_a_year_and_a_source_is_not(self):
        default = "public, max-age=60"
        self.assertIn("immutable", images.cache_control_for("logos/_v/brand.abc.48w.webp", default))
        self.assertEqual(images.cache_control_for("logos/brand.png", default), default)

    def test_a_byte_budget_lowers_the_quality_of_a_heavy_photo(self):
        import random

        rng = random.Random(7)
        noisy = Image.new("RGB", (400, 300))
        noisy.putdata([(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(400 * 300)])
        noisy.save(self.root / "logos" / "noise.png")
        plain = images.variant_url("/media/logos/noise.png", 400)
        with override_settings(KEEL_WEB={"frontend": {"media_variants": {"max_bytes_per_pixel": 0.5}}}):
            budgeted = images.variant_url("/media/logos/noise.png", 400)
        self.assertNotEqual(plain, budgeted)
        self.assertLess(self.file_for(budgeted).stat().st_size, self.file_for(plain).stat().st_size)

    def test_a_source_hook_crops_another_file_and_finishes_the_crop(self):
        clean = self.root / "logos" / "_clean" / "brand.png"
        clean.parent.mkdir()
        Image.new("RGB", (512, 512), (10, 200, 10)).save(clean)
        seen = []

        def hook(source):
            seen.append(source.name)
            alt = source.parent / "_clean" / source.name
            return (alt, lambda frame: frame.transpose(Image.FLIP_LEFT_RIGHT)) if alt.is_file() else None

        hook.version = "1"
        with override_settings(KEEL_WEB={"frontend": {"media_variants": {"source_hook": hook}}}):
            crop = images.crop_variant_url("/media/logos/brand.png", 100, (1, 1))
        self.assertEqual(seen, ["brand.png"])
        with Image.open(self.file_for(crop["url"])) as made:
            self.assertEqual(made.convert("RGB").getpixel((50, 50))[1] > 150, True)

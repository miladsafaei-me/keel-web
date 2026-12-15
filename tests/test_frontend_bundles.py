"""Tests for keel_web.frontend.bundles and {% css_bundle %}.

Run: DJANGO_SETTINGS_MODULE=tests.settings python -m django test tests.test_frontend_bundles
"""
import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.template import Context, Template, TemplateSyntaxError
from django.test import SimpleTestCase, override_settings

from keel_web.frontend import bundles


class CssBundleTests(SimpleTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.static = Path(tmp.name)
        for path, css in {
            "vendor/fonts/inter.css": "@font-face{src:url(inter.woff2)}",
            "css/base.css": "body{background:url(../img/ground.png)}",
            "css/pages/home.css": ".hero{background:url('/static/abs.png')}",
        }.items():
            (self.static / path).parent.mkdir(parents=True, exist_ok=True)
            (self.static / path).write_text(css)
        self.use({"site": ["vendor/fonts/inter.css", "css/base.css"], "home": ["css/pages/home.css"]})

    def use(self, declared, enabled=True):
        override = override_settings(
            STATICFILES_DIRS=[str(self.static)],
            KEEL_WEB={"frontend": {"enabled": enabled, "output_dir": str(self.static), "css_bundles": declared}},
        )
        override.enable()
        self.addCleanup(override.disable)

    def render(self, text, context=None):
        return Template("{% load keel_frontend %}" + text).render(Context(context or {}))

    def test_relative_urls_are_rebased_onto_the_bundle_directory(self):
        css = bundles.render("site")
        self.assertIn("url('../vendor/fonts/inter.woff2')", css)
        self.assertIn("url('../img/ground.png')", css)

    def test_absolute_urls_are_left_as_written(self):
        self.assertIn("url('/static/abs.png')", bundles.render("home"))

    def test_an_unbuilt_bundle_links_each_source(self):
        html = self.render('{% css_bundle "site" %}')
        self.assertEqual(html.count("<link"), 2)
        self.assertIn('href="/static/vendor/fonts/inter.css"', html)

    def test_a_built_bundle_is_one_link(self):
        bundles.build_all()
        html = self.render('{% css_bundle "site" %}')
        self.assertEqual(html, '<link rel="stylesheet" href="/static/keel_frontend/site.css">')

    def test_a_disabled_frontend_links_sources_even_when_built(self):
        bundles.build_all()
        self.use({"site": ["vendor/fonts/inter.css", "css/base.css"]}, enabled=False)
        self.assertEqual(self.render('{% css_bundle "site" %}').count("<link"), 2)

    def test_an_unknown_bundle_is_a_template_error(self):
        with self.assertRaises(TemplateSyntaxError):
            self.render('{% css_bundle "nope" %}')

    def test_a_missing_source_is_named(self):
        self.use({"broken": ["css/gone.css"]})
        self.assertEqual(bundles.missing_sources(), ["broken: css/gone.css"])

    def test_the_command_builds_every_bundle_and_drops_undeclared_ones(self):
        stale = self.static / "keel_frontend" / "retired.css"
        stale.parent.mkdir(parents=True)
        stale.write_text("")
        call_command("build_frontend_assets", stdout=StringIO())
        self.assertTrue((self.static / "keel_frontend" / "site.css").is_file())
        self.assertTrue((self.static / "keel_frontend" / "home.css").is_file())
        self.assertFalse(stale.exists())

    def test_a_built_bundle_is_minified_and_keeps_strings(self):
        self.use({"min": ["css/min.css"]})
        (self.static / "css" / "min.css").write_text(
            '/* note */\n.a  ,  .b > .c {\n  content : "x  /* y */  z" ;\n}\n'
            "@media screen and (min-width: 40em) { .d { margin: calc(1px + 2px) ; } }\n"
        )
        self.assertEqual(
            bundles.render("min"),
            '.a,.b>.c{content :"x  /* y */  z"}@media screen and (min-width:40em){.d{margin:calc(1px + 2px)}}\n',
        )

    def test_an_inline_bundle_is_a_style_element_with_static_urls(self):
        bundles.build_all()
        html = self.render('{% css_bundle_inline "site" %}')
        self.assertTrue(html.startswith("<style>") and html.endswith("</style>"))
        self.assertIn("url('/static/vendor/fonts/inter.woff2')", html)
        self.assertIn("url('/static/img/ground.png')", html)

    def test_an_unbuilt_inline_bundle_falls_back_to_links(self):
        self.assertEqual(self.render('{% css_bundle_inline "site" %}').count("<link"), 2)

    def test_a_static_script_is_written_into_the_page(self):
        (self.static / "js").mkdir()
        (self.static / "js" / "theme.js").write_text("var a = '</b>';\n")
        self.assertEqual(self.render('{% inline_static_script "js/theme.js" %}'), "<script>var a = '<\\/b>';</script>")

    def test_static_stylesheets_are_written_into_one_style_element(self):
        (self.static / "cp").mkdir()
        (self.static / "cp" / "a.css").write_text(".a {\n  color: red;\n}\n")
        (self.static / "cp" / "b.css").write_text(".b { background: url(../img/ground.png); }\n")
        html = self.render('{% inline_static_styles "cp/a.css" "cp/b.css" %}')
        self.assertTrue(html.startswith("<style>.a{color:red}") and html.endswith("</style>"))
        self.assertIn("url('/static/img/ground.png')", html)

    def test_inline_static_styles_takes_a_list_and_writes_nothing_for_none(self):
        (self.static / "cp").mkdir()
        (self.static / "cp" / "a.css").write_text(".a{color:red}")
        self.assertEqual(self.render("{% inline_static_styles sheets %}", {"sheets": ["cp/a.css"]}), "<style>.a{color:red}</style>")
        self.assertEqual(self.render("{% inline_static_styles sheets %}", {"sheets": []}), "")


class PurgeTests(SimpleTestCase):
    CSS = (
        ":root{--a:1}body{margin:0}.used{color:red}.gone{color:blue}.used,.gone{x:1}"
        '.used:hover,.used:not(.gone){y:1}[data-theme="dark"] .used{z:1}#hero .used{w:1}.js-open{v:1}'
        "@media (min-width:40em){.gone{a:1}.used{b:1}}@media print{.gone{c:1}}"
        "@font-face{font-family:X;src:url(x.woff2)}@keyframes spin{to{transform:rotate(1turn)}}"
        '.used::after{content:"}"}'
    )

    def test_rules_for_absent_components_go_and_the_rest_stay(self):
        from keel_web.frontend.purge import purge_css

        html = '<html data-theme="light"><body><div id="hero" class="used other">x</div></body></html>'
        self.assertEqual(
            purge_css(self.CSS, html, safelist=("js-*",)),
            ":root{--a:1}body{margin:0}.used{color:red}.used{x:1}"
            '.used:hover,.used:not(.gone){y:1}[data-theme="dark"] .used{z:1}#hero .used{w:1}.js-open{v:1}'
            "@media (min-width:40em){.used{b:1}}"
            "@font-face{font-family:X;src:url(x.woff2)}@keyframes spin{to{transform:rotate(1turn)}}"
            '.used::after{content:"}"}',
        )

    def test_the_middleware_trims_only_marked_styles(self):
        from django.http import HttpResponse

        from keel_web.frontend.purge import PurgeInlineCssMiddleware

        page = '<style data-keel-purge>.a{x:1}.b{y:1}</style><style>.b{z:1}</style><p class="a">'
        response = PurgeInlineCssMiddleware(lambda request: HttpResponse(page))(None)
        self.assertEqual(response.content.decode(), '<style data-keel-purge>.a{x:1}</style><style>.b{z:1}</style><p class="a">')


class SplitStatesTests(SimpleTestCase):
    def test_interaction_rules_go_to_the_later_part(self):
        from keel_web.frontend.purge import split_states

        first, later = split_states(
            ".a{x:1}.a:hover{y:1}.a:hover,.b{z:1}.a:focus-visible{w:1}"
            "@media (hover:hover){.a:hover{v:1}}@media (min-width:40em){.a{u:1}.a:active{t:1}}"
        )
        self.assertEqual(first, ".a{x:1}.a:hover,.b{z:1}@media (min-width:40em){.a{u:1}}")
        self.assertEqual(later, ".a:hover{y:1}.a:focus-visible{w:1}@media (hover:hover){.a:hover{v:1}}"
                                "@media (min-width:40em){.a:active{t:1}}")

    def test_hidden_components_named_in_defer_classes_go_later(self):
        from keel_web.frontend.purge import split_states

        with override_settings(KEEL_WEB={"frontend": {"defer_classes": ("drawer",)}}):
            first, later = split_states(".a{x:1}.drawer__panel{y:1}.drawer,.a{z:1}.side-drawer{w:1}")
        self.assertEqual((first, later), (".a{x:1}.drawer,.a{z:1}.side-drawer{w:1}", ".drawer__panel{y:1}"))

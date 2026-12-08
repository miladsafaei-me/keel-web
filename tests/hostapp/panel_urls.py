from django.urls import include, path

from keel_web.panel.views import join

urlpatterns = [
    path("join", join, name="join"),
    path("panel/", include("keel_web.panel.urls")),
    path("panel/newsletter/", include("keel_web.newsletter.urls")),
]


def nav(request):
    from keel_web.newsletter.nav import newsletter_item
    from keel_web.panel.nav import account_section, dashboard_item

    return [{"label": "Overview", "items": [dashboard_item(), newsletter_item()]}, account_section(request)]


def cards(request):
    return [{"label": "Things", "value": 3, "icon": "calendar"}]


def admin_nav(request):
    """A sidebar with plain paths, for the admin drawn inside the panel's chrome (no panel URLconf needed)."""
    return [{"label": "Readers", "items": [
        {"label": "Editor groups", "icon": "users", "url": "/staff-admin/auth/group/",
         "match_prefix": "/staff-admin/auth/group/"},
    ]}]

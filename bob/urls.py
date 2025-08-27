# discord_bob_bot/urls.py (main project URLs)
from django.contrib import admin
from django.urls import path
from . import views


urlpatterns = [
    path("admin/", admin.site.urls),
    # Web interface
    path("", views.dashboard_view, name="dashboard"),
    # API endpoints
    path("api/stats/", views.api_stats_view, name="api_stats"),
    path("api/servers/", views.api_servers_view, name="api_servers"),
    path("api/activities/", views.api_activities_view, name="api_activities"),
    path("api/avatar/", views.api_avatar_view, name="api_avatar"),
    path("api/health/", views.api_health_view, name="api_health"),
    path(
        "api/force-rename/<int:guild_id>/",
        views.api_force_rename_view,
        name="api_force_rename",
    ),
]

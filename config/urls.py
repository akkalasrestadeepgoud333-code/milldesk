from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from mill.login import MillLoginView
from mill.views import protected_media

handler403 = "config.errors.forbidden"
handler404 = "config.errors.not_found"
handler500 = "config.errors.server_error"

admin.site.site_header = "MillDesk Database"
admin.site.site_title = "MillDesk Database"
admin.site.index_title = "All records"

urlpatterns = [
    path("login/", MillLoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("database/", admin.site.urls),
    path("owner/", include("owner.urls")),
    # Uploaded documents are served only to logged-in users (see mill.views.protected_media).
    path("media/<path:path>", protected_media, name="media"),
    path("", include("mill.urls")),
]

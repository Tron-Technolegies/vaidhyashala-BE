from django.contrib import admin
from django.urls import path, include

from accounts.media_views import serve_company_media


urlpatterns = [

    path("admin/", admin.site.urls),

    path(
        "api/media/<path:file_path>",
        serve_company_media,
        name="company_media"
    ),

    path("api/", include("adminApp.urls")),

    path(
        "api/accounts/",
        include("accounts.urls")
    ),

]
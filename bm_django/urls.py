"""Root URL configuration. Delegates everything to the bilingual_manga app."""

from django.urls import include, path

handler404 = "bilingual_manga.views.not_found"

urlpatterns = [
    path("", include("bilingual_manga.urls")),
]

from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("entities", views.EntityViewSet)

urlpatterns = [
    path("search/", views.SearchView.as_view()),
    path("search-index/", views.IndexView.as_view()),
    path("documents/<int:pk>/connections/", views.DocumentConnectionsView.as_view()),
    *router.urls,
]

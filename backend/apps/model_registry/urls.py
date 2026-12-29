from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views
from .streaming import generate

router = SimpleRouter()
router.register("models", views.ModelViewSet)
router.register("model-jobs", views.ModelJobViewSet)
router.register("uploads", views.UploadViewSet)

urlpatterns = [
    path("models/server-files/", views.ServerFilesView.as_view()),
    path("models/<int:pk>/generate/", generate),
    *router.urls,
]

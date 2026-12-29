from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("document-uploads", views.DocumentUploadViewSet, basename="document-upload")
router.register("document-categories", views.CategoryViewSet)
router.register("documents", views.DocumentViewSet)
router.register("knowledge-bases", views.KnowledgeBaseViewSet)

urlpatterns = [path("documents/options/", views.OptionsView.as_view()), *router.urls]

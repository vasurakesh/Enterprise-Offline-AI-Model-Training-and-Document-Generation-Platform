from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView

from apps.accounts.permissions import capability

v1 = [
    path("", include("apps.accounts.urls")),
    path("", include("apps.audit.urls")),
    path("", include("apps.model_registry.urls")),
    path("", include("apps.documents.urls")),
    path("", include("apps.retrieval.urls")),
    path("", include("apps.chat.urls")),
    path("", include("apps.styles.urls")),
    path("", include("apps.monitoring.urls")),
    path("schema/", SpectacularAPIView.as_view(permission_classes=[capability("system.view")])),
]

urlpatterns = [path("api/v1/", include(v1))]

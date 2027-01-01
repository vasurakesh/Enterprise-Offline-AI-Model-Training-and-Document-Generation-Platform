from django.urls import path
from rest_framework.routers import SimpleRouter

from .views import RuleKindsView, StyleCheckView, StyleProfileViewSet, StyleRuleViewSet, TermViewSet
from .writing import write

router = SimpleRouter()
router.register("style-profiles", StyleProfileViewSet)
router.register("style-rules", StyleRuleViewSet)
router.register("terms", TermViewSet)

urlpatterns = [
    path("style-rule-kinds/", RuleKindsView.as_view()),
    path("style-check/", StyleCheckView.as_view()),
    path("write/", write),
    *router.urls,
]

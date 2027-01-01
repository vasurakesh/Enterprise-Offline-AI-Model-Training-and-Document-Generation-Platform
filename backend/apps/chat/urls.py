from django.urls import path
from rest_framework.routers import SimpleRouter

from .answering import ask
from .views import ConversationViewSet

router = SimpleRouter()
router.register("conversations", ConversationViewSet)

urlpatterns = [path("conversations/<int:pk>/ask/", ask), *router.urls]

from django.urls import path

from . import views

urlpatterns = [
    path("health/live/", views.live),
    path("health/", views.HealthView.as_view()),
    path("dashboard/", views.DashboardView.as_view()),
    path("system/", views.SystemView.as_view()),
]

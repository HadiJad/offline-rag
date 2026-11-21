from django.urls import path

from apps.ui import views

app_name = "ui"

urlpatterns = [
    path("", views.home, name="home"),
    path("health/", views.health, name="health"),
]

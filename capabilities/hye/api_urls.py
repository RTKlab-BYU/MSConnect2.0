from django.urls import path

from .views import HyePipelineView


app_name = "hye"

urlpatterns = [
    path("pipeline/", HyePipelineView.as_view(), name="pipeline"),
]

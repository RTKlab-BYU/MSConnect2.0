from django.urls import path

from .views import HyeGraphImageView, HyeGraphListView, HyePipelineView


app_name = "hye"

urlpatterns = [
    path("pipeline/", HyePipelineView.as_view(), name="pipeline"),
    path("graphs/", HyeGraphListView.as_view(), name="graphs"),
    path("graphs/<str:filename>/", HyeGraphImageView.as_view(), name="graph-image"),
]

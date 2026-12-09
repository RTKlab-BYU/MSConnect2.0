from django.urls import path

from .views import HyeGraphImageView, HyeGraphListView, HyePipelineView


from .project_graphs import ProjectHyeGraphImageView, ProjectHyeGraphsView


app_name = "hye"

urlpatterns = [
    path("project-graphs/", ProjectHyeGraphsView.as_view(), name="project-graphs"),
    path("project-graphs/<str:fingerprint>/<str:filename>/", ProjectHyeGraphImageView.as_view(), name="project-graph-image"),
    path("pipeline/", HyePipelineView.as_view(), name="pipeline"),
    path("graphs/", HyeGraphListView.as_view(), name="graphs"),
    path("graphs/<str:filename>/", HyeGraphImageView.as_view(), name="graph-image"),
]

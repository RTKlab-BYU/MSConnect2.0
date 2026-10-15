from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import api

router = DefaultRouter()
router.register("universities", api.UniversityViewSet)
router.register("facilities", api.FacilityViewSet)
router.register("labs", api.LabViewSet)
router.register("user-profiles", api.UserProfileViewSet)
router.register("lab-memberships", api.LabMembershipViewSet)
router.register("instruments", api.InstrumentViewSet)
router.register("instrument-configurations", api.InstrumentConfigurationViewSet)
router.register("projects", api.ProjectViewSet)
router.register("analysis-presets", api.AnalysisPresetViewSet)
router.register("intake-requests", api.ProjectIntakeRequestViewSet, basename="intake-request")
router.register("experiments", api.ExperimentViewSet)
router.register("samples", api.SampleViewSet)
router.register("runs", api.RunViewSet)
router.register("raw-files", api.RawFileViewSet)
router.register("raw-file-derivatives", api.RawFileDerivativeViewSet)
router.register("raw-file-archives", api.RawFileArchiveViewSet)
router.register("raw-file-archive-copies", api.RawFileArchiveCopyViewSet)
router.register("processing-job-artifacts", api.ProcessingJobArtifactViewSet)
router.register("direct-uploads", api.DirectUploadSessionViewSet)
router.register("sample-manifests", api.SampleManifestViewSet)
router.register("file-match-exceptions", api.FileMatchExceptionViewSet)
router.register("acquisition-worklists", api.AcquisitionWorklistViewSet)
router.register("worklist-entries", api.WorklistEntryViewSet)
router.register("pipeline-events", api.PipelineEventViewSet, basename="pipeline-event")
router.register("processing-pipelines", api.ProcessingPipelineViewSet)
router.register("deployment-releases", api.DeploymentReleaseViewSet)
router.register("processing-nodes", api.ProcessingNodeViewSet)
router.register("acquisition-agents", api.AcquisitionAgentViewSet)
router.register("acquisition-routes", api.AcquisitionRouteViewSet)
router.register("processing-jobs", api.ProcessingJobViewSet)
router.register("proteins", api.ProteinViewSet)
router.register("peptides", api.PeptideViewSet)
router.register("protein-identifications", api.ProteinIdentificationViewSet)
router.register("peptide-identifications", api.PeptideIdentificationViewSet)
router.register("protein-quants", api.ProteinQuantViewSet)
router.register("peptide-quants", api.PeptideQuantViewSet)

urlpatterns = [
    path("auth/me/", api.CurrentUserView.as_view()),
    path("auth/signup/", api.SignupView.as_view()),
    path("deployment-settings/", api.DeploymentSettingsView.as_view()),
    path("deployment-releases/audit/", api.DeploymentReleaseAuditView.as_view()),
    path("notifications/test/", api.NotificationTestView.as_view()),
    path("intake-requests/metrics/", api.ProjectIntakeRequestViewSet.as_view({"get": "metrics"})),
    path("system-health/", api.SystemHealthView.as_view()),
    path("agents/ping/", api.AgentPingView.as_view()),
    path("agents/config/", api.AgentConfigView.as_view()),
    path("agents/heartbeat/", api.AgentHeartbeatView.as_view()),
    path("agents/raw-files/import/", api.AgentRawFileImportView.as_view()),
    path("agents/ingestion-failures/", api.AgentIngestionFailureView.as_view()),
    path("processing-jobs/claim-next/", api.ProcessingJobClaimView.as_view()),
    path("processing-jobs/<int:pk>/start/", api.ProcessingJobStartView.as_view()),
    path("processing-jobs/<int:pk>/renew/", api.ProcessingJobRenewView.as_view()),
    path("processing-jobs/<int:pk>/complete/", api.ProcessingJobCompleteView.as_view()),
    path("processing-jobs/<int:pk>/fail/", api.ProcessingJobFailView.as_view()),
    path("qc/overview/", api.QcOverviewView.as_view()),
    path("qc/details/", api.QcDetailsView.as_view()),
    path("qc/hye-runs/", api.HyeRunHistoryView.as_view()),
    path("", include(router.urls)),
]

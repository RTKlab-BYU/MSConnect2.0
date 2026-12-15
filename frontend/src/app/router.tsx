import { lazy, Suspense } from "react";
import { createBrowserRouter, Navigate, useParams } from "react-router-dom";

import { AppShell } from "@/components/shell/app-shell";
import { RoleGuard } from "@/components/shell/role-guard";
import { NotFoundRoute, RouteErrorBoundary, RouteFallback } from "@/components/shell/route-fallback";
import { isFacilityProfile } from "@/lib/instance-profile";

const SignupPage = lazy(() => import("@/features/auth/signup-page"));
const VerifyEmailPage = lazy(() => import("@/features/auth/verify-email-page"));
const AcceptInvitationPage = lazy(() => import("@/features/auth/accept-invitation-page"));
const AdminSetupPage = lazy(() => import("@/features/admin/setup-page"));
const AdminGlobalSettingsPage = lazy(() => import("@/features/admin/global-settings-page"));
const AdminAssistantPage = lazy(() => import("@/features/admin/assistant-admin-page"));
const StorageManagementPage = lazy(() => import("@/features/admin/storage-management-page"));
const AdminQcStandardsPage = lazy(() => import("@/features/admin/qc-standards-page"));
const AgentProvisioningPage = lazy(() => import("@/features/admin/agent-provisioning-page"));
const InstrumentConfigurationsPage = lazy(() => import("@/features/admin/instrument-configurations-page"));
const ProjectsPage = lazy(() => import("@/features/projects/projects-page"));
const ProjectWorkspacePage = lazy(() => import("@/features/projects/project-workspace-page"));
const WorklistGeneratorPage = lazy(() => import("@/features/worklist-generator/worklist-generator-page"));
const SampleReportPage = lazy(() => import("@/features/projects/sample-report-page"));
const SubmissionWizardPage = lazy(() => import("@/features/intake/submission-wizard-page"));
const SubmissionsPage = lazy(() => import("@/features/intake/submissions-page"));
const SubmissionDetailPage = lazy(() => import("@/features/intake/submission-detail-page"));
const IntakeQueuePage = lazy(() => import("@/features/intake/intake-queue-page"));
const DashboardPage = lazy(() => import("@/features/dashboard/dashboard-page"));
const AdminDashboardPage = lazy(() => import("@/features/admin/admin-dashboard-page"));
const QcPage = lazy(() => import("@/features/qc/qc-page"));
const HyePairPage = lazy(() => import("@/features/qc/hye-pair-page"));
const MonitoringPage = lazy(() => import("@/features/monitoring/monitoring-page"));
const ProcessingPage = lazy(() => import("@/features/processing/processing-page"));
const AcquisitionAgentPage = lazy(() => import("@/features/acquisition-agent/acquisition-agent-page"));
const UploadsPage = lazy(() => import("@/features/uploads/uploads-page"));
const SettingsPage = lazy(() => import("@/features/settings/settings-page"));

function ProjectHyeQcRedirect() {
  const { projectId } = useParams();
  return <Navigate to={`/qc/hye?project=${encodeURIComponent(projectId ?? "")}`} replace />;
}

export const router = createBrowserRouter(
  [
    {
      path: "/",
      element: <Navigate to="/projects" replace />,
      errorElement: <RouteErrorBoundary />,
    },
    {
      path: "/project",
      element: <Navigate to="/projects" replace />,
      errorElement: <RouteErrorBoundary />,
    },
    {
      path: "signup",
      element: (
        <Suspense fallback={<RouteFallback label="Loading signup" />}>
          <SignupPage />
        </Suspense>
      ),
      errorElement: <RouteErrorBoundary />,
    },
    {
      path: "verify-email/:token",
      element: <Suspense fallback={<RouteFallback label="Verifying email" />}><VerifyEmailPage /></Suspense>,
      errorElement: <RouteErrorBoundary />,
    },
    {
      path: "accept-invite/:uid/:token",
      element: <Suspense fallback={<RouteFallback label="Loading invitation" />}><AcceptInvitationPage /></Suspense>,
      errorElement: <RouteErrorBoundary />,
    },
    {
      path: "/",
      element: <AppShell />,
      errorElement: <RouteErrorBoundary />,
      children: [
        {
          path: "dashboard",
          element: (
            <Suspense fallback={<RouteFallback label="Loading dashboard" />}>
              <DashboardPage />
            </Suspense>
          ),
        },
        {
          path: "admin",
          element: (
            <RoleGuard allow={["admin", "pi"]}>
              <Suspense fallback={<RouteFallback label="Loading admin dashboard" />}>
                <AdminDashboardPage />
              </Suspense>
            </RoleGuard>
          ),
        },
        {
          path: "admin/users",
          element: (
            <RoleGuard allow={["admin"]}>
              <Navigate to="/admin/setup?view=users" replace />
            </RoleGuard>
          ),
        },
        {
          path: "admin/labs",
          element: (
            <RoleGuard allow={["admin"]}>
              <Navigate to="/admin/setup?view=labs" replace />
            </RoleGuard>
          ),
        },
        {
          path: "admin/setup",
          element: <RoleGuard allow={["admin"]}><Suspense fallback={<RouteFallback label="Loading users and labs" />}><AdminSetupPage /></Suspense></RoleGuard>,
        },
        {
          path: "admin/lc-ms",
          element: (
            <RoleGuard allow={["admin"]} allowFacilityManager>
              <Suspense fallback={<RouteFallback label="Loading LC-MS configurations" />}><InstrumentConfigurationsPage /></Suspense>
            </RoleGuard>
          ),
        },
        {
          path: "admin/settings",
          element: (
            <RoleGuard allow={["admin"]}>
              <Suspense fallback={<RouteFallback label="Loading global settings" />}><AdminGlobalSettingsPage /></Suspense>
            </RoleGuard>
          ),
        },
        {
          path: "admin/storage",
          element: <RoleGuard allow={["admin"]}><Suspense fallback={<RouteFallback label="Loading storage management" />}><StorageManagementPage /></Suspense></RoleGuard>,
        },
        {
          path: "admin/qc-standards",
          element: <RoleGuard allow={["admin"]}><Suspense fallback={<RouteFallback label="Loading QC standards" />}><AdminQcStandardsPage /></Suspense></RoleGuard>,
        },
        {
          path: "admin/assistant",
          element: (
            <RoleGuard allow={["admin"]}>
              <Suspense fallback={<RouteFallback label="Loading AI assistant settings" />}><AdminAssistantPage /></Suspense>
            </RoleGuard>
          ),
        },
        {
          path: "admin/agents",
          element: (
            <RoleGuard allow={["admin"]}>
              <Navigate to="/admin/nodes" replace />
            </RoleGuard>
          ),
        },
        {
          path: "admin/nodes",
          element: <RoleGuard allow={["admin"]}><Suspense fallback={<RouteFallback label="Loading nodes and compute" />}><AgentProvisioningPage /></Suspense></RoleGuard>,
        },
        {
          path: "intake",
          element: isFacilityProfile ? (
            <RoleGuard allow={["admin", "pi"]}>
              <Suspense fallback={<RouteFallback label="Loading intake queue" />}>
                <IntakeQueuePage />
              </Suspense>
            </RoleGuard>
          ) : <Navigate to="/projects" replace />,
        },
        {
          path: "projects",
          element: (
            <Suspense fallback={<RouteFallback label="Loading projects" />}>
              <ProjectsPage />
            </Suspense>
          ),
        },
        {
          path: "worklist-generator",
          element: (
            <Suspense fallback={<RouteFallback label="Loading worklist generator" />}>
              <WorklistGeneratorPage />
            </Suspense>
          ),
        },
        {
          path: "qc",
          element: (
            <RoleGuard allow={["admin", "pi", "researcher", "collaborator"]}>
              <Suspense fallback={<RouteFallback label="Loading QC workspace" />}><QcPage /></Suspense>
            </RoleGuard>
          ),
        },
        {
          path: "qc/hye",
          element: (
            <RoleGuard allow={["admin", "pi", "researcher", "collaborator"]}>
              <Suspense fallback={<RouteFallback label="Loading HYE QC workspace" />}><QcPage /></Suspense>
            </RoleGuard>
          ),
        },
        {
          path: "qc/prtc",
          element: (
            <RoleGuard allow={["admin", "pi", "researcher", "collaborator"]}>
              <Suspense fallback={<RouteFallback label="Loading PRTC QC workspace" />}><QcPage /></Suspense>
            </RoleGuard>
          ),
        },
        {
          path: "qc/pq500",
          element: (
            <RoleGuard allow={["admin", "pi", "researcher", "collaborator"]}>
              <Suspense fallback={<RouteFallback label="Loading PQ500 QC workspace" />}><QcPage /></Suspense>
            </RoleGuard>
          ),
        },
        {
          path: "qc/hye/:worklistId/:pairLabel",
          element: (
            <RoleGuard allow={["admin", "pi", "researcher", "collaborator"]}>
              <Suspense fallback={<RouteFallback label="Loading HYE record" />}>
                <HyePairPage />
              </Suspense>
            </RoleGuard>
          ),
        },
        {
          path: "monitoring",
          element: (
            <RoleGuard allow={["admin", "pi"]}>
              <Suspense fallback={<RouteFallback label="Loading monitoring dashboard" />}>
                <MonitoringPage />
              </Suspense>
            </RoleGuard>
          ),
        },
        {
          path: "processing",
          element: (
            <RoleGuard allow={["admin", "pi"]}>
              <Suspense fallback={<RouteFallback label="Loading processing control" />}>
                <ProcessingPage />
              </Suspense>
            </RoleGuard>
          ),
        },
        {
          path: "processing/admin",
          element: (
            <RoleGuard allow={["admin", "pi"]}>
              <Navigate to="/admin/nodes?view=compute" replace />
            </RoleGuard>
          ),
        },
        {
          path: "acquisition-agent",
          element: (
            <RoleGuard allow={["admin", "pi"]}>
              <Suspense fallback={<RouteFallback label="Loading acquisition console" />}>
                <AcquisitionAgentPage />
              </Suspense>
            </RoleGuard>
          ),
        },
        { path: "watcher", element: <Navigate to="/acquisition-agent" replace /> },
        {
          path: "uploads",
          element: (
            <RoleGuard allow={["admin", "pi"]}>
              <Suspense fallback={<RouteFallback label="Loading uploads" />}>
                <UploadsPage />
              </Suspense>
            </RoleGuard>
          ),
        },
        {
          path: "submissions",
          element: isFacilityProfile ? (
            <Suspense fallback={<RouteFallback label="Loading submissions" />}>
              <SubmissionsPage />
            </Suspense>
          ) : <Navigate to="/projects" replace />,
        },
        {
          path: "submissions/new",
          element: isFacilityProfile ? (
            <Suspense fallback={<RouteFallback label="Loading submission wizard" />}>
              <SubmissionWizardPage />
            </Suspense>
          ) : <Navigate to="/projects" replace />,
        },
        {
          path: "submissions/:submissionId",
          element: isFacilityProfile ? (
            <Suspense fallback={<RouteFallback label="Loading submission detail" />}>
              <SubmissionDetailPage />
            </Suspense>
          ) : <Navigate to="/projects" replace />,
        },
        {
          path: "projects/:projectId/qc",
          element: (
            <RoleGuard allow={["admin", "pi", "researcher", "collaborator"]}>
              <ProjectHyeQcRedirect />
            </RoleGuard>
          ),
        },
        {
          path: "projects/:projectId",
          element: (
            <Suspense fallback={<RouteFallback label="Loading project workspace" />}>
              <ProjectWorkspacePage />
            </Suspense>
          ),
        },
        {
          path: "projects/:projectId/:section",
          element: (
            <Suspense fallback={<RouteFallback label="Loading project workspace" />}>
              <ProjectWorkspacePage />
            </Suspense>
          ),
        },
        {
          path: "projects/:projectId/experiments/:experimentId",
          element: (
            <Suspense fallback={<RouteFallback label="Loading experiment workspace" />}>
              <ProjectWorkspacePage />
            </Suspense>
          ),
        },
        {
          path: "projects/:projectId/experiments/:experimentId/:section",
          element: (
            <Suspense fallback={<RouteFallback label="Loading experiment workspace" />}>
              <ProjectWorkspacePage />
            </Suspense>
          ),
        },
        {
          path: "projects/:projectId/samples/:sampleId",
          element: (
            <Suspense fallback={<RouteFallback label="Loading sample report" />}>
              <SampleReportPage />
            </Suspense>
          ),
        },
        {
          path: "settings",
          element: (
            <RoleGuard allow={["admin"]}>
              <Suspense fallback={<RouteFallback label="Loading settings" />}>
                <SettingsPage />
              </Suspense>
            </RoleGuard>
          ),
        },
        {
          path: "*",
          element: <NotFoundRoute />,
        },
      ],
    },
  ],
  { basename: "/app" },
);

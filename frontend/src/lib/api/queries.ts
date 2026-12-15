import { deleteResource, downloadResource, getResource, paginatedResource, patchResource, postResource, type ListParams, uploadResource } from "@/lib/api/client";
import type {
  AcquisitionWorklist,
  AcquisitionRoute,
  AcquisitionAgent,
  AccountEmailResult,
  AdminUserAccessIndex,
  AdminUserRecord,
  AdminLabDirectory,
  AdminRuntimeSettings,
  AdminStorageIndex,
  AppRole,
  MembershipRole,
  AnalysisBatch,
  AnalysisPreset,
  DiannPreset,
  ReferenceAsset,
  ChromatogramsResponse,
  CurrentUser,
  DeploymentSettings,
  DeploymentRelease,
  DiannPreflightResponse,
  Experiment,
  Facility,
  Lab,
  FindingsWorkspaceResponse,
  DirectUploadSession,
  FileMatchException,
  InstrumentConfiguration,
  Instrument,
  Paginated,
  PipelineEvent,
  IntakeMetrics,
  IntakeMetadata,
  ProjectIntakeRequest,
  PrepareFindingsWorkspacePayload,
  PrepareFindingsWorkspaceResponse,
  PreAcquisitionSetupPayload,
  PreAcquisitionSetupPreflightResponse,
  PreAcquisitionSetupResponse,
  ProcessingJob,
  ProcessingJobLiveLog,
  ProcessingJobOverview,
  ProcessingNode,
  ProcessingNodeOverview,
  ProjectAssistantIndex,
  ProjectAssistantThread,
  ProjectMemberDirectory,
  ProcessingPipeline,
  Project,
  ProjectPortfolioOverview,
  ProjectQuickStartPayload,
  ProjectQuickStartResponse,
  ProjectResearcherStatus,
  ProjectSummary,
  QcDetails,
  QcOverview,
  QcStandard,
  RawFile,
  RawFileDerivative,
  RawFileOverview,
  Run,
  RunSummary,
  Sample,
  SystemHealthSnapshot,
  SpectraResponse,
  SpectrumDetailResponse,
  WorklistImportPayload,
  WorklistImportResponse,
  WorklistGeneratorResponse,
} from "@/lib/api/types";

export const queryKeys = {
  projects: (params?: ListParams) => ["projects", params] as const,
  project: (id: number) => ["project", id] as const,
  projectExperiments: (id: number) => ["project", id, "experiments"] as const,
  experiment: (id: number) => ["experiment", id] as const,
  lab: (id: number) => ["lab", id] as const,
  directUploadSessions: (params?: ListParams) => ["direct-upload-sessions", params] as const,
  projectSummary: (id: number) => ["project", id, "summary"] as const,
  projectResearcherStatus: (id: number, params?: ListParams) => ["project", id, "researcher-status", params] as const,
  projectDiannPreflight: (id: number, params?: ListParams) => ["project", id, "diann-preflight", params] as const,
  analysisPresets: (params?: ListParams) => ["analysis-presets", params] as const,
  diannPresets: (params?: ListParams) => ["diann-presets", params] as const,
  fileMatchExceptions: (params?: ListParams) => ["file-match-exceptions", params] as const,
  pipelineEvents: (params?: ListParams) => ["pipeline-events", params] as const,
  projectProcessingJobs: (id: number) => ["project", id, "processing-jobs"] as const,
  analysisBatches: (id: number) => ["project", id, "analysis-batches"] as const,
  findingsWorkspace: (id: number) => ["project", id, "findings-workspace"] as const,
  currentUser: () => ["current-user"] as const,
  adminUserAccess: () => ["admin-user-access"] as const,
  adminLabDirectory: () => ["admin-lab-directory"] as const,
  adminRuntimeSettings: () => ["admin-runtime-settings"] as const,
  adminStorage: (project?: number) => ["admin-storage", project] as const,
  rawFiles: (params: ListParams) => ["raw-files", params] as const,
  rawFilesOverview: (params?: ListParams) => ["raw-files", "overview", params] as const,
  rawFileDerivatives: (params?: ListParams) => ["raw-file-derivatives", params] as const,
  rawFileSpectra: (id: number, params?: ListParams) => ["raw-files", id, "spectra", params] as const,
  rawFileSpectrum: (id: number, spectrumId: string) => ["raw-files", id, "spectra", spectrumId] as const,
  rawFileChromatograms: (id: number) => ["raw-files", id, "chromatograms"] as const,
  processingJobs: (params: ListParams) => ["processing-jobs", params] as const,
  processingJobLiveLog: (id: number) => ["processing-job", id, "live-log"] as const,
  processingJobsOverview: (params?: ListParams) => ["processing-jobs", "overview", params] as const,
  processingNodes: (params?: ListParams) => ["processing-nodes", params] as const,
  processingNodesOverview: (params?: ListParams) => ["processing-nodes", "overview", params] as const,
  processingPipelines: (params?: ListParams) => ["processing-pipelines", params] as const,
  deploymentSettings: () => ["deployment-settings"] as const,
  deploymentReleases: (params?: ListParams) => ["deployment-releases", params] as const,
  instrumentConfigurations: (params?: ListParams) => ["instrument-configurations", params] as const,
  instruments: (params?: ListParams) => ["instruments", params] as const,
  acquisitionAgents: (params?: ListParams) => ["acquisition-agents", params] as const,
  facilities: (params?: ListParams) => ["facilities", params] as const,
  systemHealth: () => ["system-health"] as const,
  samples: (params: ListParams) => ["samples", params] as const,
  runs: (params: ListParams) => ["runs", params] as const,
  runSummary: (id: number) => ["runs", id, "summary"] as const,
  acquisitions: (params: ListParams) => ["acquisition-worklists", params] as const,
  acquisitionRoutes: (params: ListParams) => ["acquisition-routes", params] as const,
  projectMembers: (id: number) => ["project", id, "members"] as const,
  qcOverview: (params?: ListParams) => ["qc", "overview", params] as const,
  qcDetails: (params?: ListParams) => ["qc", "details", params] as const,
  qcStandards: (params?: ListParams) => ["qc-standards", params] as const,
  intakeRequests: (params?: ListParams) => ["intake-requests", params] as const,
  intakeMetrics: () => ["intake-requests", "metrics"] as const,
};

export function fetchCurrentUser(): Promise<CurrentUser> {
  return getResource<CurrentUser>("/auth/me/");
}

export function signupAccount(payload: {
  username: string;
  email: string;
  password: string;
  lab_name?: string;
  institution_name?: string;
  membership_role?: "collaborator" | "pi";
}): Promise<{ user: CurrentUser; verification: { email_sent: boolean }; lab_id: number; lab_code: string }> {
  return postResource("/auth/signup/", payload);
}

export function fetchAdminUserAccess(): Promise<AdminUserAccessIndex> {
  return getResource<AdminUserAccessIndex>("/admin/user-access/");
}

export function inviteAdminUser(payload: {
  username: string;
  email: string;
  lab: number;
  global_role: AppRole;
  membership_role: MembershipRole;
}): Promise<{ user: AdminUserRecord; email_sent: boolean; invite_url?: string }> {
  return postResource("/admin/user-access/", payload);
}

export function updateAdminUserAccess(userId: number, payload: {
  lab_id: number;
  global_role: AppRole;
  membership_role: MembershipRole;
  membership_active: boolean;
}): Promise<{ user: AdminUserRecord }> {
  return patchResource(`/admin/user-access/${userId}/`, payload);
}

export function resendAdminUserEmail(userId: number): Promise<AccountEmailResult> {
  return postResource(`/admin/user-access/${userId}/resend-email/`, {});
}

export function deleteProvisionedAgent(role: "acquisition_agent" | "processor", id: number): Promise<void> {
  return deleteResource(`/admin/agents/${role}/${id}/`);
}

export type AssistantCredentialStatus = { providers: Record<"openai" | "anthropic", { configured: boolean }> };

export function fetchAssistantCredentialStatus(): Promise<AssistantCredentialStatus> {
  return getResource("/admin/assistant-credentials/");
}

export function saveAssistantCredential(payload: { provider: "openai" | "anthropic"; api_key?: string; clear?: boolean }): Promise<{ provider: string; configured: boolean }> {
  return postResource("/admin/assistant-credentials/", payload);
}

export function resendMyVerification(): Promise<AccountEmailResult> {
  return postResource("/auth/resend-verification/", {});
}

export function fetchAdminLabDirectory(): Promise<AdminLabDirectory> {
  return getResource<AdminLabDirectory>("/admin/lab-directory/");
}

export function createAdminOrganization(payload: Record<string, string | number>) {
  return postResource<{ kind: string; record: Record<string, unknown> }>("/admin/lab-directory/", payload);
}

export function fetchAdminRuntimeSettings(): Promise<AdminRuntimeSettings> {
  return getResource<AdminRuntimeSettings>("/admin/runtime-settings/");
}

export function fetchAdminStorage(projectId?: number): Promise<AdminStorageIndex> {
  const query = projectId ? `?project=${projectId}` : "";
  return getResource<AdminStorageIndex>(`/admin/storage/${query}`);
}

export function acceptInvitation(payload: { uid: string; token: string; password: string }): Promise<{ verified: boolean; user_id: number }> {
  return postResource("/auth/accept-invitation/", payload);
}

export function fetchProjects(params?: ListParams): Promise<Paginated<Project>> {
  return paginatedResource<Project>("/projects/", { ordering: "-updated_at", ...params });
}

export function fetchProjectPortfolio(): Promise<ProjectPortfolioOverview> {
  return getResource<ProjectPortfolioOverview>("/projects/portfolio/");
}

export function fetchAnalysisPresets(params?: ListParams): Promise<Paginated<AnalysisPreset>> {
  return paginatedResource<AnalysisPreset>("/analysis-presets/", { active: true, ordering: "name", ...params });
}

export function fetchFileMatchExceptions(params?: ListParams): Promise<Paginated<FileMatchException>> {
  return paginatedResource<FileMatchException>("/file-match-exceptions/", { ordering: "status,created_at", ...params });
}

export function resolveFileMatchException(id: number, run: number, resolution_note = "") {
  return postResource<FileMatchException>(`/file-match-exceptions/${id}/resolve/`, { run, resolution_note });
}

export function fetchProject(id: number): Promise<Project> {
  return getResource<Project>(`/projects/${id}/`);
}

export function fetchProjectMembers(id: number): Promise<ProjectMemberDirectory> {
  return getResource<ProjectMemberDirectory>(`/projects/${id}/members/`);
}

export function shareProjectWithUser(projectId: number, userId: number) {
  return postResource(`/projects/${projectId}/members/`, { user: userId });
}

export function removeProjectMember(projectId: number, userId: number) {
  return deleteResource(`/projects/${projectId}/members/${userId}/`);
}

export function fetchAcquisitionRoutes(params: ListParams = {}) {
  return paginatedResource<AcquisitionRoute>("/acquisition-routes/", params);
}

export function assignProjectAcquisitionAgent(projectId: number, agentId: number) {
  return postResource<{ agent: AcquisitionAgent; routes: AcquisitionRoute[] }>(`/projects/${projectId}/acquisition-agent/`, { agent: agentId });
}

export function startProjectFolderAcquisition(projectId: number, payload: {
  agent: number;
  experiment_name: string;
  acquisition_output_path: string;
}) {
  return postResource<{ experiment: Experiment; route: AcquisitionRoute }>(
    `/projects/${projectId}/start-folder-acquisition/`,
    payload,
  );
}

export function finishProjectFolderAcquisition(projectId: number, routeId: number) {
  return postResource<AcquisitionRoute>(`/projects/${projectId}/finish-folder-acquisition/`, { route: routeId });
}

export function fetchProjectAssistant(id: number, experimentId?: number): Promise<ProjectAssistantIndex> {
  return getResource<ProjectAssistantIndex>(`/projects/${id}/assistant/${experimentId ? `?experiment=${experimentId}` : ""}`);
}

export function createProjectAssistantThread(id: number, provider: string, model: string, experimentId?: number): Promise<ProjectAssistantThread> {
  return postResource<ProjectAssistantThread>(`/projects/${id}/assistant/`, { provider, model, ...(experimentId ? { experiment: experimentId } : {}) });
}

export function fetchProjectAssistantThread(projectId: number, threadId: number): Promise<ProjectAssistantThread> {
  return getResource<ProjectAssistantThread>(`/projects/${projectId}/assistant/threads/${threadId}/`);
}

export function sendProjectAssistantMessage(projectId: number, threadId: number, content: string) {
  return postResource<{ user_message: number; assistant_message: import("@/lib/api/types").ProjectAssistantMessage }>(
    `/projects/${projectId}/assistant/threads/${threadId}/messages/`,
    { content },
  );
}

export function fetchExperiments(params?: ListParams): Promise<Paginated<Experiment>> {
  return paginatedResource<Experiment>("/experiments/", { ordering: "-updated_at", ...params });
}

export function fetchExperiment(id: number): Promise<Experiment> {
  return getResource<Experiment>(`/experiments/${id}/`);
}

export function fetchLab(id: number): Promise<Lab> {
  return getResource<Lab>(`/labs/${id}/`);
}

export function fetchDirectUploadSessions(params?: ListParams): Promise<Paginated<DirectUploadSession>> {
  return paginatedResource<DirectUploadSession>("/direct-uploads/", { ordering: "-updated_at", ...params });
}

export function fetchProjectSummary(id: number): Promise<ProjectSummary> {
  return getResource<ProjectSummary>(`/projects/${id}/summary/`);
}

export function fetchProjectResearcherStatus(id: number, params?: ListParams): Promise<ProjectResearcherStatus> {
  const query = new URLSearchParams();
  Object.entries(params ?? {}).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") query.set(key, String(value));
  });
  return getResource<ProjectResearcherStatus>(`/projects/${id}/researcher-status/${query.toString() ? `?${query}` : ""}`);
}

export function fetchProjectDiannPreflight(id: number, params?: ListParams): Promise<DiannPreflightResponse> {
  const query = new URLSearchParams();
  Object.entries(params ?? {}).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") query.set(key, String(value));
  });
  return getResource<DiannPreflightResponse>(`/projects/${id}/diann-preflight/${query.toString() ? `?${query}` : ""}`);
}

export function fetchDiannPresets(params?: ListParams): Promise<Paginated<DiannPreset>> {
  return paginatedResource<DiannPreset>("/diann-presets/", { active: "true", ordering: "name", ...params });
}

export function createDiannPreset(payload: Pick<DiannPreset, "project" | "name" | "description" | "organisms" | "settings">): Promise<DiannPreset> {
  return postResource<DiannPreset>("/diann-presets/", payload);
}

export function updateProjectDiannSettings(
  id: number,
  experiment: number,
  settings: Record<string, unknown>,
  sampleType = "real_sample",
  options: { presetId?: number | null; presetName?: string; organisms?: string[] } = {},
) {
  return patchResource<DiannPreflightResponse>(`/projects/${id}/diann-settings/?experiment=${experiment}`, {
    settings,
    sample_type: sampleType,
    preset_id: options.presetId ?? null,
    ...(options.presetName ? { preset_name: options.presetName } : {}),
    ...(options.organisms ? { organisms: options.organisms } : {}),
  });
}

export function fetchPipelineEvents(params?: ListParams): Promise<Paginated<PipelineEvent>> {
  return paginatedResource<PipelineEvent>("/pipeline-events/", { ordering: "-created_at", ...params });
}

export function fetchIntakeRequests(params?: ListParams): Promise<Paginated<ProjectIntakeRequest>> {
  return paginatedResource<ProjectIntakeRequest>("/intake-requests/", { ordering: "-updated_at", ...params });
}

export function fetchIntakeRequest(id: number): Promise<ProjectIntakeRequest> {
  return getResource<ProjectIntakeRequest>(`/intake-requests/${id}/`);
}

export type IntakeRequestCreatePayload = {
  lab: number;
  requested_title: string;
  requested_code: string;
  objective: string;
  sample_count_estimate: number;
  acquisition_deadline: string | null;
  institution_name: string;
  contact_name: string;
  contact_email: string;
  invoice_email: string;
  organism: string;
  matrix: string;
  plate_format: "96" | "384";
  shipping_notes: string;
  hazards_notes: string;
  metadata: IntakeMetadata;
};

export function createIntakeRequest(payload: IntakeRequestCreatePayload) {
  return postResource<ProjectIntakeRequest>("/intake-requests/", payload);
}

export function reviewIntakeRequest(id: number, payload: { status: ProjectIntakeRequest["status"]; review_note?: string }) {
  return postResource<ProjectIntakeRequest>(`/intake-requests/${id}/review/`, payload);
}

export function promoteIntakeRequest(id: number) {
  return postResource<{ intake_request: ProjectIntakeRequest; project_id: number; project_code: string }>(`/intake-requests/${id}/promote/`, {});
}

export function fetchIntakeMetrics() {
  return getResource<IntakeMetrics>("/intake-requests/metrics/");
}

export function fetchFindingsWorkspace(projectId: number): Promise<FindingsWorkspaceResponse> {
  return getResource<FindingsWorkspaceResponse>(`/capabilities/findings-workflow/projects/${projectId}/workspace/`);
}

export function prepareFindingsWorkspace(projectId: number, payload: PrepareFindingsWorkspacePayload): Promise<PrepareFindingsWorkspaceResponse> {
  return postResource<PrepareFindingsWorkspaceResponse>(`/capabilities/findings-workflow/projects/${projectId}/workspace/`, payload);
}

export function indexFindingsWorkspace(workspaceId: number): Promise<FindingsWorkspaceResponse> {
  return postResource<FindingsWorkspaceResponse>(`/capabilities/findings-workflow/workspaces/${workspaceId}/index/`, {});
}

export function quickStartProject(payload: ProjectQuickStartPayload): Promise<ProjectQuickStartResponse> {
  return postResource<ProjectQuickStartResponse>("/projects/quick-start/", payload);
}

export function createPreAcquisitionSetup(payload: PreAcquisitionSetupPayload): Promise<PreAcquisitionSetupResponse> {
  return postResource<PreAcquisitionSetupResponse>("/projects/pre-acquisition-setup/", payload);
}

export function previewPreAcquisitionSetup(payload: PreAcquisitionSetupPayload): Promise<PreAcquisitionSetupPreflightResponse> {
  return postResource<PreAcquisitionSetupPreflightResponse>("/projects/pre-acquisition-preflight/", payload);
}

export function uploadReferenceAsset(file: File, assetType: "fasta" | "spectral_library", scope: "experiment" | "project", projectId?: number, experimentId?: number, organisms?: string[]) {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("asset_type", assetType);
  formData.append("scope", scope);
  if (projectId) formData.append("project", String(projectId));
  if (experimentId) formData.append("experiment", String(experimentId));
  if (organisms?.length) formData.append("organisms", organisms.join(","));
  return uploadResource<{ id: number; filename: string; asset_type: string; checksum_sha256: string }>(
    "/reference-assets/upload/",
    formData,
  );
}

export function retrieveProjectUniProtFasta(projectId: number, organisms: string[], experimentId?: number) {
  return postResource<ReferenceAsset>(`/projects/${projectId}/retrieve-uniprot-fasta/`, {
    organisms,
    ...(experimentId ? { experiment: experimentId } : {}),
  });
}

export function fetchReferenceAssets(params?: ListParams) {
  return paginatedResource<ReferenceAsset>("/reference-assets/", { ordering: "-created_at", ...params });
}

export function setReferenceAssetActive(id: number, active: boolean) {
  return postResource<ReferenceAsset>(`/reference-assets/${id}/set-active/`, { active });
}

export function pairReferenceAssetWithFasta(spectralLibraryId: number, fastaAssetId: number) {
  return postResource<ReferenceAsset>(`/reference-assets/${spectralLibraryId}/pair-fasta/`, {
    fasta_reference_asset_id: fastaAssetId,
  });
}

export function importProjectWorklist(projectId: number, payload: WorklistImportPayload): Promise<WorklistImportResponse> {
  return postResource<WorklistImportResponse>(`/projects/${projectId}/import-worklist/`, payload);
}

export function generateProjectWorklist(projectId: number, workbook: File, options: {
  worklistName: string;
  experimentName?: string;
  instrumentConfigurationId?: number;
  generatorMetadata?: Record<string, unknown>;
}): Promise<WorklistImportResponse> {
  const formData = new FormData();
  formData.append("workbook", workbook);
  formData.append("worklist_name", options.worklistName);
  if (options.experimentName) formData.append("experiment_name", options.experimentName);
  if (options.instrumentConfigurationId) formData.append("instrument_configuration", String(options.instrumentConfigurationId));
  if (options.generatorMetadata) formData.append("generator_metadata", JSON.stringify(options.generatorMetadata));
  return uploadResource<WorklistImportResponse>(`/projects/${projectId}/generate-worklist/`, formData);
}

export function createWorklistMetadataTemplate(payload: { name: string; description: string; groups: string[] }): Promise<WorklistGeneratorResponse> {
  return postResource<WorklistGeneratorResponse>("/capabilities/worklist-generator/metadata/", payload);
}

export function createWorklistPlateTemplate(metadata: File): Promise<WorklistGeneratorResponse> {
  const formData = new FormData();
  formData.append("metadata", metadata);
  return uploadResource<WorklistGeneratorResponse>("/capabilities/worklist-generator/worklist-template/", formData);
}

export function downloadWorklist(worklistId: number, exportFormat: "ms" | "lc"): Promise<Blob> {
  return downloadResource(`/acquisition-worklists/${worklistId}/export/?export_format=${exportFormat}`);
}

export function downloadGeneratedWorklist(worklistId: number, exportFormat: "ms" | "lc"): Promise<Blob> {
  return downloadResource(`/acquisition-worklists/${worklistId}/generated-csv/?export_format=${exportFormat}`);
}

export function downloadGeneratedWorklistSource(worklistId: number): Promise<Blob> {
  return downloadResource(`/acquisition-worklists/${worklistId}/source-workbook/`);
}

export function queueProjectReadyRuns(projectId: number, experimentId?: number): Promise<{ queued: number; jobs: ProcessingJob[] }> {
  return postResource(`/projects/${projectId}/queue-ready-runs/`, experimentId ? { experiment: experimentId } : {});
}

export function queueProjectRuns(projectId: number, runIds: number): Promise<{ requested: number; queued: number; jobs: ProcessingJob[] }>;
export function queueProjectRuns(projectId: number, runIds: number[]): Promise<{ requested: number; queued: number; jobs: ProcessingJob[] }>;
export function queueProjectRuns(
  projectId: number,
  runIds: number | number[],
  experimentId?: number,
): Promise<{ requested: number; queued: number; jobs: ProcessingJob[] }>;
export function queueProjectRuns(
  projectId: number,
  runIds: number | number[],
  experimentId?: number,
): Promise<{ requested: number; queued: number; jobs: ProcessingJob[] }> {
  return postResource(`/projects/${projectId}/queue-runs/`, {
    run_ids: Array.isArray(runIds) ? runIds : [runIds],
    ...(experimentId ? { experiment: experimentId } : {}),
  });
}

export function rerunLatestDiannBatch(projectId: number): Promise<{
  worklist_id: number;
  project_id: number;
  pipeline_id: number;
  converted: number;
  rerun: number;
  skipped: number;
}> {
  return postResource(`/projects/${projectId}/rerun-latest-diann-batch/`, {});
}

export function reanalyzeProject(
  projectId: number,
  payload: { executor: "local" | "slurm"; experiment?: number; run_ids?: number[]; organisms?: string[]; diann_settings?: Record<string, unknown>; sample_type?: string; speclib_mode?: "reuse" | "rebuild" | "custom"; speclib_path?: string },
): Promise<AnalysisBatch[]> {
  return postResource<AnalysisBatch[]>(`/projects/${projectId}/reanalyze/`, payload);
}

export function reanalyzeProjectRun(projectId: number, runId: number): Promise<ProcessingJob> {
  return postResource<ProcessingJob>(`/projects/${projectId}/reanalyze-run/`, { run_id: runId });
}

export function fetchAnalysisBatches(projectId: number): Promise<Paginated<AnalysisBatch>> {
  return paginatedResource<AnalysisBatch>("/analysis-batches/", {
    project: projectId,
    ordering: "-created_at",
    page: 1,
    page_size: 10,
  });
}

export function updateWorklistEntry(id: number, payload: Partial<AcquisitionWorklist> & Record<string, unknown>): Promise<unknown> {
  return patchResource(`/worklist-entries/${id}/`, payload);
}

export function updateRun(id: number, payload: Partial<Run>): Promise<Run> {
  return patchResource<Run>(`/runs/${id}/`, payload);
}

export function fetchRawFiles(params: ListParams): Promise<Paginated<RawFile>> {
  return paginatedResource<RawFile>("/raw-files/", { ordering: "-imported_at", ...params });
}

export function fetchRawFileDerivatives(params?: ListParams): Promise<Paginated<RawFileDerivative>> {
  return paginatedResource<RawFileDerivative>("/raw-file-derivatives/", { ordering: "-updated_at", ...params });
}

export function fetchRawFileSpectra(id: number, params?: ListParams): Promise<SpectraResponse> {
  const query = new URLSearchParams();
  Object.entries(params ?? {}).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") query.set(key, String(value));
  });
  return getResource<SpectraResponse>(`/raw-files/${id}/spectra/${query.toString() ? `?${query}` : ""}`);
}

export function fetchRawFileSpectrum(id: number, spectrumId: string): Promise<SpectrumDetailResponse> {
  return getResource<SpectrumDetailResponse>(`/raw-files/${id}/spectra/${encodeURIComponent(spectrumId)}/`);
}

export function fetchRawFileChromatograms(id: number): Promise<ChromatogramsResponse> {
  return getResource<ChromatogramsResponse>(`/raw-files/${id}/chromatograms/`);
}

export function fetchProcessingJobs(params: ListParams): Promise<Paginated<ProcessingJob>> {
  return paginatedResource<ProcessingJob>("/processing-jobs/", { ordering: "-created_at", ...params });
}

export function fetchProcessingJobLiveLog(jobId: number): Promise<ProcessingJobLiveLog> {
  return getResource<ProcessingJobLiveLog>(`/processing-jobs/${jobId}/live-log/`);
}

export function fetchProcessingJobsOverview(params?: ListParams): Promise<ProcessingJobOverview> {
  const query = new URLSearchParams();
  Object.entries(params ?? {}).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") query.set(key, String(value));
  });
  return getResource<ProcessingJobOverview>(`/processing-jobs/overview/${query.toString() ? `?${query}` : ""}`);
}

export function fetchProcessingNodes(params?: ListParams): Promise<Paginated<ProcessingNode>> {
  return paginatedResource<ProcessingNode>("/processing-nodes/", { ordering: "name", ...params });
}

export function updateProcessingNode(id: number, payload: { diann_threads: number }): Promise<ProcessingNode> {
  return patchResource<ProcessingNode>(`/processing-nodes/${id}/`, payload);
}

export function fetchProcessingNodesOverview(params?: ListParams): Promise<ProcessingNodeOverview> {
  const query = new URLSearchParams();
  Object.entries(params ?? {}).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") query.set(key, String(value));
  });
  return getResource<ProcessingNodeOverview>(`/processing-nodes/overview/${query.toString() ? `?${query}` : ""}`);
}

export function fetchSystemHealth(): Promise<SystemHealthSnapshot> {
  return getResource<SystemHealthSnapshot>("/system-health/");
}

export function controlProcessingNode(
  id: number,
  payload: { command: "start" | "pause" | "resume" | "drain" | "restart" | "stop" | "upgrade" | "reconfigure"; reason?: string; parameters?: Record<string, unknown> },
): Promise<ProcessingNode> {
  return postResource<ProcessingNode>(`/processing-nodes/${id}/control/`, payload);
}

export function markProcessingNodeOffline(id: number, reason?: string): Promise<ProcessingNode> {
  return postResource<ProcessingNode>(`/processing-nodes/${id}/mark-offline/`, { reason: reason ?? "" });
}

export function fetchProcessingNodeEvents(id: number): Promise<import("./types").ProcessingNodeEvent[]> {
  return getResource(`/processing-nodes/${id}/events/`);
}

export function runProcessingNodeDiagnostics(id: number, checks?: string[]) {
  return postResource(`/processing-nodes/${id}/diagnostics/`, { checks });
}

export function fetchProcessingPipelines(params?: ListParams): Promise<Paginated<ProcessingPipeline>> {
  return paginatedResource<ProcessingPipeline>("/processing-pipelines/", { ordering: "name", ...params });
}

export function fetchDeploymentSettings(): Promise<DeploymentSettings> {
  return getResource<DeploymentSettings>("/deployment-settings/");
}

export function updateDeploymentSettings(
  payload: Partial<Pick<DeploymentSettings, "prtc_skyline_pipeline" | "targeted_skyline_pipeline" | "metadata">>,
) {
  return patchResource<DeploymentSettings>("/deployment-settings/", payload);
}

export function fetchDeploymentReleases(params?: ListParams): Promise<Paginated<DeploymentRelease>> {
  return paginatedResource<DeploymentRelease>("/deployment-releases/", { ordering: "-created_at", ...params });
}
export function createDeploymentRelease(payload: Partial<DeploymentRelease>): Promise<DeploymentRelease> {
  return postResource<DeploymentRelease>("/deployment-releases/", payload);
}
export function promoteDeploymentRelease(id: number): Promise<DeploymentRelease> {
  return postResource<DeploymentRelease>(`/deployment-releases/${id}/promote/`, {});
}
export function rolloutDeploymentRelease(id: number, node_ids?: number[]): Promise<unknown> {
  return postResource(`/deployment-releases/${id}/rollout/`, node_ids?.length ? { node_ids } : {});
}
export function verifyDeploymentRelease(id: number, rollback = true): Promise<unknown> {
  return postResource(`/deployment-releases/${id}/verify/`, { rollback });
}
export function fetchDeploymentReleaseAudit(): Promise<Array<{ id: number; created_at: string; message: string; actor_username?: string; payload: Record<string, unknown> }>> {
  return getResource("/deployment-releases/audit/");
}
export function sendNotificationTest(): Promise<{ sent: number; detail: string }> {
  return postResource("/notifications/test/", {});
}

export function fetchInstrumentConfigurations(params?: ListParams): Promise<Paginated<InstrumentConfiguration>> {
  return paginatedResource<InstrumentConfiguration>("/instrument-configurations/", { ordering: "name", ...params });
}

export function fetchFacilities(params?: ListParams): Promise<Paginated<Facility>> {
  return paginatedResource<Facility>("/facilities/", { ordering: "name", ...params });
}

export function fetchInstruments(params?: ListParams): Promise<Paginated<Instrument>> {
  return paginatedResource<Instrument>("/instruments/", { ordering: "nickname", ...params });
}

export type InstrumentConfigurationPayload = Omit<InstrumentConfiguration, "id" | "created_at" | "updated_at">;

export function createInstrumentConfiguration(payload: InstrumentConfigurationPayload): Promise<InstrumentConfiguration> {
  return postResource("/instrument-configurations/", payload);
}

export function updateInstrumentConfiguration(id: number, payload: InstrumentConfigurationPayload): Promise<InstrumentConfiguration> {
  return patchResource(`/instrument-configurations/${id}/`, payload);
}

export function createInstrument(payload: Omit<Instrument, "id" | "created_at" | "updated_at">): Promise<Instrument> {
  return postResource("/instruments/", payload);
}

export function fetchAcquisitionAgents(params?: ListParams): Promise<Paginated<AcquisitionAgent>> {
  return paginatedResource<AcquisitionAgent>("/acquisition-agents/", { ordering: "name", ...params });
}

export function updateAcquisitionAgent(id: number, payload: { ms_instrument: number | null }): Promise<AcquisitionAgent> {
  return patchResource(`/acquisition-agents/${id}/`, payload);
}

export type ProvisionedAgent = {
  role: "acquisition_agent" | "processor";
  id: number;
  name: string;
  node_type?: string;
  provisioning_status: "pending" | "ready";
  active?: boolean;
  status?: string;
  last_seen_at?: string | null;
  last_heartbeat_at?: string | null;
};

export type AgentProvisioningIndex = { acquisition_agents: ProvisionedAgent[]; watchers?: ProvisionedAgent[]; processors: ProvisionedAgent[] };
export type AgentProvisioningCreated = {
  role: "acquisition_agent" | "processor";
  id: number;
  name: string;
  engine?: string;
  token: string;
  provisioning_status: "pending" | "ready";
  instructions: {
    api_url: string;
    install_and_check: string;
    after_ready: string;
    runtime?: "docker" | "host";
    samba?: {
      server: string;
      shares: { raw: string; results: string; shared: string };
      roots: { raw: string; results: string; shared: string };
    };
  };
};

export function fetchAgentProvisioning(): Promise<AgentProvisioningIndex> {
  return getResource("/admin/agents/");
}

export function createProvisionedAgent(payload: Record<string, string | number>): Promise<AgentProvisioningCreated> {
  return postResource("/admin/agents/", payload);
}

export function activateProvisionedAgent(role: "acquisition_agent" | "processor", id: number): Promise<ProvisionedAgent> {
  return postResource(`/admin/agents/${role}/${id}/ready/`, {});
}

export function fetchRawFilesOverview(params?: ListParams): Promise<RawFileOverview> {
  const query = new URLSearchParams();
  Object.entries(params ?? {}).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") query.set(key, String(value));
  });
  return getResource<RawFileOverview>(`/raw-files/overview/${query.toString() ? `?${query}` : ""}`);
}

export function fetchSamples(params: ListParams): Promise<Paginated<Sample>> {
  return paginatedResource<Sample>("/samples/", { ordering: "name", ...params });
}

export function fetchRuns(params: ListParams): Promise<Paginated<Run>> {
  return paginatedResource<Run>("/runs/", { ordering: "worklist_position", ...params });
}

export function fetchRunSummary(id: number): Promise<RunSummary> {
  return getResource<RunSummary>(`/runs/${id}/summary/`);
}

export function fetchAcquisitions(params: ListParams): Promise<Paginated<AcquisitionWorklist>> {
  return paginatedResource<AcquisitionWorklist>("/acquisition-worklists/", { ordering: "-updated_at", ...params });
}

export function fetchQcOverview(params?: ListParams): Promise<QcOverview> {
  const query = new URLSearchParams();
  Object.entries(params ?? {}).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") query.set(key, String(value));
  });
  return getResource<QcOverview>(`/qc/overview/${query.toString() ? `?${query}` : ""}`);
}

export function fetchQcDetails(params?: ListParams): Promise<QcDetails> {
  const query = new URLSearchParams();
  Object.entries(params ?? {}).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") query.set(key, String(value));
  });
  return getResource<QcDetails>(`/qc/details/${query.toString() ? `?${query}` : ""}`);
}

export function fetchQcStandards(params?: ListParams): Promise<Paginated<QcStandard>> {
  return paginatedResource<QcStandard>("/qc-standards/", { page_size: 200, ...params });
}

export function createQcStandard(payload: Partial<QcStandard>): Promise<QcStandard> {
  return postResource<QcStandard>("/qc-standards/", payload);
}

export function updateQcStandard(id: number, payload: Partial<QcStandard>): Promise<QcStandard> {
  return patchResource<QcStandard>(`/qc-standards/${id}/`, payload);
}

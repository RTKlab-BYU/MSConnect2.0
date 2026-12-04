import { useMutation, useQuery } from "@tanstack/react-query";
import { BarChart3, BrainCircuit, CheckCircle2, Copy, Download, FileUp, FolderKanban, MessageCircle, RefreshCw, Save, Settings2, UsersRound, X } from "lucide-react";
import type { FormEvent, ReactNode } from "react";
import { useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";

import { MetricCard, PageHero } from "@/components/layout/page-section";
import { Breadcrumbs } from "@/components/ui/breadcrumb";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { StatusBadge } from "@/components/ui/status-badge";
import { ProjectAssistantPanel } from "@/features/projects/project-assistant-panel";
import { FINDINGS_WORKFLOW_COMMANDS } from "@/features/projects/findings-workflow-commands";
import {
  parseWorklistText,
  roleOptions,
  type InstrumentWorklistKind,
  validateWorklistTags,
} from "@/features/projects/worklist-import";
import {
  fetchAcquisitions,
  fetchCurrentUser,
  fetchFileMatchExceptions,
  fetchExperiment,
  fetchExperiments,
  fetchProjectResearcherStatus,
  fetchProjectMembers,
  shareProjectWithUser,
  removeProjectMember,
  fetchAcquisitionRoutes,
  fetchAcquisitionAgents,
  fetchProjectDiannPreflight,
  fetchFindingsWorkspace,
  fetchQcStandards,
  fetchProcessingJobs,
  fetchRawFiles,
  downloadGeneratedWorklist,
  downloadWorklist,
  indexFindingsWorkspace,
  importProjectWorklist,
  prepareFindingsWorkspace,
  queueProjectRuns,
  queueProjectReadyRuns,
  rerunLatestDiannBatch,
  reanalyzeProject,
  reanalyzeProjectRun,
  fetchAnalysisBatches,
  updateProjectDiannSettings,
  resolveFileMatchException,
  queryKeys,
  updateRun,
  updateWorklistEntry,
} from "@/lib/api/queries";
import { queryClient } from "@/lib/api/query-client";
import { formatBytes, formatDate } from "@/lib/format";
import type { AcquisitionWorklist, AnalysisBatch, FileMatchException, FindingsWorkspace, ProjectResearcherRun, RawFile, WorklistImportRow } from "@/lib/api/types";
import { isOperatorRole } from "@/lib/ui-surface";

const runStatusOptions = ["planned", "acquired", "imported", "processed", "failed"] as const;

function runProgressStatus(row: ProjectResearcherRun): string {
  if (row.run.status === "failed" || row.raw_file?.status === "failed" || row.processing_job?.status === "failed") return "failed";
  if (row.processing_job?.status === "running") return "processing";
  if (row.processing_job?.status === "complete") return "processed";
  if (row.processing_job?.status === "assigned") return "queued";
  if (row.processing_job?.status) return row.processing_job.status;
  if (row.raw_file?.status === "imported") return "uploaded";
  return row.raw_file?.status || row.run.status;
}

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

type EditDraft = {
  runId: number;
  worklistEntryId: number | null;
  runName: string;
  position: string;
  expectedFilename: string;
  fileRole: string;
  status: string;
  hyePairLabel: string;
  notes: string;
};

const defaultDiannSettings = {
  report: "diann-report.parquet",
  q_value: 0.005,
  matrices: true,
  individual_reports: false,
  individual_mass_acc: true,
  individual_windows: true,
  generate_speclib: false,
  fasta_search: false,
  mass_acc: 15,
  mass_acc_ms1: 10,
};

function parseSettings(raw: string): Record<string, unknown> {
  try {
    const parsed: unknown = JSON.parse(raw || "{}");
    return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed as Record<string, unknown> : {};
  } catch {
    return {};
  }
}

const lifecycleSections = [
  ["overview", "Overview"],
  ["worklists", "Worklists"],
  ["acquisition", "Acquisition"],
  ["processing", "Processing"],
  ["qc", "QC"],
] as const;

export default function ProjectWorkspacePage() {
  const params = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const projectId = Number(params.projectId);
  const experimentId = Number(params.experimentId);
  const activeSection = lifecycleSections.some(([section]) => section === params.section) ? params.section! : "overview";
  const quickStartImportError = (location.state as { quickStartImportError?: string } | null)?.quickStartImportError;
  const isExperimentRoute = Number.isFinite(experimentId);
  const [selectedRunId, setSelectedRunId] = useState<number | null>(null);
  const [runPage, setRunPage] = useState(1);
  const [worklistOpen, setWorklistOpen] = useState(false);
  const [worklistName, setWorklistName] = useState("Imported LC-MS worklist");
  const [msWorklistFile, setMsWorklistFile] = useState<File | null>(null);
  const [msWorklistRows, setMsWorklistRows] = useState<WorklistImportRow[]>([]);
  const [lcWorklistFile, setLcWorklistFile] = useState<File | null>(null);
  const [lcWorklistRows, setLcWorklistRows] = useState<WorklistImportRow[]>([]);
  const [worklistError, setWorklistError] = useState("");
  const [shareOpen, setShareOpen] = useState(false);
  const [editDraft, setEditDraft] = useState<EditDraft | null>(null);
  const [selectedRunIds, setSelectedRunIds] = useState<number[]>([]);
  const [workspaceMode, setWorkspaceMode] = useState<"personal" | "shared">("personal");
  const [dataStrategy, setDataStrategy] = useState<"manifest" | "symlink">("manifest");
  const [rerunNotice, setRerunNotice] = useState("");
  const [worklistDownload, setWorklistDownload] = useState<{ id: number; kind: "ms" | "lc" } | null>(null);
  const [worklistDownloadError, setWorklistDownloadError] = useState("");
  const [analysisExecutor, setAnalysisExecutor] = useState<"local" | "slurm">("local");
  const [analysisOrganism, setAnalysisOrganism] = useState("metadata");
  const [presetExperimentId, setPresetExperimentId] = useState(isExperimentRoute ? String(experimentId) : "");
  const [speclibMode, setSpeclibMode] = useState<"reuse" | "rebuild" | "custom">("reuse");
  const [speclibPath, setSpeclibPath] = useState("");
  const [reanalyzeMode, setReanalyzeMode] = useState<"run" | "batch">("batch");
  const [reanalyzeRunId, setReanalyzeRunId] = useState("");
  const [advancedSettings, setAdvancedSettings] = useState(JSON.stringify(defaultDiannSettings, null, 2));
  const [presetSampleType, setPresetSampleType] = useState("real_sample");
  const [selectedWellType, setSelectedWellType] = useState("");
  const [wellTypeMappings, setWellTypeMappings] = useState<Record<string, string>>({});
  const [presetEdited, setPresetEdited] = useState(false);
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [selectedAcquisitionAgentId, setSelectedAcquisitionAgentId] = useState("");
  const statusParams = isExperimentRoute ? { experiment: experimentId } : undefined;
  const presetExperimentParams = isExperimentRoute ? statusParams : presetExperimentId ? { experiment: Number(presetExperimentId) } : undefined;
  const statusQueryKey = queryKeys.projectResearcherStatus(projectId, statusParams);
  const preflightQueryKey = queryKeys.projectDiannPreflight(projectId, presetExperimentParams);

  const statusQuery = useQuery({
    queryKey: statusQueryKey,
    queryFn: () => fetchProjectResearcherStatus(projectId, statusParams),
    enabled: Number.isFinite(projectId),
    refetchInterval: activeSection === "qc" ? 5_000 : 30_000,
  });
  const worklistParams = {
    project: projectId,
    ...(isExperimentRoute ? { experiment: experimentId } : {}),
    page: 1,
    page_size: 100,
  };
  const worklistsQuery = useQuery({
    queryKey: queryKeys.acquisitions(worklistParams),
    queryFn: () => fetchAcquisitions(worklistParams),
    enabled: Number.isFinite(projectId) && activeSection === "worklists",
  });
  const qcStandardsQuery = useQuery({
    queryKey: queryKeys.qcStandards({ active: "true" }),
    queryFn: () => fetchQcStandards({ active: "true" }),
    enabled: activeSection === "qc",
  });
  const preflightQuery = useQuery({
    queryKey: preflightQueryKey,
    queryFn: () => fetchProjectDiannPreflight(projectId, presetExperimentParams),
    enabled: Number.isFinite(projectId) && (activeSection === "acquisition" || activeSection === "worklists" || activeSection === "analysis"),
    refetchInterval: 60_000,
  });
  const experimentsQuery = useQuery({
    queryKey: queryKeys.projectExperiments(projectId),
    queryFn: () => fetchExperiments({ project: projectId, page: 1, page_size: 100 }),
    enabled: Number.isFinite(projectId),
  });
  const experimentQuery = useQuery({
    queryKey: queryKeys.experiment(experimentId),
    queryFn: () => fetchExperiment(experimentId),
    enabled: isExperimentRoute,
  });
  const acquisitionAgentRoutesQuery = useQuery({
    queryKey: queryKeys.acquisitionRoutes({ project: projectId, page: 1, page_size: 100 }),
    queryFn: () => fetchAcquisitionRoutes({ project: projectId, page: 1, page_size: 100 }),
    enabled: Number.isFinite(projectId) && activeSection === "acquisition",
    refetchInterval: 5_000,
  });
  const acquisitionAgentsQuery = useQuery({
    queryKey: queryKeys.acquisitionAgents({ page: 1, page_size: 100, active: "true" }),
    queryFn: () => fetchAcquisitionAgents({ page: 1, page_size: 100, active: "true" }),
    enabled: Number.isFinite(projectId) && activeSection === "acquisition",
    refetchInterval: 15_000,
  });
  const processingJobsQuery = useQuery({
    queryKey: queryKeys.projectProcessingJobs(projectId),
    queryFn: () => fetchProcessingJobs({ project: projectId, page: 1, page_size: 50 }),
    enabled: Number.isFinite(projectId) && (activeSection === "overview" || activeSection === "processing" || activeSection === "acquisition"),
    refetchInterval: 10_000,
  });
  const analysisBatchesQuery = useQuery({
    queryKey: queryKeys.analysisBatches(projectId),
    queryFn: () => fetchAnalysisBatches(projectId),
    enabled: Number.isFinite(projectId) && (activeSection === "overview" || activeSection === "analysis"),
    refetchInterval: 10_000,
  });
  const findingsQuery = useQuery({
    queryKey: queryKeys.findingsWorkspace(projectId),
    queryFn: () => fetchFindingsWorkspace(projectId),
    enabled: Number.isFinite(projectId) && activeSection === "analysis",
  });
  const currentUserQuery = useQuery({
    queryKey: queryKeys.currentUser(),
    queryFn: fetchCurrentUser,
  });
  const data = statusQuery.data;
  const project = data?.project;
  const isOperator = isOperatorRole(currentUserQuery.data?.global_role);
  const canManageSharing = Boolean(project && (project.owner === currentUserQuery.data?.id || currentUserQuery.data?.global_role === "admin"));
  const experiment = experimentQuery.data ?? data?.experiment ?? null;
  const experiments = useMemo(() => experimentsQuery.data?.results ?? [], [experimentsQuery.data?.results]);
  const runs = useMemo(() => data?.runs ?? [], [data?.runs]);
  const visibleRuns = runs.slice((runPage - 1) * 50, runPage * 50);
  const worklists = worklistsQuery.data?.results ?? [];
  const acquisitionRoutes = acquisitionAgentRoutesQuery.data?.results ?? [];
  const selectedAcquisitionRoute = acquisitionRoutes.find((route) => String(route.id) === selectedAcquisitionAgentId);
  const selectedAcquisitionAgent = acquisitionAgentsQuery.data?.results.find((agent) => String(agent.id) === String(selectedAcquisitionRoute?.agent));
  const qcStandards = qcStandardsQuery.data?.results ?? [];
  const selectedRun = runs.find((row) => row.run.id === selectedRunId) ?? runs[0];
  const readyToProcess = runs.filter((row) => row.raw_file && !row.processing_job);
  const selectedRows = runs.filter((row) => selectedRunIds.includes(row.run.id));
  const selectedReadyRows = selectedRows.filter((row) => row.raw_file && !row.processing_job);
  const allSelected = Boolean(runs.length) && selectedRunIds.length === runs.length;
  const worklistTagError = useMemo(() => validateWorklistTags(msWorklistRows), [msWorklistRows]);
  const detectedWellTypes = useMemo(() => Array.from(new Set(runs.flatMap(({ sample, worklist_entry_metadata }) => {
    const metadata = { ...(sample.metadata ?? {}), ...(worklist_entry_metadata ?? {}) };
    return [metadata.well_type, metadata.vendor_sample_type, metadata.generator_condition_type, metadata.sample_type, metadata.sample_type_name]
      .map((value) => String(value ?? "").trim())
      .filter(Boolean);
  }))).sort((a, b) => a.localeCompare(b)), [runs]);
  const diannSettingsForm = parseSettings(advancedSettings);

  useEffect(() => {
    if (!selectedWellType && detectedWellTypes.length) setSelectedWellType(detectedWellTypes[0]);
    setWellTypeMappings((current) => Object.fromEntries(detectedWellTypes.map((wellType) => [
      wellType,
      current[wellType] ?? (/blank/i.test(wellType) ? "blank" : /hye|qc|control/i.test(wellType) ? "qc_hye" : /library/i.test(wellType) ? "library" : "real_sample"),
    ])));
  }, [detectedWellTypes, selectedWellType]);

  useEffect(() => {
    setRunPage(1);
    setSelectedRunIds([]);
    setSelectedRunId(null);
  }, [projectId, experimentId]);
  useEffect(() => {
    if (!isExperimentRoute && !presetExperimentId && experiments.length === 1) {
      setPresetExperimentId(String(experiments[0].id));
    }
  }, [experiments, isExperimentRoute, presetExperimentId]);
  const latestDiannJob = useMemo(
    () =>
      (processingJobsQuery.data?.results ?? []).find(
        (job) => job.required_engine.toLowerCase().includes("diann") || job.pipeline_name.toLowerCase().includes("diann"),
      ) ??
      (processingJobsQuery.data?.results ?? [])[0] ??
      null,
    [processingJobsQuery.data?.results],
  );
  const pageEyebrow = isExperimentRoute ? "Experiment workspace" : "Project workspace";
  const pageTitle = experiment?.name ?? project?.code ?? "Loading project";
  const pageDescription = isExperimentRoute
    ? experiment
      ? `${project?.code ?? "Project"} · ${experiment.hypothesis || "Single acquisition series"}`
      : "Loading experiment."
    : project?.title ?? "Retrieving project status.";

  async function downloadWorklistCsv(worklist: AcquisitionWorklist, kind: "ms" | "lc") {
    setWorklistDownload({ id: worklist.id, kind });
    setWorklistDownloadError("");
    const artifacts = worklist.metadata?.generator_artifacts;
    const artifactFilename = artifacts && typeof artifacts === "object"
      ? (artifacts as Record<string, unknown>)[`${kind}_filename`]
      : undefined;
    const hasGeneratedArtifact = typeof artifactFilename === "string" && artifactFilename.length > 0;
    try {
      const blob = hasGeneratedArtifact
        ? await downloadGeneratedWorklist(worklist.id, kind)
        : await downloadWorklist(worklist.id, kind);
      const stem = (project?.code || worklist.name).replace(/[^A-Za-z0-9_-]+/g, "_").replace(/^[_-]+|[_-]+$/g, "") || "worklist";
      downloadBlob(blob, `${stem}_${kind}.csv`);
    } catch (error) {
      setWorklistDownloadError(error instanceof Error ? error.message : `The ${kind.toUpperCase()} worklist could not be downloaded.`);
    } finally {
      setWorklistDownload(null);
    }
  }

  function updateDiannSetting(key: string, value: unknown) {
    setAdvancedSettings(JSON.stringify({ ...parseSettings(advancedSettings), [key]: value }, null, 2));
    setPresetEdited(true);
  }

  const importMutation = useMutation({
    mutationFn: () =>
      importProjectWorklist(projectId, {
        worklist_name: worklistName,
        experiment_name: experiment?.name ?? undefined,
        rows: worklistRowsForImport(msWorklistRows),
        ms_filename: msWorklistFile?.name,
        lc_filename: lcWorklistFile?.name,
        lc_rows: worklistRowsForImport(lcWorklistRows),
      }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: statusQueryKey });
      await queryClient.invalidateQueries({ queryKey: preflightQueryKey });
      await queryClient.invalidateQueries({ queryKey: queryKeys.projectExperiments(projectId) });
      await queryClient.invalidateQueries({ queryKey: queryKeys.acquisitions(worklistParams) });
      setWorklistOpen(false);
      setMsWorklistFile(null);
      setMsWorklistRows([]);
      setLcWorklistFile(null);
      setLcWorklistRows([]);
      setWorklistError("");
    },
    onError: (error) => setWorklistError(error instanceof Error ? error.message : "Could not import worklist."),
  });
  const queueMutation = useMutation({
    mutationFn: () => queueProjectReadyRuns(projectId, isExperimentRoute ? experimentId : undefined),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: statusQueryKey });
    },
  });
  const queueSelectedMutation = useMutation({
    mutationFn: () => queueProjectRuns(projectId, selectedReadyRows.map((row) => row.run.id), isExperimentRoute ? experimentId : undefined),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: statusQueryKey });
      setSelectedRunIds([]);
    },
  });
  const rerunBatchMutation = useMutation({
    mutationFn: () => rerunLatestDiannBatch(projectId),
    onSuccess: async (result) => {
      await queryClient.invalidateQueries({ queryKey: statusQueryKey });
      await queryClient.invalidateQueries({ queryKey: queryKeys.projectSummary(projectId) });
      setRerunNotice(
        `Converted ${result.converted} file${result.converted === 1 ? "" : "s"} and requeued ${result.rerun} DIA-NN job${result.rerun === 1 ? "" : "s"}.`,
      );
    },
  });
  const savePresetMutation = useMutation({
    mutationFn: () => {
      const targetExperiment = isExperimentRoute ? experimentId : Number(presetExperimentId);
      if (!targetExperiment) throw new Error("Choose an experiment with a processing worklist to save its DIA-NN presets.");
      const parsed: unknown = JSON.parse(advancedSettings || "{}");
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("DIA-NN settings must be a JSON object.");
      return updateProjectDiannSettings(projectId, targetExperiment, parsed as Record<string, unknown>, presetSampleType);
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: preflightQueryKey });
      setPresetEdited(false);
      setRerunNotice(`Saved DIA-NN preset for ${presetSampleType.replaceAll("_", " ")}.`);
    },
  });
  const reanalyzeMutation = useMutation({
    mutationFn: () => {
      let diannSettings: Record<string, unknown>;
      try {
        const parsed: unknown = JSON.parse(advancedSettings || "{}");
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("DIA-NN advanced settings must be a JSON object.");
        diannSettings = parsed as Record<string, unknown>;
      } catch (error) {
        throw new Error(error instanceof Error ? error.message : "Invalid DIA-NN advanced settings JSON.");
      }
      const organismOptions: Record<string, string[]> = {
        hye: ["human", "yeast", "ecoli"], human: ["human"], pig: ["pig"], rat: ["rat"], mouse: ["mouse"],
      };
      return reanalyzeProject(projectId, {
        executor: analysisExecutor,
        ...(isExperimentRoute ? { experiment: experimentId } : {}),
        ...(analysisOrganism === "metadata" ? {} : { organisms: organismOptions[analysisOrganism] }),
        diann_settings: presetEdited ? diannSettings : {},
        sample_type: presetSampleType,
        speclib_mode: speclibMode,
        ...(speclibMode === "custom" ? { speclib_path: speclibPath.trim() } : {}),
      });
    },
    onSuccess: async (batches: AnalysisBatch[]) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: statusQueryKey }),
        queryClient.invalidateQueries({ queryKey: queryKeys.projectProcessingJobs(projectId) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.analysisBatches(projectId) }),
      ]);
      setRerunNotice(`Queued ${batches.length} experiment analysis batch${batches.length === 1 ? "" : "es"} on ${analysisExecutor === "slurm" ? "BYU Slurm" : "local processors"}.`);
    },
  });
  const reanalyzeRunMutation = useMutation({
    mutationFn: () => reanalyzeProjectRun(projectId, Number(reanalyzeRunId)),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: statusQueryKey }),
        queryClient.invalidateQueries({ queryKey: queryKeys.projectProcessingJobs(projectId) }),
      ]);
      setRerunNotice("Queued the selected run for DIA-NN reanalysis.");
    },
  });
  const editMutation = useMutation({
    mutationFn: async (draft: EditDraft) => {
      await updateRun(draft.runId, {
        run_name: draft.runName,
        status: draft.status as ProjectResearcherRun["run"]["status"],
      });
      if (draft.worklistEntryId) {
        await updateWorklistEntry(draft.worklistEntryId, {
          position: Number(draft.position),
          expected_filename: draft.expectedFilename,
          file_role: draft.fileRole,
          hye_pair_label: draft.hyePairLabel,
          notes: draft.notes,
        });
      }
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: statusQueryKey });
      setEditDraft(null);
    },
  });
  const prepareWorkspaceMutation = useMutation({
    mutationFn: () => prepareFindingsWorkspace(projectId, { mode: workspaceMode, data_strategy: dataStrategy }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.findingsWorkspace(projectId) });
    },
  });
  const indexWorkspaceMutation = useMutation({
    mutationFn: (workspaceId: number) => indexFindingsWorkspace(workspaceId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.findingsWorkspace(projectId) });
    },
  });

  const health = data?.system_health.status ?? "yellow";
  const healthLabel = health === "green" ? "System green" : health === "red" ? "System red" : "System yellow";
  const healthClass = health === "green" ? "bg-success/10 text-success" : health === "red" ? "bg-destructive/10 text-destructive" : "bg-warning/15 text-warning";

  function onWorklistFile(file: File | undefined, kind: InstrumentWorklistKind) {
    if (kind === "ms") {
      setMsWorklistFile(file ?? null);
      setMsWorklistRows([]);
    } else {
      setLcWorklistFile(file ?? null);
      setLcWorklistRows([]);
    }
    setWorklistError("");
    if (!file) return;
    file
      .text()
      .then((text) => {
        const parsedRows = parseWorklistText(text, kind);
        if (kind === "ms") setMsWorklistRows(parsedRows);
        else setLcWorklistRows(parsedRows);
      })
      .catch((error) => setWorklistError(error instanceof Error ? error.message : "Could not read worklist file."));
  }

  function submitWorklist(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!msWorklistRows.length) {
      setWorklistError("Choose a valid MS CSV or TSV worklist. The MS file defines the planned runs.");
      return;
    }
    if (worklistTagError) {
      setWorklistError(worklistTagError);
      return;
    }
    importMutation.mutate();
  }

  function startEdit(row: ProjectResearcherRun) {
    setEditDraft({
      runId: row.run.id,
      worklistEntryId: row.worklist_entry_id,
      runName: row.run.run_name,
      position: String(row.run.worklist_position ?? ""),
      expectedFilename: row.run.expected_filename,
      fileRole: row.run.file_role,
      status: row.run.status,
      hyePairLabel: row.run.hye_pair_label,
      notes: "",
    });
    setSelectedRunId(row.run.id);
  }

  function toggleRunSelected(runId: number) {
    setSelectedRunIds((current) => (current.includes(runId) ? current.filter((id) => id !== runId) : [...current, runId]));
  }

  function toggleAllSelected() {
    setSelectedRunIds(allSelected ? [] : runs.map((row) => row.run.id));
  }

  return (
    <div className="grid gap-4">
      <Breadcrumbs
        items={[
          { label: "Projects", href: "/projects" },
          { label: project?.code ?? "Project", href: project ? `/projects/${projectId}` : "/projects" },
          ...(isExperimentRoute ? [{ label: experiment?.name ?? "Experiment" }] : []),
        ]}
      />

      <PageHero
        eyebrow={pageEyebrow}
        title={pageTitle}
        description={pageDescription}
        actions={canManageSharing ? <Button type="button" variant="secondary" onClick={() => setShareOpen(true)}><UsersRound className="h-4 w-4" />Share project</Button> : undefined}
      />
      {project ? <ProjectSharingDialog projectId={project.id} open={shareOpen} onOpenChange={setShareOpen} /> : null}
      {quickStartImportError ? <div role="alert" className="rounded-md border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">Project created, but its worklist could not be imported: {quickStartImportError} Use Import worklist below to retry.</div> : null}
      <div className="flex min-w-0 flex-wrap items-center gap-2">
            {project ? <StatusBadge status={project.status} /> : null}
            <span className={`inline-flex h-9 items-center rounded-sm px-3 text-sm font-semibold ${healthClass}`}>{healthLabel}</span>
            {experiments.length > 1 ? (
              <Select
                value={isExperimentRoute ? String(experimentId) : "project"}
                onValueChange={(value) => navigate(value === "project" ? `/projects/${projectId}/overview` : `/projects/${projectId}/experiments/${value}/overview`)}
              >
                <SelectTrigger className="h-9 w-full max-w-full bg-background sm:w-64"><SelectValue placeholder="Select experiment" /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="project">All project runs</SelectItem>
                  {experiments.map((item) => <SelectItem key={item.id} value={String(item.id)}>{item.name}</SelectItem>)}
                </SelectContent>
              </Select>
            ) : null}
            {experiments.length === 1 && !isExperimentRoute ? (
              <Button asChild variant="ghost" className="min-w-0 max-w-full">
                <Link to={`/projects/${projectId}/experiments/${experiments[0].id}/overview`}>
                  <span className="block max-w-[min(70vw,24rem)] truncate">Open experiment · {experiments[0].name}</span>
                </Link>
              </Button>
            ) : null}
            {isExperimentRoute ? (
              <Button asChild variant="secondary">
                <Link to={`/projects/${projectId}/overview`}>Project overview</Link>
              </Button>
            ) : null}
            <Button type="button" variant={assistantOpen ? "secondary" : "ghost"} className="ml-auto" aria-expanded={assistantOpen} onClick={() => setAssistantOpen((open) => !open)}>
              {assistantOpen ? <X className="h-4 w-4" /> : <MessageCircle className="h-4 w-4" />}
              {assistantOpen ? "Close assistant" : "Ask assistant"}
            </Button>
            {activeSection === "worklists" ? <>
            {canManageSharing ? <Button asChild variant="secondary"><Link to={`/worklist-generator?project=${projectId}${isExperimentRoute ? `&experiment=${experimentId}` : ""}`}>Generate worklist</Link></Button> : null}
            {canManageSharing ? <Dialog open={worklistOpen} onOpenChange={setWorklistOpen}>
              <DialogTrigger asChild>
                <Button>
                  <FileUp className="h-4 w-4" />
                  Import worklist
                </Button>
              </DialogTrigger>
              <DialogContent className="max-h-[90vh] max-w-4xl overflow-auto">
                <DialogHeader>
                  <DialogTitle>Import an instrument worklist</DialogTitle>
                  <DialogDescription>
                    Upload the MS worklist and its matching LC sequence when available. Review and tag MS rows in the preview; MSConnect stores the resulting samples, roles, and metadata with this experiment.
                    {isExperimentRoute ? " The import will attach to the selected experiment." : " The import will attach to the default experiment for this project."}
                  </DialogDescription>
                </DialogHeader>
                <form className="grid gap-4" onSubmit={submitWorklist}>
                  <label className="grid gap-1 text-sm font-semibold">
                    Worklist name
                    <Input aria-label="Worklist name" value={worklistName} onChange={(event) => setWorklistName(event.target.value)} />
                  </label>
                  <div className="grid gap-3 md:grid-cols-2">
                    <WorklistFilePicker kind="ms" file={msWorklistFile} count={msWorklistRows.length} required onFile={(file) => onWorklistFile(file, "ms")} />
                    <WorklistFilePicker kind="lc" file={lcWorklistFile} count={lcWorklistRows.length} onFile={(file) => onWorklistFile(file, "lc")} />
                  </div>
                  <details className="rounded-md bg-muted px-3 py-2 text-sm">
                    <summary className="cursor-pointer font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">Download anonymized paired examples</summary>
                    <div className="mt-3 grid gap-3 sm:grid-cols-3">
                      <WorklistExampleLinks label="HYE and library" stem="hye" />
                      <WorklistExampleLinks label="Blanks" stem="blank" />
                      <WorklistExampleLinks label="Preamble and prep QC" stem="preamble" />
                    </div>
                    <a className="mt-3 inline-block text-xs underline underline-offset-2" href="/static/app/worklist-examples/README.md" download>Read the tagging guide</a>
                  </details>
                  <p className="text-xs text-muted-foreground">Unknown vendor rows need a role. Blank rows need a blank type; QC rows need a stage and material.</p>
                  <WorklistPreview
                    rows={msWorklistRows}
                    onRowChange={(index, update) => setMsWorklistRows((current) => current.map((row, rowIndex) => rowIndex === index ? update(row) : row))}
                  />
                  {worklistError || worklistTagError ? <div className="rounded-lg border border-destructive/30 bg-destructive/10 p-3 text-sm text-destructive" role="alert" aria-live="polite">{worklistError || worklistTagError}</div> : null}
                  <div className="flex justify-end gap-2 border-t pt-3">
                    <Button type="button" variant="secondary" onClick={() => setWorklistOpen(false)}>
                      Cancel
                    </Button>
                    <Button type="submit" disabled={importMutation.isPending || !msWorklistRows.length || Boolean(worklistTagError) || (isExperimentRoute && !experiment)}>
                      {importMutation.isPending ? "Importing..." : "Import worklist"}
                    </Button>
                  </div>
                </form>
              </DialogContent>
            </Dialog> : null}
            </> : null}
      </div>

      <nav aria-label="Project lifecycle" className="flex min-w-0 flex-wrap gap-1 overflow-hidden rounded-lg bg-muted p-1">
        {lifecycleSections.map(([id, label]) => (
          <Link
            key={id}
            to={workspaceSectionPath(projectId, isExperimentRoute ? experimentId : null, id)}
            aria-current={activeSection === id ? "page" : undefined}
            className={`max-w-full rounded-md px-3 py-2 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${activeSection === id ? "bg-card font-semibold text-foreground shadow-sm" : "text-muted-foreground hover:bg-card/70 hover:text-foreground"}`}
          >{label}</Link>
        ))}
      </nav>

      {activeSection === "overview" ? <>
      <section aria-label="Project lifecycle stages" className="grid min-w-0 gap-3 md:grid-cols-2 2xl:grid-cols-4">
        <LifecycleStage title="Planning" number="01" description="Project context and experimental setup">
          <LifecycleItem label="Project entry" complete={Boolean(project)} detail={project?.code ?? "Loading project"} />
          <LifecycleItem label="Background / description" complete={Boolean(project?.description?.trim())} detail={project?.description?.trim() ? "Description added" : "Add context in project settings"} />
          <LifecycleItem label="Metadata" complete={runs.some((row) => Object.keys(row.sample.metadata ?? {}).length > 0)} detail={`${new Set(runs.map((row) => row.sample.id)).size} sample${new Set(runs.map((row) => row.sample.id)).size === 1 ? "" : "s"} with run records`} />
          <LifecycleLink to={workspaceSectionPath(projectId, isExperimentRoute ? experimentId : null, "worklists")} label="Worklists" complete={runs.some((row) => row.worklist_entry_id)} detail={runs.some((row) => row.worklist_entry_id) ? "Worklist entries available" : "Create or import a worklist"} />
        </LifecycleStage>
        <LifecycleStage title="Acquisitions" number="02" description="Sample readiness and instrument runs">
          <LifecycleItem label="Samples prepared" complete={runs.length > 0} detail={`${new Set(runs.map((row) => row.sample.id)).size} sample${new Set(runs.map((row) => row.sample.id)).size === 1 ? "" : "s"} in workspace`} />
          <LifecycleLink to={workspaceSectionPath(projectId, isExperimentRoute ? experimentId : null, "worklists")} label="Acquisition schedule" complete={runs.some((row) => row.worklist_entry_id)} detail={runs.some((row) => row.worklist_entry_id) ? "Schedule available" : "No schedule linked"} />
          <LifecycleLink to={workspaceSectionPath(projectId, isExperimentRoute ? experimentId : null, "acquisition")} label="Running / acquired" complete={runs.some((row) => ["acquired", "imported", "processed"].includes(row.run.status))} detail={`${runs.filter((row) => ["acquired", "imported", "processed"].includes(row.run.status)).length} of ${runs.length} runs acquired`} />
        </LifecycleStage>
        <LifecycleStage title="Analysis" number="03" description="Processing and quality review">
          <LifecycleLink to={workspaceSectionPath(projectId, isExperimentRoute ? experimentId : null, "processing")} label="DIA-NN processing" complete={runs.some((row) => Boolean(row.processing_job))} detail={`${runs.filter((row) => Boolean(row.processing_job)).length} runs with processing jobs`} />
          <LifecycleLink to={workspaceSectionPath(projectId, isExperimentRoute ? experimentId : null, "qc")} label="QC review" complete={runs.some((row) => row.raw_file)} detail={`${runs.filter((row) => row.raw_file).length} raw files ready for QC`} />
          <LifecycleItem label="Analysis outputs" complete={runs.some((row) => row.stats.reported_protein_count > 0)} detail={runs.some((row) => row.stats.reported_protein_count > 0) ? "Protein results are available" : "Results appear after processing"} />
        </LifecycleStage>
        <LifecycleStage title="Publish" number="04" description="Prepare outputs for sharing">
          <LifecycleItem label="Figures" complete={false} detail="Review figures before sharing" />
          <LifecycleItem label="Findings summary" complete={Boolean(findingsQuery.data)} detail={findingsQuery.data ? "Findings workspace ready" : "Add and review project findings"} />
          <LifecycleItem label="Publish to PRIDE" complete={false} detail="Publishing integration is planned" />
        </LifecycleStage>
      </section>
      </> : null}

      {activeSection === "acquisition" ? <>
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div><CardTitle>Live acquisition agents</CardTitle><CardDescription>Choose a project agent and review its latest LC setup validation. Status updates every five seconds.</CardDescription></div>
            <Button type="button" variant="secondary" disabled={!selectedAcquisitionAgentId || acquisitionAgentRoutesQuery.isFetching || acquisitionAgentsQuery.isFetching} onClick={() => { void acquisitionAgentRoutesQuery.refetch(); void acquisitionAgentsQuery.refetch(); }}>
              <RefreshCw className="h-4 w-4" />{acquisitionAgentRoutesQuery.isFetching || acquisitionAgentsQuery.isFetching ? "Checking…" : "Refresh LC setup"}
            </Button>
          </div>
        </CardHeader>
        <CardContent className="grid min-w-0 gap-3">
          <label className="grid max-w-xl gap-1 text-sm font-medium">Acquisition agent
            <Select value={selectedAcquisitionAgentId} onValueChange={setSelectedAcquisitionAgentId}>
              <SelectTrigger aria-label="Choose acquisition agent"><SelectValue placeholder="Choose an agent assigned to this project" /></SelectTrigger>
              <SelectContent>
                {(acquisitionAgentRoutesQuery.data?.results ?? []).map((route) => <SelectItem key={route.id} value={String(route.id)}>{route.agent_name} · {route.name}</SelectItem>)}
              </SelectContent>
            </Select>
          </label>
          {acquisitionRoutes.filter((route) => !selectedAcquisitionAgentId || String(route.id) === selectedAcquisitionAgentId).map((route) => <div key={route.id} className="grid min-w-0 gap-2 rounded-md bg-muted p-3 md:grid-cols-[minmax(0,1fr)_auto_auto] md:items-center">
            <div className="min-w-0"><div className="break-words font-semibold">{route.agent_name} · {route.name}</div><div className="mt-1 break-all text-xs text-muted-foreground">{route.source_prefix || "Project root"} → {route.spool_folder || "Spool root"} · {route.mode}</div><div className="mt-1 text-xs text-muted-foreground">Last agent check-in: {route.agent_last_seen_at ? formatDate(route.agent_last_seen_at) : "Never"}</div></div>
            <StatusBadge status={route.agent_status === "online" ? "complete" : route.agent_status === "stale" ? "warning" : "failed"} />
            <StatusBadge status={route.status} />
          </div>)}
          {selectedAcquisitionAgentId ? <div className="grid gap-1 rounded-md border p-3 text-xs" role="status"><span className="font-semibold">LC setup check</span><span className="text-muted-foreground">{acquisitionAgentRoutesQuery.isFetching || acquisitionAgentsQuery.isFetching ? "Refreshing agent and route status…" : selectedAcquisitionRoute?.agent_status === "online" ? "Agent is online. Review the configured route and its latest local validation below." : "Agent is offline or has not checked in. Check the acquisition PC and LC spool configuration."}</span><span className="break-words text-muted-foreground">Latest local validation: {selectedAcquisitionAgent?.last_validation && Object.keys(selectedAcquisitionAgent.last_validation).length ? JSON.stringify(selectedAcquisitionAgent.last_validation) : "No validation report recorded yet."}</span></div> : null}
          {!acquisitionAgentRoutesQuery.data?.results.length ? <div className="border border-dashed p-4 text-sm text-muted-foreground">{acquisitionAgentRoutesQuery.isLoading ? "Loading project acquisition routes…" : "No acquisition routes are assigned to this project yet."}</div> : null}
          {acquisitionAgentRoutesQuery.isError ? <div role="alert" className="text-sm text-destructive">Could not load project acquisition routes: {acquisitionAgentRoutesQuery.error.message}</div> : null}
        </CardContent>
      </Card>
      <Card id="acquisition" className="scroll-mt-36">
        <CardHeader>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <CardTitle>DIA-NN preflight</CardTitle>
              <CardDescription>Resolved settings and command options that will be used for this project before upload or queueing.</CardDescription>
            </div>
            <Button variant="secondary" onClick={() => preflightQuery.refetch()} disabled={preflightQuery.isFetching}>
              <RefreshCw className="h-4 w-4" />
              {preflightQuery.isFetching ? "Refreshing..." : "Refresh preflight"}
            </Button>
          </div>
        </CardHeader>
        <CardContent className="grid gap-3">
          <div className="grid gap-2 md:grid-cols-4">
            <div className="rounded-md border p-3"><div className="text-xs text-muted-foreground">DIA-NN settings</div><div className="mt-1 font-semibold">{preflightQuery.data?.is_valid ? "Appropriate" : preflightQuery.isLoading ? "Checking…" : "Needs review"}</div></div>
            <div className="rounded-md border p-3"><div className="text-xs text-muted-foreground">Preset</div><div className="mt-1 truncate font-semibold">{preflightQuery.data?.processing_preset || "Not configured"}</div></div>
            <div className="rounded-md border p-3"><div className="text-xs text-muted-foreground">Engine</div><div className="mt-1 font-semibold">DIA-NN {preflightQuery.data?.diann_version || "—"}</div></div>
            <div className="rounded-md border p-3"><div className="text-xs text-muted-foreground">Current acquisition</div><div className="mt-1 font-semibold">{latestDiannJob?.status === "running" ? "Processing live" : `${readyToProcess.length} runs ready`}</div></div>
          </div>
          <details className="rounded-md border px-3 py-2">
            <summary className="cursor-pointer text-sm font-semibold">DIA-NN configuration and validation details</summary>
            <div className="mt-3 grid min-w-0 gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(220px,320px)]">
          <div className="grid gap-3">
            <div className="grid gap-2 md:grid-cols-2">
              <div className="rounded-md bg-muted p-3">
                <div className="text-xs font-bold uppercase text-muted-foreground">Source</div>
                <div className="mt-1 font-semibold">{preflightQuery.data?.source_label ?? "Loading preflight..."}</div>
                <div className="mt-1 text-sm text-muted-foreground">{preflightQuery.data?.source_detail ?? "Resolve the pipeline snapshot used for upload."}</div>
              </div>
              <div className="rounded-md bg-muted p-3">
                <div className="text-xs font-bold uppercase text-muted-foreground">Preset / version</div>
                <div className="mt-1 font-semibold">{preflightQuery.data?.processing_preset || "-"}</div>
                <div className="mt-1 text-sm text-muted-foreground">DIA-NN {preflightQuery.data?.diann_version || "-"}</div>
              </div>
              <div className="rounded-md bg-muted p-3">
                <div className="text-xs font-bold uppercase text-muted-foreground">Speclib mode</div>
                <div className="mt-1 font-semibold">{speclibModeLabel(preflightQuery.data?.speclib_mode)}</div>
                <div className="mt-1 text-sm text-muted-foreground">{speclibModeDetail(preflightQuery.data?.speclib_mode)}</div>
              </div>
            </div>
            <div className="rounded-md bg-muted p-3">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <div className="text-xs font-bold uppercase text-muted-foreground">Resolved settings</div>
                  <div className="text-sm text-muted-foreground">This is the effective pipeline snapshot after site performance tags are applied.</div>
                </div>
                <StatusBadge status={preflightQuery.data?.is_valid ? "complete" : "warning"} />
              </div>
              <pre className="mt-3 max-h-80 max-w-full overflow-auto whitespace-pre-wrap break-all rounded-lg bg-slate-950 p-4 text-xs text-slate-100">
                <code>{JSON.stringify(preflightQuery.data?.settings ?? {}, null, 2)}</code>
              </pre>
            </div>
          </div>
          <div className="grid gap-3">
            <div className="rounded-md bg-muted p-3">
              <div className="text-xs font-bold uppercase text-muted-foreground">Performance tags</div>
              <pre className="mt-2 max-w-full overflow-auto whitespace-pre-wrap break-all rounded-lg bg-background p-3 text-xs">
                <code>{JSON.stringify(preflightQuery.data?.performance_tags ?? {}, null, 2)}</code>
              </pre>
            </div>
            <div className="rounded-md bg-muted p-3">
              <div className="text-xs font-bold uppercase text-muted-foreground">Experimental tags</div>
              <pre className="mt-2 max-w-full overflow-auto whitespace-pre-wrap break-all rounded-lg bg-background p-3 text-xs">
                <code>{JSON.stringify(preflightQuery.data?.experimental_tags ?? {}, null, 2)}</code>
              </pre>
            </div>
            <div className="rounded-md bg-muted p-3">
              <div className="text-xs font-bold uppercase text-muted-foreground">Validation</div>
              {preflightQuery.data?.validation_errors?.length ? (
                <ul className="mt-2 grid gap-2 text-sm text-destructive">
                  {preflightQuery.data.validation_errors.map((error) => (
                    <li key={error} className="rounded-lg border border-destructive/20 bg-destructive/10 px-3 py-2">
                      {error}
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="mt-2 rounded-md bg-success/10 px-3 py-2 text-sm text-success">
                  No validation errors. The preflight snapshot is ready for upload or processing.
                </div>
              )}
            </div>
            <div className="rounded-md bg-muted p-3">
              <div className="text-xs font-bold uppercase text-muted-foreground">Command options</div>
              <div className="mt-2 flex flex-wrap gap-2">
                {(preflightQuery.data?.options ?? []).length ? (
                  preflightQuery.data?.options.map((option) => (
                    <span key={option} className="rounded-sm bg-background px-2 py-1 font-mono text-xs">
                      {option}
                    </span>
                  ))
                ) : (
                  <span className="text-sm text-muted-foreground">No explicit DIA-NN options resolved.</span>
                )}
              </div>
            </div>
          </div>
            </div>
          </details>
        </CardContent>
      </Card>
      <ProjectRawFileInbox projectId={projectId} experimentId={isExperimentRoute ? experimentId : null} runs={runs} canResolve={isOperator} />
      </> : null}

      {activeSection === "processing" ? <>
      <Card id="processing" className="scroll-mt-36">
        <CardHeader>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <CardTitle>Processing jobs</CardTitle>
              <CardDescription>Recent jobs for this project, with current node and run state.</CardDescription>
            </div>
            <div className="flex flex-wrap gap-2">
              <StatusBadge status={latestDiannJob ? latestDiannJob.status : readyToProcess.length ? "queued" : "planned"} />
              {isOperator ? (
                <Button asChild variant="secondary">
                  <Link to={`/processing?project=${projectId}&pipeline=all&status=all&active=true`}>
                    <BarChart3 className="h-4 w-4" />
                    Open queue
                  </Link>
                </Button>
              ) : null}
            </div>
          </div>
        </CardHeader>
        <CardContent className="grid gap-2">
          <div className="grid gap-2 rounded-md border p-3 sm:grid-cols-[minmax(180px,220px)_minmax(220px,1fr)_auto] sm:items-end">
            <label className="grid gap-1 text-sm font-medium">Reanalysis target
              <Select value={reanalyzeMode} onValueChange={(value) => setReanalyzeMode(value as "run" | "batch")}>
                <SelectTrigger aria-label="Reanalysis target"><SelectValue /></SelectTrigger><SelectContent><SelectItem value="run">Specific run</SelectItem><SelectItem value="batch">Experiment / project batch</SelectItem></SelectContent>
              </Select>
            </label>
            {reanalyzeMode === "run" ? <label className="grid gap-1 text-sm font-medium">Run with raw file
              <Select value={reanalyzeRunId} onValueChange={setReanalyzeRunId}>
                <SelectTrigger aria-label="Run to reanalyze"><SelectValue placeholder="Choose a run" /></SelectTrigger><SelectContent>
                  {runs.filter((row) => row.raw_file).map((row) => <SelectItem key={row.run.id} value={String(row.run.id)}>{row.run.run_name} · {row.raw_file?.filename}</SelectItem>)}
                </SelectContent>
              </Select>
            </label> : <div className="text-sm text-muted-foreground">Reanalyze all eligible sample runs{isExperimentRoute ? ` in ${experiment?.name ?? "this experiment"}` : " across this project"} and rebuild the batch outputs.</div>}
            <Button
              disabled={!isOperator || (reanalyzeMode === "run" ? !reanalyzeRunId || reanalyzeRunMutation.isPending : reanalyzeMutation.isPending)}
              onClick={() => reanalyzeMode === "run" ? reanalyzeRunMutation.mutate() : reanalyzeMutation.mutate()}
            >
              <RefreshCw className="h-4 w-4" />
              {reanalyzeMode === "run" ? (reanalyzeRunMutation.isPending ? "Queueing run…" : "Reanalyze run") : (reanalyzeMutation.isPending ? "Queueing batch…" : "Reanalyze batch")}
            </Button>
          </div>
          {rerunNotice ? <div role="status" className="rounded-md bg-success/10 px-3 py-2 text-sm text-success">{rerunNotice}</div> : null}
          {reanalyzeRunMutation.error instanceof Error ? <div role="alert" className="text-sm text-destructive">{reanalyzeRunMutation.error.message}</div> : null}
          {reanalyzeMutation.error instanceof Error ? <div role="alert" className="text-sm text-destructive">{reanalyzeMutation.error.message}</div> : null}
          {(processingJobsQuery.data?.results ?? []).map((job) => (
            <div key={job.id} className="grid gap-2 rounded-md border p-3 md:grid-cols-[minmax(0,1fr)_130px_160px_150px] md:items-center">
              <div className="min-w-0"><div className="truncate font-medium">{job.run_name || job.raw_file_filename}</div><Link className="block truncate text-xs text-primary underline decoration-dotted underline-offset-4" to={`/projects/${projectId}/samples/${job.sample_id}`}>{job.pipeline_name} {job.pipeline_version} · {job.raw_file_filename}</Link></div>
              <StatusBadge status={job.status} />
              <div className="truncate text-sm text-muted-foreground">{job.node_name || "Awaiting processor"}</div>
              <div className="text-xs text-muted-foreground">{formatDate(job.started_at || job.created_at)}</div>
            </div>
          ))}
          {!processingJobsQuery.data?.results.length ? <div className="rounded-md border border-dashed p-5 text-sm text-muted-foreground">No processing jobs have been created for this project yet.</div> : null}
          <div className="text-xs text-muted-foreground">Refreshes every 10 seconds. Detailed queue controls remain on the processing page.</div>
        </CardContent>
      </Card>
      </> : null}

      {activeSection === "qc" ? <>
      <section id="qc" className="scroll-mt-36">
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div><CardTitle>{isExperimentRoute ? "Experiment QC" : "Project QC"}</CardTitle><CardDescription>Active standard definitions and tagged injections for this {isExperimentRoute ? "experiment" : "project"}.</CardDescription></div>
              <span className="text-xs text-muted-foreground">Updated {statusQuery.dataUpdatedAt ? formatDate(new Date(statusQuery.dataUpdatedAt).toISOString()) : "—"}</span>
            </div>
          </CardHeader>
          <CardContent className="grid gap-3">
            {qcStandardsQuery.isLoading ? <p className="text-sm text-muted-foreground">Loading QC standards…</p> : null}
            {qcStandardsQuery.isError ? <p role="alert" className="text-sm text-destructive">{qcStandardsQuery.error.message}</p> : null}
            {qcStandards.map((standard) => {
              const count = runs.filter((row) => String(row.run.qc_standard ?? "") === String(standard.id) || row.run.qc_program === standard.code).length;
              const standardParams = new URLSearchParams({ standard: String(standard.id), project: String(projectId) });
              if (isExperimentRoute) standardParams.set("experiment", String(experimentId));
              return <Link key={standard.id} to={`/qc?${standardParams}`} className="rounded-md border p-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring hover:border-primary/50"><div className="flex flex-wrap items-center justify-between gap-2"><span className="font-semibold">{standard.name} <span className="font-normal text-muted-foreground">v{standard.version}</span></span><span className="text-sm text-muted-foreground">{count} tagged injection{count === 1 ? "" : "s"}</span></div><p className="mt-1 text-xs text-muted-foreground">{standard.application.replaceAll("_", " ")} · {standard.analysis_type.replaceAll("_", " ")}</p></Link>;
            })}
            {!qcStandardsQuery.isLoading && !qcStandardsQuery.isError && qcStandards.length === 0 ? <div className="rounded-md border border-dashed p-5 text-sm text-muted-foreground">No QC standards are active. An administrator can add standards from Administration → QC standards.</div> : null}
          </CardContent>
        </Card>
      </section>
      </> : null}

      {activeSection === "analysis" ? <>
      <Card>
        <CardHeader>
          <CardTitle>Reanalyze {isExperimentRoute ? "experiment" : "project"}</CardTitle>
          <CardDescription>
            Reprocess each sample raw file with its saved DIA-NN settings, then run one experiment-wide DIA-NN analysis with individual reports and matrices. Each batch snapshots settings and reference checksums when queued.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3">
          <p className="text-sm text-muted-foreground">Experiment/project metadata organism: {(preflightQuery.data?.organisms ?? []).join(" + ") || (preflightQuery.isLoading ? "loading…" : "Human + Yeast + E. coli (default)")}. Choose an override below if the metadata needs attention.</p>
          <div className="flex flex-wrap items-center gap-3">
            <Select value={analysisExecutor} onValueChange={(value) => setAnalysisExecutor(value as "local" | "slurm")}>
              <SelectTrigger className="w-56"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="local">Local processors</SelectItem>
                <SelectItem value="slurm">BYU Slurm</SelectItem>
              </SelectContent>
            </Select>
            <Select value={analysisOrganism} onValueChange={setAnalysisOrganism}>
              <SelectTrigger className="w-56" aria-label="DIA-NN organism"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="metadata">Use project metadata</SelectItem>
                <SelectItem value="hye">Human + Yeast + E. coli</SelectItem>
                <SelectItem value="human">Human</SelectItem>
                <SelectItem value="pig">Pig</SelectItem>
                <SelectItem value="rat">Rat</SelectItem>
                <SelectItem value="mouse">Mouse</SelectItem>
              </SelectContent>
            </Select>
            <Select value={speclibMode} onValueChange={(value) => setSpeclibMode(value as "reuse" | "rebuild" | "custom")}>
              <SelectTrigger className="w-56" aria-label="Spectral library mode"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="reuse">Reuse project library / build if needed</SelectItem>
                <SelectItem value="rebuild">Build a new project library</SelectItem>
                <SelectItem value="custom">Use shared library path</SelectItem>
              </SelectContent>
            </Select>
            <Button
              disabled={!isOperator || reanalyzeMutation.isPending || (speclibMode === "custom" && !speclibPath.trim())}
              onClick={() => reanalyzeMutation.mutate()}
            >
              <RefreshCw className="h-4 w-4" />
              {reanalyzeMutation.isPending ? "Queueing analysis…" : "Queue reanalysis"}
            </Button>
          </div>
          {speclibMode === "custom" ? <Input aria-label="Shared spectral library path" placeholder="/shared/reference-assets/spectral_library/project/library.speclib" value={speclibPath} onChange={(event) => setSpeclibPath(event.target.value)} /> : null}
          <div className="grid gap-3 rounded-md border p-3">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <label className="grid min-w-56 gap-1 text-sm font-medium">Preset applies to
                <Select value={presetSampleType} onValueChange={(value) => {
                  setPresetSampleType(value);
                  setPresetEdited(false);
                  const saved = preflightQuery.data?.sample_type_presets?.[value];
                  if (saved) setAdvancedSettings(JSON.stringify(saved, null, 2));
                  else setAdvancedSettings('{\n  "report": "diann-report.parquet",\n  "q_value": 0.005,\n  "matrices": true,\n  "individual_reports": false,\n  "individual_mass_acc": true,\n  "individual_windows": true,\n  "generate_speclib": false,\n  "fasta_search": false,\n  "out_library": ""\n}');
                }}>
                  <SelectTrigger aria-label="Preset sample type"><SelectValue /></SelectTrigger><SelectContent>
                    <SelectItem value="real_sample">Real samples</SelectItem><SelectItem value="qc_hye">QC / HYE</SelectItem><SelectItem value="blank">Blanks</SelectItem><SelectItem value="library">Library runs</SelectItem>
                  </SelectContent>
                </Select>
              </label>
              <Button variant="secondary" disabled={!isOperator || !isExperimentRoute || savePresetMutation.isPending} onClick={() => savePresetMutation.mutate()}><Save className="h-4 w-4" />{savePresetMutation.isPending ? "Saving preset…" : "Save project preset"}</Button>
            </div>
            <p className="text-xs text-muted-foreground">Recommended DIA-NN settings are the starting point. Edit analytical options below; compute threads and temporary storage are assigned by the selected processing node.</p>
            <label className="grid gap-1 text-sm font-medium">Analytical settings (JSON)
              <textarea className="min-h-36 rounded-md border bg-background px-3 py-2 font-mono text-xs" value={advancedSettings} onChange={(event) => { setAdvancedSettings(event.target.value); setPresetEdited(true); }} spellCheck={false} aria-label="DIA-NN analytical settings JSON" />
              <span className="font-normal text-muted-foreground">Use DIA-NN setting names and values, for example {`{"mass_acc":15,"mass_acc_ms1":10,"extra_options":["--peak-window","0.7"]}`}. Performance tags are hidden and controlled by the processing node.</span>
            </label>
            {savePresetMutation.error instanceof Error ? <div role="alert" className="text-sm text-destructive">{savePresetMutation.error.message}</div> : null}
          </div>
          {rerunNotice ? <div role="status" className="rounded-md bg-success/10 px-4 py-3 text-sm text-success">{rerunNotice}</div> : null}
          {reanalyzeMutation.error instanceof Error ? <div role="alert" className="rounded-md border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">{reanalyzeMutation.error.message}</div> : null}
          <div className="divide-y rounded-md border">
            {(analysisBatchesQuery.data?.results ?? []).slice(0, 5).map((batch) => (
              <div key={batch.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm">
                <span className="font-medium">{batch.experiment_name} · batch {batch.id}{batch.error_message ? <span className="ml-2 text-destructive">{batch.error_message}</span> : null}</span>
                <span className="text-muted-foreground">{batch.executor === "slurm" ? "BYU Slurm" : "Local"} · {batch.status} · {batch.job_ids.length} jobs</span>
              </div>
            ))}
            {!analysisBatchesQuery.isLoading && !analysisBatchesQuery.data?.results.length ? (
              <div className="px-3 py-3 text-sm text-muted-foreground">No analysis batches have been queued.</div>
            ) : null}
          </div>
        </CardContent>
      </Card>
      <section id="analysis" className="scroll-mt-36 grid gap-4">
        <Card>
          <CardHeader><CardTitle>Existing analysis outputs</CardTitle><CardDescription>Project-level output counts from completed runs. This view exposes existing results; statistical testing remains in the configured analysis workflow.</CardDescription></CardHeader>
          <CardContent className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <MetricCard label="Reported proteins" value={data?.summary.reported_protein_count ?? 0} detail="existing quantification" />
            <MetricCard label="Reported peptides" value={data?.summary.reported_peptide_count ?? 0} detail="existing quantification" />
            <MetricCard label="Reported precursors" value={data?.summary.reported_precursor_count ?? 0} detail="existing quantification" />
          </CardContent>
        </Card>
      </section>

      <section className="scroll-mt-36">
      <FindingsWorkflowPanel
        workspace={findingsQuery.data?.workspace ?? null}
        defaultRoot={findingsQuery.data?.default_root_path ?? ""}
        mode={workspaceMode}
        dataStrategy={dataStrategy}
        onModeChange={setWorkspaceMode}
        onDataStrategyChange={setDataStrategy}
        onPrepare={() => prepareWorkspaceMutation.mutate()}
        preparePending={prepareWorkspaceMutation.isPending}
        prepareError={prepareWorkspaceMutation.error instanceof Error ? prepareWorkspaceMutation.error.message : ""}
        onIndex={(workspaceId) => indexWorkspaceMutation.mutate(workspaceId)}
        indexPending={indexWorkspaceMutation.isPending}
      />
      </section>
      </> : null}

      {assistantOpen ? <aside className="fixed inset-y-16 right-3 z-40 flex w-[min(420px,calc(100vw-1.5rem))] flex-col shadow-xl" aria-label="Project assistant chat">
        <ProjectAssistantPanel projectId={projectId} compact onClose={() => setAssistantOpen(false)} />
      </aside> : null}

      {activeSection === "worklists" ? <>
      {rerunNotice ? <div className="rounded-md bg-success/10 px-4 py-3 text-sm text-success">{rerunNotice}</div> : null}
      <Card>
        <CardHeader>
          <CardTitle>Saved worklists</CardTitle>
          <CardDescription>Download the MS and LC CSV files saved with each project worklist.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3">
          {worklistDownloadError ? <div className="rounded-md border border-destructive/30 bg-destructive/10 p-3 text-sm text-destructive" role="alert">{worklistDownloadError}</div> : null}
          {worklistsQuery.isLoading ? <p className="text-sm text-muted-foreground">Loading saved worklists…</p> : null}
          {worklistsQuery.isError ? <p className="text-sm text-destructive">Saved worklists could not be loaded.</p> : null}
          {worklists.map((worklist) => (
            <div key={worklist.id} className="flex min-w-0 flex-wrap items-center justify-between gap-3 rounded-md border p-3">
              <div className="flex min-w-0 items-center gap-3">
                <div className="min-w-0">
                  <div className="truncate font-semibold" title={worklist.name}>{worklist.name}</div>
                  <div className="text-xs text-muted-foreground">Updated {formatDate(worklist.updated_at)} · revision {worklist.revision}</div>
                </div>
                <StatusBadge status={worklist.status} />
              </div>
              <div className="flex flex-wrap gap-2">
                {(["ms", "lc"] as const).map((kind) => {
                  const isDownloading = worklistDownload?.id === worklist.id && worklistDownload.kind === kind;
                  return (
                    <Button key={kind} type="button" size="sm" variant="secondary" disabled={Boolean(worklistDownload)} onClick={() => void downloadWorklistCsv(worklist, kind)}>
                      <Download className="h-3.5 w-3.5" />
                      {isDownloading ? "Downloading…" : `Download ${kind.toUpperCase()} CSV`}
                    </Button>
                  );
                })}
              </div>
            </div>
          ))}
          {!worklistsQuery.isLoading && !worklistsQuery.isError && !worklists.length ? (
            <div className="rounded-md border border-dashed p-5 text-center text-sm text-muted-foreground">No saved worklists yet. Generate or import one to add downloads here.</div>
          ) : null}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>DIA-NN presets</CardTitle>
          <CardDescription>Metadata is read from the imported worklist first. Assign each detected well type to a preset, adjust settings with the controls, and save the preset here.</CardDescription>
        </CardHeader>
        <CardContent className="grid min-w-0 gap-4">
          <div className="grid gap-3 rounded-md bg-muted p-3 md:grid-cols-2">
            <div className="grid gap-1 text-sm"><span className="font-medium">Metadata and engine</span><span>Organisms: {(preflightQuery.data?.organisms ?? []).join(" + ") || "Not set"}</span><span className="text-muted-foreground">DIA-NN {preflightQuery.data?.diann_version || "version not configured"} · {preflightQuery.data?.is_valid ? "preflight valid" : "settings may need review"}</span></div>
            <div className="grid gap-1 text-sm"><span className="font-medium">Detected well types</span><span className="text-muted-foreground">{detectedWellTypes.length ? detectedWellTypes.join(" · ") : "No worklist well type metadata found yet. Import a worklist to populate this list."}</span></div>
          </div>
          {detectedWellTypes.length ? <div className="grid gap-2">
            <h3 className="text-sm font-semibold">Assign preset by well type</h3>
            {detectedWellTypes.map((wellType) => <div key={wellType} className="grid min-w-0 items-center gap-2 rounded-md border p-2 sm:grid-cols-[minmax(0,1fr)_minmax(180px,260px)]">
              <span className="break-words text-sm">{wellType}</span>
              <Select value={wellTypeMappings[wellType] ?? "real_sample"} onValueChange={(value) => setWellTypeMappings((current) => ({ ...current, [wellType]: value }))}>
                <SelectTrigger aria-label={`DIA-NN preset for ${wellType}`}><SelectValue /></SelectTrigger><SelectContent>
                  <SelectItem value="real_sample">Real samples</SelectItem><SelectItem value="qc_hye">QC / HYE</SelectItem><SelectItem value="blank">Blanks</SelectItem><SelectItem value="library">Library runs</SelectItem>
                </SelectContent>
              </Select>
            </div>)}
          </div> : null}
          <div className="grid min-w-0 gap-4 rounded-md border p-3">
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {!isExperimentRoute ? <label className="grid gap-1 text-sm font-medium">Experiment preset belongs to
                <Select value={presetExperimentId} onValueChange={(value) => setPresetExperimentId(value)}>
                  <SelectTrigger aria-label="Experiment for DIA-NN preset"><SelectValue placeholder="Choose experiment" /></SelectTrigger><SelectContent>
                    {experiments.map((item) => <SelectItem key={item.id} value={String(item.id)}>{item.name}</SelectItem>)}
                  </SelectContent>
                </Select>
              </label> : null}
              <label className="grid gap-1 text-sm font-medium">Edit settings for
                <Select value={selectedWellType || presetSampleType} onValueChange={(value) => {
                  if (wellTypeMappings[value]) {
                    setSelectedWellType(value);
                    setPresetSampleType(wellTypeMappings[value]);
                  } else {
                    setPresetSampleType(value);
                  }
                  setPresetEdited(false);
                  const type = wellTypeMappings[value] ?? value;
                  const saved = preflightQuery.data?.sample_type_presets?.[type];
                  setAdvancedSettings(JSON.stringify(saved ?? defaultDiannSettings, null, 2));
                }}>
                  <SelectTrigger aria-label="Well type or preset to edit"><SelectValue /></SelectTrigger><SelectContent>
                    {detectedWellTypes.map((wellType) => <SelectItem key={wellType} value={wellType}>Well type · {wellType}</SelectItem>)}
                    <SelectItem value="real_sample">Real samples</SelectItem><SelectItem value="qc_hye">QC / HYE</SelectItem><SelectItem value="blank">Blanks</SelectItem><SelectItem value="library">Library runs</SelectItem>
                  </SelectContent>
                </Select>
              </label>
              <label className="grid gap-1 text-sm font-medium">Preset type
                <Select value={presetSampleType} onValueChange={(value) => {
                  setPresetSampleType(value);
                  setPresetEdited(false);
                  setAdvancedSettings(JSON.stringify(preflightQuery.data?.sample_type_presets?.[value] ?? defaultDiannSettings, null, 2));
                }}>
                  <SelectTrigger aria-label="DIA-NN preset type"><SelectValue /></SelectTrigger><SelectContent>
                    <SelectItem value="real_sample">Real samples</SelectItem><SelectItem value="qc_hye">QC / HYE</SelectItem><SelectItem value="blank">Blanks</SelectItem><SelectItem value="library">Library runs</SelectItem>
                  </SelectContent>
                </Select>
              </label>
            </div>
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              <label className="grid gap-1 text-sm">Q-value threshold
                <Select value={String(diannSettingsForm.q_value ?? 0.005)} onValueChange={(value) => updateDiannSetting("q_value", Number(value))}>
                  <SelectTrigger aria-label="DIA-NN q-value threshold"><SelectValue /></SelectTrigger><SelectContent><SelectItem value="0.001">0.001</SelectItem><SelectItem value="0.005">0.005</SelectItem><SelectItem value="0.01">0.01</SelectItem></SelectContent>
                </Select>
              </label>
              {([['mass_acc', 'MS2 mass accuracy'], ['mass_acc_ms1', 'MS1 mass accuracy']] as const).map(([key, label]) => <label key={key} className="grid gap-1 text-sm">{label} (ppm)
                <input className="h-10 rounded-md border bg-background px-3 tabular-nums" type="number" min="1" max="100" step="1" value={Number(diannSettingsForm[key] ?? (key === "mass_acc" ? 15 : 10))} onChange={(event) => updateDiannSetting(key, Number(event.target.value))} />
              </label>)}
            </div>
            <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
              {([['matrices', 'Generate matrices'], ['individual_reports', 'Individual reports'], ['individual_mass_acc', 'Individual mass accuracy'], ['individual_windows', 'Individual windows'], ['generate_speclib', 'Generate spectral library'], ['fasta_search', 'Search FASTA']] as const).map(([key, label]) => <label key={key} className="flex min-h-10 items-center gap-2 rounded-md border px-3 text-sm"><input type="checkbox" checked={Boolean(diannSettingsForm[key] ?? defaultDiannSettings[key as keyof typeof defaultDiannSettings])} onChange={(event) => updateDiannSetting(key, event.target.checked)} />{label}</label>)}
            </div>
            <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-3">
              <p className="max-w-2xl text-xs text-muted-foreground">Threads and temporary storage are assigned by the processing node. Saving updates the experiment preset used for this sample type.</p>
              <Button variant="secondary" disabled={!isOperator || (!isExperimentRoute && !presetExperimentId) || savePresetMutation.isPending} onClick={() => savePresetMutation.mutate()}><Save className="h-4 w-4" />{savePresetMutation.isPending ? "Saving…" : "Save DIA-NN preset"}</Button>
            </div>
            {savePresetMutation.error instanceof Error ? <div role="alert" className="text-sm text-destructive">{savePresetMutation.error.message}</div> : null}
          </div>
        </CardContent>
      </Card>
      <Card id="worklists" className="scroll-mt-36">
        <CardHeader>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <CardTitle>Runs</CardTitle>
              <CardDescription>
                Each row is a planned LC-MS injection with raw-file, queue, and result status.
                {isExperimentRoute ? " This view is scoped to the selected experiment." : ""}
              </CardDescription>
            </div>
            <div className="flex flex-wrap gap-2">
              {isOperator ? (
                <>
                  <Button variant="secondary" disabled={!readyToProcess.length || queueMutation.isPending} onClick={() => queueMutation.mutate()}>
                    <CheckCircle2 className="h-4 w-4" />
                    {queueMutation.isPending ? "Queueing..." : "Queue ready runs"}
                  </Button>
                  {!isExperimentRoute ? (
                    <Button variant="secondary" disabled={!project || rerunBatchMutation.isPending} onClick={() => rerunBatchMutation.mutate()}>
                      <RefreshCw className="h-4 w-4" />
                      {rerunBatchMutation.isPending ? "Requeueing..." : "Rerun latest batch"}
                    </Button>
                  ) : null}
                </>
              ) : null}
            </div>
          </div>
        </CardHeader>
        <CardContent>
          <SelectedRunsPanel
            projectId={projectId}
            rows={selectedRows}
            readyCount={selectedReadyRows.length}
            onClear={() => setSelectedRunIds([])}
            onQueue={() => queueSelectedMutation.mutate()}
            queuePending={queueSelectedMutation.isPending}
            isOperator={isOperator}
          />
          <div className="flex justify-end py-2"><Pager page={runPage} count={runs.length} onPage={setRunPage} pageSize={50} /></div>
          <div className="grid gap-2 xl:hidden">
            {visibleRuns.map((row, index) => (
              <article key={row.run.id} className="grid min-w-0 gap-3 rounded-md border p-3">
                <div className="flex min-w-0 items-start gap-3">
                  <input
                    aria-label={`Select ${row.run.run_name}`}
                    checked={selectedRunIds.includes(row.run.id)}
                    className="mt-1 h-4 w-4 shrink-0"
                    type="checkbox"
                    onChange={() => toggleRunSelected(row.run.id)}
                  />
                  <div className="min-w-0 flex-1">
                    <div className="flex min-w-0 items-center gap-2">
                      <span className="shrink-0 font-mono text-xs text-muted-foreground">{(runPage - 1) * 50 + index + 1}</span>
                      <Button type="button" variant="ghost" className="h-auto min-w-0 justify-start truncate p-0 text-left font-semibold" onClick={() => setSelectedRunId(row.run.id)}>{row.run.run_name}</Button>
                    </div>
                    <Link className="mt-1 block truncate text-sm text-muted-foreground hover:text-foreground" title={row.sample.name} to={`/projects/${projectId}/samples/${row.sample.id}`}>
                      {row.sample.name}
                    </Link>
                  </div>
                  <StatusBadge status={runProgressStatus(row)} />
                </div>
                <div className="grid min-w-0 grid-cols-[minmax(0,1fr)_auto] items-end gap-3 border-t pt-2">
                  <div className="min-w-0">
                    <div className="text-xs font-medium text-muted-foreground">{row.raw_file ? "Uploaded File" : "Expected File"}</div>
                    <Link className="block truncate font-mono text-xs text-primary underline decoration-dotted underline-offset-4" title={row.raw_file?.filename || row.run.expected_filename || ""} to={`/projects/${projectId}/samples/${row.sample.id}`}>
                      {row.raw_file?.filename || row.run.expected_filename || "Awaiting upload"}
                    </Link>
                  </div>
                  <div className="text-right">
                    <div className="text-xs text-muted-foreground">Protein groups</div>
                    <div className="font-semibold tabular-nums">{row.stats.reported_protein_count || row.stats.protein_quant_count || "—"}</div>
                  </div>
                  <Button className="col-span-2 w-full" size="sm" variant="secondary" onClick={() => startEdit(row)}>
                    <Settings2 className="h-3.5 w-3.5" />
                    Edit run
                  </Button>
                </div>
              </article>
            ))}
            {!runs.length ? <div className="rounded-md border border-dashed p-6 text-center text-sm text-muted-foreground">Import a worklist to establish the planned LC-MS runs for this project.</div> : null}
          </div>
          <div className="hidden min-w-0 rounded-md border xl:block">
            <table className="w-full table-fixed text-sm tabular-nums">
              <thead className="bg-secondary/65 text-left text-[11px] uppercase tracking-[0.06em] text-muted-foreground">
                <tr>
                  <th className="w-10 px-2 py-2">
                    <input aria-label="Select all runs" checked={allSelected} className="h-4 w-4" type="checkbox" onChange={toggleAllSelected} />
                  </th>
                  <th className="w-14 px-2 py-2">Order</th>
                  <th className="px-2 py-2">Run / Sample</th>
                  <th className="px-2 py-2">Uploaded File</th>
                  <th className="w-36 px-2 py-2">Progress</th>
                  <th className="w-28 px-2 py-2">Protein Groups</th>
                  <th className="w-28 px-2 py-2">Actions</th>
                </tr>
              </thead>
              <tbody>
                {visibleRuns.map((row, index) => (
                  <tr key={row.run.id} className={selectedRun?.run.id === row.run.id ? "border-t bg-secondary/45" : "border-t"}>
                    <td className="px-2 py-2">
                      <input aria-label={`Select ${row.run.run_name}`} checked={selectedRunIds.includes(row.run.id)} className="h-4 w-4" type="checkbox" onChange={() => toggleRunSelected(row.run.id)} />
                    </td>
                    <td className="px-2 py-2 font-mono text-muted-foreground">{(runPage - 1) * 50 + index + 1}</td>
                    <td className="min-w-0 px-2 py-2">
                      <Button type="button" variant="ghost" className="h-auto max-w-full justify-start truncate p-0 text-left font-semibold" onClick={() => setSelectedRunId(row.run.id)}>{row.run.run_name}</Button>
                      <Link className="block truncate text-xs text-muted-foreground hover:text-foreground" title={row.sample.name} to={`/projects/${projectId}/samples/${row.sample.id}`}>{row.sample.name}</Link>
                    </td>
                    <td className="min-w-0 px-2 py-2">
                      <Link className="block truncate font-mono text-xs text-primary underline decoration-dotted underline-offset-4" title={row.raw_file?.filename || row.run.expected_filename || ""} to={`/projects/${projectId}/samples/${row.sample.id}`}>{row.raw_file?.filename || row.run.expected_filename || "Awaiting upload"}</Link>
                    </td>
                    <td className="px-2 py-2"><StatusBadge status={runProgressStatus(row)} /></td>
                    <td className="px-2 py-2 font-semibold">{row.stats.reported_protein_count || row.stats.protein_quant_count || "—"}</td>
                    <td className="px-2 py-2">
                      <Button size="sm" variant="secondary" onClick={() => startEdit(row)}>
                        <Settings2 className="h-3.5 w-3.5" />
                        Edit Run
                      </Button>
                    </td>
                  </tr>
                ))}
                {!runs.length ? <tr><td className="px-3 py-8 text-center text-muted-foreground" colSpan={7}>Import a worklist to establish the planned LC-MS runs for this project.</td></tr> : null}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>

      {selectedRun ? <RunDetail projectId={projectId} row={selectedRun} onEdit={() => startEdit(selectedRun)} /> : null}

      <Dialog open={Boolean(editDraft)} onOpenChange={(open) => !open && setEditDraft(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Edit run</DialogTitle>
            <DialogDescription>Update the worklist ground truth for this injection.</DialogDescription>
          </DialogHeader>
          {editDraft ? (
            <form
              className="grid gap-3"
              onSubmit={(event) => {
                event.preventDefault();
                editMutation.mutate(editDraft);
              }}
            >
              <TextField label="Run name" value={editDraft.runName} onChange={(runName) => setEditDraft((current) => current && { ...current, runName })} />
              <TextField label="Order" type="number" value={editDraft.position} onChange={(position) => setEditDraft((current) => current && { ...current, position })} />
              <TextField label="Expected filename" value={editDraft.expectedFilename} onChange={(expectedFilename) => setEditDraft((current) => current && { ...current, expectedFilename })} />
              <label className="grid gap-1 text-sm font-bold">
                Role
                <Select value={editDraft.fileRole} onValueChange={(fileRole) => setEditDraft((current) => current && { ...current, fileRole })}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>{roleOptions.map((role) => <SelectItem key={role} value={role}>{role}</SelectItem>)}</SelectContent>
                </Select>
              </label>
              <label className="grid gap-1 text-sm font-bold">
                Status
                <Select value={editDraft.status} onValueChange={(status) => setEditDraft((current) => current && { ...current, status })}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>{runStatusOptions.map((status) => <SelectItem key={status} value={status}>{status}</SelectItem>)}</SelectContent>
                </Select>
              </label>
              <TextField label="HYE pair" value={editDraft.hyePairLabel} onChange={(hyePairLabel) => setEditDraft((current) => current && { ...current, hyePairLabel })} />
              <TextField label="Notes" value={editDraft.notes} onChange={(notes) => setEditDraft((current) => current && { ...current, notes })} />
              <div className="flex justify-end gap-2 border-t pt-3">
                <Button type="button" variant="secondary" onClick={() => setEditDraft(null)}>Cancel</Button>
                <Button type="submit" disabled={editMutation.isPending}>
                  <Save className="h-4 w-4" />
                  {editMutation.isPending ? "Saving..." : "Save"}
                </Button>
              </div>
            </form>
          ) : null}
        </DialogContent>
      </Dialog>
      </> : null}
    </div>
  );
}

function ProjectRawFileInbox({
  projectId,
  experimentId,
  runs,
  canResolve,
}: {
  projectId: number;
  experimentId: number | null;
  runs: ProjectResearcherRun[];
  canResolve: boolean;
}) {
  const [search, setSearch] = useState("");
  const [rawPage, setRawPage] = useState(1);
  const [matchPage, setMatchPage] = useState(1);
  const [targets, setTargets] = useState<Record<number, string>>({});
  const rawParams = { project: projectId, ...(experimentId ? { experiment: experimentId } : {}), page: rawPage, page_size: 25, search };
  const matchParams = { project: projectId, ...(experimentId ? { experiment: experimentId } : {}), status: "open", page: matchPage, page_size: 25, search };
  const rawFilesQuery = useQuery({
    queryKey: queryKeys.rawFiles(rawParams),
    queryFn: () => fetchRawFiles(rawParams),
  });
  const matchExceptionsQuery = useQuery({
    queryKey: queryKeys.fileMatchExceptions(matchParams),
    queryFn: () => fetchFileMatchExceptions(matchParams),
  });
  const resolveMutation = useMutation({
    mutationFn: (value: { exceptionId: number; runId: number }) => resolveFileMatchException(value.exceptionId, value.runId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["raw-files"] });
      await queryClient.invalidateQueries({ queryKey: ["file-match-exceptions"] });
      await queryClient.invalidateQueries({ queryKey: ["project", projectId, "researcher-status"] });
    },
  });
  const rawFiles = rawFilesQuery.data?.results ?? [];
  const exceptions = matchExceptionsQuery.data?.results ?? [];

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div><CardTitle>Raw files</CardTitle><CardDescription>Search project files and review files that still need a run match.</CardDescription></div>
          <Input className="h-9 w-full sm:w-64" type="search" aria-label="Search raw files" placeholder="Search files…" value={search} onChange={(event) => { setSearch(event.target.value); setRawPage(1); setMatchPage(1); }} />
        </div>
      </CardHeader>
      <CardContent className="grid gap-5">
        <section className="grid gap-2">
          <div className="flex items-center justify-between gap-3"><h3 className="text-sm font-semibold">Files in this project <span className="font-normal text-muted-foreground">({rawFilesQuery.data?.count ?? 0})</span></h3><Pager page={rawPage} count={rawFilesQuery.data?.count ?? 0} onPage={setRawPage} /></div>
          {rawFiles.map((file) => <RawFileRow key={file.id} file={file} />)}
          {!rawFiles.length ? <div className="rounded-md border border-dashed p-4 text-sm text-muted-foreground">No matched files found for this search.</div> : null}
        </section>
        <section className="grid gap-2 border-t pt-4">
          <div className="flex items-center justify-between gap-3"><h3 className="text-sm font-semibold">Files needing a match <span className="font-normal text-muted-foreground">({matchExceptionsQuery.data?.count ?? 0})</span></h3><Pager page={matchPage} count={matchExceptionsQuery.data?.count ?? 0} onPage={setMatchPage} /></div>
          {exceptions.map((exception) => (
            <MatchExceptionRow
              key={exception.id}
              exception={exception}
              runs={runs}
              canResolve={canResolve}
              selectedRun={targets[exception.id] ?? ""}
              pending={resolveMutation.isPending}
              onSelect={(runId) => setTargets((current) => ({ ...current, [exception.id]: runId }))}
              onResolve={() => {
                const runId = Number(targets[exception.id]);
                if (runId) resolveMutation.mutate({ exceptionId: exception.id, runId });
              }}
            />
          ))}
          {!exceptions.length ? <div className="rounded-md border border-dashed p-4 text-sm text-muted-foreground">No unmatched files are waiting for review.</div> : null}
          {resolveMutation.error instanceof Error ? <div role="alert" className="text-sm text-destructive">{resolveMutation.error.message}</div> : null}
        </section>
      </CardContent>
    </Card>
  );
}

function RawFileRow({ file }: { file: RawFile }) {
  return (
    <div className="grid min-w-0 gap-2 rounded-md border px-3 py-2 sm:grid-cols-[minmax(0,1fr)_120px_100px] sm:items-center">
      <div className="min-w-0"><div className="truncate text-sm font-medium" title={file.filename}>{file.filename}</div><div className="truncate text-xs text-muted-foreground" title={file.source_path}>{file.source_path}</div></div>
      <StatusBadge status={file.status} />
      <span className="text-xs text-muted-foreground">{formatBytes(file.size_bytes)}</span>
    </div>
  );
}

function MatchExceptionRow({
  exception,
  runs,
  canResolve,
  selectedRun,
  pending,
  onSelect,
  onResolve,
}: {
  exception: FileMatchException;
  runs: ProjectResearcherRun[];
  canResolve: boolean;
  selectedRun: string;
  pending: boolean;
  onSelect: (runId: string) => void;
  onResolve: () => void;
}) {
  return (
    <div className="grid min-w-0 gap-2 rounded-md border px-3 py-2 md:grid-cols-[minmax(0,1fr)_minmax(200px,280px)_auto] md:items-center">
      <div className="min-w-0"><div className="truncate text-sm font-medium" title={exception.filename}>{exception.filename}</div><div className="text-xs text-muted-foreground">{exception.reason}</div></div>
      {canResolve ? <label className="grid gap-1 text-xs text-muted-foreground">Attach to run
        <Select value={selectedRun} onValueChange={onSelect}>
          <SelectTrigger className="h-9 bg-background"><SelectValue placeholder="Choose a run" /></SelectTrigger>
          <SelectContent>{runs.map((row) => <SelectItem key={row.run.id} value={String(row.run.id)}>{row.run.run_name} · {row.sample.name}</SelectItem>)}</SelectContent>
        </Select>
      </label> : <span className="text-xs text-muted-foreground">Ask a project operator to match this file.</span>}
      {canResolve ? <Button size="sm" disabled={!selectedRun || pending} onClick={onResolve}>{pending ? "Matching…" : "Attach"}</Button> : null}
    </div>
  );
}

function Pager({ page, count, onPage, pageSize = 25 }: { page: number; count: number; onPage: (page: number) => void; pageSize?: number }) {
  const lastPage = Math.max(1, Math.ceil(count / pageSize));
  if (lastPage < 2) return null;
  return <div className="flex items-center gap-1 text-xs text-muted-foreground"><Button size="sm" variant="ghost" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</Button><span>{page} / {lastPage}</span><Button size="sm" variant="ghost" disabled={page >= lastPage} onClick={() => onPage(page + 1)}>Next</Button></div>;
}

function LifecycleStage({ title, number, description, children }: { title: string; number: string; description: string; children: ReactNode }) {
  return <Card className="min-w-0">
    <CardHeader className="pb-3">
      <div className="flex items-start gap-3">
        <span aria-hidden="true" className="grid h-8 w-8 shrink-0 place-items-center border text-xs font-semibold text-muted-foreground">{number}</span>
        <div className="min-w-0"><CardTitle className="text-base">{title}</CardTitle><CardDescription className="mt-1">{description}</CardDescription></div>
      </div>
    </CardHeader>
    <CardContent className="grid gap-2">{children}</CardContent>
  </Card>;
}

function LifecycleItem({ label, complete, detail }: { label: string; complete: boolean; detail: string }) {
  return <div className="flex min-w-0 items-start gap-2 border-t pt-2">
    <span aria-label={complete ? "Complete" : "Incomplete"} className={`mt-0.5 grid h-4 w-4 shrink-0 place-items-center border text-[10px] font-bold ${complete ? "border-success bg-success text-success-foreground" : "border-muted-foreground/40 text-transparent"}`}>{complete ? "✓" : "·"}</span>
    <div className="min-w-0"><div className="text-sm font-medium">{label}</div><div className="break-words text-xs text-muted-foreground">{detail}</div></div>
  </div>;
}

function LifecycleLink({ to, label, complete, detail }: { to: string; label: string; complete: boolean; detail: string }) {
  return <Link to={to} className="block rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"><LifecycleItem label={label} complete={complete} detail={detail} /></Link>;
}

function workspaceSectionPath(projectId: number, experimentId: number | null, section: string) {
  return experimentId
    ? `/projects/${projectId}/experiments/${experimentId}/${section}`
    : `/projects/${projectId}/${section}`;
}

function SelectedRunsPanel({
  projectId,
  rows,
  readyCount,
  onClear,
  onQueue,
  queuePending,
  isOperator,
}: {
  projectId: number;
  rows: ProjectResearcherRun[];
  readyCount: number;
  onClear: () => void;
  onQueue: () => void;
  queuePending: boolean;
  isOperator: boolean;
}) {
  if (!rows.length) return null;
  const rawFileCount = rows.filter((row) => row.raw_file).length;
  const failedCount = rows.filter((row) => row.run.status === "failed" || row.processing_job?.status === "failed").length;
  const firstSample = rows[0]?.sample;

  return (
    <div className="mb-3 flex flex-wrap items-center justify-between gap-3 rounded-lg border bg-secondary/55 p-3">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <div className="font-black">{rows.length} selected</div>
        <div className="text-muted-foreground">{rawFileCount} with raw files</div>
        <div className="text-muted-foreground">{readyCount} ready to queue</div>
        <div className={failedCount ? "font-bold text-warning" : "text-muted-foreground"}>{failedCount} failed</div>
      </div>
      <div className="flex flex-wrap gap-2">
        {firstSample ? (
          <Button asChild size="sm" variant="secondary">
            <Link to={`/projects/${projectId}/samples/${firstSample.id}`}>
              Open first sample
            </Link>
          </Button>
        ) : null}
        {isOperator ? (
          <Button size="sm" variant="secondary" disabled={!readyCount || queuePending} onClick={onQueue}>
            <CheckCircle2 className="h-3.5 w-3.5" />
            {queuePending ? "Queueing..." : "Queue selected"}
          </Button>
        ) : null}
        <Button size="sm" variant="ghost" onClick={onClear}>
          Clear
        </Button>
      </div>
    </div>
  );
}

function RunDetail({
  projectId,
  row,
  onEdit,
}: {
  projectId: number;
  row: ProjectResearcherRun;
  onEdit: () => void;
}) {
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <CardTitle>{row.run.run_name}</CardTitle>
          <CardDescription>{row.worklist_name || "No worklist"} · <Link className="text-primary underline underline-offset-2" to={`/projects/${projectId}/samples/${row.sample.id}`}>{row.run.expected_filename || "No expected filename"}</Link></CardDescription>
          </div>
          <Button variant="secondary" onClick={onEdit}>
            <Settings2 className="h-4 w-4" />
            Edit run
          </Button>
        </div>
      </CardHeader>
    </Card>
  );
}

function FindingsWorkflowPanel({
  workspace,
  defaultRoot,
  mode,
  dataStrategy,
  onModeChange,
  onDataStrategyChange,
  onPrepare,
  preparePending,
  prepareError,
  onIndex,
  indexPending,
}: {
  workspace: FindingsWorkspace | null;
  defaultRoot: string;
  mode: "personal" | "shared";
  dataStrategy: "manifest" | "symlink";
  onModeChange: (mode: "personal" | "shared") => void;
  onDataStrategyChange: (strategy: "manifest" | "symlink") => void;
  onPrepare: () => void;
  preparePending: boolean;
  prepareError: string;
  onIndex: (workspaceId: number) => void;
  indexPending: boolean;
}) {
  const commands = workspace?.claude_commands ?? [...FINDINGS_WORKFLOW_COMMANDS];

  function copyCommands() {
    void navigator.clipboard?.writeText(commands.join("\n"));
  }

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <CardTitle>Findings Workflow · Claude Code</CardTitle>
            <CardDescription>Prepare an analysis workspace for experimental design, QC, validated findings, figures, and reports. These slash commands run in Claude Code; the OpenAI project assistant cannot execute them.</CardDescription>
          </div>
          {workspace ? <StatusBadge status={workspace.status} /> : null}
        </div>
      </CardHeader>
      <CardContent className="grid gap-4 xl:grid-cols-[1fr_420px]">
        <div className="grid gap-3">
          <div className="grid gap-3 md:grid-cols-2">
            <label className="grid gap-1 text-sm font-bold">
              Workspace mode
              <Select value={mode} onValueChange={(value) => onModeChange(value as "personal" | "shared")}>
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="personal">Personal</SelectItem>
                  <SelectItem value="shared">Shared</SelectItem>
                </SelectContent>
              </Select>
            </label>
            <label className="grid gap-1 text-sm font-bold">
              Data access
              <Select value={dataStrategy} onValueChange={(value) => onDataStrategyChange(value as "manifest" | "symlink")}>
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="manifest">Path manifest</SelectItem>
                  <SelectItem value="symlink">Read-only symlinks</SelectItem>
                </SelectContent>
              </Select>
            </label>
          </div>

          <div className="rounded-md bg-muted p-3">
            <div className="flex items-center gap-2 text-sm font-bold">
              <FolderKanban className="h-4 w-4" />
              Workspace
            </div>
            <div className="mt-2 break-all font-mono text-xs text-muted-foreground">
              {workspace?.workspace_path ?? defaultRoot ?? "Prepare the workspace to create project files."}
            </div>
            {workspace ? (
              <div className="mt-2 grid gap-1 text-xs text-muted-foreground">
                <span>Walkthrough: {workspace.walkthrough_path}</span>
                <span>Findings: {workspace.findings_count} · Reports: {workspace.reports_count}</span>
                {workspace.latest_report_path ? <span>Latest report: {workspace.latest_report_path}</span> : null}
              </div>
            ) : null}
          </div>

          {prepareError ? <div className="rounded-lg border border-destructive/30 bg-destructive/10 p-3 text-sm text-destructive">{prepareError}</div> : null}

          <div className="flex flex-wrap gap-2">
            <Button onClick={onPrepare} disabled={preparePending}>
              <BrainCircuit className="h-4 w-4" />
              {preparePending ? "Preparing..." : workspace ? "Refresh workspace export" : "Prepare workspace"}
            </Button>
            {workspace ? (
              <Button variant="secondary" onClick={() => onIndex(workspace.id)} disabled={indexPending}>
                <RefreshCw className="h-4 w-4" />
                {indexPending ? "Indexing..." : "Index outputs"}
              </Button>
            ) : null}
          </div>
        </div>

        <div className="rounded-md bg-secondary p-3">
          <div className="flex items-center justify-between gap-3">
            <div className="text-sm font-black">Commands to run in Claude Code</div>
            <Button size="sm" variant="secondary" onClick={copyCommands}>
              <Copy className="h-3.5 w-3.5" />
              Copy
            </Button>
          </div>
          <ol className="mt-3 grid gap-2 text-sm text-muted-foreground">
            <li><span className="font-bold text-foreground">1.</span> Run the first two commands once to install the plugin, then restart Claude Code.</li>
            <li><span className="font-bold text-foreground">2.</span> Open Claude Code in the workspace path shown here.</li>
            <li><span className="font-bold text-foreground">3.</span> Run workflow commands one at a time and follow each stage’s prompts and checks. Use <code>/findings-workflow:status</code> to reorient.</li>
          </ol>
          <pre className="mt-3 max-h-52 overflow-auto rounded-lg bg-background p-3 text-xs"><code>{commands.join("\n")}</code></pre>
        </div>
      </CardContent>
    </Card>
  );
}

function WorklistExampleLinks({ label, stem }: { label: string; stem: string }) {
  const root = "/static/app/worklist-examples";
  const files = [
    [`${root}/example-sequence-${stem}-ms.csv`, "MS sequence"],
    [`${root}/example-sequence-${stem}-lc.csv`, "LC sequence"],
    [`${root}/example-sequence-${stem}-tags.csv`, "Tag reference"],
  ] as const;
  return (
    <section className="min-w-0 rounded-md border bg-card p-3">
      <h3 className="text-sm font-semibold">{label}</h3>
      <div className="mt-2 grid gap-1 text-xs">
        {files.map(([href, title]) => <a key={href} className="underline underline-offset-2" href={href} download>{title}</a>)}
      </div>
    </section>
  );
}

function WorklistPreview({
  rows,
  onRowChange,
}: {
  rows: WorklistImportRow[];
  onRowChange: (index: number, update: (row: WorklistImportRow) => WorklistImportRow) => void;
}) {
  const qcStandardsQuery = useQuery({
    queryKey: queryKeys.qcStandards({ active: "true" }),
    queryFn: () => fetchQcStandards({ active: "true" }),
  });
  const qcStandards = qcStandardsQuery.data?.results ?? [];
  if (!rows.length) {
    return <div className="rounded-md bg-muted p-4 text-sm text-muted-foreground">No rows parsed yet. Expected columns include sample, run, filename, role, condition, well, and position.</div>;
  }
  return (
    <div className="table-scroll max-h-72 rounded-lg border">
      <table className="w-full min-w-[1250px] text-sm">
        <thead className="bg-secondary/65 text-left text-xs uppercase text-muted-foreground">
          <tr>
            <th className="px-3 py-2">Order</th>
            <th className="px-3 py-2">Run</th>
            <th className="px-3 py-2">Sample</th>
            <th className="px-3 py-2">Filename</th>
            <th className="px-3 py-2">Role</th>
            <th className="px-3 py-2">Condition</th>
            <th className="px-3 py-2">Metadata stored with the sample or run</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, rowIndex) => {
            const metadata = row.metadata ?? {};
            const roleNeedsSelection = Boolean(metadata.role_tagging_required) && metadata.role_confirmed !== true;
            const rowStandard = qcStandards.find((standard) => String(standard.id) === String(row.qc_standard))
              ?? qcStandards.find((standard) => standard.code === row.qc_program);
            const updateMetadata = (key: string, value: string) => onRowChange(rowIndex, (current) => ({
              ...current,
              ...(key === "notes" ? { notes: value } : {}),
              metadata: { ...current.metadata, [key]: value },
            }));
            return (
            <tr key={`${row.position}-${row.expected_filename}`} className="border-t">
              <td className="px-3 py-2">{row.position}</td>
              <td className="px-3 py-2">{row.run_name || "-"}</td>
              <td className="px-3 py-2">
                <Input className="w-40" aria-label={`Sample name for ${row.expected_filename}`} value={row.sample_name} onChange={(event) => onRowChange(rowIndex, (current) => ({ ...current, sample_name: event.target.value }))} />
                {rowStandard?.analysis_type === "hye_ratio" || row.qc_program === "hye" ? <Input className="mt-1 w-40" aria-label={`HYE pair label for ${row.expected_filename}`} placeholder="HYE pair label" value={row.hye_pair_label ?? ""} onChange={(event) => onRowChange(rowIndex, (current) => ({ ...current, hye_pair_label: event.target.value }))} /> : null}
              </td>
              <td className="max-w-[260px] break-all px-3 py-2">{row.expected_filename}</td>
              <td className="px-3 py-2">
                <Select
                  value={roleNeedsSelection ? "" : ["hye", "prtc", "pq500"].includes(row.file_role) ? "qc" : row.file_role}
                  onValueChange={(value) => onRowChange(rowIndex, (current) => ({
                    ...current,
                    file_role: value as WorklistImportRow["file_role"],
                    qc_program: "",
                    qc_standard: null,
                    metadata: { ...current.metadata, role_confirmed: true },
                  }))}
                >
                  <SelectTrigger aria-label={`Sample role for ${row.expected_filename}`} className="w-36"><SelectValue placeholder="Choose role" /></SelectTrigger>
                  <SelectContent>{roleOptions.filter((role) => !["hye", "prtc", "pq500"].includes(role)).map((role) => <SelectItem key={role} value={role}>{role.replaceAll("_", " ")}</SelectItem>)}</SelectContent>
                </Select>
                {row.file_role === "qc" || ["hye", "prtc", "pq500"].includes(row.file_role) ? (
                  <Select
                    value={String(row.qc_standard ?? qcStandards.find((standard) => standard.code === row.qc_program)?.id ?? "none")}
                    onValueChange={(value) => {
                      const standard = qcStandards.find((item) => String(item.id) === value);
                      onRowChange(rowIndex, (current) => ({
                        ...current,
                        qc_standard: standard?.id ?? null,
                        qc_program: standard?.code === "hye" || standard?.code === "prtc" || standard?.code === "pq500" ? standard.code : "",
                        file_role: "qc",
                      }));
                    }}
                  >
                    <SelectTrigger aria-label={`QC standard for ${row.expected_filename}`} className="mt-1 w-48"><SelectValue placeholder="Choose QC standard" /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="none">Choose QC standard</SelectItem>
                      {qcStandards.map((standard) => <SelectItem key={standard.id} value={String(standard.id)}>{standard.name} v{standard.version}</SelectItem>)}
                    </SelectContent>
                  </Select>
                ) : null}
              </td>
              <td className="px-3 py-2"><Input className="w-32" aria-label={`Condition for ${row.expected_filename}`} value={row.condition ?? ""} onChange={(event) => onRowChange(rowIndex, (current) => ({ ...current, condition: event.target.value }))} /></td>
              <td className="min-w-[380px] px-3 py-2">
                <div className="grid gap-1.5">
                  {row.file_role === "sample" || row.file_role === "library" ? <Input aria-label={`Sample type for ${row.expected_filename}`} placeholder="Sample type" value={String(metadata.sample_type ?? "").toLowerCase() === "unknown" ? "" : String(metadata.sample_type ?? "")} onChange={(event) => updateMetadata("sample_type", event.target.value)} /> : null}
                  {row.file_role === "blank" || row.file_role === "true_blank" ? <Input aria-label={`Blank type for ${row.expected_filename}`} placeholder="Blank type (solvent, process, etc.)" value={String(metadata.blank_type ?? "")} onChange={(event) => updateMetadata("blank_type", event.target.value)} /> : null}
                  {row.file_role === "qc" ? <div className="grid gap-1.5 sm:grid-cols-2"><Input aria-label={`QC stage for ${row.expected_filename}`} placeholder="QC stage" value={String(metadata.qc_stage ?? "")} onChange={(event) => updateMetadata("qc_stage", event.target.value)} /><Input aria-label={`QC material for ${row.expected_filename}`} placeholder="QC material" value={String(metadata.qc_material ?? "")} onChange={(event) => updateMetadata("qc_material", event.target.value)} /></div> : null}
                  {row.file_role === "sample" ? (
                    <details className="text-xs">
                      <summary className="cursor-pointer text-muted-foreground">More sample metadata</summary>
                      <div className="mt-2 grid gap-1.5 sm:grid-cols-2">
                        {["subject_id", "matrix", "species", "digestion_protocol", "enrichment_protocol", "prep_batch", "replicate", "notes"].map((key) => (
                          <Input key={key} aria-label={`${key.replaceAll("_", " ")} for ${row.expected_filename}`} placeholder={key.replaceAll("_", " ")} value={String(metadata[key] ?? "")} onChange={(event) => updateMetadata(key, event.target.value)} />
                        ))}
                      </div>
                    </details>
                  ) : null}
                </div>
              </td>
            </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function worklistRowsForImport(rows: WorklistImportRow[]) {
  return rows.map((row) => ({
    ...row,
    file_role: ["hye", "prtc", "pq500"].includes(row.file_role) ? "qc" as const : row.file_role,
    metadata: Object.fromEntries(Object.entries(row.metadata ?? {}).filter(([key]) => !["role_tagging_required", "role_confirmed"].includes(key))),
  }));
}

function WorklistFilePicker({
  kind,
  file,
  count,
  required = false,
  onFile,
}: {
  kind: InstrumentWorklistKind;
  file: File | null;
  count: number;
  required?: boolean;
  onFile: (file?: File) => void;
}) {
  const instrument = kind.toUpperCase();
  return (
    <div className="min-w-0 rounded-md bg-muted p-3">
      <label className="grid cursor-pointer gap-3 focus-within:outline-none focus-within:ring-2 focus-within:ring-ring focus-within:ring-offset-2">
        <span className="flex items-start justify-between gap-2">
          <span className="min-w-0">
            <span className="block text-sm font-semibold">{instrument} worklist{required ? " · required" : " · optional"}</span>
            <span className="mt-1 block text-xs font-normal text-muted-foreground">{kind === "ms" ? "Creates the planned run sequence." : "Saved alongside MS rows as LC method/injection reference."}</span>
          </span>
          <span className="shrink-0 rounded-sm bg-background px-2.5 py-1.5 text-xs font-semibold shadow-sm">Choose file</span>
        </span>
        <input
          className="sr-only"
          type="file"
          accept=".csv,.tsv,.txt"
          aria-label={`Choose ${instrument} CSV or TSV worklist${required ? " (required)" : " (optional)"}`}
          onChange={(event) => onFile(event.target.files?.[0])}
        />
      </label>
      <div className="mt-2 flex min-w-0 items-center justify-between gap-2 border-t border-border/50 pt-2 text-xs" aria-live="polite">
        <span className="min-w-0 truncate text-muted-foreground" title={file?.name}>{file ? `${file.name} · ${count} rows parsed` : "No file selected"}</span>
        {file ? <button type="button" className="shrink-0 font-semibold text-primary underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" onClick={() => onFile(undefined)}>Remove</button> : null}
      </div>
      {!file && required ? <div className="mt-1 text-[11px] text-muted-foreground">MS is required. LC can be added later.</div> : null}
    </div>
  );
}

function ProjectSharingDialog({ projectId, open, onOpenChange }: { projectId: number; open: boolean; onOpenChange: (open: boolean) => void }) {
  const [selectedUser, setSelectedUser] = useState("");
  const [error, setError] = useState("");
  const membersQuery = useQuery({
    queryKey: queryKeys.projectMembers(projectId),
    queryFn: () => fetchProjectMembers(projectId),
    enabled: open,
  });
  const addMutation = useMutation({
    mutationFn: () => shareProjectWithUser(projectId, Number(selectedUser)),
    onSuccess: async () => {
      setSelectedUser("");
      setError("");
      await queryClient.invalidateQueries({ queryKey: queryKeys.projectMembers(projectId) });
    },
    onError: (reason) => setError(reason instanceof Error ? reason.message : "Could not share the project."),
  });
  const removeMutation = useMutation({
    mutationFn: (userId: number) => removeProjectMember(projectId, userId),
    onSuccess: async () => { await queryClient.invalidateQueries({ queryKey: queryKeys.projectMembers(projectId) }); },
    onError: (reason) => setError(reason instanceof Error ? reason.message : "Could not remove project access."),
  });
  const directory = membersQuery.data;

  return <Dialog open={open} onOpenChange={onOpenChange}>
    <DialogContent className="max-w-xl">
      <DialogHeader><DialogTitle>Project access</DialogTitle><DialogDescription>Shared users can view project data and live acquisition agents. They cannot edit worklists, runs, or project settings. Only active members of this project’s lab are eligible.</DialogDescription></DialogHeader>
      <div className="grid gap-3">
        <div className="grid gap-2 sm:grid-cols-[1fr_auto] sm:items-end">
          <label className="grid gap-1 text-sm font-semibold" htmlFor="project-share-user">Add a lab member
            <select id="project-share-user" className="h-10 min-w-0 border border-input bg-background px-3 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" value={selectedUser} onChange={(event) => setSelectedUser(event.target.value)}>
              <option value="">Select user…</option>
              {(directory?.available_users ?? []).map((user) => <option key={user.id} value={user.id}>{user.display_name} (@{user.username})</option>)}
            </select>
          </label>
          <Button type="button" disabled={!selectedUser || addMutation.isPending} onClick={() => addMutation.mutate()}>{addMutation.isPending ? "Sharing…" : "Add viewer"}</Button>
        </div>
        <div className="border-t pt-3">
          <h3 className="mb-2 text-sm font-semibold">Current viewers</h3>
          <div className="grid gap-1">
            {(directory?.members ?? []).map((member) => <div key={member.id} className="flex min-w-0 flex-wrap items-center justify-between gap-2 border border-border px-3 py-2">
              <div className="min-w-0"><div className="truncate text-sm font-medium">{member.display_name}</div><div className="text-xs text-muted-foreground">@{member.username} · read only</div></div>
              <Button type="button" size="sm" variant="ghost" aria-label={`Remove ${member.username} from this project`} disabled={removeMutation.isPending} onClick={() => { if (window.confirm(`Remove ${member.username}'s access to this project?`)) removeMutation.mutate(member.user); }}>Remove</Button>
            </div>)}
            {!directory?.members.length ? <p className="text-sm text-muted-foreground">No additional viewers have been added.</p> : null}
          </div>
        </div>
        {membersQuery.isLoading ? <p className="text-sm text-muted-foreground">Loading lab members…</p> : null}
        {error || membersQuery.isError ? <p role="alert" className="break-words text-sm text-destructive">{error || (membersQuery.error instanceof Error ? membersQuery.error.message : "Could not load project members.")}</p> : null}
      </div>
    </DialogContent>
  </Dialog>;
}

function speclibModeLabel(mode?: string) {
  if (mode === "reuse") return "Reuse speclib";
  if (mode === "smoke") return "Smoke only";
  if (mode === "build") return "Build speclib";
  return "-";
}

function speclibModeDetail(mode?: string) {
  if (mode === "reuse") return "Use the generated project speclib for report runs.";
  if (mode === "smoke") return "Launcher check only. Not the production search path.";
  if (mode === "build") return "Generate a project speclib on the first pass.";
  return "Resolve the project preflight to see the DIA-NN speclib mode.";
}

function TextField(props: { label: string; value: string; onChange: (value: string) => void; type?: string }) {
  return (
    <label className="grid gap-1 text-sm font-bold">
      {props.label}
      <Input type={props.type ?? "text"} value={props.value} onChange={(event) => props.onChange(event.target.value)} required />
    </label>
  );
}

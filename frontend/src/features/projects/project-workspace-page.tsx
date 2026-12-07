import { useMutation, useQuery } from "@tanstack/react-query";
import { BarChart3, BrainCircuit, CheckCircle2, Copy, Download, FileUp, FolderKanban, MessageCircle, RefreshCw, Save, Settings2, UsersRound, X } from "lucide-react";
import type { FormEvent, ReactNode } from "react";
import { useEffect, useMemo, useRef, useState } from "react";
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
  assignProjectAcquisitionAgent,
  startProjectFolderAcquisition,
  finishProjectFolderAcquisition,
  fetchDiannPresets,
  createDiannPreset,
  fetchReferenceAssets,
  pairReferenceAssetWithFasta,
  uploadReferenceAsset,
  retrieveProjectUniProtFasta,
  fetchProjectDiannPreflight,
  fetchFindingsWorkspace,
  fetchQcStandards,
  fetchProcessingJobs,
  fetchRawFiles,
  downloadGeneratedWorklist,
  downloadGeneratedWorklistSource,
  downloadWorklist,
  indexFindingsWorkspace,
  importProjectWorklist,
  prepareFindingsWorkspace,
  queueProjectRuns,
  queueProjectReadyRuns,
  rerunLatestDiannBatch,
  reanalyzeProject,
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
const DIANN_PREBUILT_ROOT = "/data/shared/reference-assets/diann-presets";
const DIANN_HUMAN_FASTA = `${DIANN_PREBUILT_ROOT}/fasta/uniprot-reviewed_yes+taxonomy_9606_07052020.fasta`;
const DIANN_HUMAN_SPECLIB = `${DIANN_PREBUILT_ROOT}/speclib/report-lib_HUMAN.speclib`;
const DIANN_PREBUILT_EXTRA_OPTIONS = [
  "--verbose", "1", "--min-fr-mz", "200", "--max-fr-mz", "1800", "--met-excision",
  "--min-pep-len", "7", "--max-pep-len", "30", "--min-pr-mz", "300", "--max-pr-mz", "1800",
  "--min-pr-charge", "1", "--max-pr-charge", "4", "--cut", "K*,R*", "--missed-cleavages", "1",
  "--unimod4", "--relaxed-prot-inf", "--rt-profiling",
];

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
  q_value: 0.01,
  matrices: true,
  individual_reports: false,
  individual_mass_acc: true,
  individual_windows: true,
  generate_speclib: false,
  fasta_search: false,
  options: ["--met-excision", "--cut", "K*,R*", "--missed-cleavages", "1", "--unimod4", "--rt-profiling"],
};

function parseSettings(raw: string): Record<string, unknown> {
  try {
    const parsed: unknown = JSON.parse(raw || "{}");
    return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed as Record<string, unknown> : {};
  } catch {
    return {};
  }
}

function fastaPathFromSettings(settings: Record<string, unknown> | undefined): string {
  if (!settings) return "";
  const direct = settings.fasta;
  const tags = settings.tags && typeof settings.tags === "object" ? settings.tags as Record<string, unknown> : {};
  const experimental = tags.experimental && typeof tags.experimental === "object" ? tags.experimental as Record<string, unknown> : {};
  const value = typeof direct === "string" ? direct : experimental.fasta;
  return typeof value === "string" ? value : "";
}

function libraryPathFromSettings(settings: Record<string, unknown> | undefined): string {
  if (!settings) return "";
  const direct = settings.library;
  const tags = settings.tags && typeof settings.tags === "object" ? settings.tags as Record<string, unknown> : {};
  const experimental = tags.experimental && typeof tags.experimental === "object" ? tags.experimental as Record<string, unknown> : {};
  const value = typeof direct === "string" ? direct : experimental.library;
  return typeof value === "string" ? value : "";
}

function prebuiltDiannSettings(fasta: string, library: string) {
  return {
    fasta,
    library,
    threads: 10,
    report: "diann-report.parquet",
    q_value: 0.01,
    matrices: true,
    individual_reports: false,
    individual_mass_acc: true,
    individual_windows: true,
    generate_speclib: false,
    fasta_search: true,
    out_library: "",
    extra_options: DIANN_PREBUILT_EXTRA_OPTIONS,
  };
}

function organismsForReference(asset: { filename: string; metadata: Record<string, unknown> }): string[] {
  const aliases: Record<string, string> = {
    human: "human", "homo sapiens": "human", "homo_sapiens": "human", "homo sapien": "human",
    mouse: "mouse", mice: "mouse", "mus musculus": "mouse", "mus_musculus": "mouse",
    rat: "rat", rats: "rat", "rattus norvegicus": "rat", "rattus_norvegicus": "rat",
    pig: "pig", pigs: "pig", "sus scrofa": "pig", "sus_scrofa": "pig",
    yeast: "yeast", "saccharomyces cerevisiae": "yeast", "saccharomyces_cerevisiae": "yeast",
    ecoli: "ecoli", "e. coli": "ecoli", "escherichia coli": "ecoli", "escherichia_coli": "ecoli",
  };
  const source = asset.metadata.organisms ?? asset.metadata.organism ?? asset.filename;
  const values = Array.isArray(source) ? source : String(source).split(/[,;+]/);
  return [...new Set(values.map((value) => {
    const token = String(value).trim().toLowerCase().replace(/\.(fasta|fa|faa|fna)(\.gz)?$/, "").replace(/[_-]+/g, " ").trim();
    return aliases[token];
  }).filter((value): value is string => Boolean(value)))];
}

function organismLabelForReference(asset: { filename: string; metadata: Record<string, unknown> }): string {
  const labels: Record<string, string> = {
    human: "Human · Homo sapiens",
    mouse: "Mouse · Mus musculus",
    rat: "Rat · Rattus norvegicus",
    pig: "Pig · Sus scrofa",
    yeast: "Yeast · Saccharomyces cerevisiae",
    ecoli: "E. coli · Escherichia coli",
  };
  const organisms = organismsForReference(asset);
  return organisms.length ? organisms.map((organism) => labels[organism]).join(" + ") : asset.filename;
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
  const [worklistDownload, setWorklistDownload] = useState<{ id: number; kind: "ms" | "lc" | "source" } | null>(null);
  const [worklistDownloadError, setWorklistDownloadError] = useState("");
  const [openSetupPanel, setOpenSetupPanel] = useState<"worklist" | "agent" | "diann" | null>("worklist");
  const [analysisExecutor, setAnalysisExecutor] = useState<"local" | "slurm">("local");
  const [presetExperimentId, setPresetExperimentId] = useState(isExperimentRoute ? String(experimentId) : "");
  const [experimentPresetSelection, setExperimentPresetSelection] = useState<"human_speclib" | "custom">("custom");
  const [selectedReanalysisRunIds, setSelectedReanalysisRunIds] = useState<number[]>([]);
  const [reanalyzeConfirmOpen, setReanalyzeConfirmOpen] = useState(false);
  const [advancedSettings, setAdvancedSettings] = useState(JSON.stringify(defaultDiannSettings, null, 2));
  const [selectedDiannPresetId, setSelectedDiannPresetId] = useState("default");
  const [fastaSelection, setFastaSelection] = useState("none");
  const [speclibSelection, setSpeclibSelection] = useState("none");
  const diannSettingsHydratedFor = useRef("");
  const [fastaAddOpen, setFastaAddOpen] = useState(false);
  const [fastaUploadFile, setFastaUploadFile] = useState<File | null>(null);
  const [speclibUploadFile, setSpeclibUploadFile] = useState<File | null>(null);
  const [uniprotOrganisms, setUniprotOrganisms] = useState<string[]>(["human", "yeast", "ecoli"]);
  const [newPresetName, setNewPresetName] = useState("");
  const [presetEdited, setPresetEdited] = useState(false);
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [selectedAcquisitionAgentId, setSelectedAcquisitionAgentId] = useState("");
  const [folderExperimentName, setFolderExperimentName] = useState("");
  const [folderAcquisitionPath, setFolderAcquisitionPath] = useState("");
  const [folderAcquisitionNotice, setFolderAcquisitionNotice] = useState("");
  const statusParams = isExperimentRoute ? { experiment: experimentId } : undefined;
  const presetExperimentParams = isExperimentRoute ? statusParams : presetExperimentId ? { experiment: Number(presetExperimentId) } : undefined;
  const statusQueryKey = queryKeys.projectResearcherStatus(projectId, statusParams);
  const preflightQueryKey = queryKeys.projectDiannPreflight(projectId, presetExperimentParams);

  const statusQuery = useQuery({
    queryKey: statusQueryKey,
    queryFn: () => fetchProjectResearcherStatus(projectId, statusParams),
    enabled: Number.isFinite(projectId),
    refetchInterval: activeSection === "qc" ? 5_000 : activeSection === "processing" ? 10_000 : 30_000,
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
    enabled: Number.isFinite(projectId) && (activeSection === "worklists" || activeSection === "processing"),
    refetchInterval: activeSection === "processing" ? 10_000 : 60_000,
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
    enabled: Number.isFinite(projectId) && activeSection === "worklists",
    refetchInterval: 5_000,
  });
  const acquisitionAgentsQuery = useQuery({
    queryKey: queryKeys.acquisitionAgents({ page: 1, page_size: 100, active: "true" }),
    queryFn: () => fetchAcquisitionAgents({ page: 1, page_size: 100, active: "true" }),
    enabled: Number.isFinite(projectId) && activeSection === "worklists",
    refetchInterval: 15_000,
  });
  const assignAcquisitionAgentMutation = useMutation({
    mutationFn: (agentId: number) => assignProjectAcquisitionAgent(projectId, agentId),
    onSuccess: async (result) => {
      setSelectedAcquisitionAgentId(String(result.agent.id));
      await queryClient.invalidateQueries({ queryKey: queryKeys.acquisitionRoutes({ project: projectId, page: 1, page_size: 100 }) });
    },
  });
  const startFolderAcquisitionMutation = useMutation({
    mutationFn: () => startProjectFolderAcquisition(projectId, {
      agent: Number(selectedAcquisitionAgentId),
      experiment_name: folderExperimentName.trim(),
      acquisition_output_path: folderAcquisitionPath.trim(),
    }),
    onSuccess: async (result) => {
      setFolderAcquisitionNotice(`Watching ${result.experiment.name}.`);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.acquisitionRoutes({ project: projectId, page: 1, page_size: 100 }) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.acquisitions(worklistParams) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.projectExperiments(projectId) }),
        queryClient.invalidateQueries({ queryKey: statusQueryKey }),
      ]);
    },
  });
  const finishFolderAcquisitionMutation = useMutation({
    mutationFn: (routeId: number) => finishProjectFolderAcquisition(projectId, routeId),
    onSuccess: async (route) => {
      setFolderAcquisitionNotice(`Finished watching ${route.name}.`);
      await queryClient.invalidateQueries({ queryKey: queryKeys.acquisitionRoutes({ project: projectId, page: 1, page_size: 100 }) });
    },
  });
  const diannPresetsQuery = useQuery({
    queryKey: queryKeys.diannPresets({ project: projectId, page: 1, page_size: 100 }),
    queryFn: () => fetchDiannPresets({ project: projectId, page: 1, page_size: 100 }),
    enabled: Number.isFinite(projectId) && activeSection === "worklists",
  });
  const referenceAssetsQuery = useQuery({
    queryKey: ["reference-assets", projectId],
    queryFn: () => fetchReferenceAssets({ page: 1, page_size: 100 }),
    enabled: Number.isFinite(projectId) && activeSection === "worklists",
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
  const canManageSharing = Boolean(project && (String(project.owner) === String(currentUserQuery.data?.id) || currentUserQuery.data?.global_role === "admin"));
  const canManageDiann = Boolean(project && currentUserQuery.data && (
    String(project.owner) === String(currentUserQuery.data.id)
    || currentUserQuery.data.global_role === "admin"
    || currentUserQuery.data.active_lab_ids.some((labId) => String(labId) === String(project.lab))
  ));
  const experiment = experimentQuery.data ?? data?.experiment ?? null;
  const experiments = useMemo(() => experimentsQuery.data?.results ?? [], [experimentsQuery.data?.results]);
  const runs = useMemo(() => data?.runs ?? [], [data?.runs]);
  const visibleRuns = runs.slice((runPage - 1) * 50, runPage * 50);
  const worklists = worklistsQuery.data?.results ?? [];
  const detectedWellTypes = [...new Set(runs.map((row) => {
    const metadata = row.worklist_entry_metadata ?? {};
    const candidate = metadata.well_type ?? metadata.sample_type ?? metadata.type;
    return typeof candidate === "string" ? candidate.trim() : "";
  }).filter(Boolean))];
  const acquisitionRoutes = (acquisitionAgentRoutesQuery.data?.results ?? []).filter((route) => route.status === "active");
  const folderWatchRoutes = acquisitionRoutes.filter((route) => route.mode === "adhoc" && route.metadata.watch_all_files === true);
  const acquisitionAgentOptions = (acquisitionAgentsQuery.data?.results ?? []).filter((agent) => agent.active && agent.ms_instrument);
  const selectedAcquisitionAgent = acquisitionAgentOptions.find((agent) => String(agent.id) === selectedAcquisitionAgentId);
  const selectedAcquisitionRoute = acquisitionRoutes.find((route) => String(route.agent) === selectedAcquisitionAgentId);
  useEffect(() => {
    if (!selectedAcquisitionAgentId && acquisitionRoutes.length) {
      setSelectedAcquisitionAgentId(String(acquisitionRoutes[0].agent));
    }
  }, [acquisitionAgentRoutesQuery.data, acquisitionRoutes, selectedAcquisitionAgentId]);
  const qcStandards = qcStandardsQuery.data?.results ?? [];
  const selectedRun = runs.find((row) => row.run.id === selectedRunId) ?? runs[0];
  const readyToProcess = runs.filter((row) => row.raw_file && !row.processing_job);
  const eligibleReanalysisRuns = isExperimentRoute
    ? runs.filter((row) => row.run.file_role === "sample" && row.raw_file && ["imported", "processed"].includes(row.raw_file.status))
    : [];
  const selectedReanalysisRuns = eligibleReanalysisRuns.filter((row) => selectedReanalysisRunIds.includes(Number(row.run.id)));
  const selectedReanalysisRunIdList = selectedReanalysisRuns.map((row) => Number(row.run.id));
  const allReanalysisRunsSelected = eligibleReanalysisRuns.length > 0 && eligibleReanalysisRuns.every((row) => selectedReanalysisRunIds.includes(Number(row.run.id)));
  const selectedRows = runs.filter((row) => selectedRunIds.includes(row.run.id));
  const selectedReadyRows = selectedRows.filter((row) => row.raw_file && !row.processing_job);
  const allSelected = Boolean(runs.length) && selectedRunIds.length === runs.length;
  const worklistTagError = useMemo(() => validateWorklistTags(msWorklistRows), [msWorklistRows]);
  const diannSettingsRaw = parseSettings(advancedSettings);
  const diannSettingsTags = diannSettingsRaw.tags && typeof diannSettingsRaw.tags === "object"
    ? diannSettingsRaw.tags as Record<string, unknown>
    : {};
  const diannExperimentalSettings = diannSettingsTags.experimental && typeof diannSettingsTags.experimental === "object"
    ? diannSettingsTags.experimental as Record<string, unknown>
    : {};
  const diannSettingsForm = { ...diannExperimentalSettings, ...diannSettingsRaw };
  const diannSummarySettings = diannSettingsForm;
  const diannOptionList = Array.isArray(diannSummarySettings.options) ? diannSummarySettings.options.map(String) : [];
  const diannPresets = (diannPresetsQuery.data?.results ?? []).filter((preset) => !preset.name.toLowerCase().includes("hye"));
  const referenceAssets = referenceAssetsQuery.data?.results ?? [];
  const selectedDiannPreset = diannPresets.find((preset) => String(preset.id) === selectedDiannPresetId);
  const fastaAssets = referenceAssets.filter((asset) => asset.active && (asset.asset_type.toLowerCase().includes("fasta") || asset.filename.toLowerCase().endsWith(".fasta") || asset.filename.toLowerCase().endsWith(".fa")));
  const selectableFastaAssets = fastaAssets.filter((asset) => {
    const path = asset.storage_path.replace(/\\/g, "/").toLowerCase();
    const filename = asset.filename.toLowerCase();
    const source = String(asset.metadata.source ?? "").toLowerCase();
    const isHumanPresetFasta = path === DIANN_HUMAN_FASTA.toLowerCase();
    const isRecentlyDownloadedUniProtFasta = source.includes("uniprot")
      || filename.includes("up000005640_2026-11-11");
    const isHyeFasta = filename.includes("hye");
    return isHumanPresetFasta || (!isRecentlyDownloadedUniProtFasta && !isHyeFasta);
  });
  const speclibAssets = referenceAssets.filter((asset) => asset.active && asset.asset_type === "spectral_library");
  const humanPairedSpeclib = speclibAssets.find((asset) => {
    const organisms = asset.metadata.paired_fasta_organisms;
    return Array.isArray(organisms) && organisms.length === 1 && organisms[0] === "human";
  });
  const diannTargetExperimentId = isExperimentRoute ? experimentId : Number(presetExperimentId) || 0;
  const savedDiannSettings = preflightQuery.data?.sample_type_presets.real_sample ?? preflightQuery.data?.settings;
  const savedFastaPath = fastaPathFromSettings(savedDiannSettings);
  const savedFastaAsset = fastaAssets.find((asset) => asset.storage_path.replace(/\\/g, "/").toLowerCase() === savedFastaPath.replace(/\\/g, "/").toLowerCase());
  const savedFastaFilename = savedFastaPath.split(/[\\/]/).filter(Boolean).at(-1) ?? "";
  const selectedFastaAsset = fastaAssets.find((asset) => String(asset.id) === fastaSelection)
    ?? (fastaSelection === "saved-path" ? savedFastaAsset : undefined);
  const visibleOrganisms = selectedFastaAsset && organismsForReference(selectedFastaAsset).length
    ? organismsForReference(selectedFastaAsset)
    : preflightQuery.data?.organisms ?? [];

  useEffect(() => {
    if (!diannTargetExperimentId || !preflightQuery.data || referenceAssetsQuery.isLoading) return;
    const targetKey = `${projectId}:${diannTargetExperimentId}`;
    if (diannSettingsHydratedFor.current === targetKey) return;
    diannSettingsHydratedFor.current = targetKey;
    const settings = preflightQuery.data.sample_type_presets.real_sample ?? preflightQuery.data.settings;
    setAdvancedSettings(JSON.stringify(settings ?? defaultDiannSettings, null, 2));
    const fastaPath = fastaPathFromSettings(settings);
    const matchingAsset = selectableFastaAssets.find((asset) => asset.storage_path.replace(/\\/g, "/").toLowerCase() === fastaPath.replace(/\\/g, "/").toLowerCase());
    const metadataOrganisms = preflightQuery.data.organisms;
    const inferredAssets = metadataOrganisms?.length
      ? selectableFastaAssets.filter((asset) => {
        const organisms = organismsForReference(asset);
        return organisms.length === metadataOrganisms.length && metadataOrganisms.every((organism) => organisms.includes(organism));
      })
      : [];
    const inferredAsset = inferredAssets.length === 1 ? inferredAssets[0] : undefined;
    setFastaSelection(matchingAsset ? String(matchingAsset.id) : inferredAsset ? String(inferredAsset.id) : fastaPath ? "saved-path" : "none");
    const libraryPath = libraryPathFromSettings(settings);
    const matchingLibrary = speclibAssets.find((asset) => asset.storage_path.replace(/\\/g, "/").toLowerCase() === libraryPath.replace(/\\/g, "/").toLowerCase());
    setSpeclibSelection(matchingLibrary ? String(matchingLibrary.id) : libraryPath ? "saved-path" : "none");
    const presetId = preflightQuery.data.sample_type_preset_refs.real_sample;
    setSelectedDiannPresetId(presetId ? String(presetId) : "default");
    const normalizedPath = (value: string) => value.replace(/\\/g, "/").toLowerCase();
    const expectedHumanFasta = String(humanPairedSpeclib?.metadata.paired_fasta_path ?? DIANN_HUMAN_FASTA);
    const expectedHumanLibrary = String(humanPairedSpeclib?.storage_path ?? DIANN_HUMAN_SPECLIB);
    setExperimentPresetSelection(
      normalizedPath(fastaPath) === normalizedPath(expectedHumanFasta)
        && normalizedPath(libraryPath) === normalizedPath(expectedHumanLibrary)
        ? "human_speclib"
        : "custom",
    );
  }, [diannTargetExperimentId, selectableFastaAssets, humanPairedSpeclib, preflightQuery.data, projectId, referenceAssetsQuery.isLoading, speclibAssets]);

  useEffect(() => {
    setRunPage(1);
    setSelectedRunIds([]);
    setSelectedReanalysisRunIds([]);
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

  async function downloadWorklistSource(worklist: AcquisitionWorklist) {
    setWorklistDownload({ id: worklist.id, kind: "source" });
    setWorklistDownloadError("");
    try {
      const blob = await downloadGeneratedWorklistSource(worklist.id);
      const artifacts = worklist.metadata?.generator_artifacts;
      const filename = artifacts && typeof artifacts === "object"
        ? (artifacts as Record<string, unknown>).source_workbook
        : undefined;
      downloadBlob(blob, typeof filename === "string" ? filename : `${worklist.name}_source.xlsx`);
    } catch (error) {
      setWorklistDownloadError(error instanceof Error ? error.message : "The source workbook could not be downloaded.");
    } finally {
      setWorklistDownload(null);
    }
  }

  function editWorklist(worklist: AcquisitionWorklist) {
    const artifacts = worklist.metadata?.generator_artifacts;
    const sourceWorkbook = artifacts && typeof artifacts === "object"
      ? (artifacts as Record<string, unknown>).source_workbook
      : undefined;
    if (typeof sourceWorkbook === "string" && sourceWorkbook) {
      navigate(`/worklist-generator?project=${projectId}&experiment=${worklist.experiment}&worklist=${worklist.id}`);
      return;
    }
    setWorklistName(worklist.name);
    setMsWorklistFile(null);
    setMsWorklistRows([]);
    setLcWorklistFile(null);
    setLcWorklistRows([]);
    setWorklistError("");
    setWorklistOpen(true);
  }

  function updateDiannSetting(key: string, value: unknown) {
    setAdvancedSettings(JSON.stringify({ ...parseSettings(advancedSettings), [key]: value }, null, 2));
    setPresetEdited(true);
    setSelectedDiannPresetId("default");
  }

  function updateReferenceSetting(key: "fasta" | "library", path: string, selection: string) {
    const settings = parseSettings(advancedSettings);
    const tags = settings.tags && typeof settings.tags === "object" ? settings.tags as Record<string, unknown> : {};
    const experimental = tags.experimental && typeof tags.experimental === "object" ? tags.experimental as Record<string, unknown> : {};
    settings[key] = path;
    settings.tags = { ...tags, experimental: { ...experimental, [key]: path } };
    if (key === "library") {
      settings.generate_speclib = false;
      settings.fasta_search = true;
    }
    setAdvancedSettings(JSON.stringify(settings, null, 2));
    setPresetEdited(true);
    setExperimentPresetSelection("custom");
    setSelectedDiannPresetId("default");
    if (key === "fasta") setFastaSelection(selection);
    else setSpeclibSelection(selection);
  }

  function chooseExperimentPreset(value: "human_speclib" | "custom") {
    setExperimentPresetSelection(value);
    if (value === "custom") {
      setSelectedDiannPresetId("default");
      setPresetEdited(true);
      return;
    }
    const fastaPath = String(humanPairedSpeclib?.metadata.paired_fasta_path ?? DIANN_HUMAN_FASTA);
    const libraryPath = String(humanPairedSpeclib?.storage_path ?? DIANN_HUMAN_SPECLIB);
    setAdvancedSettings(JSON.stringify(prebuiltDiannSettings(fastaPath, libraryPath), null, 2));
    const fastaAsset = fastaAssets.find((asset) => asset.storage_path.replace(/\\/g, "/").toLowerCase() === fastaPath.replace(/\\/g, "/").toLowerCase());
    const libraryAsset = speclibAssets.find((asset) => asset.storage_path.replace(/\\/g, "/").toLowerCase() === libraryPath.replace(/\\/g, "/").toLowerCase());
    setFastaSelection(fastaAsset ? String(fastaAsset.id) : "saved-path");
    setSpeclibSelection(libraryAsset ? String(libraryAsset.id) : "saved-path");
    setSelectedDiannPresetId("default");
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
    mutationFn: async () => {
      const targetExperiment = isExperimentRoute ? experimentId : Number(presetExperimentId);
      if (!targetExperiment) throw new Error("Choose an experiment with a processing worklist first.");
      let baseSettings: Record<string, unknown> = selectedDiannPreset?.settings ?? savedDiannSettings ?? defaultDiannSettings;
      if (presetEdited) {
        const parsed: unknown = JSON.parse(advancedSettings || "{}");
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("DIA-NN settings must be a JSON object.");
        baseSettings = parsed as Record<string, unknown>;
      }
      const fasta = fastaAssets.find((asset) => String(asset.id) === fastaSelection)
        ?? (fastaSelection === "saved-path" ? savedFastaAsset : undefined);
      const spectralLibrary = speclibAssets.find((asset) => String(asset.id) === speclibSelection);
      if (spectralLibrary && !fasta) {
        throw new Error("Choose a registered FASTA before pairing a spectral library with it.");
      }
      const settings = { ...baseSettings };
      if (fasta) settings["fasta"] = fasta.storage_path;
      else if (fastaSelection === "none") settings["fasta"] = "";
      const settingsTags = settings.tags && typeof settings.tags === "object" ? settings.tags as Record<string, unknown> : {};
      const experimentalSettings = settingsTags.experimental && typeof settingsTags.experimental === "object"
        ? settingsTags.experimental as Record<string, unknown>
        : {};
      if (spectralLibrary) {
        settings["library"] = spectralLibrary.storage_path;
        settings["generate_speclib"] = false;
        settings["fasta_search"] = true;
        settings["tags"] = {
          ...settingsTags,
          experimental: {
            ...experimentalSettings,
            library: spectralLibrary.storage_path,
            generate_speclib: false,
            fasta_search: true,
          },
        };
        await pairReferenceAssetWithFasta(Number(spectralLibrary.id), Number(fasta?.id));
      } else if (!presetEdited) {
        settings["library"] = "";
        settings["tags"] = {
          ...settingsTags,
          experimental: { ...experimentalSettings, library: "" },
        };
      }
      const fastaOrganisms = fasta ? organismsForReference(fasta) : [];
      const organisms = experimentPresetSelection === "human_speclib"
        ? ["human"]
        : fastaOrganisms.length ? fastaOrganisms : preflightQuery.data?.organisms ?? [];
      let preset = selectedDiannPreset ?? null;
      const name = newPresetName.trim();
      if (name) {
        preset = await createDiannPreset({
          project: projectId,
          name,
          description: "Project DIA-NN preset",
          organisms,
          settings,
        });
      }
      const presetName = name || preset?.name || (experimentPresetSelection === "human_speclib" ? "Human w/ speclib" : "Custom DIA-NN settings");
      const result = await updateProjectDiannSettings(projectId, targetExperiment, settings, "real_sample", {
        presetId: preset ? Number(preset.id) : null,
        presetName,
        ...(organisms.length ? { organisms } : {}),
      });
      return { result, preset, saved: Boolean(name) };
    },
    onSuccess: async ({ preset, saved }) => {
      await queryClient.invalidateQueries({ queryKey: ["reference-assets"] });
      if (saved) {
        await queryClient.invalidateQueries({ queryKey: queryKeys.diannPresets({ project: projectId, page: 1, page_size: 100 }) });
        if (preset) setSelectedDiannPresetId(String(preset.id));
      }
      await queryClient.invalidateQueries({ queryKey: preflightQueryKey });
      await queryClient.invalidateQueries({ queryKey: statusQueryKey });
      setPresetEdited(false);
      setNewPresetName("");
      setOpenSetupPanel(null);
      setRerunNotice(saved ? `Saved and applied ${preset?.name ?? "the project DIA-NN preset"}.` : "Applied DIA-NN settings to this project.");
    },
  });
  const fastaUploadMutation = useMutation({
    mutationFn: () => {
      if (!fastaUploadFile) throw new Error("Choose a FASTA file to upload.");
      return uploadReferenceAsset(fastaUploadFile, "fasta", "project", projectId, isExperimentRoute ? experimentId : Number(presetExperimentId) || undefined, uniprotOrganisms);
    },
    onSuccess: async (asset) => {
      await queryClient.invalidateQueries({ queryKey: ["reference-assets"] });
      setFastaSelection(String(asset.id));
      setFastaUploadFile(null);
      setFastaAddOpen(false);
      setRerunNotice(`Added FASTA ${asset.filename}.`);
    },
  });
  const speclibUploadMutation = useMutation({
    mutationFn: () => {
      if (!speclibUploadFile) throw new Error("Choose a spectral-library file to upload.");
      return uploadReferenceAsset(
        speclibUploadFile,
        "spectral_library",
        "project",
        projectId,
        isExperimentRoute ? experimentId : Number(presetExperimentId) || undefined,
      );
    },
    onSuccess: async (asset) => {
      await queryClient.invalidateQueries({ queryKey: ["reference-assets"] });
      setSpeclibSelection(String(asset.id));
      setSpeclibUploadFile(null);
      setRerunNotice(`Added spectral library ${asset.filename}. Select its FASTA and save to register the pair.`);
    },
  });
  const uniprotFastaMutation = useMutation({
    mutationFn: () => retrieveProjectUniProtFasta(
      projectId,
      uniprotOrganisms,
      isExperimentRoute ? experimentId : Number(presetExperimentId) || undefined,
    ),
    onSuccess: async (asset) => {
      await queryClient.invalidateQueries({ queryKey: ["reference-assets"] });
      setFastaSelection(String(asset.id));
      setFastaAddOpen(false);
      setRerunNotice(`Retrieved reviewed UniProt FASTA ${asset.filename}.`);
    },
  });
  const reanalyzeMutation = useMutation({
    mutationFn: () => reanalyzeProject(projectId, {
      executor: analysisExecutor,
      experiment: experimentId,
      run_ids: selectedReanalysisRunIdList,
      sample_type: "real_sample",
    }),
    onSuccess: async (batches: AnalysisBatch[]) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: statusQueryKey }),
        queryClient.invalidateQueries({ queryKey: queryKeys.projectProcessingJobs(projectId) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.analysisBatches(projectId) }),
      ]);
      setSelectedReanalysisRunIds([]);
      setReanalyzeConfirmOpen(false);
      setRerunNotice(`Queued ${batches.length} experiment analysis batch${batches.length === 1 ? "" : "es"} on ${analysisExecutor === "slurm" ? "BYU Slurm" : "local processors"}.`);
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

      {activeSection === "acquisition" ? <ProjectRawFileInbox projectId={projectId} experimentId={isExperimentRoute ? experimentId : null} runs={runs} canResolve={isOperator} /> : null}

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
          <details className="rounded-md border px-3 py-2">
            <summary className="cursor-pointer text-sm font-semibold">Planned processing by worklist tags and types</summary>
            <div className="mt-3 grid gap-2">
              {(data?.planned_processing_groups ?? []).map((group, index) => (
                <div key={`${group.file_role}-${group.sample_type}-${group.preset_name}-${index}`} className="grid gap-2 rounded-md bg-muted p-3 sm:grid-cols-[minmax(0,1fr)_minmax(180px,auto)] sm:items-center">
                  <div className="min-w-0">
                    <div className="font-medium">{group.sample_type || group.qc_standard || group.qc_program.toUpperCase() || group.file_role.replaceAll("_", " ")}</div>
                    <div className="text-xs text-muted-foreground">{group.file_role.replaceAll("_", " ")}{group.qc_program ? ` · ${group.qc_program.toUpperCase()}` : ""}{group.qc_standard ? ` · ${group.qc_standard}` : ""}</div>
                    {Object.keys(group.tags).length ? <div className="mt-1 flex flex-wrap gap-1">{Object.entries(group.tags).map(([tag, value]) => <span key={tag} className="rounded-full border bg-background px-2 py-0.5 text-[11px] text-muted-foreground">{tag.replaceAll("_", " ")}: {value}</span>)}</div> : null}
                    <div className="mt-1 text-sm">Preset: <span className="font-semibold">{group.preset_name}</span></div>
                  </div>
                  <div className="text-xs tabular-nums text-muted-foreground">{group.uploaded_count} / {group.planned_count} raw files uploaded</div>
                </div>
              ))}
              {!data?.planned_processing_groups.length ? <p className="rounded-md border border-dashed p-3 text-sm text-muted-foreground">No active worklist runs are available to summarize yet.</p> : null}
            </div>
          </details>
          {(processingJobsQuery.data?.results ?? []).map((job) => (
            <div key={job.id} className="grid gap-2 rounded-md border p-3 md:grid-cols-[minmax(0,1fr)_130px_160px_150px] md:items-center">
              <div className="min-w-0"><div className="truncate font-medium">{job.run_name || job.raw_file_filename}</div><Link className="block truncate text-xs text-primary underline decoration-dotted underline-offset-4" to={`/projects/${projectId}/samples/${job.sample_id}`}>{job.pipeline_name} {job.pipeline_version} · {job.raw_file_filename}</Link></div>
              <StatusBadge status={job.status} />
              <div className="truncate text-sm text-muted-foreground">{job.node_name || "Awaiting processor"}</div>
              <div className="text-xs text-muted-foreground">{formatDate(job.started_at || job.created_at)}</div>
            </div>
          ))}
          {!processingJobsQuery.data?.results.length ? <div className="rounded-md border border-dashed p-5 text-sm text-muted-foreground">No processing jobs have been created for this project yet.</div> : null}
          <details className="rounded-md border px-3 py-2">
            <summary className="cursor-pointer text-sm font-semibold">Select real samples for reanalysis</summary>
            <div className="mt-3 grid gap-3">
              {!isExperimentRoute ? <p className="text-sm text-muted-foreground">Open an experiment to select its real-sample runs for reanalysis.</p> : <>
                <p className="text-sm text-muted-foreground">Select imported real-sample runs. QC, blank, true-blank, and library runs are not included in reanalysis batches.</p>
                <label className="grid max-w-xs gap-1 text-sm font-medium">Reanalysis executor<Select value={analysisExecutor} onValueChange={(value) => setAnalysisExecutor(value as "local" | "slurm")}><SelectTrigger aria-label="Reanalysis executor"><SelectValue /></SelectTrigger><SelectContent><SelectItem value="local">Local processors</SelectItem><SelectItem value="slurm">BYU Slurm</SelectItem></SelectContent></Select></label>
                {eligibleReanalysisRuns.length ? <>
                  <label className="flex items-center gap-2 text-sm font-medium"><input type="checkbox" checked={allReanalysisRunsSelected} onChange={() => setSelectedReanalysisRunIds(allReanalysisRunsSelected ? [] : eligibleReanalysisRuns.map((row) => Number(row.run.id)))} />Select all {eligibleReanalysisRuns.length} eligible real samples</label>
                  <div className="grid max-h-72 gap-1 overflow-auto rounded-md border p-2">
                    {eligibleReanalysisRuns.map((row) => <label key={row.run.id} className="flex items-center gap-2 rounded px-2 py-1.5 text-sm hover:bg-muted"><input type="checkbox" checked={selectedReanalysisRunIds.includes(Number(row.run.id))} onChange={() => setSelectedReanalysisRunIds((current) => current.includes(Number(row.run.id)) ? current.filter((id) => id !== Number(row.run.id)) : [...current, Number(row.run.id)])} /><span className="min-w-0 truncate">{row.run.run_name || row.sample.name}</span><span className="ml-auto shrink-0 text-xs text-muted-foreground">{runProgressStatus(row)}</span></label>)}
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <span className="text-xs text-muted-foreground">Preset: {preflightQuery.data?.sample_type_preset_names.real_sample ?? "Saved experiment preset"}</span>
                    <Button type="button" disabled={!isOperator || !selectedReanalysisRunIdList.length || reanalyzeMutation.isPending || !preflightQuery.data?.is_valid} onClick={() => setReanalyzeConfirmOpen(true)}><RefreshCw className="h-4 w-4" />Reanalyze {selectedReanalysisRunIdList.length} selected</Button>
                  </div>
                </> : <p className="rounded-md border border-dashed p-3 text-sm text-muted-foreground">No imported real-sample runs are available for reanalysis.</p>}
              </>}
            </div>
          </details>
          <Dialog open={reanalyzeConfirmOpen} onOpenChange={setReanalyzeConfirmOpen}>
            <DialogContent>
              <DialogHeader>
                <DialogTitle>Confirm DIA-NN reanalysis</DialogTitle>
                <DialogDescription>Queue the selected real samples with the saved experiment preset.</DialogDescription>
              </DialogHeader>
              <div className="grid gap-2 text-sm">
                <div><span className="font-semibold">Runs:</span> {selectedReanalysisRunIdList.length}</div>
                <div><span className="font-semibold">Preset:</span> {preflightQuery.data?.sample_type_preset_names.real_sample ?? "Saved experiment preset"}</div>
                <div className="text-muted-foreground">The batch rollup will include only these selected runs.</div>
              </div>
              {reanalyzeMutation.error instanceof Error ? <p role="alert" className="text-sm text-destructive">{reanalyzeMutation.error.message}</p> : null}
              <div className="mt-4 flex justify-end gap-2"><Button type="button" variant="secondary" onClick={() => setReanalyzeConfirmOpen(false)}>Cancel</Button><Button type="button" disabled={!selectedReanalysisRuns.length || reanalyzeMutation.isPending} onClick={() => reanalyzeMutation.mutate()}>{reanalyzeMutation.isPending ? "Queueing…" : "Confirm and queue"}</Button></div>
            </DialogContent>
          </Dialog>
          {rerunNotice ? <div role="status" className="rounded-md bg-success/10 px-3 py-2 text-sm text-success">{rerunNotice}</div> : null}
          <div className="text-xs text-muted-foreground">Refreshes every 10 seconds. Live processing jobs refresh every 10 seconds.</div>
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
          <CardTitle>DIA-NN analysis batches</CardTitle>
          <CardDescription>Review queued and completed analysis batches. Select real-sample runs from the Processing page to start a new batch.</CardDescription>
        </CardHeader>
        <CardContent>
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
      <Card className="overflow-hidden">
        <CardHeader>
          <CardTitle>Acquisition setup</CardTitle>
          <CardDescription>Choose one acquisition source: use an existing worklist, or start a folder acquisition when no worklist is on file. Select the MS computer separately.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-2">
          <button type="button" className="flex w-full items-center justify-between rounded-md border p-3 text-left" onClick={() => setOpenSetupPanel(openSetupPanel === "worklist" ? null : "worklist")}>
            <span><span className="block font-semibold">1. Acquisition source</span><span className="text-sm text-muted-foreground">{worklists.length ? `${worklists.length} existing worklist${worklists.length === 1 ? "" : "s"}` : "No worklist on file · start a folder acquisition"}</span></span><span aria-hidden="true">{openSetupPanel === "worklist" ? "−" : "+"}</span>
          </button>
          {openSetupPanel === "worklist" ? <div className="grid gap-2 rounded-md border p-3">
            {worklistDownloadError ? <div role="alert" className="text-sm text-destructive">{worklistDownloadError}</div> : null}
            {worklistsQuery.isLoading ? <p className="text-sm text-muted-foreground">Loading saved worklists…</p> : null}
            {worklists.map((worklist) => {
              const artifacts = worklist.metadata?.generator_artifacts;
              const hasSourceWorkbook = Boolean(artifacts && typeof artifacts === "object" && typeof (artifacts as Record<string, unknown>).source_workbook === "string");
              return <div key={worklist.id} className="flex min-w-0 flex-wrap items-center justify-between gap-2 rounded-md border p-3">
              <div className="min-w-0"><div className="truncate font-semibold">{worklist.name}</div><div className="text-xs text-muted-foreground">Updated {formatDate(worklist.updated_at)} · revision {worklist.revision}</div></div>
              <div className="flex flex-wrap gap-2">{(["ms", "lc"] as const).map((kind) => <Button key={kind} size="sm" variant="secondary" disabled={Boolean(worklistDownload)} onClick={() => void downloadWorklistCsv(worklist, kind)}><Download className="h-3.5 w-3.5" />{worklistDownload?.id === worklist.id && worklistDownload.kind === kind ? "Downloading…" : `Download ${kind.toUpperCase()} CSV`}</Button>)}{hasSourceWorkbook ? <Button size="sm" variant="secondary" disabled={Boolean(worklistDownload)} onClick={() => void downloadWorklistSource(worklist)}><Download className="h-3.5 w-3.5" />{worklistDownload?.id === worklist.id && worklistDownload.kind === "source" ? "Downloading…" : "Download source workbook"}</Button> : null}{canManageSharing ? <Button size="sm" variant="secondary" disabled={Boolean(worklist.frozen_at) || ["acquiring", "complete"].includes(worklist.status)} onClick={() => editWorklist(worklist)}>Edit worklist</Button> : null}</div>
            </div>;
            })}
            {!worklistsQuery.isLoading && worklistsQuery.isError ? <p role="alert" className="text-sm text-destructive">Could not load existing worklists: {worklistsQuery.error.message}</p> : null}
            {!worklistsQuery.isLoading && !worklistsQuery.isError && !worklists.length ? <section className="grid gap-3 rounded-md border bg-background p-3">
              <div><h3 className="font-semibold">Start a folder acquisition</h3><p className="mt-1 text-sm text-muted-foreground">Create an experiment and upload every supported raw acquisition file found in the folder. This does not create or require a worklist or LC configuration.</p></div>
              <div className="grid gap-3 md:grid-cols-2">
                <label className="grid gap-1 text-sm font-medium">Experiment name<Input value={folderExperimentName} onChange={(event) => setFolderExperimentName(event.target.value)} placeholder="e.g. Pilot acquisition" /></label>
                <label className="grid gap-1 text-sm font-medium md:col-span-2">Acquisition folder path<Input value={folderAcquisitionPath} onChange={(event) => setFolderAcquisitionPath(event.target.value)} placeholder="e.g. D:\\InstrumentData\\Project\\Acquisition 1" /><span className="text-xs font-normal text-muted-foreground">Use the full path as seen by the selected MS computer. The watcher scans subfolders too.</span></label>
              </div>
              {folderAcquisitionNotice ? <p role="status" className="rounded-md bg-success/10 px-3 py-2 text-sm text-success">{folderAcquisitionNotice}</p> : null}
              {startFolderAcquisitionMutation.error instanceof Error ? <p role="alert" className="text-sm text-destructive">Could not start the folder acquisition: {startFolderAcquisitionMutation.error.message}</p> : null}
              <Button type="button" className="w-fit" disabled={!selectedAcquisitionAgentId || !folderExperimentName.trim() || !folderAcquisitionPath.trim() || startFolderAcquisitionMutation.isPending} onClick={() => startFolderAcquisitionMutation.mutate()}>{startFolderAcquisitionMutation.isPending ? "Starting folder watch…" : "Create experiment and watch folder"}</Button>
            </section> : null}
          </div> : null}

          <button type="button" className="flex w-full items-center justify-between rounded-md border p-3 text-left" onClick={() => setOpenSetupPanel(openSetupPanel === "agent" ? null : "agent")}>
            <span><span className="block font-semibold">2. Acquisition agent</span><span className="text-sm text-muted-foreground">{selectedAcquisitionAgent?.ms_instrument_name ?? (selectedAcquisitionAgent ? "Mass spectrometer selected" : "Select the mass spectrometer for this project")}</span></span><span aria-hidden="true">{openSetupPanel === "agent" ? "−" : "+"}</span>
          </button>
          {openSetupPanel === "agent" ? <div className="grid gap-3 rounded-md border p-3">
            <div className="flex flex-wrap items-end gap-3"><label className="grid min-w-64 flex-1 gap-1 text-sm font-medium">Mass spectrometer
              <Select value={selectedAcquisitionAgentId} onValueChange={(value) => assignAcquisitionAgentMutation.mutate(Number(value))} disabled={assignAcquisitionAgentMutation.isPending}><SelectTrigger aria-label="Choose mass spectrometer"><SelectValue placeholder="Choose a mass spectrometer" /></SelectTrigger><SelectContent>{acquisitionAgentOptions.map((agent) => <SelectItem key={agent.id} value={String(agent.id)}>{agent.ms_instrument_name ?? agent.name}</SelectItem>)}</SelectContent></Select>
            </label><Button type="button" variant="secondary" disabled={acquisitionAgentRoutesQuery.isFetching || acquisitionAgentsQuery.isFetching} onClick={() => { void acquisitionAgentRoutesQuery.refetch(); void acquisitionAgentsQuery.refetch(); }}><RefreshCw className="h-4 w-4" />{acquisitionAgentRoutesQuery.isFetching || acquisitionAgentsQuery.isFetching ? "Refreshing…" : "Refresh agents"}</Button></div>
            {selectedAcquisitionRoute ? <div role="status" className="grid gap-1 rounded-md bg-muted p-3 text-sm"><div className="font-medium">Acquisition agent {selectedAcquisitionRoute.agent_status}</div><div className="text-muted-foreground">Last seen {selectedAcquisitionRoute.agent_last_seen_at ? formatDate(selectedAcquisitionRoute.agent_last_seen_at) : "never"} · {acquisitionRoutes.filter((route) => String(route.agent) === selectedAcquisitionAgentId).length} active route(s)</div><div className="break-words text-xs text-muted-foreground">Worklist routes match expected filenames. Folder acquisitions upload supported raw files from the selected folder. LC and method details stay with experiment metadata.</div></div> : null}
            {selectedAcquisitionAgent && !selectedAcquisitionRoute ? <p role="status" className="text-sm text-muted-foreground">The selected computer has no active monitoring route yet.</p> : null}
            {assignAcquisitionAgentMutation.error instanceof Error ? <p role="alert" className="text-sm text-destructive">Could not assign the acquisition computer: {assignAcquisitionAgentMutation.error.message}</p> : null}
            {acquisitionAgentRoutesQuery.isError ? <p role="alert" className="text-sm text-destructive">Could not load acquisition routes: {acquisitionAgentRoutesQuery.error.message}</p> : null}
            {!acquisitionAgentsQuery.isLoading && !acquisitionAgentOptions.length ? <p className="text-sm text-muted-foreground">No active acquisition computers are available for this project’s facility.</p> : null}
          </div> : null}
          {folderWatchRoutes.length ? <section className="grid gap-2 rounded-md border bg-background p-3"><h3 className="text-sm font-semibold">Folder watches in progress</h3>{folderWatchRoutes.map((route) => <div key={route.id} className="flex flex-wrap items-center justify-between gap-3 rounded-md bg-muted p-3 text-sm"><div className="min-w-0"><div className="font-medium">{route.experiment_name || route.name}</div><div className="break-all text-xs text-muted-foreground">{String(route.metadata.acquisition_output_path || "Folder path unavailable")} · {route.agent_status === "online" ? "watcher online" : `watcher ${route.agent_status}`}</div></div><Button type="button" variant="secondary" disabled={finishFolderAcquisitionMutation.isPending} onClick={() => finishFolderAcquisitionMutation.mutate(Number(route.id))}>{finishFolderAcquisitionMutation.isPending ? "Finishing…" : "Finish acquisition"}</Button></div>)}{finishFolderAcquisitionMutation.error instanceof Error ? <p role="alert" className="text-sm text-destructive">Could not finish the acquisition: {finishFolderAcquisitionMutation.error.message}</p> : null}</section> : null}

          <button type="button" className="flex w-full items-center justify-between rounded-md border p-3 text-left" onClick={() => setOpenSetupPanel(openSetupPanel === "diann" ? null : "diann")}>
            <span><span className="block font-semibold">3. DIA-NN setup</span><span className="text-sm text-muted-foreground">{selectedFastaAsset?.filename ?? (fastaSelection === "saved-path" ? savedFastaFilename || "Saved FASTA path" : "No FASTA selected")}</span></span><span aria-hidden="true">{openSetupPanel === "diann" ? "−" : "+"}</span>
          </button>
          {openSetupPanel === "diann" ? <div className="grid gap-4 rounded-md border p-3">
            {!isExperimentRoute && experiments.length > 1 ? <label className="grid max-w-xl gap-1 text-sm font-medium">Experiment for these settings
              <Select value={presetExperimentId} onValueChange={setPresetExperimentId}><SelectTrigger aria-label="Experiment for DIA-NN settings"><SelectValue placeholder="Choose an experiment" /></SelectTrigger><SelectContent>{experiments.map((item) => <SelectItem key={item.id} value={String(item.id)}>{item.name}</SelectItem>)}</SelectContent></Select>
            </label> : null}
            <label className="grid max-w-xl gap-1 text-sm font-medium">Experiment DIA-NN preset
              <Select value={experimentPresetSelection} onValueChange={(value) => chooseExperimentPreset(value as "human_speclib" | "custom")}><SelectTrigger aria-label="Experiment DIA-NN preset"><SelectValue /></SelectTrigger><SelectContent><SelectItem value="human_speclib">Human w/ speclib</SelectItem><SelectItem value="custom">Custom references and settings</SelectItem></SelectContent></Select>
              <span className="text-xs font-normal text-muted-foreground">This preset applies to non-QC runs. QC/HYE uses the global admin preset.</span>
            </label>
            <details className="max-w-2xl rounded-md border px-3 py-2">
              <summary className="cursor-pointer text-sm font-semibold">Edit reference files</summary>
              <div className="mt-3 grid gap-3">
                <p className="text-xs text-muted-foreground">Changing either file switches this experiment to a custom preset. The reference paths are kept in the advanced settings JSON.</p>
                <label className="grid gap-1 text-sm font-medium">FASTA / organism
                  <Select value={fastaSelection} onValueChange={(value) => {
                    if (value === "__add_fasta__") { setFastaAddOpen(true); return; }
                    const asset = fastaAssets.find((item) => String(item.id) === value);
                    const path = value === "saved-path" ? savedFastaPath : asset?.storage_path ?? "";
                    updateReferenceSetting("fasta", path, value);
                  }}><SelectTrigger aria-label="Choose a FASTA"><SelectValue placeholder="Choose a FASTA" /></SelectTrigger><SelectContent><SelectItem value="none">No FASTA selected</SelectItem>{fastaSelection === "saved-path" && savedFastaPath ? <SelectItem value="saved-path">Saved FASTA path · {savedFastaFilename || savedFastaPath}</SelectItem> : null}{selectableFastaAssets.map((asset) => <SelectItem key={asset.id} value={String(asset.id)}>{organismLabelForReference(asset)}</SelectItem>)}<SelectItem value="__add_fasta__">＋ Add FASTA…</SelectItem></SelectContent></Select>
                </label>
                <label className="grid gap-1 text-sm font-medium">Spectral library
                  <Select value={speclibSelection} onValueChange={(value) => {
                    const asset = speclibAssets.find((item) => String(item.id) === value);
                    const currentPath = String(diannSettingsForm.library ?? "");
                    const path = value === "saved-path" ? currentPath : asset?.storage_path ?? "";
                    updateReferenceSetting("library", path, value);
                  }}><SelectTrigger aria-label="Choose a spectral library"><SelectValue placeholder="No spectral library selected" /></SelectTrigger><SelectContent><SelectItem value="none">No spectral library</SelectItem>{speclibSelection === "saved-path" && diannSettingsForm.library ? <SelectItem value="saved-path">Saved library path</SelectItem> : null}{speclibAssets.map((asset) => <SelectItem key={asset.id} value={String(asset.id)}>{asset.filename}</SelectItem>)}</SelectContent></Select>
                </label>
              </div>
            </details>
            <details className="max-w-2xl rounded-md border px-3 py-2">
              <summary className="cursor-pointer text-sm font-semibold">Add a spectral library</summary>
              <div className="mt-3 grid gap-2 rounded-md bg-muted/30 p-3">
                <input type="file" accept=".speclib,.parquet,.tsv,.lib" aria-label="Choose spectral library to upload" onChange={(event) => setSpeclibUploadFile(event.target.files?.[0] ?? null)} />
                <Button type="button" variant="secondary" className="w-fit" disabled={!canManageDiann || !speclibUploadFile || speclibUploadMutation.isPending} onClick={() => speclibUploadMutation.mutate()}>
                  <FileUp className="h-4 w-4" />{speclibUploadMutation.isPending ? "Uploading…" : "Upload spectral library"}
                </Button>
                {speclibUploadMutation.error instanceof Error ? <p role="alert" className="text-sm text-destructive">{speclibUploadMutation.error.message}</p> : null}
              </div>
            </details>
            {fastaAddOpen ? <div className="grid gap-3 rounded-md border bg-muted/30 p-3 sm:grid-cols-2">
              <div className="grid gap-2 sm:col-span-2"><div className="text-sm font-semibold">Organisms in this FASTA</div><div className="grid grid-cols-2 gap-1 sm:grid-cols-3">{([['human', 'Human · Homo sapiens'], ['mouse', 'Mouse · Mus musculus'], ['rat', 'Rat · Rattus norvegicus'], ['pig', 'Pig · Sus scrofa'], ['yeast', 'Yeast · Saccharomyces cerevisiae'], ['ecoli', 'E. coli · Escherichia coli']] as const).map(([organism, label]) => <label key={organism} className="flex items-center gap-2 rounded border px-2 py-1.5 text-xs"><input type="checkbox" checked={uniprotOrganisms.includes(organism)} onChange={(event) => setUniprotOrganisms((current) => event.target.checked ? [...new Set([...current, organism])] : current.filter((item) => item !== organism))} />{label}</label>)}</div><p className="text-xs text-muted-foreground">Select any combination. The selection tags uploaded files and builds combined UniProt FASTAs.</p></div>
              <div className="grid content-start gap-2"><div className="text-sm font-semibold">Upload a FASTA</div><input type="file" accept=".fasta,.fa,.faa,.fna" aria-label="Choose FASTA file to upload" onChange={(event) => setFastaUploadFile(event.target.files?.[0] ?? null)} /><Button type="button" variant="secondary" className="w-fit" disabled={!fastaUploadFile || !uniprotOrganisms.length || !canManageDiann || fastaUploadMutation.isPending} onClick={() => fastaUploadMutation.mutate()}><FileUp className="h-4 w-4" />{fastaUploadMutation.isPending ? "Uploading…" : "Upload FASTA"}</Button></div>
              <div className="grid content-start gap-2"><div className="text-sm font-semibold">Retrieve reviewed FASTA from UniProt</div><p className="text-xs text-muted-foreground">UniProt reference proteomes are reviewed before retrieval.</p><Button type="button" variant="secondary" className="w-fit" disabled={!canManageDiann || !uniprotOrganisms.length || uniprotFastaMutation.isPending} onClick={() => uniprotFastaMutation.mutate()}><Download className="h-4 w-4" />{uniprotFastaMutation.isPending ? "Retrieving…" : "Retrieve reviewed FASTA"}</Button></div>
              <div className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground sm:col-span-2"><span>FASTA files are stored as project reference assets and become selectable here.</span><Button type="button" size="sm" variant="ghost" onClick={() => { setFastaAddOpen(false); setFastaUploadFile(null); }}>Close</Button></div>
              {fastaUploadMutation.error instanceof Error ? <div role="alert" className="text-sm text-destructive sm:col-span-2">{fastaUploadMutation.error.message}</div> : null}
              {uniprotFastaMutation.error instanceof Error ? <div role="alert" className="text-sm text-destructive sm:col-span-2">{uniprotFastaMutation.error.message}</div> : null}
            </div> : null}
            <div className="rounded-md bg-muted p-3 text-sm"><div className="font-medium">{preflightQuery.data?.source === "project_pipeline" ? "Saved DIA-NN settings" : "DIA-NN starting defaults"}</div><div className="mt-1 text-muted-foreground">Q-value {String(diannSummarySettings.q_value ?? "not set")} · matrices {diannSummarySettings.matrices ? "on" : "off"} · individual mass accuracy {diannSummarySettings.individual_mass_acc ? "on" : "off"} · individual windows {diannSummarySettings.individual_windows ? "on" : "off"} · RT profiling {diannOptionList.includes("--rt-profiling") ? "on" : "off"}</div><div className="mt-1 text-xs text-muted-foreground">Detected organism: {visibleOrganisms.join(" + ") || "Unknown or missing"} · well types: {detectedWellTypes.join(", ") || "not found"}</div></div>
            <details className="rounded-md border px-3 py-2">
              <summary className="cursor-pointer text-sm font-semibold">Advanced DIA-NN settings</summary>
              <div className="mt-3 grid gap-4">
                <p className="text-xs text-muted-foreground">Adjust the general starting settings or load a saved project preset. QC/HYE settings are administered separately and remain locked here.</p>
                {diannPresets.length ? <div className="grid gap-2"><div className="text-sm font-medium">Saved presets</div><div className="flex flex-wrap gap-2">{diannPresets.map((preset) => <Button key={preset.id} type="button" size="sm" variant={String(preset.id) === selectedDiannPresetId ? "default" : "secondary"} aria-pressed={String(preset.id) === selectedDiannPresetId} onClick={() => { setSelectedDiannPresetId(String(preset.id)); setExperimentPresetSelection("custom"); setAdvancedSettings(JSON.stringify(preset.settings, null, 2)); const presetFastaPath = fastaPathFromSettings(preset.settings); const presetFasta = fastaAssets.find((asset) => asset.storage_path.replace(/\\/g, "/").toLowerCase() === presetFastaPath.replace(/\\/g, "/").toLowerCase()); setFastaSelection(presetFasta ? String(presetFasta.id) : presetFastaPath ? "saved-path" : "none"); const presetLibraryPath = libraryPathFromSettings(preset.settings); const presetLibrary = speclibAssets.find((asset) => asset.storage_path.replace(/\\/g, "/").toLowerCase() === presetLibraryPath.replace(/\\/g, "/").toLowerCase()); setSpeclibSelection(presetLibrary ? String(presetLibrary.id) : presetLibraryPath ? "saved-path" : "none"); setPresetEdited(true); }}>{preset.name}{preset.project ? "" : " · base"}</Button>)}</div><Button type="button" size="sm" variant="ghost" className="w-fit" onClick={() => { setSelectedDiannPresetId("default"); setExperimentPresetSelection("custom"); setAdvancedSettings(JSON.stringify(defaultDiannSettings, null, 2)); setFastaSelection("none"); setSpeclibSelection("none"); setPresetEdited(true); }}>Use general defaults</Button></div> : null}
                <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                  <label className="grid gap-1 text-sm">Q-value threshold<Select value={String(diannSettingsForm.q_value ?? 0.01)} onValueChange={(value) => updateDiannSetting("q_value", Number(value))}><SelectTrigger aria-label="DIA-NN q-value threshold"><SelectValue /></SelectTrigger><SelectContent><SelectItem value="0.001">0.001</SelectItem><SelectItem value="0.005">0.005</SelectItem><SelectItem value="0.01">0.01</SelectItem></SelectContent></Select></label>
                  {([['mass_acc', 'MS2 mass accuracy'], ['mass_acc_ms1', 'MS1 mass accuracy']] as const).map(([key, label]) => <label key={key} className="grid gap-1 text-sm">{label} (ppm)<input className="h-10 rounded-md border bg-background px-3 tabular-nums" type="number" min="1" max="100" step="1" value={Number(diannSettingsForm[key] ?? (key === "mass_acc" ? 15 : 10))} onChange={(event) => updateDiannSetting(key, Number(event.target.value))} /></label>)}
                </div>
                <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">{([['matrices', 'Generate matrices'], ['individual_reports', 'Individual reports'], ['individual_mass_acc', 'Individual mass accuracy'], ['individual_windows', 'Individual windows'], ['generate_speclib', 'Generate spectral library'], ['fasta_search', 'Search FASTA']] as const).map(([key, label]) => <label key={key} className="flex min-h-10 items-center gap-2 rounded-md border px-3 text-sm"><input type="checkbox" checked={Boolean(diannSettingsForm[key] ?? defaultDiannSettings[key as keyof typeof defaultDiannSettings])} onChange={(event) => updateDiannSetting(key, event.target.checked)} />{label}</label>)}</div>
                <label className="grid gap-1 text-sm">Additional settings JSON<textarea className="min-h-36 rounded-md border bg-background px-3 py-2 font-mono text-xs" value={advancedSettings} onChange={(event) => { const value = event.target.value; setAdvancedSettings(value); setPresetEdited(true); setSelectedDiannPresetId("default"); try { const parsed = JSON.parse(value) as Record<string, unknown>; const currentFasta = fastaPathFromSettings(parsed); const currentLibrary = libraryPathFromSettings(parsed); const expectedFasta = String(humanPairedSpeclib?.metadata.paired_fasta_path ?? DIANN_HUMAN_FASTA); const expectedLibrary = String(humanPairedSpeclib?.storage_path ?? DIANN_HUMAN_SPECLIB); const normalizedPath = (path: string) => path.replace(/\\/g, "/").toLowerCase(); if (normalizedPath(currentFasta) !== normalizedPath(expectedFasta) || normalizedPath(currentLibrary) !== normalizedPath(expectedLibrary)) setExperimentPresetSelection("custom"); } catch { /* Preserve the selected preset while the JSON draft is incomplete. */ } }} spellCheck={false} /></label>
                <label className="grid max-w-xl gap-1 text-sm font-medium">Optional name to save as a project preset<Input value={newPresetName} onChange={(event) => setNewPresetName(event.target.value)} placeholder="e.g. Human library-free" /></label>
              </div>
            </details>
            <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-3"><span className="text-xs text-muted-foreground">{canManageDiann ? "The selected FASTA and DIA-NN settings are saved with this experiment. Leave FASTA blank when it is unknown or missing; add a preset name under Advanced to reuse these settings." : "Project lab membership is required to save or apply DIA-NN settings."}</span><Button disabled={!canManageDiann || (!isExperimentRoute && !presetExperimentId) || savePresetMutation.isPending} onClick={() => savePresetMutation.mutate()}><Save className="h-4 w-4" />{savePresetMutation.isPending ? "Saving…" : newPresetName.trim() ? "Save and apply preset" : "Save and apply settings"}</Button></div>
            {savePresetMutation.error instanceof Error ? <div role="alert" className="text-sm text-destructive">{savePresetMutation.error.message}</div> : null}
            {rerunNotice ? <div role="status" className="text-sm text-success">{rerunNotice}</div> : null}
          </div> : null}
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

function TextField(props: { label: string; value: string; onChange: (value: string) => void; type?: string }) {
  return (
    <label className="grid gap-1 text-sm font-bold">
      {props.label}
      <Input type={props.type ?? "text"} value={props.value} onChange={(event) => props.onChange(event.target.value)} required />
    </label>
  );
}

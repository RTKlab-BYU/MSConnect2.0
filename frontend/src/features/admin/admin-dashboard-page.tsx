import { useMutation, useQuery } from "@tanstack/react-query";
import {
  Activity,
  ArrowRight,
  FileUp,
  FlaskConical,
  LineChart,
  Microscope,
  Server,
  Settings2,
  ShieldAlert,
  TerminalSquare,
} from "lucide-react";
import { Link } from "react-router-dom";
import { useEffect, useState, type ChangeEvent } from "react";

import { MetricCard, PageHero } from "@/components/layout/page-section";
import { Breadcrumbs } from "@/components/ui/breadcrumb";
import { AdminTabs } from "@/features/admin/admin-tabs";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { StatusBadge } from "@/components/ui/status-badge";
import {
  fetchAcquisitions,
  fetchDeploymentSettings,
  fetchProcessingJobsOverview,
  fetchProcessingNodes,
  fetchProcessingNodesOverview,
  fetchProcessingPipelines,
  fetchProjects,
  fetchRawFilesOverview,
  fetchSystemHealth,
  queryKeys,
  updateDeploymentSettings,
} from "@/lib/api/queries";
import { queryClient } from "@/lib/api/query-client";
import type { ProcessingNode, ProcessingPipeline } from "@/lib/api/types";
import { formatDate } from "@/lib/format";

const numberFormat = new Intl.NumberFormat();

const featureLinks = [
  {
    title: "Project Operations",
    description: "Portfolio, intake, project reports, sample pages, and selected-run queueing.",
    href: "/projects",
    icon: FlaskConical,
  },
  {
    title: "Processing Control",
    description: "Queue state, active jobs, node load, retry pressure, and attention jobs.",
    href: "/processing",
    icon: Activity,
  },
  {
    title: "Processor Admin",
    description: "Live processor hosts, IPs, engine health, storage roots, and admin controls.",
    href: "/admin/nodes?view=compute&type=processor",
    icon: Server,
  },
  {
    title: "Storage & Archives",
    description: "Server capacity, project archive coverage, backup copies, cold-storage setup, and connected collection nodes.",
    href: "/admin/storage",
    icon: Server,
  },
  {
    title: "Monitoring",
    description: "Operational snapshots for queues, raw files, and node heartbeat trends.",
    href: "/monitoring",
    icon: LineChart,
  },
  {
    title: "QC Workspace",
    description: "QC standards, configured analyses, and run review.",
    href: "/qc",
    icon: Microscope,
  },
  {
    title: "Acquisition agent",
    description: "Direct upload sessions, raw-file storage registration, and file intake checks.",
    href: "/admin/nodes?view=compute&type=acquisition_agent",
    icon: FileUp,
  },
  {
    title: "Settings",
    description: "Users, labs, instruments, pipelines, storage, agents, and security records.",
    href: "/settings",
    icon: Settings2,
  },
  {
    title: "AI assistant",
    description: "Provider readiness, enabled models, and server-side assistant configuration.",
    href: "/admin/assistant",
    icon: TerminalSquare,
  },
];

const processorBootProfiles = [
  {
    engine: "diann",
    host: "Linux or Windows worker",
    versionLabel: "DIA-NN install or container tag",
    command: [
      "MSCONNECT_PROCESSOR_ENGINE=diann \\",
      "MSCONNECT_AGENT_NAME=diann-01 \\",
      "MSCONNECT_AGENT_TOKEN=<processor-token> \\",
      "MSCONNECT_API_BASE_URL=http://msconnect-server:8000/api \\",
      "RAW_FILE_STORAGE_ROOT=/mnt/msconnect/raw \\",
      "RESULTS_ROOT=/mnt/msconnect/results \\",
      "PROCESSOR_SHARED_STORAGE_ROOT=/mnt/msconnect \\",
      ".venv/bin/python manage.py run_processor_agent --engine diann",
    ].join("\n"),
  },
  {
    engine: "fragpipe",
    host: "Linux or Windows worker",
    versionLabel: "FragPipe/MSFragger/Philosopher versions",
    command: [
      "MSCONNECT_PROCESSOR_ENGINE=fragpipe \\",
      "MSCONNECT_AGENT_NAME=fragpipe-01 \\",
      "MSCONNECT_AGENT_TOKEN=<processor-token> \\",
      "MSCONNECT_API_BASE_URL=http://msconnect-server:8000/api \\",
      "RAW_FILE_STORAGE_ROOT=/mnt/msconnect/raw \\",
      "RESULTS_ROOT=/mnt/msconnect/results \\",
      "PROCESSOR_SHARED_STORAGE_ROOT=/mnt/msconnect \\",
      ".venv/bin/python manage.py run_processor_agent --engine fragpipe",
    ].join("\n"),
  },
  {
    engine: "skyline",
    host: "Windows worker",
    versionLabel: "Skyline command-line install",
    command: [
      "$env:MSCONNECT_PROCESSOR_ENGINE='skyline'",
      "$env:MSCONNECT_AGENT_NAME='skyline-win-01'",
      "$env:MSCONNECT_AGENT_TOKEN='<processor-token>'",
      "$env:MSCONNECT_API_BASE_URL='http://msconnect-server:8000/api'",
      "$env:RAW_FILE_STORAGE_ROOT='\\\\nas\\msconnect\\raw'",
      "$env:RESULTS_ROOT='\\\\nas\\msconnect\\results'",
      "$env:PROCESSOR_SHARED_STORAGE_ROOT='\\\\nas\\msconnect'",
      ".\\.venv\\Scripts\\python manage.py run_processor_agent --engine skyline",
    ].join("\n"),
  },
  {
    engine: "spectronaut",
    host: "Windows enterprise worker",
    versionLabel: "Spectronaut CLI install",
    command: [
      "$env:MSCONNECT_PROCESSOR_ENGINE='spectronaut'",
      "$env:MSCONNECT_AGENT_NAME='spectronaut-win-01'",
      "$env:MSCONNECT_AGENT_TOKEN='<processor-token>'",
      "$env:MSCONNECT_API_BASE_URL='http://msconnect-server:8000/api'",
      "$env:RAW_FILE_STORAGE_ROOT='\\\\nas\\msconnect\\raw'",
      "$env:RESULTS_ROOT='\\\\nas\\msconnect\\results'",
      "$env:PROCESSOR_SHARED_STORAGE_ROOT='\\\\nas\\msconnect'",
      ".\\.venv\\Scripts\\python manage.py run_processor_agent --engine spectronaut",
    ].join("\n"),
  },
  {
    engine: "proteome-discoverer",
    host: "Windows enterprise worker",
    versionLabel: "Proteome Discoverer CLI or handoff wrapper",
    command: [
      "$env:MSCONNECT_PROCESSOR_ENGINE='proteome-discoverer'",
      "$env:MSCONNECT_AGENT_NAME='pd-win-01'",
      "$env:MSCONNECT_AGENT_TOKEN='<processor-token>'",
      "$env:MSCONNECT_API_BASE_URL='http://msconnect-server:8000/api'",
      "$env:RAW_FILE_STORAGE_ROOT='\\\\nas\\msconnect\\raw'",
      "$env:RESULTS_ROOT='\\\\nas\\msconnect\\results'",
      "$env:PROCESSOR_SHARED_STORAGE_ROOT='\\\\nas\\msconnect'",
      ".\\.venv\\Scripts\\python manage.py run_processor_agent --engine proteome-discoverer",
    ].join("\n"),
  },
];

const readinessCommands = [
  "curl -f http://localhost:8080/healthz/",
  "curl -f http://localhost:8080/readyz/",
  "docker compose run --rm acquisition-agent python manage.py check_agent_runtime --role acquisition_agent --write-test",
  "docker compose run --rm processor python manage.py check_agent_runtime --role processor --engine processor --write-test",
  "docker compose exec web python manage.py create_e2e_smoke_fixture --code E2E-SMOKE",
  "docker compose run --rm acquisition-agent python manage.py run_acquisition_agent --once --match-run-by-name",
  "docker compose run --rm processor python manage.py run_processor_agent --once",
  "docker compose exec web python manage.py verify_e2e_smoke_fixture --code E2E-SMOKE",
];

const UNSET_PIPELINE = "__unset__";
const EMPTY_DIANN_PERFORMANCE_TAGS = { threads: "", temp: "" };

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function readDiannPerformanceTags(metadata: Record<string, unknown> | undefined) {
  const diann = isPlainObject(metadata?.diann) ? metadata.diann : {};
  const performanceTags = isPlainObject(diann.performance_tags) ? diann.performance_tags : {};
  return {
    threads: typeof performanceTags.threads === "number" || typeof performanceTags.threads === "string" ? String(performanceTags.threads) : "",
    temp: typeof performanceTags.temp === "string" ? performanceTags.temp : "",
  };
}

function buildDeploymentMetadata(
  metadata: Record<string, unknown> | undefined,
  performanceTags: { threads: string; temp: string },
) {
  const nextMetadata = { ...(metadata ?? {}) };
  const diann = isPlainObject(nextMetadata.diann) ? { ...nextMetadata.diann } : {};
  const nextPerformanceTags: Record<string, unknown> = {};

  if (performanceTags.threads.trim()) {
    nextPerformanceTags.threads = Number(performanceTags.threads);
  }
  if (performanceTags.temp.trim()) {
    nextPerformanceTags.temp = performanceTags.temp.trim();
  }

  diann.performance_tags = nextPerformanceTags;
  nextMetadata.diann = diann;
  return nextMetadata;
}

export default function AdminDashboardPage() {
  const projectsQuery = useQuery({
    queryKey: queryKeys.projects({ page: 1, page_size: 1 }),
    queryFn: () => fetchProjects({ page: 1, page_size: 1 }),
  });
  const rawFilesQuery = useQuery({
    queryKey: queryKeys.rawFilesOverview(),
    queryFn: () => fetchRawFilesOverview(),
    refetchInterval: 15_000,
  });
  const jobsQuery = useQuery({
    queryKey: queryKeys.processingJobsOverview(),
    queryFn: () => fetchProcessingJobsOverview(),
    refetchInterval: 15_000,
  });
  const nodesQuery = useQuery({
    queryKey: queryKeys.processingNodes({ page: 1, page_size: 500 }),
    queryFn: () => fetchProcessingNodes({ page: 1, page_size: 500 }),
    refetchInterval: 10_000,
  });
  const systemHealthQuery = useQuery({
    queryKey: queryKeys.systemHealth(),
    queryFn: fetchSystemHealth,
    refetchInterval: 10_000,
  });
  const nodesOverviewQuery = useQuery({
    queryKey: queryKeys.processingNodesOverview(),
    queryFn: () => fetchProcessingNodesOverview(),
    refetchInterval: 10_000,
  });
  const pipelinesQuery = useQuery({
    queryKey: queryKeys.processingPipelines({ page: 1, page_size: 500 }),
    queryFn: () => fetchProcessingPipelines({ page: 1, page_size: 500 }),
  });
  const acquisitionsQuery = useQuery({
    queryKey: queryKeys.acquisitions({ page: 1, page_size: 1 }),
    queryFn: () => fetchAcquisitions({ page: 1, page_size: 1 }),
  });
  const deploymentSettingsQuery = useQuery({
    queryKey: queryKeys.deploymentSettings(),
    queryFn: fetchDeploymentSettings,
  });
  const [selectedPrtcPipeline, setSelectedPrtcPipeline] = useState(UNSET_PIPELINE);
  const [selectedTargetedPipeline, setSelectedTargetedPipeline] = useState(UNSET_PIPELINE);
  const [performanceThreads, setPerformanceThreads] = useState(EMPTY_DIANN_PERFORMANCE_TAGS.threads);
  const [performanceTemp, setPerformanceTemp] = useState(EMPTY_DIANN_PERFORMANCE_TAGS.temp);
  const [deploymentMetadataError, setDeploymentMetadataError] = useState("");
  const nodes = nodesQuery.data?.results ?? [];
  const systemHealth = systemHealthQuery.data;
  const deploymentSettings = deploymentSettingsQuery.data;
  const deploymentPerformanceTags = readDiannPerformanceTags(deploymentSettings?.metadata);
  const deploymentMetadataPreview = buildDeploymentMetadata(deploymentSettings?.metadata, {
    threads: performanceThreads,
    temp: performanceTemp,
  });
  const skylinePipelines = (pipelinesQuery.data?.results ?? []).filter((pipeline) => pipelineSupportsSkyline(pipeline));
  const activePrtcPipelineId = deploymentSettings?.prtc_skyline_pipeline ? String(deploymentSettings.prtc_skyline_pipeline) : UNSET_PIPELINE;
  const activeTargetedPipelineId = deploymentSettings?.targeted_skyline_pipeline
    ? String(deploymentSettings.targeted_skyline_pipeline)
    : UNSET_PIPELINE;
  const currentPrtcLabel = deploymentSettings?.prtc_skyline_pipeline_name
    ? `${deploymentSettings.prtc_skyline_pipeline_name}${deploymentSettings.prtc_skyline_pipeline_version ? ` · ${deploymentSettings.prtc_skyline_pipeline_version}` : ""}`
    : "Unset";
  const currentTargetedLabel = deploymentSettings?.targeted_skyline_pipeline_name
    ? `${deploymentSettings.targeted_skyline_pipeline_name}${deploymentSettings.targeted_skyline_pipeline_version ? ` · ${deploymentSettings.targeted_skyline_pipeline_version}` : ""}`
    : "Unset";
  const selectedPipelineChanged =
    selectedPrtcPipeline !== activePrtcPipelineId || selectedTargetedPipeline !== activeTargetedPipelineId;
  const deploymentMetadataChanged =
    performanceThreads !== deploymentPerformanceTags.threads || performanceTemp !== deploymentPerformanceTags.temp;
  const deploymentMutation = useMutation({
    mutationFn: () => {
      const threads = performanceThreads.trim();
      if (threads && !/^\d+$/.test(threads)) {
        throw new Error("Performance threads must be a positive integer.");
      }
      const metadata = buildDeploymentMetadata(deploymentSettings?.metadata, {
        threads,
        temp: performanceTemp,
      });
      return updateDeploymentSettings({
        prtc_skyline_pipeline: selectedPrtcPipeline === UNSET_PIPELINE ? null : Number(selectedPrtcPipeline),
        targeted_skyline_pipeline: selectedTargetedPipeline === UNSET_PIPELINE ? null : Number(selectedTargetedPipeline),
        metadata,
      });
    },
    onSuccess: async () => {
      setDeploymentMetadataError("");
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.deploymentSettings() }),
        queryClient.invalidateQueries({ queryKey: queryKeys.systemHealth() }),
      ]);
    },
    onError: (error) => setDeploymentMetadataError(error instanceof Error ? error.message : "Could not save deployment settings."),
  });
  const redNodes = nodes.filter((node) => node.health === "red").length;
  const yellowNodes = nodes.filter((node) => node.health === "yellow").length;
  const engineRows = summarizeEngines(nodes.filter((node) => !["watcher", "acquisition_agent"].includes(node.node_type.toLowerCase())));
  const systemStatus = systemHealth?.status ?? (redNodes || (jobsQuery.data?.failed ?? 0) > 0 ? "red" : yellowNodes ? "yellow" : "green");
  const healthAlerts = systemHealth?.alerts ?? [];
  const readinessEntries = Object.entries((systemHealth?.readiness ?? {}) as Record<string, ReadinessEntry>);

  useEffect(() => {
    setSelectedPrtcPipeline(activePrtcPipelineId);
    setSelectedTargetedPipeline(activeTargetedPipelineId);
  }, [activePrtcPipelineId, activeTargetedPipelineId]);

  useEffect(() => {
    setPerformanceThreads(deploymentPerformanceTags.threads);
    setPerformanceTemp(deploymentPerformanceTags.temp);
  }, [deploymentPerformanceTags.temp, deploymentPerformanceTags.threads]);

  return (
    <div className="grid gap-4">
      <Breadcrumbs items={[{ label: "Admin" }]} />

      <PageHero
        eyebrow="System administration"
        title="Admin dashboard"
        description="System-wide operations across projects, acquisition-agent intake, raw storage, processing, QC, system readiness, and node health."
        actions={
          <>
            <Button asChild variant="secondary">
              <Link to="/admin/nodes?view=compute&type=processor">
                <Server className="h-4 w-4" />
                Processor admin
              </Link>
            </Button>
            <Button asChild variant="secondary"><Link to="/admin/assistant"><TerminalSquare className="h-4 w-4" />AI assistant</Link></Button>
          </>
        }
      />
      <AdminTabs />

      <Card className={systemStatus === "red" ? "border-destructive/40 bg-destructive/10" : systemStatus === "yellow" ? "border-amber-300 bg-amber-50/70" : ""}>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <CardTitle>System warnings</CardTitle>
              <CardDescription>Persistent health checks for Django, storage, acquisition agents, processor nodes, and backlog pressure.</CardDescription>
            </div>
            <StatusBadge status={healthBadgeStatus(systemStatus)} />
          </div>
        </CardHeader>
        <CardContent className="grid gap-4 xl:grid-cols-[1.2fr_1fr]">
          <div className="grid gap-3">
            {healthAlerts.length ? (
              healthAlerts.map((alert) => (
                <div key={alert.code} className="flex flex-wrap items-start justify-between gap-3 rounded-sm border bg-card px-4 py-3">
                  <div className="grid gap-1">
                    <div className="flex items-center gap-2 font-bold">
                      <StatusBadge status={alertStatus(alert.severity)} />
                      {alert.title}
                    </div>
                    <div className="text-sm text-muted-foreground">{alert.detail}</div>
                    {alert.guidance ? <div className="max-w-3xl border-l-2 border-primary/60 pl-2 text-xs text-foreground/80">Next: {alert.guidance}</div> : null}
                  </div>
                  {alert.route ? (
                    <Button asChild size="sm" variant="secondary">
                      <Link to={alert.route}>Open</Link>
                    </Button>
                  ) : null}
                </div>
              ))
            ) : (
              <div className="rounded-sm border bg-card px-4 py-3 text-sm text-muted-foreground">
                No health warnings. Connected nodes, job queues, and storage checks are currently green.
              </div>
            )}
            <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-4">
              <MiniHealthStat label="Connected nodes" value={systemHealth?.nodes.connected ?? 0} detail={`${systemHealth?.nodes.total ?? 0} total`} />
              <MiniHealthStat label="Stale nodes" value={systemHealth?.nodes.stale ?? 0} detail="heartbeat timeout" />
              <MiniHealthStat label="Downed nodes" value={systemHealth?.nodes.offline ?? 0} detail="offline containers" />
              <MiniHealthStat label="Active jobs" value={systemHealth?.jobs.active ?? 0} detail={`${systemHealth?.jobs.failed ?? 0} failed`} />
            </div>
          </div>

          <div className="grid gap-2">
            {readinessEntries.map(([key, value]) => (
              <div key={key} className="rounded-sm border bg-card px-3 py-3">
                <div className="flex items-center justify-between gap-3">
                  <div className="font-bold">{readinessLabel(key, value)}</div>
                  <StatusBadge status={readinessStatus(value as { ok: boolean })} />
                </div>
                <div className="mt-1 text-xs text-muted-foreground">{readinessDetail(value)}</div>
                {!value.ok && value.guidance ? <div className="mt-2 border-l-2 border-destructive/60 pl-2 text-xs text-foreground/80">Next: {value.guidance}</div> : null}
              </div>
            ))}
          </div>
        </CardContent>
      </Card>

      <section className="grid gap-3 md:grid-cols-2 xl:grid-cols-6">
        <MetricCard label="Projects" value={metricValue(projectsQuery.data?.count)} detail="system portfolio" />
        <MetricCard label="Raw Files" value={metricValue(rawFilesQuery.data?.total)} detail={`${metricValue(rawFilesQuery.data?.unmatched)} unmatched`} />
        <MetricCard label="Pipelines" value={metricValue(pipelinesQuery.data?.count)} detail="registered versions" />
        <MetricCard label="Worklists" value={metricValue(acquisitionsQuery.data?.count)} detail="acquisition plans" />
        <MetricCard label="Nodes" value={metricValue(nodesOverviewQuery.data?.total)} detail={`${metricValue(nodesOverviewQuery.data?.stale)} stale`} />
        <MetricCard label="Active Jobs" value={metricValue(jobsQuery.data?.active)} detail={`${metricValue(jobsQuery.data?.failed)} failed`} />
      </section>

      <Card>
        <CardHeader>
          <CardTitle>Skyline lanes</CardTitle>
          <CardDescription>Keep PRTC as the active lab routing lane and reserve a separate targeted Skyline scaffold for future assays.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4 xl:grid-cols-[1fr_1fr]">
          <LanePanel
            title="PRTC"
            description="Active ingest routing. PRTC files land here first."
            currentLabel={currentPrtcLabel}
            updatedAt={deploymentSettings?.updated_at}
            selectLabel="Active PRTC pipeline"
            selectPlaceholder={skylinePipelines.length ? "Select a pipeline" : "No pipelines available"}
            value={selectedPrtcPipeline}
            onChange={setSelectedPrtcPipeline}
            pipelines={skylinePipelines}
          />
          <LanePanel
            title="Targeted"
            description="Scaffold only. Keep this lane ready for future Skyline assays."
            currentLabel={currentTargetedLabel}
            updatedAt={deploymentSettings?.updated_at}
            selectLabel="Targeted pipeline"
            selectPlaceholder={skylinePipelines.length ? "Select a pipeline" : "No pipelines available"}
            value={selectedTargetedPipeline}
            onChange={setSelectedTargetedPipeline}
            pipelines={skylinePipelines}
          />
          <div className="xl:col-span-2 flex flex-wrap items-center justify-between gap-3 border-t pt-3">
            <div className="text-xs text-muted-foreground">{skylinePipelines.length} Skyline-capable pipeline(s) detected.</div>
            <Button disabled={!selectedPipelineChanged || deploymentMutation.isPending} onClick={() => deploymentMutation.mutate()}>
              {deploymentMutation.isPending ? "Saving..." : "Save Skyline lanes"}
            </Button>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>DIA-NN performance tags</CardTitle>
          <CardDescription>Admin-owned worker limits that are merged into every DIA-NN pipeline preview and run.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4 xl:grid-cols-[320px_1fr]">
          <div className="grid gap-3">
            <label className="grid gap-1 text-sm font-bold">
              Threads
              <Input
                type="number"
                min="1"
                step="1"
                value={performanceThreads}
                onChange={(event: ChangeEvent<HTMLInputElement>) => {
                  setDeploymentMetadataError("");
                  setPerformanceThreads(event.target.value);
                }}
                placeholder="8"
              />
            </label>
            <label className="grid gap-1 text-sm font-bold">
              Temp path
              <Input
                value={performanceTemp}
                onChange={(event: ChangeEvent<HTMLInputElement>) => {
                  setDeploymentMetadataError("");
                  setPerformanceTemp(event.target.value);
                }}
                placeholder="/scratch/diann"
              />
            </label>
            <div className="text-xs text-muted-foreground">
              Researchers can still choose experimental DIA-NN settings. These values are reserved for system capacity limits.
            </div>
            {deploymentMetadataError ? <div className="rounded-lg border border-destructive/30 bg-destructive/10 p-3 text-sm text-destructive">{deploymentMetadataError}</div> : null}
            <Button disabled={(!selectedPipelineChanged && !deploymentMetadataChanged) || deploymentMutation.isPending} onClick={() => deploymentMutation.mutate()}>
              {deploymentMutation.isPending ? "Saving..." : "Save deployment settings"}
            </Button>
          </div>
          <div className="grid gap-3">
            <div className="rounded-sm border bg-card p-4">
              <div className="text-xs font-bold uppercase text-muted-foreground">Resolved metadata preview</div>
              <pre className="mt-3 max-h-72 overflow-auto rounded-lg bg-slate-950 p-3 text-xs text-slate-100">
                <code>{JSON.stringify(deploymentMetadataPreview, null, 2)}</code>
              </pre>
            </div>
            <div className="rounded-sm border bg-card p-4 text-sm text-muted-foreground">
              Saved at <span className="font-mono">{formatDate(deploymentSettings?.updated_at)}</span>. DIA-NN previews and uploads will use this site profile.
            </div>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>End-to-End Readiness</CardTitle>
          <CardDescription>Run these checks before handing the system to users or adding external Windows processors.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4 xl:grid-cols-[360px_1fr]">
          <div className="grid gap-3">
            <ReadinessStep title="Web" detail="/healthz proves Django is serving; /readyz checks database and storage roots." />
            <ReadinessStep title="Node connections" detail="Runtime checks validate DNS, TCP, node key role, API ping, and shared storage." />
            <ReadinessStep title="Smoke" detail="Create a small fixture, let the acquisition agent import it, let the processor complete it, then verify artifacts." />
          </div>
          <pre className="max-h-80 overflow-auto rounded-lg bg-slate-950 p-4 text-xs text-slate-100"><code>{readinessCommands.join("\n")}</code></pre>
        </CardContent>
      </Card>

      <section className="grid gap-4 xl:grid-cols-[1fr_420px]">
        <Card>
          <CardHeader>
            <CardTitle>System Features</CardTitle>
            <CardDescription>Operational entry points for the full MSConnect workspace.</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-3 md:grid-cols-2">
            {featureLinks.map((feature) => (
              <FeatureLink key={feature.href} {...feature} />
            ))}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
              <CardTitle>Live Processor Health</CardTitle>
              <CardDescription>Processing workers only. Acquisition agent health has its own administration tab.</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-3">
            {engineRows.map((engine) => (
              <div key={engine.type} className="min-w-0 bg-secondary/55 p-3">
                <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
                  <div className="min-w-0 break-words font-semibold">{engine.type}</div>
                  <StatusBadge className="shrink-0" status={engine.red ? "failed" : engine.yellow ? "warning" : "complete"} />
                </div>
                <div className="mt-2 break-words text-sm text-muted-foreground">
                  {engine.total} nodes · {engine.green} green · {engine.yellow} yellow · {engine.red} red
                </div>
              </div>
            ))}
            {!engineRows.length ? <div className="rounded-lg border p-4 text-sm text-muted-foreground">No processor nodes have reported yet.</div> : null}
          </CardContent>
        </Card>
      </section>

      <section className="grid gap-4 xl:grid-cols-[420px_1fr]">
        <Card>
          <CardHeader>
            <CardTitle>Newest Heartbeats</CardTitle>
            <CardDescription>Host identity, IP address, and heartbeat recency.</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-2">
            {nodes
              .slice()
              .sort((left, right) => new Date(right.last_heartbeat_at ?? 0).getTime() - new Date(left.last_heartbeat_at ?? 0).getTime())
              .slice(0, 8)
              .map((node) => (
                <NodeHeartbeatRow key={node.id} node={node} />
              ))}
            {!nodes.length ? <div className="rounded-lg border p-4 text-sm text-muted-foreground">No live instances registered.</div> : null}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Boot Processor Nodes</CardTitle>
            <CardDescription>Start one command runner per engine or host pool; each heartbeat registers the node in Processor Admin.</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-3">
            <div className="grid gap-3 md:grid-cols-2">
              {processorBootProfiles.map((profile) => (
                <ProcessorBootCard key={profile.engine} {...profile} />
              ))}
            </div>
          </CardContent>
        </Card>
      </section>
    </div>
  );
}

function ReadinessStep({ title, detail }: { title: string; detail: string }) {
  return (
    <div className="rounded-lg border bg-background/50 p-3">
      <div className="flex items-center gap-2 font-black">
        <ShieldAlert className="h-4 w-4" />
        {title}
      </div>
      <div className="mt-1 text-sm leading-5 text-muted-foreground">{detail}</div>
    </div>
  );
}

function FeatureLink({
  title,
  description,
  href,
  icon: Icon,
}: {
  title: string;
  description: string;
  href: string;
  icon: typeof ShieldAlert;
}) {
  return (
    <Button asChild variant="ghost" className="h-auto justify-start rounded-lg border bg-background/50 p-4 text-left">
      <Link to={href} className="grid w-full gap-3">
        <span className="flex items-center justify-between gap-3">
          <span className="flex min-w-0 items-center gap-3">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md bg-secondary">
              <Icon className="h-4 w-4" />
            </span>
            <span className="truncate font-black">{title}</span>
          </span>
          <ArrowRight className="h-4 w-4 shrink-0" />
        </span>
        <span className="whitespace-normal text-sm font-normal leading-5 text-muted-foreground">{description}</span>
      </Link>
    </Button>
  );
}

function LanePanel({
  title,
  description,
  currentLabel,
  updatedAt,
  selectLabel,
  selectPlaceholder,
  value,
  onChange,
  pipelines,
}: {
  title: string;
  description: string;
  currentLabel: string;
  updatedAt?: string;
  selectLabel: string;
  selectPlaceholder: string;
  value: string;
  onChange: (value: string) => void;
  pipelines: ProcessingPipeline[];
}) {
  return (
    <div className="grid gap-3 rounded-2xl border bg-background/50 p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-xs font-black uppercase tracking-[0.14em] text-muted-foreground">{title}</div>
          <div className="mt-1 font-semibold">{currentLabel}</div>
        </div>
        <StatusBadge status={title === "PRTC" ? "complete" : "warning"} />
      </div>
      <div className="text-sm text-muted-foreground">{description}</div>
      <div className="text-xs text-muted-foreground">
        {updatedAt ? `Last updated ${formatDate(updatedAt)}` : "No deployment setting saved yet."}
      </div>
      <label className="grid gap-2 text-sm font-medium">
        {selectLabel}
        <Select value={value} onValueChange={onChange}>
          <SelectTrigger>
            <SelectValue placeholder={selectPlaceholder} />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={UNSET_PIPELINE}>Unset</SelectItem>
            {pipelines.map((pipeline) => (
              <SelectItem key={pipeline.id} value={String(pipeline.id)}>
                {pipeline.name} · {pipeline.version}
                {pipelineSupportsSkyline(pipeline) ? " · Skyline" : ""}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </label>
    </div>
  );
}

function NodeHeartbeatRow({ node }: { node: ProcessingNode }) {
  return (
    <div className="rounded-lg border bg-background/50 p-3">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="truncate font-semibold">{node.name}</div>
          <div className="text-xs text-muted-foreground">{node.node_type} · {node.ip_address || "No IP"}</div>
        </div>
        <StatusBadge status={node.health === "red" ? "failed" : node.health === "yellow" ? "warning" : "complete"} />
      </div>
      <div className="mt-2 text-xs text-muted-foreground">
        {node.last_heartbeat_at ? `${formatDate(node.last_heartbeat_at)} (${node.seconds_since_heartbeat ?? "-"}s ago)` : "No heartbeat"}
      </div>
    </div>
  );
}

function ProcessorBootCard({
  engine,
  host,
  versionLabel,
  command,
}: {
  engine: string;
  host: string;
  versionLabel: string;
  command: string;
}) {
  return (
    <div className="rounded-lg border bg-background/50 p-3">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 font-black">
            <TerminalSquare className="h-4 w-4" />
            {engine}
          </div>
          <div className="mt-1 text-xs text-muted-foreground">{host}</div>
        </div>
        <StatusBadge status="queued" />
      </div>
      <div className="mt-3 rounded-md border bg-secondary/45 p-2 text-xs text-muted-foreground">{versionLabel}</div>
      <pre className="mt-3 max-h-56 overflow-auto rounded-md bg-slate-950 p-3 text-xs text-slate-100"><code>{command}</code></pre>
    </div>
  );
}

function pipelineSupportsSkyline(pipeline: ProcessingPipeline) {
  const params = pipeline.parameters ?? {};
  const tokens = [
    pipeline.name,
    pipeline.version,
    String(params.adapter ?? ""),
    String(params.required_engine ?? ""),
    String(params.engine_profile ?? ""),
    String(params.processor_engine_profile ?? ""),
    String(params.node_type ?? ""),
    String(params.engine ?? ""),
  ]
    .join(" ")
    .toLowerCase();
  return tokens.includes("skyline");
}

function summarizeEngines(nodes: ProcessingNode[]) {
  const byType = new Map<string, { type: string; total: number; green: number; yellow: number; red: number }>();
  for (const node of nodes) {
    const current = byType.get(node.node_type) ?? { type: node.node_type, total: 0, green: 0, yellow: 0, red: 0 };
    current.total += 1;
    current[node.health] += 1;
    byType.set(node.node_type, current);
  }
  return [...byType.values()].sort((left, right) => left.type.localeCompare(right.type));
}

function metricValue(value?: number) {
  return value === undefined ? "-" : numberFormat.format(value);
}

function alertStatus(severity: string) {
  if (severity === "critical") return "failed";
  if (severity === "warning") return "warning";
  return "complete";
}

function readinessStatus(value: ReadinessEntry) {
  return value.ok ? "complete" : "failed";
}

function readinessLabel(key: string, value: ReadinessEntry) {
  return value.label || key.replace(/_/g, " ");
}

function readinessDetail(value: ReadinessEntry) {
  if (value.detail) return value.detail;
  if (value.error) return value.error;
  if (value.path) return value.path;
  return "OK";
}

function healthBadgeStatus(status: "green" | "yellow" | "red") {
  return status === "red" ? "failed" : status === "yellow" ? "warning" : "complete";
}

type ReadinessEntry = {
  ok: boolean;
  guidance?: string;
  label?: string;
  detail?: string;
  error?: string;
  path?: string;
};

function MiniHealthStat({ label, value, detail }: { label: string; value: number; detail: string }) {
  return (
    <div className="rounded-sm border bg-card px-3 py-3">
      <div className="text-[11px] font-black uppercase tracking-[0.16em] text-muted-foreground">{label}</div>
      <div className="mt-2 text-2xl font-black">{metricValue(value)}</div>
      <div className="mt-1 text-xs text-muted-foreground">{detail}</div>
    </div>
  );
}

import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Area, AreaChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { MetricCard, PageHero } from "@/components/layout/page-section";
import { Breadcrumbs } from "@/components/ui/breadcrumb";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { StatusBadge } from "@/components/ui/status-badge";
import { fetchAcquisitionAgents, fetchInstrumentConfigurations, fetchInstruments, fetchProcessingJobs, fetchProcessingJobsOverview, fetchProcessingNodesOverview, queryKeys } from "@/lib/api/queries";
import { formatDate } from "@/lib/format";
import { useRunStatusFeed } from "@/lib/realtime/status-feed";
import { useQuery } from "@tanstack/react-query";

type HistoryPoint = { time: string; active: number; failed: number; rawFiles: number };
type MachinePoint = { time: string; candidates: number; uploaded: number; active: number };
const palette = ["hsl(var(--info))", "hsl(var(--primary))", "hsl(var(--warning))", "hsl(var(--success))"];
const EMPTY_LIST: never[] = [];

export default function MonitoringPage() {
  const feed = useRunStatusFeed();
  const [history, setHistory] = useState<HistoryPoint[]>([]);
  const [machineHistory, setMachineHistory] = useState<Record<string, MachinePoint[]>>({});
  const [selectedLc, setSelectedLc] = useState<Record<string, string>>({});
  const [agentFilter, setAgentFilter] = useState("all");
  const [processorFilter, setProcessorFilter] = useState("all");
  const active = feed.jobsOverview?.active ?? 0;
  const failed = feed.jobsOverview?.failed ?? 0;
  const rawFiles = feed.rawFilesOverview?.total ?? 0;

  const agentsQuery = useQuery({ queryKey: ["acquisition-agents", { page: 1, page_size: 200 }], queryFn: () => fetchAcquisitionAgents({ page: 1, page_size: 200 }), refetchInterval: 15_000 });
  const instrumentsQuery = useQuery({ queryKey: ["instruments", { page: 1, page_size: 500 }], queryFn: () => fetchInstruments({ page: 1, page_size: 500 }), refetchInterval: 60_000 });
  const configurationsQuery = useQuery({ queryKey: ["instrument-configurations", { page: 1, page_size: 500 }], queryFn: () => fetchInstrumentConfigurations({ page: 1, page_size: 500 }), refetchInterval: 60_000 });
  const failedJobsQuery = useQuery({ queryKey: queryKeys.processingJobs({ status: "failed", page: 1, page_size: 20 }), queryFn: () => fetchProcessingJobs({ status: "failed", page: 1, page_size: 20 }), refetchInterval: 15_000 });
  const nodesQuery = useQuery({ queryKey: queryKeys.processingNodesOverview(), queryFn: () => fetchProcessingNodesOverview(), refetchInterval: 15_000 });
  const allJobsByNodeQuery = useQuery({ queryKey: queryKeys.processingJobsOverview(), queryFn: () => fetchProcessingJobsOverview(), refetchInterval: 15_000 });

  const agents = agentsQuery.data?.results ?? EMPTY_LIST;
  const instruments = useMemo(() => (instrumentsQuery.data?.results ?? EMPTY_LIST).filter((item) => item.instrument_type === "ms" || item.instrument_type === "lcms"), [instrumentsQuery.data]);
  const configurations = useMemo(() => (configurationsQuery.data?.results ?? EMPTY_LIST).filter((item) => item.active), [configurationsQuery.data]);
  const msMachines = useMemo(() => instruments.map((instrument) => ({
    instrument,
    agents: agents.filter((agent) => String(agent.ms_instrument) === String(instrument.id)),
    configurations: configurations.filter((configuration) => String(configuration.ms_instrument) === String(instrument.id)),
  })), [agents, configurations, instruments]);
  const feedNodes = feed.nodes.length ? feed.nodes : EMPTY_LIST;
  const activeJobs = feed.activeJobs.length ? feed.activeJobs : EMPTY_LIST;
  const acquisitionAgents = useMemo(() => feedNodes.filter((node) => node.node_type.toLowerCase().includes("acquisition_agent") || node.node_type.toLowerCase().includes("watcher") || node.metadata.mode === "staged-direct-upload"), [feedNodes]);
  const processors = useMemo(() => feedNodes.filter((node) => !acquisitionAgents.includes(node)), [acquisitionAgents, feedNodes]);
  const filteredAgents = useMemo(() => agentFilter === "all" ? acquisitionAgents : acquisitionAgents.filter((node) => String(node.id) === agentFilter), [acquisitionAgents, agentFilter]);
  const filteredProcessors = useMemo(() => processorFilter === "all" ? processors : processors.filter((node) => String(node.id) === processorFilter), [processorFilter, processors]);

  useEffect(() => {
    if (!feed.lastUpdatedAt) return;
    const time = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" }).format(new Date(feed.lastUpdatedAt));
    setHistory((current) => [...current.slice(-39), { time, active, failed, rawFiles }]);
    setMachineHistory((current) => {
      const next = { ...current };
      for (const { instrument, agents: assigned } of msMachines) {
        const nodeIds = new Set(assigned.map((agent) => String(agent.id)));
        const nodes = acquisitionAgents.filter((node) => nodeIds.has(String(node.metadata.acquisition_agent_id ?? node.id)) || assigned.some((agent) => agent.name === node.name));
        const candidates = nodes.reduce((sum, node) => sum + Number(node.metadata.candidate_count ?? 0), 0);
        const uploaded = nodes.reduce((sum, node) => sum + Number(node.metadata.uploads_completed_this_scan ?? 0), 0);
        const machineActive = activeJobs.filter((job) => job.node !== null && nodes.some((node) => String(node.id) === String(job.node))).length;
        const key = String(instrument.id);
        next[key] = [...(current[key] ?? []).slice(-39), { time, candidates, uploaded, active: machineActive }];
      }
      return next;
    });
  }, [acquisitionAgents, active, activeJobs, failed, feed.lastUpdatedAt, msMachines, rawFiles]);

  const statusText = feed.reconnecting ? "Refreshing live status" : feed.connected ? "Live status updating" : "Live status unavailable";
  const nodeCounts = nodesQuery.data;
  const byNode = useMemo(() => new Map((allJobsByNodeQuery.data?.by_node ?? []).map((item) => [String(item.node_id), item.count])), [allJobsByNodeQuery.data]);

  return (
    <div className="grid gap-4">
      <Breadcrumbs items={[{ label: "Monitoring" }]} />
      <PageHero eyebrow="High-throughput operations" title="Live status" description="Instrument activity, acquisition agents, processing capacity, and the next operational actions." actions={<div className="rounded-md border bg-secondary/50 px-3 py-2 text-sm font-semibold">{statusText}{feed.lastUpdatedAt ? <span className="ml-2 font-normal text-muted-foreground">{formatDate(new Date(feed.lastUpdatedAt).toISOString())}</span> : null}</div>} />

      <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard label="Active jobs" value={active} detail="queued, assigned, running, retrying" />
        <MetricCard label="Failed jobs" value={failed} detail="open failed-run review" />
        <MetricCard label="Nodes online" value={feed.nodes.filter((node) => node.health === "green").length} detail={`${nodeCounts?.total ?? 0} registered nodes`} />
        <MetricCard label="Acquisition agents" value={acquisitionAgents.filter((node) => node.health === "green").length} detail={`${acquisitionAgents.length} reporting nodes`} />
        <MetricCard label="Processor nodes" value={processors.filter((node) => node.health === "green").length} detail={`${processors.length} reporting nodes`} />
        <MetricCard label="Raw files" value={rawFiles} detail="known SDMS files" />
        <MetricCard label="Unmatched raw" value={feed.rawFilesOverview?.unmatched ?? "—"} detail="open raw-file matching" />
      </section>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.5fr)_minmax(320px,1fr)]">
        <Card>
          <CardHeader><CardTitle>Mass spectrometers</CardTitle><CardDescription>Per instrument, pair an LC-MS setup already registered for that MS and follow the acquisition computer trend.</CardDescription></CardHeader>
          <CardContent className="grid gap-4 md:grid-cols-2">
            {msMachines.map(({ instrument, agents: assigned, configurations: setups }) => {
              const selected = selectedLc[String(instrument.id)] ?? "";
              const setup = setups.find((item) => String(item.id) === selected) ?? setups[0];
              const liveNodes = acquisitionAgents.filter((node) => assigned.some((agent) => agent.name === node.name));
              const currentCandidates = liveNodes.reduce((sum, node) => sum + Number(node.metadata.candidate_count ?? 0), 0);
              const currentUploads = liveNodes.reduce((sum, node) => sum + Number(node.metadata.uploads_completed_this_scan ?? 0), 0);
              return <section key={instrument.id} className="min-w-0 border bg-background">
                <div className="flex flex-wrap items-start justify-between gap-2 border-b px-4 py-3"><div><h3 className="font-semibold">{instrument.nickname}</h3><p className="text-xs text-muted-foreground">{instrument.manufacturer} {instrument.model}</p></div><StatusBadge status={liveNodes.some((node) => node.health === "green") ? "connected" : "offline"} /></div>
                <div className="grid gap-3 p-4">
                  <label className="grid gap-1 text-xs font-medium text-muted-foreground">LC-MS setup paired with this MS
                    <select aria-label={`LC setup for ${instrument.nickname}`} className="h-9 rounded-md border border-input bg-background px-2 text-sm text-foreground" value={selected || (setups[0] ? String(setups[0].id) : "")} onChange={(event) => setSelectedLc((current) => ({ ...current, [String(instrument.id)]: event.target.value }))}>
                      {!setups.length ? <option value="">No LC setup registered</option> : setups.map((item) => <option key={item.id} value={item.id}>{item.lc_instrument_name || item.name}{item.method_name ? ` · ${item.method_name}` : ""}</option>)}
                    </select>
                  </label>
                  <div className="grid grid-cols-3 gap-2 text-center"><SmallStat label="Agents" value={assigned.length} /><SmallStat label="Candidates" value={currentCandidates} /><SmallStat label="Uploaded" value={currentUploads} /></div>
                  <div className="h-36" aria-label={`Acquisition trend for ${instrument.nickname}`}>
                    <ResponsiveContainer width="100%" height="100%"><LineChart data={machineHistory[String(instrument.id)] ?? []} margin={{ left: -24, right: 8, top: 8, bottom: 0 }}><CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" /><XAxis dataKey="time" tickLine={false} axisLine={false} fontSize={10} /><YAxis allowDecimals={false} tickLine={false} axisLine={false} fontSize={10} /><Tooltip /><Line type="monotone" dataKey="candidates" name="Candidates" stroke={palette[0]} dot={false} /><Line type="monotone" dataKey="uploaded" name="Uploaded" stroke={palette[1]} dot={false} /></LineChart></ResponsiveContainer>
                  </div>
                  <p className="text-xs text-muted-foreground">{assigned.length ? `Agent${assigned.length === 1 ? "" : "s"}: ${assigned.map((agent) => agent.name).join(", ")}` : "No acquisition agent assigned to this MS."}{setup ? ` · LC: ${setup.lc_instrument_name || setup.name}` : ""}</p>
                </div>
              </section>;
            })}
            {!msMachines.length ? <div className="border border-dashed p-4 text-sm text-muted-foreground md:col-span-2">No mass spectrometers are registered yet. Add one in <Link className="underline" to="/admin/lc-ms">LC-MS setups</Link>.</div> : null}
          </CardContent>
        </Card>

        <div className="grid content-start gap-4">
          <Card><CardHeader><CardTitle>Processed backlog trend</CardTitle><CardDescription>Live snapshots from the current page session.</CardDescription></CardHeader><CardContent className="h-64"><ResponsiveContainer width="100%" height="100%"><AreaChart data={history} margin={{ left: -24, right: 8, top: 8, bottom: 0 }}><CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" /><XAxis dataKey="time" tickLine={false} axisLine={false} fontSize={10} /><YAxis allowDecimals={false} tickLine={false} axisLine={false} fontSize={10} /><Tooltip /><Legend /><Area dataKey="active" name="Active" stroke={palette[0]} fill="hsl(var(--info) / 0.16)" /><Area dataKey="failed" name="Failed" stroke="hsl(var(--destructive))" fill="hsl(var(--destructive) / 0.12)" /></AreaChart></ResponsiveContainer></CardContent></Card>
          <Card><CardHeader><CardTitle>Resolve issues</CardTitle><CardDescription>Open the relevant queue and continue the repair there.</CardDescription></CardHeader><CardContent className="grid gap-2 sm:grid-cols-2 xl:grid-cols-1">
            <ActionLink to="/processing?status=failed" title={`${failed} failed run${failed === 1 ? "" : "s"}`} detail="Inspect errors, then retry or resolve." />
            <ActionLink to="/acquisition-agent" title={`${feed.rawFilesOverview?.unmatched ?? 0} unmatched raw files`} detail="Assign each file to its expected project and run." />
            <ActionLink to="/projects" title="Unmatched LC to projects" detail="Open a project to assign its LC-MS setup to acquisition metadata." />
          </CardContent></Card>
        </div>
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        <NodePanel title="Acquisition agents" nodes={filteredAgents} allNodes={acquisitionAgents} value={agentFilter} onChange={setAgentFilter} empty="No acquisition agents are reporting." byNode={byNode} />
        <NodePanel title="Processor nodes" nodes={filteredProcessors} allNodes={processors} value={processorFilter} onChange={setProcessorFilter} empty="No processor nodes are reporting." byNode={byNode} />
      </div>

      <Card><CardHeader><CardTitle>Failed runs</CardTitle><CardDescription>Most recent failed processing jobs. Select a row to inspect the job details.</CardDescription></CardHeader><CardContent className="grid gap-2">
        {(failedJobsQuery.data?.results ?? []).map((job) => <Link key={job.id} to="/processing?status=failed" className="grid gap-1 border px-3 py-2 hover:bg-secondary/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:grid-cols-[minmax(0,1fr)_auto]"><span className="min-w-0"><span className="block truncate text-sm font-medium">{job.run_name || job.raw_file_filename || `Job #${job.id}`}</span><span className="block truncate text-xs text-muted-foreground">{job.project_code} · {job.node_name || "Unassigned node"} · {job.error_message || "No error detail recorded"}</span></span><StatusBadge status={job.status} /></Link>)}
        {!failedJobsQuery.data?.results?.length ? <div className="border border-dashed p-4 text-sm text-muted-foreground">No failed runs are waiting for review.</div> : null}
        <div><Button asChild variant="secondary"><Link to="/processing?status=failed">Open all failed runs</Link></Button></div>
      </CardContent></Card>
    </div>
  );
}

function SmallStat({ label, value }: { label: string; value: number }) { return <div className="border px-2 py-1.5"><div className="text-base font-semibold tabular-nums">{value}</div><div className="text-[10px] uppercase tracking-wide text-muted-foreground">{label}</div></div>; }

function ActionLink({ to, title, detail }: { to: string; title: string; detail: string }) {
  return <Link to={to} className="block border px-3 py-2 hover:bg-secondary/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"><span className="block text-sm font-semibold">{title}</span><span className="mt-0.5 block text-xs text-muted-foreground">{detail}</span></Link>;
}

function NodePanel({ title, nodes, allNodes, value, onChange, empty, byNode }: { title: string; nodes: ReturnType<typeof useRunStatusFeed>["nodes"]; allNodes: ReturnType<typeof useRunStatusFeed>["nodes"]; value: string; onChange: (value: string) => void; empty: string; byNode: Map<string, number> }) {
  const [trend, setTrend] = useState<Record<string, Array<{ time: string; jobs: number; activity: number }>>>({});
  useEffect(() => {
    if (!nodes.length) return;
    const now = new Date();
    const time = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" }).format(now);
    setTrend((current) => {
      const next = { ...current };
      for (const node of nodes) {
        const activity = Number(node.metadata.candidate_count ?? node.metadata.uploads_completed_this_scan ?? 0);
        next[String(node.id)] = [...(current[String(node.id)] ?? []).slice(-39), { time, jobs: byNode.get(String(node.id)) ?? 0, activity }];
      }
      return next;
    });
  }, [nodes, byNode]);
  return <Card><CardHeader><div className="flex flex-wrap items-end justify-between gap-3"><div><CardTitle>{title}</CardTitle><CardDescription>Heartbeat, current work, and node level history.</CardDescription></div><label className="grid gap-1 text-xs text-muted-foreground">Filter by {title === "Acquisition agents" ? "agent" : "node"}<select aria-label={`Filter ${title}`} className="h-9 min-w-44 rounded-md border border-input bg-background px-2 text-sm text-foreground" value={value} onChange={(event) => onChange(event.target.value)}><option value="all">All {title.toLowerCase()}</option>{allNodes.map((node) => <option key={node.id} value={String(node.id)}>{node.name}</option>)}</select></label></div></CardHeader><CardContent className="grid gap-3">
    {nodes.map((node) => {
      const agent = node.node_type.toLowerCase().includes("acquisition_agent") || node.node_type.toLowerCase().includes("watcher");
      const target = agent ? `/admin/nodes?view=compute&type=acquisition_agent&node=${node.id}` : `/admin/nodes?view=compute&type=processor&node=${node.id}`;
      const online = node.seconds_since_heartbeat !== null && node.seconds_since_heartbeat <= 120 && node.health !== "red";
      return <Link key={node.id} to={target} className="grid gap-3 border p-3 hover:bg-secondary/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:grid-cols-[minmax(0,1fr)_180px]"><div className="min-w-0"><div className="flex items-center justify-between gap-2"><span className="truncate text-sm font-semibold">{node.name}</span><StatusBadge status={node.status} /></div><div className="mt-1 text-xs text-muted-foreground">{node.node_type} · {online ? "heartbeat current" : "heartbeat overdue/offline"} · last seen {formatDate(node.last_heartbeat_at)}</div>{node.metadata.latest_candidate ? <div className="mt-1 truncate text-xs text-muted-foreground">Latest: {String(node.metadata.latest_candidate)}</div> : null}</div><div className="h-16"><ResponsiveContainer width="100%" height="100%"><LineChart data={trend[String(node.id)] ?? []}><XAxis dataKey="time" hide /><YAxis hide allowDecimals={false} /><Tooltip /><Line dataKey="jobs" name="Assigned jobs" stroke={palette[2]} dot={false} /><Line dataKey="activity" name={agent ? "Candidates/uploads" : "Node activity"} stroke={palette[0]} dot={false} /></LineChart></ResponsiveContainer><div className="text-right text-[10px] text-muted-foreground">{byNode.get(String(node.id)) ?? 0} jobs</div></div>
      </Link>;
    })}
    {!nodes.length ? <div className="border border-dashed p-4 text-sm text-muted-foreground">{empty}</div> : null}
  </CardContent></Card>;
}

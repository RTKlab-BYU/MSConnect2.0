import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { MetricCard, PageHero } from "@/components/layout/page-section";
import { MachineTrendChart } from "@/components/data/machine-trend-chart";
import { Breadcrumbs } from "@/components/ui/breadcrumb";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { StatusBadge } from "@/components/ui/status-badge";
import { HyeAnalyticsCharts } from "@/features/qc/hye-analytics-charts";
import { HyeRunExplorer } from "@/features/qc/hye-run-explorer";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  fetchAcquisitions,
  fetchCurrentUser,
  fetchExperiments,
  fetchProjects,
  fetchQcDetails,
  fetchQcOverview,
  queryKeys,
} from "@/lib/api/queries";
import { formatDate } from "@/lib/format";

export default function QcPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const program = location.pathname.includes("/prtc") || searchParams.get("program") === "prtc"
    ? "prtc"
    : location.pathname.includes("/instrument") || searchParams.get("program") === "instrument"
      ? "instrument"
      : "hye";
  const project = searchParams.get("project") ?? "all";
  const experiment = searchParams.get("experiment") ?? "all";
  const worklist = searchParams.get("worklist") ?? "all";
  const machine = searchParams.get("machine") ?? "all";
  const start = searchParams.get("start") ?? "";
  const end = searchParams.get("end") ?? "";
  const metric = searchParams.get("metric") ?? "score";

  const currentUserQuery = useQuery({
    queryKey: queryKeys.currentUser(),
    queryFn: fetchCurrentUser,
  });
  const currentUser = currentUserQuery.data;
  const canViewHyeDatabase = Boolean(
    currentUser?.is_superuser || currentUser?.global_role === "admin" || currentUser?.global_role === "pi",
  );

  function updateParam(key: string, value: string) {
    const next = new URLSearchParams(searchParams);
    if (!value || value === "all") {
      next.delete(key);
    } else {
      next.set(key, value);
    }
    if (key === "project") {
      next.delete("worklist");
      next.delete("experiment");
    }
    if (key === "experiment") {
      next.delete("worklist");
    }
    setSearchParams(next, { replace: true });
  }

  const qcParams = {
    program,
    project: project === "all" ? "" : project,
    experiment: experiment === "all" ? "" : experiment,
    worklist: worklist === "all" ? "" : worklist,
    machine: machine === "all" ? "" : machine,
    start,
    end,
  };

  const projectsQuery = useQuery({
    queryKey: queryKeys.projects({ page_size: 200 }),
    queryFn: () => fetchProjects({ page_size: 200 }),
  });
  const worklistsQuery = useQuery({
    queryKey: queryKeys.acquisitions({ page_size: 200, project: project === "all" ? "" : project, experiment: experiment === "all" ? "" : experiment }),
    queryFn: () => fetchAcquisitions({ page_size: 200, project: project === "all" ? "" : project, experiment: experiment === "all" ? "" : experiment }),
  });
  const experimentsQuery = useQuery({
    queryKey: queryKeys.projectExperiments(project === "all" ? 0 : Number(project)),
    queryFn: () => fetchExperiments({ page_size: 200, project: project === "all" ? "" : project }),
    enabled: project !== "all",
  });
  const overviewQuery = useQuery({
    queryKey: queryKeys.qcOverview(qcParams),
    queryFn: () => fetchQcOverview(qcParams),
    refetchInterval: 5_000,
  });
  const detailsQuery = useQuery({
    queryKey: queryKeys.qcDetails(qcParams),
    queryFn: () => fetchQcDetails(qcParams),
    refetchInterval: 5_000,
  });

  const overview = overviewQuery.data;
  const details = detailsQuery.data;
  const prtcRuns = details?.runs ?? [];
  const instrumentRuns = details?.instrument_runs ?? [];
  const machineSummaries = details?.machine_summaries ?? [];
  const machineSeries = details?.machine_series ?? [];
  const passThreshold = details ? Math.round(details.thresholds.pass_relative_error * 100) : 20;
  const warningThreshold = details ? Math.round(details.thresholds.warning_relative_error * 100) : 50;
  const healthValues = (details?.pairs ?? []).map((pair) => pair.health_score).filter((value): value is number => value !== null);
  const healthScore = healthValues.length ? Math.round(healthValues.reduce((sum, value) => sum + value, 0) / healthValues.length) : null;
  const hyeProjects = useMemo(() => {
    const pairsByProject = new Map<number, NonNullable<typeof details>["pairs"]>();
    for (const pair of details?.pairs ?? []) {
      pairsByProject.set(pair.project_id, [...(pairsByProject.get(pair.project_id) ?? []), pair]);
    }
    return (projectsQuery.data?.results ?? [])
      .filter((item) => pairsByProject.has(Number(item.id)))
      .map((item) => {
        const pairs = pairsByProject.get(Number(item.id)) ?? [];
        const completeCount = pairs.filter((pair) => Boolean(pair.completed_at)).length;
        const latestCompleted = pairs.map((pair) => pair.completed_at).filter((value): value is string => Boolean(value)).sort().at(-1) ?? null;
        return { project: item, pairs, completeCount, latestCompleted };
      });
  }, [details?.pairs, projectsQuery.data?.results]);

  return (
    <div className="grid gap-4">
      <Breadcrumbs items={[{ label: "QC" }]} />

      <PageHero
        eyebrow="Assay health"
        title="QC"
        description={program === "hye" ? "Review HYE database runs and project-linked HYE quality results." : program === "prtc" ? "Continuous Skyline monitoring for the PRTC peptide standard." : "Single-run instrument health from Bruker BPC and TIC chromatograms."}
        actions={
          <>
            <StatusBadge status="qc" />
            <StatusBadge status={program === "hye" ? "pass" : program === "prtc" ? "warning" : "complete"} />
          </>
        }
      />

      <Tabs className="grid gap-4" value={program} onValueChange={(value) => navigate(value === "prtc" ? "/qc/prtc" : value === "instrument" ? "/qc/instrument" : "/qc/hye")}>
        <TabsList>
          <TabsTrigger value="hye">HYE</TabsTrigger>
          <TabsTrigger value="instrument">Instrument</TabsTrigger>
          <TabsTrigger value="prtc">PRTC</TabsTrigger>
        </TabsList>

        {program !== "hye" || project !== "all" ? <Card>
          <CardHeader>
            <CardTitle>QC filters</CardTitle>
            <CardDescription>{program === "instrument" ? "Filter instrument QC acquisitions by project, worklist, instrument, and acquisition date." : "Scope QC reporting by project or acquisition worklist."}</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              <Select value={project} onValueChange={(value) => updateParam("project", value)}>
                <SelectTrigger>
                  <SelectValue placeholder="Project" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All projects</SelectItem>
                  {(projectsQuery.data?.results ?? []).map((item) => (
                    <SelectItem key={item.id} value={String(item.id)}>
                      {item.code}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {project !== "all" ? <Select value={experiment} onValueChange={(value) => updateParam("experiment", value)}>
                <SelectTrigger><SelectValue placeholder="Experiment" /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All experiments</SelectItem>
                  {(experimentsQuery.data?.results ?? []).map((item) => <SelectItem key={item.id} value={String(item.id)}>{item.name}</SelectItem>)}
                </SelectContent>
              </Select> : null}
              <Select value={worklist} onValueChange={(value) => updateParam("worklist", value)}>
                <SelectTrigger>
                  <SelectValue placeholder="Worklist" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All worklists</SelectItem>
                  {(worklistsQuery.data?.results ?? []).map((item) => (
                    <SelectItem key={item.id} value={String(item.id)}>
                      {item.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <Select value={machine} onValueChange={(value) => updateParam("machine", value)}>
                <SelectTrigger><SelectValue placeholder="Machine" /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All machines</SelectItem>
                  {(program === "instrument" ? instrumentRuns.map((run) => ({ machine_key: run.instrument_key, machine_label: run.instrument_label })) : machineSummaries).filter((item, index, items) => items.findIndex((other) => other.machine_key === item.machine_key) === index).map((item) => <SelectItem key={item.machine_key} value={item.machine_key}>{item.machine_label}</SelectItem>)}
                </SelectContent>
              </Select>
              {program === "hye" ? <Select value={metric} onValueChange={(value) => updateParam("metric", value)}>
                <SelectTrigger><SelectValue placeholder="Series" /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="score">Aggregate error</SelectItem>
                  <SelectItem value="health_score">Health score</SelectItem>
                  <SelectItem value="ratio_homo_sapiens">Human B/A ratio</SelectItem>
                  <SelectItem value="ratio_saccharomyces_cerevisiae">Yeast B/A ratio</SelectItem>
                  <SelectItem value="ratio_escherichia_coli">E. coli B/A ratio</SelectItem>
                </SelectContent>
              </Select> : null}
              <label className="grid gap-1 text-xs font-bold uppercase text-muted-foreground">From<input className="h-10 rounded-md border border-transparent bg-muted px-3 text-sm font-normal text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" type="date" value={start} onChange={(event) => updateParam("start", event.target.value)} /></label>
              <label className="grid gap-1 text-xs font-bold uppercase text-muted-foreground">To<input className="h-10 rounded-md border border-transparent bg-muted px-3 text-sm font-normal text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" type="date" value={end} onChange={(event) => updateParam("end", event.target.value)} /></label>
              <div className="rounded-md bg-muted px-4 py-3 text-sm text-muted-foreground">{program === "instrument" ? "Instrument chromatograms are shown for available acquisitions." : `Ratios within ${passThreshold}% pass; warning extends to ${warningThreshold}%.`}</div>
            </div>
          </CardContent>
        </Card> : null}

        {program === "instrument" ? <section className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
          <MetricCard label="Instrument QC runs" value={overview?.qc_injection_count ?? "-"} detail="acquisitions in scope" />
          <MetricCard label="Chromatograms" value={instrumentRuns.reduce((total, run) => total + run.traces.length, 0)} detail="BPC and TIC traces available" />
          <MetricCard label="Instruments" value={new Set(instrumentRuns.map((run) => run.instrument_key)).size} detail="distinct instrument identities" />
          <MetricCard label="Latest acquisition" value={formatDate(overview?.latest_completed_at)} detail="most recent run in scope" />
        </section> : program === "prtc" || project !== "all" ? <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-6">
          <MetricCard label="QC Injections" value={overview?.qc_injection_count ?? "-"} detail="control runs in scope" />
          <MetricCard label="Complete Pairs" value={overview?.complete_pair_count ?? "-"} detail="A/B pairs with quant output" />
          <MetricCard label="Out of Spec" value={overview?.out_of_spec_pair_count ?? "-"} detail="warning or failed pairs" />
          <MetricCard label="Missing Raw" value={overview?.missing_raw_file_count ?? "-"} detail="expected QC files not uploaded" />
          <MetricCard label="Latest Complete" value={formatDate(overview?.latest_completed_at)} detail="most recent finished pair" />
          <MetricCard label="HYE Health" value={healthScore === null ? "-" : `${healthScore}/100`} detail="ratio and completeness indicator" />
        </section> : null}

        <TabsContent value="hye" className="mt-0 grid gap-4">
          {project === "all" ? (
            <section className="grid gap-3">
              {canViewHyeDatabase ? <HyeRunExplorer /> : null}
              <div className="grid gap-1">
                <h2 className="text-lg font-semibold">HYE projects</h2>
                <p className="text-sm text-muted-foreground">Projects with tagged HYE pairs. Open one to review its summary and sequence files.</p>
              </div>
              {hyeProjects.length ? hyeProjects.map(({ project: item, pairs, completeCount, latestCompleted }) => (
                <Link key={item.id} to={`/qc/hye?project=${item.id}`} className="block rounded-xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                  <Card className="transition-colors hover:border-primary/50">
                    <CardHeader className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center">
                      <div className="min-w-0">
                        <CardTitle className="break-words">{item.code} · {item.title}</CardTitle>
                        <CardDescription className="mt-1">Latest HYE result: {formatDate(latestCompleted)}</CardDescription>
                      </div>
                      <div className="flex flex-wrap gap-2 text-sm">
                        <StatusBadge status={completeCount === pairs.length ? "complete" : "warning"} />
                        <span className="rounded-md bg-muted px-3 py-1.5">{pairs.length} {pairs.length === 1 ? "pair" : "pairs"}</span>
                        <span className="rounded-md bg-muted px-3 py-1.5">{completeCount} complete</span>
                      </div>
                    </CardHeader>
                  </Card>
                </Link>
              )) : <p className="rounded-xl border border-dashed p-4 text-sm text-muted-foreground">There are no project-linked HYE pairs. Administrators and PIs can review the shared HYE analysis database above.</p>}
            </section>
          ) : (
            <>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <Button asChild variant="secondary" size="sm"><Link to="/qc/hye">All HYE projects</Link></Button>
            <span className="text-sm text-muted-foreground">HYE pair summaries and sequence files for the selected project.</span>
          </div>
          <HyeAnalyticsCharts
            ratioBoxes={details?.protein_ratio_boxes ?? []}
            entityCounts={details?.entity_count_series ?? []}
          />
          {machineSummaries.length ? (
            <section className="grid gap-4">
              {machineSummaries.map((machine) => (
                <MachineTrendChart
                  key={machine.machine_key}
                  title={machine.machine_label}
                  description={`Pairs: ${machine.pair_count} · complete: ${machine.complete_pair_count} · latest: ${formatDate(machine.latest_completed_at)}`}
                  data={machineSeries.filter((point) => point.machine_key === machine.machine_key)}
                  metric={metric}
                  metricLabel={metric === "score" ? "Aggregate error" : metric === "health_score" ? "Health score" : metric.replace("ratio_", "").replaceAll("_", " ")}
                />
              ))}
            </section>
          ) : null}

          {details?.pairs.length ? (
            details.pairs.map((pair) => (
              <Card key={`${pair.worklist_id}-${pair.pair_label}`}>
                <CardHeader>
                  <div className="grid min-w-0 gap-3 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-start">
                    <div className="min-w-0">
                      <div className="break-words text-xs font-bold uppercase text-muted-foreground">{pair.worklist_name}</div>
                      <CardTitle className="mt-1 break-all">{pair.pair_label}</CardTitle>
                      <dl className="mt-3 grid min-w-0 gap-1.5">
                        <div className="grid min-w-0 grid-cols-[1.25rem_minmax(0,1fr)] gap-2 rounded-md bg-muted px-2.5 py-2 text-sm">
                          <dt className="font-bold text-muted-foreground">A</dt>
                          <dd className="min-w-0 break-all font-mono text-xs leading-5">{pair.a_filename || pair.a_run_name || "Missing"}</dd>
                        </div>
                        <div className="grid min-w-0 grid-cols-[1.25rem_minmax(0,1fr)] gap-2 rounded-md bg-muted px-2.5 py-2 text-sm">
                          <dt className="font-bold text-muted-foreground">B</dt>
                          <dd className="min-w-0 break-all font-mono text-xs leading-5">{pair.b_filename || pair.b_run_name || "Missing"}</dd>
                        </div>
                      </dl>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusBadge status={pair.status} />
                      <span className={`rounded-sm px-2 py-1 text-xs font-semibold ${pair.machine_key === "unassigned" ? "bg-warning/10 text-warning" : "bg-success/10 text-success"}`}>
                        {pair.machine_key === "unassigned" ? "Machine unassigned" : "Machine assigned"}
                      </span>
                      <Button asChild variant="secondary" size="sm">
                        <Link to={`/projects/${pair.project_id}`}>{pair.project_code}</Link>
                      </Button>
                      <Button asChild variant="secondary" size="sm">
                        <Link to={`/qc/hye/${pair.worklist_id}/${encodeURIComponent(pair.pair_label)}`}>Pair record</Link>
                      </Button>
                    </div>
                  </div>
                </CardHeader>
                <CardContent className="grid gap-3">
                  <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                    <div className="rounded-md bg-muted px-3 py-2 text-sm">
                      <div className="text-xs font-bold uppercase text-muted-foreground">Shared Proteins</div>
                      <div className="mt-1 text-lg font-semibold">{pair.shared_total_n}</div>
                    </div>
                    <div className="rounded-md bg-muted px-3 py-2 text-sm">
                      <div className="text-xs font-bold uppercase text-muted-foreground">Completed</div>
                      <div className="mt-1 text-lg font-semibold">{formatDate(pair.completed_at)}</div>
                    </div>
                    <div className="rounded-md bg-muted px-3 py-2 text-sm">
                      <div className="text-xs font-bold uppercase text-muted-foreground">Project</div>
                      <div className="mt-1 text-lg font-semibold">{pair.project_code}</div>
                    </div>
                    <div className="rounded-md bg-muted px-3 py-2 text-sm">
                      <div className="text-xs font-bold uppercase text-muted-foreground">Machine</div>
                      <div className="mt-1 text-lg font-semibold">{pair.machine_label}</div>
                    </div>
                  </div>
                  <div className="table-scroll">
                    <table className="w-full min-w-[840px] text-sm">
                      <thead className="text-left text-xs uppercase text-muted-foreground">
                        <tr>
                          <th className="border-b border-border/60 px-2 py-2">Organism</th>
                          <th className="border-b border-border/60 px-2 py-2">Status</th>
                          <th className="border-b border-border/60 px-2 py-2">Shared N</th>
                          <th className="border-b border-border/60 px-2 py-2">Median log2 A</th>
                          <th className="border-b border-border/60 px-2 py-2">Median log2 B</th>
                          <th className="border-b border-border/60 px-2 py-2">Observed B/A</th>
                          <th className="border-b border-border/60 px-2 py-2">Ideal B/A</th>
                          <th className="border-b border-border/60 px-2 py-2">Relative Error</th>
                        </tr>
                      </thead>
                      <tbody>
                        {pair.organisms.map((organism) => (
                          <tr key={organism.organism} className="border-b border-border/50 last:border-b-0">
                            <td className="px-2 py-2 font-medium">{organism.organism}</td>
                            <td className="px-2 py-2">
                              <StatusBadge status={organism.status} />
                            </td>
                            <td className="px-2 py-2">{organism.shared_n}</td>
                            <td className="px-2 py-2">{organism.median_log2_a ?? "-"}</td>
                            <td className="px-2 py-2">{organism.median_log2_b ?? "-"}</td>
                            <td className="px-2 py-2">{organism.observed_ratio ?? "-"}</td>
                            <td className="px-2 py-2">{organism.ideal_ratio}</td>
                            <td className="px-2 py-2">
                              {organism.relative_error === null ? "-" : `${Math.round(organism.relative_error * 100)}%`}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <div className="grid gap-3 md:grid-cols-2">
                    <Card className="border-dashed">
                      <CardHeader className="pb-3">
                        <CardTitle className="text-base">Pair score</CardTitle>
                        <CardDescription>Levey-Jennings input for the selected HYE pair.</CardDescription>
                      </CardHeader>
                      <CardContent className="grid gap-2 text-sm">
                        <div className="flex items-center justify-between gap-3">
                          <span className="text-muted-foreground">Mean relative error</span>
                          <span className="font-semibold">{pair.score === null ? "-" : pair.score.toFixed(4)}</span>
                        </div>
                        <div className="flex items-center justify-between gap-3">
                          <span className="text-muted-foreground">Worst relative error</span>
                          <span className="font-semibold">{pair.worst_relative_error === null ? "-" : pair.worst_relative_error.toFixed(4)}</span>
                        </div>
                        <div className="flex items-center justify-between gap-3">
                          <span className="text-muted-foreground">Machine key</span>
                          <span className="font-mono text-xs">{pair.machine_key}</span>
                        </div>
                      </CardContent>
                    </Card>
                    <Card className="border-dashed">
                      <CardHeader className="pb-3">
                        <CardTitle className="text-base">Machine routing</CardTitle>
                        <CardDescription>Run A and Run B can share or differ in machine identity.</CardDescription>
                      </CardHeader>
                      <CardContent className="grid gap-2 text-sm">
                        <div className="flex items-center justify-between gap-3">
                          <span className="text-muted-foreground">A machine</span>
                          <span className="font-semibold">{pair.a_machine_label}</span>
                        </div>
                        <div className="flex items-center justify-between gap-3">
                          <span className="text-muted-foreground">B machine</span>
                          <span className="font-semibold">{pair.b_machine_label}</span>
                        </div>
                      </CardContent>
                    </Card>
                  </div>
                </CardContent>
              </Card>
            ))
          ) : (
            <Card>
              <CardHeader>
                <CardTitle>No HYE QC pseudo-project</CardTitle>
                <CardDescription>{details?.empty_message || "Loading HYE QC metrics..."}</CardDescription>
              </CardHeader>
            </Card>
          )}
            </>
          )}
        </TabsContent>

        <TabsContent value="instrument" className="mt-0 grid gap-4">
          {instrumentRuns.length ? instrumentRuns.map((run) => (
            <Card key={run.raw_file_id}>
              <CardHeader>
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="text-xs font-bold uppercase text-muted-foreground">{run.project_code} · {run.instrument_label}</div>
                    <CardTitle className="mt-1">{run.sample_name}</CardTitle>
                    <CardDescription className="mt-1">{run.filename} · {formatDate(run.acquired_at)}</CardDescription>
                  </div>
                  <Button asChild variant="secondary" size="sm"><Link to={`/projects/${run.project_id}`}>Open project</Link></Button>
                </div>
              </CardHeader>
              <CardContent className="grid gap-4 lg:grid-cols-2">
                {run.traces.map((trace) => (
                  <Card key={trace.name} className="border-dashed">
                    <CardHeader className="pb-2">
                      <CardTitle className="text-base">{trace.name}</CardTitle>
                      <CardDescription>{trace.point_count.toLocaleString()} points · min {formatMetric(trace.min_intensity)} · max {formatMetric(trace.max_intensity)} · mean {formatMetric(trace.mean_intensity)}</CardDescription>
                    </CardHeader>
                    <CardContent className="h-64">
                      <ResponsiveContainer width="100%" height="100%">
                        <AreaChart data={trace.points} margin={{ left: 0, right: 8, top: 8, bottom: 0 }}>
                          <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" />
                          <XAxis dataKey="time_min" type="number" domain={["dataMin", "dataMax"]} tickFormatter={(value) => `${Number(value).toFixed(0)}m`} fontSize={11} />
                          <YAxis tickFormatter={(value) => Number(value).toExponential(0)} width={58} fontSize={11} />
                          <Tooltip labelFormatter={(value) => `${Number(value).toFixed(2)} min`} formatter={(value) => typeof value === "number" ? value.toLocaleString() : String(value ?? "-")} />
                          <Area type="monotone" dataKey="intensity" stroke="hsl(var(--primary))" fill="hsl(var(--primary) / 0.18)" isAnimationActive={false} />
                        </AreaChart>
                      </ResponsiveContainer>
                    </CardContent>
                  </Card>
                ))}
              </CardContent>
            </Card>
          )) : <Card><CardHeader><CardTitle>No instrument QC acquisitions</CardTitle><CardDescription>{details?.empty_message || "No Bruker acquisitions with chromatogram data are available in this scope."}</CardDescription></CardHeader></Card>}
        </TabsContent>

        <TabsContent value="prtc" className="mt-0 grid gap-4">
          <Card>
            <CardHeader>
              <CardTitle>PRTC standards</CardTitle>
              <CardDescription>
                Skyline PRTC monitoring for the configured 15-peptide standard set.
              </CardDescription>
            </CardHeader>
            <CardContent className="grid gap-3">
              <div className="grid gap-3 md:grid-cols-3">
                <div className="rounded-md bg-muted px-3 py-3">
                  <div className="text-xs font-bold uppercase text-muted-foreground">Completed PRTC</div>
                  <div className="mt-2 text-xl font-bold">{prtcRuns.length}</div>
                  <div className="mt-1 text-sm text-muted-foreground">Skyline jobs with saved stats</div>
                </div>
                <div className="rounded-md bg-muted px-3 py-3">
                  <div className="text-xs font-bold uppercase text-muted-foreground">Detected Peptides</div>
                  <div className="mt-2 text-xl font-bold">
                    {prtcRuns[0] ? `${prtcRuns[0].detected_peptide_count}/${prtcRuns[0].expected_peptide_count}` : "-"}
                  </div>
                  <div className="mt-1 text-sm text-muted-foreground">latest completed injection</div>
                </div>
                <div className="rounded-md bg-muted px-3 py-3">
                  <div className="text-xs font-bold uppercase text-muted-foreground">Max RT Shift</div>
                  <div className="mt-2 text-xl font-bold">{formatMetric(prtcRuns[0]?.max_abs_rt_shift_seconds, "s")}</div>
                  <div className="mt-1 text-sm text-muted-foreground">latest completed injection</div>
                </div>
              </div>
            </CardContent>
          </Card>

          {prtcRuns.length ? (
            <Card>
              <CardHeader>
                <CardTitle>Skyline PRTC runs</CardTitle>
                <CardDescription>Per-upload Skyline report stats saved by processor jobs.</CardDescription>
              </CardHeader>
              <CardContent>
                <div className="table-scroll">
                  <table className="w-full min-w-[980px] text-sm">
                    <thead className="text-left text-xs uppercase text-muted-foreground">
                      <tr>
                        <th className="border-b border-border/60 px-2 py-2">Run</th>
                        <th className="border-b border-border/60 px-2 py-2">Status</th>
                        <th className="border-b border-border/60 px-2 py-2">Peptides</th>
                        <th className="border-b border-border/60 px-2 py-2">Total Area</th>
                        <th className="border-b border-border/60 px-2 py-2">Mean RT Shift</th>
                        <th className="border-b border-border/60 px-2 py-2">Max RT Shift</th>
                        <th className="border-b border-border/60 px-2 py-2">Missing</th>
                        <th className="border-b border-border/60 px-2 py-2">Completed</th>
                      </tr>
                    </thead>
                    <tbody>
                      {prtcRuns.map((run) => (
                        <tr key={run.job_id} className="border-b border-border/50 last:border-b-0">
                          <td className="px-2 py-2">
                            <div className="font-medium">{run.run_name || run.filename}</div>
                            <div className="text-xs text-muted-foreground">{run.filename}</div>
                          </td>
                          <td className="px-2 py-2">
                            <StatusBadge status={run.status === "fail" ? "failed" : run.status} />
                          </td>
                          <td className="px-2 py-2">
                            {run.detected_peptide_count}/{run.expected_peptide_count}
                          </td>
                          <td className="px-2 py-2">{formatMetric(run.total_area)}</td>
                          <td className="px-2 py-2">{formatMetric(run.mean_rt_shift_seconds, "s")}</td>
                          <td className="px-2 py-2">{formatMetric(run.max_abs_rt_shift_seconds, "s")}</td>
                          <td className="px-2 py-2">
                            {[...run.missing_peptides, ...run.out_of_tolerance_peptides].join(", ") || "-"}
                          </td>
                          <td className="px-2 py-2">{formatDate(run.finished_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </CardContent>
            </Card>
          ) : (
            <Card>
              <CardHeader>
                <CardTitle>No PRTC Skyline results</CardTitle>
                <CardDescription>
                  {overview?.empty_message || "PRTC metrics will appear after PRTC uploads are processed by Skyline."}
                </CardDescription>
              </CardHeader>
            </Card>
          )}
        </TabsContent>
      </Tabs>
    </div>
  );
}

function formatMetric(value: number | null | undefined, suffix = "") {
  if (value === null || value === undefined) {
    return "-";
  }
  const formatted = Math.abs(value) >= 1000 ? value.toExponential(2) : value.toFixed(2);
  return suffix ? `${formatted} ${suffix}` : formatted;
}

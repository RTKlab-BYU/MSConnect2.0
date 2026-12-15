import { useEffect, useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useLocation, useSearchParams } from "react-router-dom";

import { MetricCard, PageHero } from "@/components/layout/page-section";
import { MachineTrendChart } from "@/components/data/machine-trend-chart";
import { HyeAnalyticsCharts } from "@/features/qc/hye-analytics-charts";
import { Breadcrumbs } from "@/components/ui/breadcrumb";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { StatusBadge } from "@/components/ui/status-badge";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  fetchAcquisitions,
  fetchExperiments,
  fetchProjects,
  fetchQcDetails,
  fetchQcOverview,
  fetchQcStandards,
  queryKeys,
} from "@/lib/api/queries";
import { formatDate } from "@/lib/format";

export default function QcPage() {
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();
  const standardsQuery = useQuery({
    queryKey: queryKeys.qcStandards({ active: "true" }),
    queryFn: () => fetchQcStandards({ active: "true" }),
  });
  const hyeOnly = location.pathname.includes("/qc/hye");
  const allStandards = standardsQuery.data?.results ?? [];
  const standards = hyeOnly
    ? allStandards.filter((standard) => standard.code === "hye" || standard.analysis_type === "hye_ratio")
    : allStandards;
  const standardParam = searchParams.get("standard") ?? "";
  const legacyCode = location.pathname.includes("/prtc") || searchParams.get("program") === "prtc"
    ? "prtc"
    : location.pathname.includes("/pq500") || searchParams.get("program") === "pq500" ? "pq500"
    : location.pathname.includes("/hye") || searchParams.get("program") === "hye" ? "hye" : "";
  const selectedStandard = standards.find((standard) => String(standard.id) === standardParam || standard.code === standardParam)
    ?? standards.find((standard) => standard.code === legacyCode)
    ?? standards[0]
    ?? null;
  const program = selectedStandard?.analysis_type === "hye_ratio" ? "hye" : selectedStandard?.analysis_type === "skyline_prtc" ? "prtc" : "generic";
  const tabValue = selectedStandard ? String(selectedStandard.id) : "none";
  const project = searchParams.get("project") ?? "all";
  const experiment = searchParams.get("experiment") ?? "all";
  const worklist = searchParams.get("worklist") ?? "all";
  const machine = searchParams.get("machine") ?? "all";
  const start = searchParams.get("start") ?? "";
  const end = searchParams.get("end") ?? "";
  const metric = searchParams.get("metric") ?? "score";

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
    standard: selectedStandard ? String(selectedStandard.id) : "",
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
  useEffect(() => {
    const experiments = experimentsQuery.data?.results ?? [];
    if (program !== "hye" || project === "all" || experiment !== "all" || experiments.length !== 1) return;
    const next = new URLSearchParams(searchParams);
    next.set("experiment", String(experiments[0].id));
    setSearchParams(next, { replace: true });
  }, [experiment, experimentsQuery.data?.results, program, project, searchParams, setSearchParams]);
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
  const machineSummaries = details?.machine_summaries ?? [];
  const machineSeries = details?.machine_series ?? [];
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
  const hyeExperiments = useMemo(() => {
    const pairsByExperiment = new Map<number, NonNullable<typeof details>["pairs"]>();
    for (const pair of details?.pairs ?? []) {
      pairsByExperiment.set(Number(pair.experiment_id), [...(pairsByExperiment.get(Number(pair.experiment_id)) ?? []), pair]);
    }
    return (experimentsQuery.data?.results ?? []).map((item) => {
        const pairs = pairsByExperiment.get(Number(item.id)) ?? [];
        const completeCount = pairs.filter((pair) => Boolean(pair.completed_at)).length;
        const latestCompleted = pairs.map((pair) => pair.completed_at).filter((value): value is string => Boolean(value)).sort().at(-1) ?? null;
        return { experiment: item, pairs, completeCount, latestCompleted };
      });
  }, [details?.pairs, experimentsQuery.data?.results]);

  return (
    <div className="grid gap-4">
      <Breadcrumbs items={[{ label: "QC" }]} />

      <PageHero
        eyebrow="Assay health"
        title="QC"
        description={selectedStandard?.description || (selectedStandard ? `${selectedStandard.name} · ${selectedStandard.application.replaceAll("_", " ")}` : "QC standards and analyses configured by your administrator.")}
        actions={
          <>
            <StatusBadge status="qc" />
            {selectedStandard ? <StatusBadge status={selectedStandard.active ? "active" : "inactive"} /> : null}
          </>
        }
      />

      {standards.length ? <Tabs className="grid gap-4" value={tabValue} onValueChange={(value) => updateParam("standard", value)}>
        <TabsList className="h-auto flex-wrap justify-start">
          {standards.map((standard) => <TabsTrigger key={standard.id} value={String(standard.id)}>{standard.name}</TabsTrigger>)}
        </TabsList>

        {program !== "hye" ? <Card>
          <CardHeader>
            <CardTitle>QC filters</CardTitle>
            <CardDescription>Scope standard QC reporting by project or acquisition worklist.</CardDescription>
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
                  {machineSummaries.map((item) => <SelectItem key={item.machine_key} value={item.machine_key}>{item.machine_label}</SelectItem>)}
                </SelectContent>
              </Select>
              <label className="grid gap-1 text-xs font-bold uppercase text-muted-foreground">From<input className="h-10 rounded-md border border-transparent bg-muted px-3 text-sm font-normal text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" type="date" value={start} onChange={(event) => updateParam("start", event.target.value)} /></label>
              <label className="grid gap-1 text-xs font-bold uppercase text-muted-foreground">To<input className="h-10 rounded-md border border-transparent bg-muted px-3 text-sm font-normal text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" type="date" value={end} onChange={(event) => updateParam("end", event.target.value)} /></label>
            </div>
          </CardContent>
        </Card> : null}

        {program === "prtc" ? <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-6">
          <MetricCard label="QC Injections" value={overview?.qc_injection_count ?? "-"} detail="control runs in scope" />
          <MetricCard label="Complete Pairs" value={overview?.complete_pair_count ?? "-"} detail="A/B pairs with quant output" />
          <MetricCard label="Out of Spec" value={overview?.out_of_spec_pair_count ?? "-"} detail="warning or failed pairs" />
          <MetricCard label="Missing Raw" value={overview?.missing_raw_file_count ?? "-"} detail="expected QC files not uploaded" />
          <MetricCard label="Latest Complete" value={formatDate(overview?.latest_completed_at)} detail="most recent finished pair" />
          <MetricCard label="HYE Health" value={healthScore === null ? "-" : `${healthScore}/100`} detail="ratio and completeness indicator" />
        </section> : null}

        {program === "hye" ? <TabsContent value={tabValue} className="mt-0 grid gap-4">
          {project === "all" ? (
            <section className="grid gap-3">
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
              )) : (
                <Card><CardHeader><CardTitle>No HYE projects yet</CardTitle><CardDescription>{details?.empty_message || "Projects will appear after worklists with HYE samples are imported."}</CardDescription></CardHeader></Card>
              )}
            </section>
          ) : experiment === "all" ? (
            <section className="grid gap-3">
              <div className="grid gap-1">
                <h2 className="text-lg font-semibold">HYE experiments</h2>
                <p className="text-sm text-muted-foreground">Open one experiment to review its HYE pairs, saved QC metadata, figures, and longitudinal trend.</p>
              </div>
              {hyeExperiments.length ? hyeExperiments.map(({ experiment: item, pairs, completeCount, latestCompleted }) => (
                <Link key={item.id} to={`/qc?standard=${selectedStandard?.id}&project=${project}&experiment=${item.id}`} className="block rounded-xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                  <Card className="transition-colors hover:border-primary/50">
                    <CardContent className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
                      <div className="min-w-0"><div className="font-semibold">{item.name}</div><div className="text-xs text-muted-foreground">Latest: {formatDate(latestCompleted)}</div></div>
                      <div className="flex flex-wrap items-center gap-2 text-xs"><StatusBadge status={pairs.length > 0 && completeCount === pairs.length ? "complete" : "warning"} /><span className="rounded-md bg-muted px-2 py-1">{pairs.length} pairs</span><span className="rounded-md bg-muted px-2 py-1">{completeCount} complete</span></div>
                    </CardContent>
                  </Card>
                </Link>
              )) : <Card><CardHeader><CardTitle>No HYE experiments yet</CardTitle><CardDescription>{details?.empty_message || "Experiments appear after a worklist with a valid HYE pair is configured."}</CardDescription></CardHeader></Card>}
            </section>
          ) : (
            <>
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

          <div className="flex flex-wrap items-center justify-between gap-3">
            <Button asChild variant="secondary" size="sm"><Link to="/qc/hye">All HYE projects</Link></Button>
            <span className="text-xs text-muted-foreground">{overview?.complete_pair_count ?? 0} complete · {overview?.out_of_spec_pair_count ?? 0} out of range · {formatDate(overview?.latest_completed_at)}</span>
          </div>

          {details?.protein_ratio_boxes || details?.entity_count_series ? <HyeAnalyticsCharts ratioBoxes={details.protein_ratio_boxes ?? []} entityCounts={details.entity_count_series ?? []} /> : null}

          {details?.pairs.length ? (
            <details className="rounded-xl border border-border bg-card">
              <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-4 py-3 font-semibold [&::-webkit-details-marker]:hidden">
                <span>Pairs</span>
                <span className="text-xs font-normal text-muted-foreground">{details.pairs.length} · expand to review pair results</span>
              </summary>
              <div className="grid gap-3 border-t border-border p-3">
            {details.pairs.map((pair) => (
              <details key={`${pair.worklist_id}-${pair.pair_label}`} className="group rounded-xl border border-border bg-card">
                <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-3 px-4 py-3 [&::-webkit-details-marker]:hidden">
                  <div className="min-w-0"><div className="font-semibold">{pair.pair_label}</div><div className="mt-0.5 break-all text-xs text-muted-foreground">{pair.a_filename || pair.a_run_name || "Missing A"} ↔ {pair.b_filename || pair.b_run_name || "Missing B"}</div></div>
                  <div className="flex items-center gap-2"><StatusBadge status={pair.status} /><span className="text-xs text-muted-foreground">{pair.organisms.filter((item) => item.status === "failed" || item.status === "warning").length} flagged</span><span className="text-muted-foreground group-open:rotate-180">⌄</span></div>
                </summary>
                <div className="border-t border-border p-4">
                <CardHeader>
                  <div className="grid min-w-0 gap-3 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-start">
                    <div className="min-w-0">
                      <div className="break-words text-xs font-bold uppercase text-muted-foreground">{pair.worklist_name}</div>
                      <CardTitle className="mt-1 break-all">{pair.pair_label}</CardTitle>
                      <p className="mt-1 text-xs text-muted-foreground">
                        {String(pair.qc_standard_snapshot.name ?? selectedStandard?.name ?? "HYE standard")} v{String(pair.qc_standard_snapshot.version ?? selectedStandard?.version ?? "—")}
                        {pair.hye_target_profile?.name ? ` · targets ${pair.hye_target_profile.name} v${pair.hye_target_profile.version}` : ""}
                        {` · pass ${Math.round(pair.pass_relative_error * 100)}% / warning ${Math.round(pair.warning_relative_error * 100)}%`}
                      </p>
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
                <details className="mb-3 rounded-md border border-border/70 bg-background">
                  <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">Runs <span className="ml-1 text-xs font-normal text-muted-foreground">{pair.run_reports.length} · expand to inspect a run</span></summary>
                  <div className="grid gap-2 border-t border-border/70 p-3 sm:grid-cols-2">
                    {pair.run_reports.map((run) => (
                      <details key={`${run.mix}-${run.run_id}`} className="rounded-md border border-border/70 bg-card px-3 py-2">
                        <summary className="cursor-pointer text-sm font-medium">Run {run.mix}: {run.run_name || run.filename || "Missing run"} <span className="text-xs font-normal text-muted-foreground">· {run.job_status || run.run_status}</span></summary>
                        <dl className="mt-2 grid gap-1 text-xs sm:grid-cols-2">
                          <div><dt className="text-muted-foreground">Raw file</dt><dd className="break-all font-mono">{run.filename || "Missing"}</dd></div>
                          <div><dt className="text-muted-foreground">Machine</dt><dd>{run.machine_label}</dd></div>
                          <div><dt className="text-muted-foreground">Run / processing</dt><dd>{run.run_status} / {run.job_status}</dd></div>
                          <div><dt className="text-muted-foreground">Processed</dt><dd>{formatDate(run.completed_at)}</dd></div>
                          <div><dt className="text-muted-foreground">Proteins</dt><dd>{run.protein_count ?? "—"}</dd></div>
                          <div><dt className="text-muted-foreground">Peptides</dt><dd>{run.peptide_count ?? "—"}</dd></div>
                        </dl>
                      </details>
                    ))}
                  </div>
                </details>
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
                </div>
              </details>
            ))}
              </div>
            </details>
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
        </TabsContent> : null}

        {program === "prtc" ? <TabsContent value={tabValue} className="mt-0 grid gap-4">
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
        </TabsContent> : null}

        {program === "generic" ? <TabsContent value={tabValue} className="mt-0 grid gap-4">
          <Card>
            <CardHeader>
              <CardTitle>{selectedStandard?.name}</CardTitle>
              <CardDescription>{details?.empty_message || "Standard-specific processing will use the definition configured by an administrator."}</CardDescription>
            </CardHeader>
            <CardContent className="grid gap-3 md:grid-cols-3">
              <div className="rounded-md bg-muted px-3 py-3">
                <div className="text-xs font-bold uppercase text-muted-foreground">Tagged injections</div>
                <div className="mt-2 text-xl font-bold">{overview?.qc_injection_count ?? 0}</div>
                <div className="mt-1 text-sm text-muted-foreground">standard rows in matching worklists</div>
              </div>
              <div className="rounded-md bg-muted px-3 py-3">
                <div className="text-xs font-bold uppercase text-muted-foreground">Raw files imported</div>
                <div className="mt-2 text-xl font-bold">{overview ? overview.qc_injection_count - overview.missing_raw_file_count : 0}</div>
                <div className="mt-1 text-sm text-muted-foreground">for the selected filters</div>
              </div>
              <div className="rounded-md bg-muted px-3 py-3">
                <div className="text-xs font-bold uppercase text-muted-foreground">Latest file</div>
                <div className="mt-2 text-base font-semibold">{formatDate(overview?.latest_completed_at)}</div>
                <div className="mt-1 text-sm text-muted-foreground">most recently imported standard file</div>
              </div>
            </CardContent>
          </Card>
          {details?.runs?.length ? <Card><CardHeader><CardTitle>Standard runs</CardTitle><CardDescription>Per-run DIA-NN intake and acquisition status.</CardDescription></CardHeader><CardContent><div className="table-scroll"><table className="w-full min-w-[720px] text-sm"><thead className="text-left text-xs uppercase text-muted-foreground"><tr><th className="border-b px-2 py-2">Run</th><th className="border-b px-2 py-2">Project</th><th className="border-b px-2 py-2">Status</th><th className="border-b px-2 py-2">Imported</th></tr></thead><tbody>{details.runs.map((run) => <tr key={run.run_id} className="border-b"><td className="px-2 py-2">{run.run_name || run.filename}</td><td className="px-2 py-2">{run.project_code}</td><td className="px-2 py-2"><StatusBadge status={run.status} /></td><td className="px-2 py-2">{formatDate(run.imported_at)}</td></tr>)}</tbody></table></div></CardContent></Card> : null}
        </TabsContent> : null}
      </Tabs> : <Card><CardHeader><CardTitle>No QC standards configured</CardTitle><CardDescription>QC is blank until an administrator adds and activates a standard. Each standard can define its analytes, acceptance criteria, and downstream analysis method.</CardDescription></CardHeader></Card>}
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

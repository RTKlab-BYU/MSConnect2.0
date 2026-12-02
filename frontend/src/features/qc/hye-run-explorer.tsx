import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw, Search } from "lucide-react";
import { useState } from "react";

import { MetricCard } from "@/components/layout/page-section";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { StatusBadge } from "@/components/ui/status-badge";
import { fetchHyeGraphs, fetchHyeRunHistory, generateHyeGraphs, queryKeys } from "@/lib/api/queries";
import { formatDate } from "@/lib/format";

export function HyeRunExplorer() {
  const queryClient = useQueryClient();
  const [filters, setFilters] = useState({ start: "", end: "", time_from: "", time_to: "", tag: "all", concentration: "all", search: "" });
  const params = {
    ...filters,
    tag: filters.tag === "all" ? "" : filters.tag,
    concentration: filters.concentration === "all" ? "" : filters.concentration,
  };
  const historyQuery = useQuery({
    queryKey: queryKeys.hyeRunHistory(params),
    queryFn: () => fetchHyeRunHistory(params),
    refetchInterval: 60_000,
  });
  const history = historyQuery.data;
  const summary = history?.summary;
  const graphsQuery = useQuery({
    queryKey: queryKeys.hyeGraphs(),
    queryFn: fetchHyeGraphs,
    refetchInterval: 60_000,
  });
  const graphs = graphsQuery.data?.graphs ?? [];
  const generateGraphsMutation = useMutation({
    mutationFn: generateHyeGraphs,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.hyeGraphs() }),
  });

  function update(key: keyof typeof filters, value: string) {
    setFilters((current) => ({ ...current, [key]: value }));
  }

  return (
    <div className="grid gap-4">
      <Card>
        <CardHeader>
          <CardTitle>HYE run history</CardTitle>
          <CardDescription>Browse shared HYE acquisitions and paired protein-ratio health from the HYE analysis database.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
          <div className="relative md:col-span-2">
            <Search className="absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
            <Input className="pl-9" placeholder="Search run name, file path, or concentration" value={filters.search} onChange={(event) => update("search", event.target.value)} />
          </div>
          <Select value={filters.tag} onValueChange={(value) => update("tag", value)}>
            <SelectTrigger><SelectValue placeholder="HYE tag" /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">HYEA and HYEB</SelectItem>
              <SelectItem value="HYEA">HYEA only</SelectItem>
              <SelectItem value="HYEB">HYEB only</SelectItem>
            </SelectContent>
          </Select>
          <Select value={filters.concentration} onValueChange={(value) => update("concentration", value)}>
            <SelectTrigger><SelectValue placeholder="Concentration" /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All concentrations</SelectItem>
              {(history?.concentrations ?? []).map((value) => <SelectItem key={value} value={value}>{value}</SelectItem>)}
            </SelectContent>
          </Select>
          <label className="grid gap-1 text-xs font-bold uppercase text-muted-foreground">Date from<input className="h-10 rounded-xl border bg-background px-3 text-sm font-normal text-foreground" type="date" value={filters.start} onChange={(event) => update("start", event.target.value)} /></label>
          <label className="grid gap-1 text-xs font-bold uppercase text-muted-foreground">Date to<input className="h-10 rounded-xl border bg-background px-3 text-sm font-normal text-foreground" type="date" value={filters.end} onChange={(event) => update("end", event.target.value)} /></label>
          <label className="grid gap-1 text-xs font-bold uppercase text-muted-foreground">Time from<input className="h-10 rounded-xl border bg-background px-3 text-sm font-normal text-foreground" type="time" value={filters.time_from} onChange={(event) => update("time_from", event.target.value)} /></label>
          <label className="grid gap-1 text-xs font-bold uppercase text-muted-foreground">Time to<input className="h-10 rounded-xl border bg-background px-3 text-sm font-normal text-foreground" type="time" value={filters.time_to} onChange={(event) => update("time_to", event.target.value)} /></label>
        </CardContent>
      </Card>

      {historyQuery.isError ? <div className="rounded-xl border border-destructive/30 bg-destructive/10 p-4 text-sm text-destructive">Could not load HYE run history.</div> : null}
      {history?.error ? <div className="rounded-xl border border-destructive/30 bg-destructive/10 p-4 text-sm text-destructive">{history.error}</div> : null}
      {history && !history.configured ? <div className="rounded-xl border border-dashed p-4 text-sm text-muted-foreground">HYE database is not configured. Set <code>HYE_DB_PATH</code> or <code>HYE_BASE_DIR</code> for the MSConnect service.</div> : null}
      {history?.configured && !history.error ? (
        <>
          <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
            <MetricCard label="Runs" value={summary?.run_count ?? 0} detail="in current filter" />
            <MetricCard label="Complete pairs" value={`${summary?.complete_pair_count ?? 0}/${summary?.pair_count ?? 0}`} detail="HYEA and HYEB present" />
            <MetricCard label="Passing" value={summary?.healthy_run_count ?? 0} detail="within ratio tolerance" />
            <MetricCard label="Needs attention" value={(summary?.warning_run_count ?? 0) + (summary?.failed_run_count ?? 0)} detail={`${summary?.warning_run_count ?? 0} warning · ${summary?.failed_run_count ?? 0} failed`} />
            <MetricCard label="Average health" value={summary?.average_health_score == null ? "—" : `${summary.average_health_score}/100`} detail="available run metrics" />
          </section>
          <Card>
            <CardHeader>
              <CardTitle>Acquisitions</CardTitle>
              <CardDescription>{summary?.latest_acquisition ? `Latest acquisition ${formatDate(summary.latest_acquisition)}` : "Run metadata and per-species ratio checks."}</CardDescription>
            </CardHeader>
            <CardContent>
              <div className="table-scroll">
                <table className="w-full min-w-[900px] text-sm">
                  <thead className="text-left text-xs uppercase text-muted-foreground">
                    <tr><th className="border-b px-2 py-2">Acquired</th><th className="border-b px-2 py-2">Run</th><th className="border-b px-2 py-2">Tag</th><th className="border-b px-2 py-2">Concentration</th><th className="border-b px-2 py-2">Pair</th><th className="border-b px-2 py-2">Health</th><th className="border-b px-2 py-2">Score</th><th className="border-b px-2 py-2">Protein CVs</th></tr>
                  </thead>
                  <tbody>
                    {(history?.runs ?? []).map((run) => (
                      <tr key={run.run_id} className="border-b last:border-0">
                        <td className="whitespace-nowrap px-2 py-3">{formatDate(run.acquisition_timestamp)}</td>
                        <td className="px-2 py-3"><div className="font-medium">{run.sample_name}</div><div className="max-w-[320px] truncate text-xs text-muted-foreground" title={run.file_path ?? ""}>{run.file_path || "No file path"}</div></td>
                        <td className="px-2 py-3"><span className={`rounded-full px-2 py-1 text-xs font-bold ${run.hye_tag.toUpperCase() === "HYEA" ? "bg-sky-500/10 text-sky-700" : "bg-violet-500/10 text-violet-700"}`}>{run.hye_tag}</span></td>
                        <td className="px-2 py-3">{run.concentration || "—"}</td>
                        <td className="px-2 py-3">{run.pair_id ? `${run.pair_id} · #${run.pair_order ?? "—"}` : "Unpaired"}</td>
                        <td className="px-2 py-3"><StatusBadge status={run.health_status} /></td>
                        <td className="px-2 py-3">{run.health_score == null ? "—" : `${run.health_score}/100`}</td>
                        <td className="px-2 py-3">{run.metrics.length ? run.metrics.map((item) => `${item.species}: ${item.cv_percentage == null ? "—" : `${item.cv_percentage.toFixed(1)}%`}`).join(" · ") : "No pair statistics"}</td>
                      </tr>
                    ))}
                    {!historyQuery.isLoading && !history?.runs.length ? <tr><td className="px-2 py-8 text-center text-muted-foreground" colSpan={8}>No HYE runs match these filters.</td></tr> : null}
                  </tbody>
                </table>
              </div>
            </CardContent>
          </Card>
        </>
      ) : null}

      <Card>
        <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle>Generated HYE graphs</CardTitle>
            <CardDescription>Plots saved from the HYE analysis database.</CardDescription>
          </div>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            disabled={generateGraphsMutation.isPending}
            onClick={() => generateGraphsMutation.mutate()}
          >
            <RefreshCw className={`mr-2 h-4 w-4 ${generateGraphsMutation.isPending ? "animate-spin" : ""}`} />
            {generateGraphsMutation.isPending ? "Generating…" : "Generate / refresh graphs"}
          </Button>
        </CardHeader>
        <CardContent className="grid gap-4">
          {generateGraphsMutation.isError ? (
            <p className="rounded-md border border-destructive/30 bg-destructive/10 p-3 text-sm text-destructive" role="alert">
              {generateGraphsMutation.error.message || "Could not generate HYE graphs."}
            </p>
          ) : null}
          {graphsQuery.isError ? (
            <p className="rounded-md border border-destructive/30 bg-destructive/10 p-3 text-sm text-destructive" role="alert">
              Could not load the HYE graph list.
            </p>
          ) : null}
          {graphsQuery.isLoading ? <p className="text-sm text-muted-foreground">Loading graphs…</p> : null}
          {graphs.length ? (
            <div className="grid min-w-0 grid-cols-1 gap-6">
              {graphs.map((graph) => (
                <a
                  key={graph.filename}
                  href={graph.url}
                  target="_blank"
                  rel="noreferrer"
                  aria-label={`Open full-size ${graph.title}`}
                  className="block overflow-hidden rounded-xl border bg-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
                >
                  <img className="block h-auto w-full" src={graph.url} alt={graph.title} loading="lazy" />
                </a>
              ))}
            </div>
          ) : null}
          {!graphsQuery.isLoading && !graphsQuery.isError && !graphs.length ? (
            <p className="rounded-md border border-dashed p-4 text-sm text-muted-foreground">
              No graphs have been generated yet. Generate them after HYE data has been ingested.
            </p>
          ) : null}
        </CardContent>
      </Card>
    </div>
  );
}

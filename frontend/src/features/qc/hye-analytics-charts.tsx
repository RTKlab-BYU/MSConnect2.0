import { useQuery } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { ListParams } from "@/lib/api/client";
import { fetchProjectHyeGraphs } from "@/lib/api/queries";

export function HyeAnalyticsCharts({ filters }: { filters: ListParams }) {
  const query = useQuery({
    queryKey: ["qc", "project-hye-graphs", filters],
    queryFn: () => fetchProjectHyeGraphs(filters),
    refetchInterval: 60_000,
  });
  return <section className="grid min-w-0 grid-cols-1 gap-6" aria-label="Project QC graphs">
    <div className="flex justify-end">
      <Button variant="secondary" size="sm" disabled={query.isFetching} onClick={() => query.refetch()}>
        <RefreshCw className={`mr-2 h-4 w-4 ${query.isFetching ? "animate-spin" : ""}`} />
        {query.isFetching ? "Refreshing…" : "Refresh graphs"}
      </Button>
    </div>
    {query.isPending ? <p className="text-sm text-muted-foreground">Preparing QC graphs…</p> : null}
    {query.isError ? <p role="alert" className="rounded-xl border border-destructive/30 p-4 text-sm text-destructive">Could not load QC graphs. {query.error.message}</p> : null}
    {!query.isPending && !query.isError && !query.data?.graphs.length ? <p className="rounded-xl border border-dashed p-6 text-center text-sm text-muted-foreground">No paired QC quantifications are available for this filter.</p> : null}
    {(query.data?.graphs ?? []).map((graph) => <a key={graph.url} href={graph.url} target="_blank" rel="noreferrer"
      aria-label={`Open full-size ${graph.title}`}
      className="block overflow-hidden rounded-xl border bg-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2">
      <img src={graph.url} alt={graph.title} className="block h-auto w-full" loading="lazy" />
    </a>)}
  </section>;
}

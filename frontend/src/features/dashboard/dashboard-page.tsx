import { useQuery } from "@tanstack/react-query";
import { Activity, AlertTriangle, ArrowRight, CheckCircle2, FlaskConical, Microscope, Server } from "lucide-react";
import { Link } from "react-router-dom";

import { MetricCard, PageHero } from "@/components/layout/page-section";
import { Breadcrumbs } from "@/components/ui/breadcrumb";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { StatusBadge } from "@/components/ui/status-badge";
import {
  fetchCurrentUser,
  fetchProcessingJobsOverview,
  fetchProjectPortfolio,
  fetchProjects,
  fetchQcOverview,
  fetchRawFilesOverview,
  queryKeys,
} from "@/lib/api/queries";
import { formatDate } from "@/lib/format";
import type { ProjectPortfolioItem } from "@/lib/api/types";
import { isOperatorRole } from "@/lib/ui-surface";

export default function DashboardPage() {
  const userQuery = useQuery({ queryKey: queryKeys.currentUser(), queryFn: fetchCurrentUser });
  const isPortfolioReviewer = userQuery.data?.global_role === "pi";
  const projectsQuery = useQuery({
    queryKey: queryKeys.projects({ page: 1, page_size: 100 }),
    queryFn: () => fetchProjects({ page: 1, page_size: 100 }),
    enabled: !isPortfolioReviewer,
  });
  const portfolioQuery = useQuery({
    queryKey: ["project-portfolio"],
    queryFn: fetchProjectPortfolio,
    enabled: isPortfolioReviewer,
  });
  const filesQuery = useQuery({ queryKey: queryKeys.rawFilesOverview(), queryFn: () => fetchRawFilesOverview() });
  const jobsQuery = useQuery({ queryKey: queryKeys.processingJobsOverview(), queryFn: () => fetchProcessingJobsOverview() });
  const qcQuery = useQuery({ queryKey: queryKeys.qcOverview(), queryFn: () => fetchQcOverview() });
  const projects = projectsQuery.data?.results ?? [];
  const recentProjects = [...projects].sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at)).slice(0, 5);
  const failed = jobsQuery.data?.failed ?? 0;
  const unmatched = filesQuery.data?.unmatched ?? 0;
  const outOfSpec = qcQuery.data?.out_of_spec_pair_count ?? 0;
  const attention = failed + unmatched + outOfSpec;
  const currentUser = userQuery.data;
  const isOperator = isOperatorRole(currentUser?.global_role);
  const portfolio = portfolioQuery.data;

  return <div className="grid min-w-0 gap-5">
    <Breadcrumbs items={[{ label: isPortfolioReviewer ? "Project Portfolio" : "Dashboard" }]} />
    <PageHero
      eyebrow={isPortfolioReviewer ? "Read-only portfolio" : currentUser?.labs?.[0]?.name ?? "Research workspace"}
      title={isPortfolioReviewer ? "Project Portfolio" : `Welcome${currentUser?.username ? `, ${currentUser.username}` : " back"}`}
      description={isPortfolioReviewer
        ? "Review progress across all projects. Open a project to inspect its runs, uploaded files, and analysis results."
        : "Your projects and the next things that need attention, in one place. Open a project to follow its worklist, acquisition, processing, QC, and results."}
      actions={<Button asChild><Link to="/projects"><FlaskConical className="h-4 w-4" />{isPortfolioReviewer ? "Browse Projects" : "View Projects"}</Link></Button>}
    />

    {isPortfolioReviewer ? (
      <>
        <section aria-label="Portfolio summary" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
          <MetricCard label="Projects" value={portfolio?.project_count ?? "—"} detail="across MSConnect" />
          <MetricCard label="Runs" value={portfolio?.run_count ?? "—"} detail="planned acquisitions" />
          <MetricCard label="Files Uploaded" value={portfolio?.uploaded_file_count ?? "—"} detail="raw inputs stored" />
          <MetricCard label="Processing" value={portfolio?.active_job_count ?? "—"} detail="runs in the queue" />
          <MetricCard label="Needs Review" value={portfolio?.failed_job_count ?? "—"} detail="failed analysis jobs" />
        </section>
        <ProjectPortfolio items={portfolio?.results ?? []} loading={portfolioQuery.isLoading} />
      </>
    ) : (
      <>
        <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
          <MetricCard label="Projects" value={projectsQuery.data?.count ?? "—"} detail={`${projects.filter((p) => p.status === "active").length} active`} />
          <MetricCard label="Raw Files" value={filesQuery.data?.total ?? "—"} detail={`${unmatched} unmatched`} />
          <MetricCard label="Active Jobs" value={jobsQuery.data?.active ?? "—"} detail="queued or processing" />
          <MetricCard label="QC Pairs" value={qcQuery.data?.complete_pair_count ?? "—"} detail={`${outOfSpec} need review`} />
          <MetricCard label="Needs Attention" value={attention} detail={attention ? "exceptions across your workspace" : "no current exceptions"} />
        </section>
        <section className="grid min-w-0 gap-4 xl:grid-cols-[minmax(0,1.5fr)_minmax(280px,0.7fr)]">
          <Card>
            <CardHeader className="flex flex-row items-start justify-between gap-3">
              <div><CardTitle>Recent Projects</CardTitle><CardDescription>Continue where your team last worked.</CardDescription></div>
              <Button asChild size="sm" variant="secondary"><Link to="/projects">All Projects <ArrowRight className="h-4 w-4" /></Link></Button>
            </CardHeader>
            <CardContent className="divide-y">
              {recentProjects.map((project) => <Link key={project.id} to={`/projects/${project.id}`} className="flex min-w-0 flex-wrap items-center justify-between gap-3 py-3 first:pt-0 last:pb-0 hover:text-primary">
                <div className="min-w-0"><div className="break-words font-bold">{project.code} <span className="font-normal text-muted-foreground">· {project.title}</span></div><div className="mt-1 text-xs text-muted-foreground">Updated {formatDate(project.updated_at)}</div></div>
                <StatusBadge status={project.status} />
              </Link>)}
              {!recentProjects.length ? <div className="py-5 text-sm text-muted-foreground">{projectsQuery.isLoading ? "Loading projects…" : "No projects are available yet."}</div> : null}
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle>Workspace Health</CardTitle><CardDescription>Items worth checking now.</CardDescription></CardHeader>
            <CardContent className="grid gap-2">
              <Attention icon={failed ? AlertTriangle : CheckCircle2} label="Failed Processing Jobs" value={failed} href="/processing" />
              <Attention icon={unmatched ? AlertTriangle : CheckCircle2} label="Unmatched Raw Files" value={unmatched} href="/uploads" />
              <Attention icon={outOfSpec ? AlertTriangle : CheckCircle2} label="QC Pairs Outside Limits" value={outOfSpec} href="/qc/hye" />
              {isOperator ? <div className="mt-2 grid grid-cols-2 gap-2"><Button asChild variant="secondary"><Link to="/monitoring"><Activity className="h-4 w-4" />Monitoring</Link></Button><Button asChild variant="secondary"><Link to="/admin/nodes?view=compute&type=processor"><Server className="h-4 w-4" />Processors</Link></Button></div> : null}
              <Button asChild variant="ghost" className="justify-start"><Link to="/qc/hye"><Microscope className="h-4 w-4" />Open QC Workspace</Link></Button>
            </CardContent>
          </Card>
        </section>
      </>
    )}
    <div className="text-xs text-muted-foreground">{currentUser?.email ? `Signed in as ${currentUser.email}` : ""}</div>
  </div>;
}

function ProjectPortfolio({ items, loading }: { items: ProjectPortfolioItem[]; loading: boolean }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>All Projects</CardTitle>
        <CardDescription>Progress is measured by runs with completed analysis. Failed jobs are marked for review.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-2">
        {items.map((project) => {
          const progress = project.run_count ? Math.round((project.processed_run_count / project.run_count) * 100) : 0;
          const status = project.failed_job_count
            ? "failed"
            : project.active_job_count
              ? "processing"
              : project.run_count > 0 && project.processed_run_count >= project.run_count
                ? "processed"
                : project.uploaded_file_count
                  ? "uploaded"
                  : "planned";
          return (
            <article key={project.id} className="grid min-w-0 gap-3 rounded-md border p-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center">
              <div className="min-w-0">
                <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                  <Link className="min-w-0 break-words font-semibold hover:text-primary" to={`/projects/${project.id}`}>
                    {project.code} <span className="font-normal text-muted-foreground">· {project.title}</span>
                  </Link>
                  <StatusBadge status={status} />
                </div>
                <div className="mt-1 break-words text-xs text-muted-foreground">{project.lab_name} · PI: {project.pi_name} · Updated {formatDate(project.updated_at)}</div>
                <div className="mt-3 grid gap-1.5">
                  <div className="flex flex-wrap justify-between gap-2 text-xs">
                    <span>{project.run_count ? `${project.processed_run_count} of ${project.run_count} runs processed` : "No runs planned"}</span>
                    <span className="text-muted-foreground">{project.uploaded_file_count} files · {project.active_job_count} processing · {project.failed_job_count} failed</span>
                  </div>
                  <div
                    aria-label={`${progress}% of runs processed`}
                    aria-valuemax={100}
                    aria-valuemin={0}
                    aria-valuenow={progress}
                    className="h-1.5 overflow-hidden rounded-full bg-muted"
                    role="progressbar"
                  >
                    <div className="h-full rounded-full bg-primary" style={{ width: `${progress}%` }} />
                  </div>
                </div>
              </div>
              <Button asChild size="sm" variant="secondary" className="w-full sm:w-auto">
                <Link to={`/projects/${project.id}`}>Open Project <ArrowRight className="h-4 w-4" /></Link>
              </Button>
            </article>
          );
        })}
        {!items.length ? <div className="rounded-md border border-dashed p-6 text-center text-sm text-muted-foreground">{loading ? "Loading project portfolio…" : "No projects are available."}</div> : null}
      </CardContent>
    </Card>
  );
}

function Attention({ icon: Icon, label, value, href }: { icon: typeof AlertTriangle; label: string; value: number; href: string }) {
  return <Link to={href} className="flex min-w-0 items-center justify-between gap-3 rounded-md border bg-background/50 p-3 hover:border-primary/40">
    <span className="flex min-w-0 items-center gap-2 text-sm"><Icon className={`h-4 w-4 shrink-0 ${value ? "text-warning" : "text-success"}`} aria-hidden="true" /><span>{label}</span></span><span className="font-semibold tabular-nums">{value}</span>
  </Link>;
}

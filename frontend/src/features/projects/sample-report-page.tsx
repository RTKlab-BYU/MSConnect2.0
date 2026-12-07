import { useQueries, useQuery } from "@tanstack/react-query";
import { ArrowLeft, BarChart3, Eye, FlaskConical, Loader2 } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";

import { MetricCard, PageHero } from "@/components/layout/page-section";
import { Breadcrumbs } from "@/components/ui/breadcrumb";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { StatusBadge } from "@/components/ui/status-badge";
import { fetchCurrentUser, fetchProcessingJobLiveLog, fetchProjectResearcherStatus, fetchRunSummary, queryKeys } from "@/lib/api/queries";
import type { ProcessingJob, ProjectResearcherRun, RunSummary } from "@/lib/api/types";
import { formatBytes, formatDate } from "@/lib/format";
import { isOperatorRole } from "@/lib/ui-surface";
import { getResource } from "@/lib/api/client";
import type { ProcessingArtifactPreview } from "@/lib/api/types";

const numberFormat = new Intl.NumberFormat();
const researcherArtifactNames = new Set([
  "report.parquet",
  "report.pg_matrix.tsv",
  "report.pr_matrix.tsv",
  "report.stats.tsv",
  "report.protein_description.tsv",
]);

export default function SampleReportPage() {
  const projectId = Number(useParams().projectId);
  const sampleId = Number(useParams().sampleId);
  const statusQuery = useQuery({
    queryKey: queryKeys.projectResearcherStatus(projectId),
    queryFn: () => fetchProjectResearcherStatus(projectId),
    enabled: Number.isFinite(projectId),
    refetchInterval: 5_000,
  });
  const currentUserQuery = useQuery({
    queryKey: queryKeys.currentUser(),
    queryFn: fetchCurrentUser,
  });
  const isOperator = isOperatorRole(currentUserQuery.data?.global_role);

  const data = statusQuery.data;
  const sampleRows = (data?.runs ?? []).filter((row) => row.sample.id === sampleId);
  const sample = sampleRows[0]?.sample;
  const runSummaryQueries = useQueries({
    queries: sampleRows.map((row) => ({
      queryKey: queryKeys.runSummary(row.run.id),
      queryFn: () => fetchRunSummary(row.run.id),
      enabled: Number.isFinite(row.run.id),
      refetchInterval: 30_000,
    })),
  });
  const sampleRuns = sampleRows.map((row, index) => ({
    row,
    summary: runSummaryQueries[index]?.data,
    isLoading: runSummaryQueries[index]?.isLoading ?? false,
    isError: runSummaryQueries[index]?.isError ?? false,
  }));
  const projectRows = data?.runs ?? [];
  const totals = sumStats(sampleRows);
  const projectTotals = sumStats(projectRows);
  const rawFileCount = sampleRows.reduce((sum, row) => sum + row.raw_file_count, 0);
  const jobCount = sampleRows.reduce((sum, row) => sum + row.processing_job_count, 0);
  const failedCount = sampleRows.filter((row) => row.run.status === "failed" || row.processing_job?.status === "failed").length;
  const allArtifacts = sampleRuns.flatMap((item) => item.summary?.artifacts ?? []);
  const allRawFiles = sampleRuns.flatMap((item) => item.summary?.raw_files ?? (item.row.raw_file ? [item.row.raw_file] : []));
  const allDerivatives = sampleRuns.flatMap((item) => item.summary?.derivatives ?? []);
  const diannJobsWithLogs = sampleRows
    .map((row) => row.processing_job)
    .filter((job): job is ProcessingJob =>
      Boolean(job && ["assigned", "running", "failed"].includes(job.status) && ["diann", "dia-nn"].includes(job.required_engine.toLowerCase())),
    );

  if (statusQuery.isLoading) {
    return (
      <div className="flex min-h-64 items-center justify-center gap-2 text-sm text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" />
        Loading sample report
      </div>
    );
  }

  if (!sample || !data) {
    return (
      <div className="grid gap-4">
        <Breadcrumbs items={[{ label: "Projects", href: "/projects" }, { label: "Sample" }]} />
        <Card>
          <CardContent className="p-6">
            <div className="text-sm text-muted-foreground">This sample is not part of the selected project.</div>
            <Button asChild className="mt-4" variant="secondary">
              <Link to={`/projects/${projectId}`}>
                <ArrowLeft className="h-4 w-4" />
                Back to project
              </Link>
            </Button>
          </CardContent>
        </Card>
      </div>
    );
  }

  return (
    <div className="grid gap-4">
      <Breadcrumbs
        items={[
          { label: "Projects", href: "/projects" },
          { label: data.project.code, href: `/projects/${projectId}` },
          { label: sample.name },
        ]}
      />

      <PageHero
        eyebrow="Sample report"
        title={sample.name}
        description={`${data.project.code} · ${sample.external_id || "No external ID"} · ${sample.species || "Species not set"} · ${sample.matrix || "Matrix not set"}`}
        actions={
          <>
            <Button asChild variant="secondary">
              <Link to={`/projects/${projectId}`}>
                <ArrowLeft className="h-4 w-4" />
                Project
              </Link>
            </Button>
            {isOperator ? (
              <Button asChild>
                <Link to={`/qc?project=${projectId}`}>
                  <BarChart3 className="h-4 w-4" />
                  QC
                </Link>
              </Button>
            ) : null}
          </>
        }
      />

      <section className="grid gap-3 md:grid-cols-2 xl:grid-cols-6">
        <MetricCard label="Runs" value={sampleRows.length} detail="for this sample" />
        <MetricCard label="Raw Files" value={rawFileCount} detail="matched inputs" />
        <MetricCard label="Jobs" value={jobCount} detail="processing attempts" />
        <MetricCard label="Failed" value={failedCount} detail="runs needing review" />
        <MetricCard label="Proteins" value={metric(totals.reported_protein_count || totals.protein_quant_count)} detail="reported or quantified" />
        <MetricCard label="Peptides" value={metric(totals.reported_peptide_count || totals.peptide_quant_count)} detail="reported or quantified" />
      </section>

      <section className="grid min-w-0 gap-4 xl:grid-cols-[minmax(0,360px)_minmax(0,1fr)]">
        <Card>
          <CardHeader>
            <CardTitle>Sample Metadata</CardTitle>
            <CardDescription>Metadata exported from the MSConnect sample record.</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="grid gap-2 text-sm">
              <MetadataRow label="Sample ID" value={sample.id} />
              <MetadataRow label="External ID" value={sample.external_id || "-"} />
              <MetadataRow label="Species" value={sample.species || "-"} />
              <MetadataRow label="Matrix" value={sample.matrix || "-"} />
              <MetadataRow label="Digestion" value={sample.digestion_protocol || "-"} />
              <MetadataRow label="Enrichment" value={sample.enrichment_protocol || "-"} />
            </div>
            <div className="mt-4 rounded-lg border bg-background/50 p-3">
              <div className="text-xs font-black uppercase text-muted-foreground">Metadata JSON</div>
              <pre className="mt-2 max-h-64 overflow-auto text-xs"><code>{JSON.stringify(sample.metadata, null, 2)}</code></pre>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Project-Relative Stats</CardTitle>
            <CardDescription>Sample totals compared with all runs in the project.</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-3">
            <RelativeStat label="Reported proteins" value={totals.reported_protein_count} projectValue={projectTotals.reported_protein_count} />
            <RelativeStat label="Reported peptides" value={totals.reported_peptide_count} projectValue={projectTotals.reported_peptide_count} />
            <RelativeStat label="Reported precursors" value={totals.reported_precursor_count} projectValue={projectTotals.reported_precursor_count} />
            <RelativeStat label="MS1 features" value={totals.ms1_feature_count || totals.indexed_ms1_spectra_count} projectValue={projectTotals.ms1_feature_count || projectTotals.indexed_ms1_spectra_count} />
            <RelativeStat label="MS2 spectra" value={totals.ms2_spectra_count || totals.indexed_ms2_spectra_count} projectValue={projectTotals.ms2_spectra_count || projectTotals.indexed_ms2_spectra_count} />
          </CardContent>
        </Card>
      </section>

      <Card>
        <CardHeader>
          <CardTitle>Related Runs</CardTitle>
          <CardDescription>All injections, raw files, jobs, and result counts tied to this sample.</CardDescription>
        </CardHeader>
        <CardContent>
          <div className="table-scroll rounded-lg border">
            <table className="w-full min-w-[980px] text-sm">
              <thead className="bg-secondary/65 text-left text-xs uppercase tracking-[0.08em] text-muted-foreground">
                <tr>
                  <th className="px-3 py-3">Order</th>
                  <th className="px-3 py-3">Run</th>
                  <th className="px-3 py-3">Role</th>
                  <th className="px-3 py-3">Raw file</th>
                  <th className="px-3 py-3">Processing</th>
                  <th className="px-3 py-3">Proteins</th>
                  <th className="px-3 py-3">Peptides</th>
                  <th className="px-3 py-3">MS1</th>
                  <th className="px-3 py-3">MS2</th>
                  <th className="px-3 py-3">Updated</th>
                </tr>
              </thead>
              <tbody>
                {sampleRows.map((row) => (
                  <tr key={row.run.id} className="border-t">
                    <td className="px-3 py-3 font-mono">{row.run.worklist_position ?? "-"}</td>
                    <td className="px-3 py-3">
                      <div className="font-semibold">{row.run.run_name}</div>
                      <div className="break-words text-xs">{row.run.expected_filename ? fileLink(row.run.expected_filename, "text-muted-foreground", projectId, sampleId) : "No expected filename"}</div>
                    </td>
                    <td className="px-3 py-3"><StatusBadge status={row.run.file_role} /></td>
                    <td className="px-3 py-3">
                      {row.raw_file ? (
                        <div>
                          <div className="font-semibold">{fileLink(row.raw_file.filename, "", projectId, sampleId)}</div>
                          <div className="text-xs text-muted-foreground">{formatBytes(row.raw_file.size_bytes)}</div>
                        </div>
                      ) : (
                        <span className="text-muted-foreground">Missing</span>
                      )}
                    </td>
                    <td className="px-3 py-3">{row.processing_job ? <StatusBadge status={row.processing_job.status} /> : <span className="text-muted-foreground">Not queued</span>}</td>
                    <td className="px-3 py-3">{metric(row.stats.reported_protein_count || row.stats.protein_quant_count)}</td>
                    <td className="px-3 py-3">{metric(row.stats.reported_peptide_count || row.stats.peptide_quant_count)}</td>
                    <td className="px-3 py-3">{metric(row.stats.ms1_feature_count || row.stats.indexed_ms1_spectra_count)}</td>
                    <td className="px-3 py-3">{metric(row.stats.ms2_spectra_count || row.stats.indexed_ms2_spectra_count)}</td>
                    <td className="px-3 py-3">{formatDate(row.run.updated_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>

      {diannJobsWithLogs.map((job) => <LiveDiannLog key={job.id} job={job} />)}

      <section className="grid gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Search results</CardTitle>
            <CardDescription>DIA-NN reports and result tables. Workflow logs and bookkeeping are available under advanced files.</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-3">
            {sampleRuns.map((item) => (
              <div key={item.row.run.id} className="rounded-lg border bg-background/50 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="font-bold">{item.row.run.run_name}</div>
                    <div className="text-xs text-muted-foreground">{item.row.raw_file?.filename ? fileLink(item.row.raw_file.filename, "text-muted-foreground", projectId, sampleId) : "No raw file attached"}</div>
                  </div>
                  <StatusBadge status={item.row.processing_job?.status ?? item.row.run.status} />
                </div>

                {item.isLoading ? (
                  <div className="mt-3 text-sm text-muted-foreground">Loading result files...</div>
                ) : item.isError ? (
                  <div className="mt-3 text-sm text-muted-foreground">Run summary unavailable.</div>
                ) : (
                  <div className="mt-3 grid gap-3">
                    {item.row.processing_job?.status === "complete" && item.row.stats.reported_protein_count === 0 && item.row.stats.reported_precursor_count === 0 && (item.summary?.artifacts ?? []).some((artifact) => displayFilename(artifact.path).toLowerCase() === "report.stats.tsv") ? (
                      <div className="rounded-md border border-amber-500/40 bg-amber-500/5 p-3 text-sm" role="status">
                        <div className="font-semibold">Search completed with no identifications</div>
                        <p className="mt-1 text-muted-foreground">DIA-NN reported 0 precursors and 0 proteins for this run. Review the input file, FASTA or library, and search settings.</p>
                      </div>
                    ) : null}
                    <div className="grid gap-2 text-sm">
                      <ResultLine label="DIA-NN report" value={artifactLink(item.summary, "diann_report", undefined, undefined, projectId, sampleId)} />
                      <ResultLine label="Protein-group matrix" value={namedArtifactLink(item.summary, ["report.pg_matrix.tsv"], projectId, sampleId)} />
                      <ResultLine label="Precursor matrix" value={namedArtifactLink(item.summary, ["report.pr_matrix.tsv"], projectId, sampleId)} />
                      <ResultLine label="Search statistics" value={namedArtifactLink(item.summary, ["report.stats.tsv"], projectId, sampleId)} />
                      <ResultLine label="Protein descriptions" value={namedArtifactLink(item.summary, ["report.protein_description.tsv"], projectId, sampleId)} />
                    </div>
                    <details className="rounded-md border px-3 py-2">
                      <summary className="cursor-pointer text-sm font-semibold">Advanced files ({(item.summary?.artifacts ?? []).filter((artifact) => !isResearchArtifact(artifact.path)).length})</summary>
                      <div className="mt-3 grid gap-2">
                        {(item.summary?.artifacts ?? []).filter((artifact) => !isResearchArtifact(artifact.path)).map((artifact) => (
                          <div key={artifact.id} className="rounded-md border bg-background p-2 text-xs">
                            <div className="flex flex-wrap items-center gap-2">
                              <Badge variant="neutral">{artifact.artifact_type}</Badge>
                              {artifact.format ? <Badge variant="info">{artifact.format}</Badge> : null}
                              {artifact.retained ? <Badge variant="success">Retained</Badge> : <Badge variant="warning">Dropped</Badge>}
                            </div>
                            <div className="mt-1 flex flex-wrap items-center justify-between gap-2">{fileLink(artifact.path, "break-all font-mono text-[11px] text-muted-foreground", projectId, sampleId)}<ArtifactPreviewButton artifactId={artifact.id} filename={displayFilename(artifact.path)} /></div>
                          </div>
                        ))}
                        {!(item.summary?.artifacts ?? []).some((artifact) => !isResearchArtifact(artifact.path)) ? <p className="text-sm text-muted-foreground">No advanced files for this run.</p> : null}
                      </div>
                    </details>
                  </div>
                )}
              </div>
            ))}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Files</CardTitle>
            <CardDescription>Raw inputs and derivative files attached to the sample.</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-3">
            <div>
              <div className="mb-2 text-xs font-black uppercase tracking-[0.16em] text-muted-foreground">Raw inputs</div>
              <div className="grid gap-2">
                {allRawFiles.map((rawFile) => (
                  <div key={rawFile.id} className="rounded-md border bg-background p-2 text-sm">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="font-semibold">{fileLink(rawFile.filename, "", projectId, sampleId)}</div>
                      <StatusBadge status={rawFile.status} />
                    </div>
                    <div className="mt-1 text-xs text-muted-foreground">
                      <div>{formatBytes(rawFile.size_bytes)}</div>
                      {fileLink(rawFile.filename, "break-all", projectId, sampleId)}
                    </div>
                  </div>
                ))}
                {!allRawFiles.length ? <div className="text-sm text-muted-foreground">No raw files found.</div> : null}
              </div>
            </div>

            <div>
              <div className="mb-2 text-xs font-black uppercase tracking-[0.16em] text-muted-foreground">Derivatives</div>
              <div className="grid gap-2">
                {allDerivatives.map((derivative) => (
                  <div key={derivative.id} className="rounded-md border bg-background p-2 text-sm">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge variant="neutral">{derivative.derivative_type}</Badge>
                      <StatusBadge status={derivative.status} />
                    </div>
                    <div className="mt-1 text-xs text-muted-foreground">
                      {fileLink(derivative.path, "break-all", projectId, sampleId)}
                      <div>{derivative.format || "Unknown format"}</div>
                    </div>
                  </div>
                ))}
                {!allDerivatives.length ? <div className="text-sm text-muted-foreground">No derivatives found.</div> : null}
              </div>
            </div>
          </CardContent>
        </Card>
      </section>

      <Card>
        <CardHeader>
          <CardTitle>All files (advanced)</CardTitle>
          <CardDescription>Technical workflow files and supporting outputs stay available here without crowding the search results.</CardDescription>
        </CardHeader>
        <CardContent>
          <details className="rounded-md border px-3 py-2">
            <summary className="cursor-pointer text-sm font-semibold">Show all files ({allArtifacts.length})</summary>
            <div className="table-scroll mt-3 rounded-lg border">
              <table className="w-full min-w-[900px] text-sm">
                <thead className="bg-secondary/65 text-left text-xs uppercase tracking-[0.08em] text-muted-foreground">
                  <tr>
                    <th className="px-3 py-3">Run</th>
                    <th className="px-3 py-3">Artifact</th>
                    <th className="px-3 py-3">Format</th>
                    <th className="px-3 py-3">Path</th>
                  </tr>
                </thead>
                <tbody>
                  {allArtifacts.map((artifact) => (
                    <tr key={artifact.id} className="border-t">
                      <td className="px-3 py-3">{artifact.run_name}</td>
                      <td className="px-3 py-3">
                        <div className="flex flex-wrap items-center gap-2">
                          <Badge variant="neutral">{artifact.artifact_type}</Badge>
                          {artifact.retained ? <Badge variant="success">Retained</Badge> : <Badge variant="warning">Dropped</Badge>}
                        </div>
                      </td>
                      <td className="px-3 py-3">{artifact.format || "-"}</td>
                      <td className="px-3 py-3"><div className="flex flex-wrap items-center gap-2">{fileLink(artifact.path, "break-all font-mono text-xs", projectId, sampleId)}<ArtifactPreviewButton artifactId={artifact.id} filename={displayFilename(artifact.path)} /></div></td>
                    </tr>
                  ))}
                  {!allArtifacts.length ? (
                    <tr>
                      <td className="px-3 py-4 text-muted-foreground" colSpan={4}>
                        No artifacts found for this sample yet.
                      </td>
                    </tr>
                  ) : null}
                </tbody>
              </table>
            </div>
          </details>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Acquisition And File Context</CardTitle>
          <CardDescription>Paths and identifiers for downstream analysis handoff.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3">
          {sampleRows.map((row) => (
            <div key={row.run.id} className="rounded-lg border bg-background/50 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 font-bold">
                  <FlaskConical className="h-4 w-4" />
                  {row.run.run_name}
                </div>
                <StatusBadge status={row.run.status} />
              </div>
              <div className="mt-2 grid gap-1 text-xs text-muted-foreground">
                <span>Expected: {row.run.expected_filename ? fileLink(row.run.expected_filename, "", projectId, sampleId) : "-"}</span>
                <span>Raw file: {row.raw_file?.filename ? fileLink(row.raw_file.filename, "", projectId, sampleId) : "missing"}</span>
              </div>
            </div>
          ))}
        </CardContent>
      </Card>
    </div>
  );
}

function LiveDiannLog({ job }: { job: ProcessingJob }) {
  const logQuery = useQuery({
    queryKey: queryKeys.processingJobLiveLog(job.id),
    queryFn: () => fetchProcessingJobLiveLog(job.id),
    refetchInterval: ["assigned", "running"].includes(job.status) ? 2_000 : false,
  });
  const logElement = useRef<HTMLPreElement>(null);

  useEffect(() => {
    const element = logElement.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [logQuery.data?.sequence]);

  return (
    <Card>
      <CardHeader>
        <CardTitle>{["assigned", "running"].includes(job.status) ? "Live DIA-NN log" : "DIA-NN log"}</CardTitle>
        <CardDescription>{job.run_name} · {job.node_name || "waiting for worker"} · job {job.id}</CardDescription>
      </CardHeader>
      <CardContent>
        {logQuery.isError ? (
          <div className="text-sm text-destructive">The live DIA-NN log is unavailable.</div>
        ) : (
          <pre ref={logElement} className="max-h-[32rem] min-h-32 overflow-auto rounded-md border bg-background p-3 font-mono text-xs leading-5 whitespace-pre-wrap break-words">
            {logQuery.data?.log || (
              job.status === "assigned"
                ? "Waiting for a processor to start DIA-NN…"
                : job.status === "failed"
                  ? "No live DIA-NN log was received for this attempt."
                  : "Waiting for DIA-NN log output…"
            )}
          </pre>
        )}
        {logQuery.data?.updated_at ? <div className="mt-2 text-right text-xs text-muted-foreground">Updated {formatDate(logQuery.data.updated_at)}</div> : null}
      </CardContent>
    </Card>
  );
}

function MetadataRow({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="flex min-w-0 items-start justify-between gap-3 border-b py-2 last:border-0">
      <span className="shrink-0 text-muted-foreground">{label}</span>
      <span className="min-w-0 flex-1 break-all text-right font-semibold">{value}</span>
    </div>
  );
}

function ResultLine({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-3 border-b py-2 last:border-0">
      <span className="text-muted-foreground">{label}</span>
      <span className="max-w-[70%] text-right font-mono text-xs">{value}</span>
    </div>
  );
}

function fileLink(value: string, className: string, projectId: number, sampleId: number) {
  if (!value || value === "-") return <span className={`break-all ${className}`.trim()}>-</span>;
  return <Link className={`break-all font-medium text-primary underline decoration-dotted underline-offset-4 hover:text-primary/80 ${className}`.trim()} to={`/projects/${projectId}/samples/${sampleId}`} title={value}>{displayFilename(value)}</Link>;
}

function displayFilename(value: string) {
  const basename = value.split(/[\\/]/).filter(Boolean).at(-1) ?? value;
  return basename
    .replace(/^(?:[a-f0-9]{64}|[a-f0-9]{32}|[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})[_-]/i, "")
    || basename;
}

function artifactLink(summary: RunSummary | undefined, artifactType: string, role: string | undefined, fallback: string | undefined, projectId: number, sampleId: number) {
  const artifact = (summary?.artifacts ?? []).find((item) => {
    if (item.artifact_type !== artifactType) return false;
    if (!role) return true;
    return item.metadata && typeof item.metadata === "object" && (item.metadata as Record<string, unknown>).role === role;
  });
  return artifact ? <span className="inline-flex flex-wrap items-center justify-end gap-2">{fileLink(artifact.path, "", projectId, sampleId)}<ArtifactPreviewButton artifactId={artifact.id} filename={displayFilename(artifact.path)} /></span> : fileLink(fallback ?? "-", "", projectId, sampleId);
}

function namedArtifactLink(summary: RunSummary | undefined, filenames: string[], projectId: number, sampleId: number) {
  const wanted = new Set(filenames.map((filename) => filename.toLowerCase()));
  const artifact = (summary?.artifacts ?? []).find((item) => wanted.has(displayFilename(item.path).toLowerCase()));
  return artifact ? <span className="inline-flex flex-wrap items-center justify-end gap-2">{fileLink(artifact.path, "", projectId, sampleId)}<ArtifactPreviewButton artifactId={artifact.id} filename={displayFilename(artifact.path)} /></span> : fileLink("-", "", projectId, sampleId);
}

function isResearchArtifact(path: string) {
  return researcherArtifactNames.has(displayFilename(path).toLowerCase());
}

function ArtifactPreviewButton({ artifactId, filename }: { artifactId: number; filename: string }) {
  const [open, setOpen] = useState(false);
  const [expandedPreviewColumn, setExpandedPreviewColumn] = useState<string | null>(null);
  const preview = useQuery({
    queryKey: ["processing-job-artifact-preview", artifactId],
    queryFn: () => getResource<ProcessingArtifactPreview>(`/processing-job-artifacts/${artifactId}/preview/`),
    enabled: open,
  });
  const extension = filename.split(".").at(-1)?.toLowerCase();
  if (!extension || !["log", "txt", "csv", "tsv", "pr", "pg", "parquet"].includes(extension)) return null;
  return <>
    <Button type="button" size="sm" variant="ghost" onClick={() => setOpen(true)}><Eye className="h-3.5 w-3.5" />Preview</Button>
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="max-h-[85vh] w-[min(1100px,calc(100vw-2rem))] overflow-hidden">
        <DialogHeader>
          <DialogTitle className="break-all font-mono text-sm">{filename}</DialogTitle>
          <DialogDescription>Showing the first 200 rows or 500 KB. Click a column heading to expand it; click again to collapse. Use the run report to review the surrounding processing context.</DialogDescription>
        </DialogHeader>
        <div className="max-h-[65vh] overflow-auto rounded border bg-background p-3">
          {preview.isLoading ? <div className="text-sm text-muted-foreground">Loading preview…</div> : null}
          {preview.isError ? <div className="text-sm text-destructive">This file could not be previewed.</div> : null}
          {preview.data?.content !== null && preview.data?.content !== undefined ? <pre className="whitespace-pre-wrap break-words font-mono text-xs leading-5">{preview.data.content}</pre> : null}
          {preview.data && preview.data.content === null ? (() => {
            const defaultColumnWidth = 160;
            const expandedColumnWidth = 384;
            const tableWidth = preview.data.columns.reduce(
              (width, column) => width + (column === expandedPreviewColumn ? expandedColumnWidth : defaultColumnWidth),
              0,
            );
            return <table className="table-fixed border-separate border-spacing-0 text-xs" style={{ width: tableWidth }}>
              <colgroup>{preview.data.columns.map((column) => <col key={column} style={{ width: column === expandedPreviewColumn ? expandedColumnWidth : defaultColumnWidth }} />)}</colgroup>
              <thead><tr>{preview.data.columns.map((column) => {
                const isExpanded = column === expandedPreviewColumn;
                return <th className="sticky top-0 z-10 border bg-secondary px-2 py-1 text-left" key={column}>
                  <button
                    type="button"
                    className="block w-full overflow-hidden text-ellipsis whitespace-nowrap rounded text-left font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    aria-label={`${isExpanded ? "Collapse" : "Expand"} ${column} column`}
                    aria-expanded={isExpanded}
                    title={`${isExpanded ? "Collapse" : "Expand"} ${column} column`}
                    onClick={() => setExpandedPreviewColumn(isExpanded ? null : column)}
                  >{column}</button>
                </th>;
              })}</tr></thead>
              <tbody>{preview.data.rows.map((row, index) => <tr className="border-t" key={index}>{preview.data!.columns.map((column) => {
                const value = String(row[column] ?? "");
                return <td className="border px-2 py-1 align-top" key={column}>
                  <div className={column === expandedPreviewColumn ? "whitespace-normal break-all" : "overflow-hidden text-ellipsis whitespace-nowrap"} title={value}>{value}</div>
                </td>;
              })}</tr>)}</tbody>
            </table>;
          })() : null}
          {preview.data?.truncated ? <p className="mt-3 text-xs text-muted-foreground">Preview is limited; the file contains more data.</p> : null}
        </div>
      </DialogContent>
    </Dialog>
  </>;
}

function RelativeStat({ label, value, projectValue }: { label: string; value: number; projectValue: number }) {
  const pct = projectValue > 0 ? Math.round((value / projectValue) * 100) : 0;
  return (
    <div className="grid gap-2 rounded-lg border bg-background/50 p-3">
      <div className="flex items-center justify-between gap-3 text-sm">
        <span className="font-bold">{label}</span>
        <span className="text-muted-foreground">{metric(value)} / {metric(projectValue)}</span>
      </div>
      <div className="h-2 rounded-full bg-muted">
        <div className="h-2 rounded-full bg-primary" style={{ width: `${Math.min(100, pct)}%` }} />
      </div>
      <div className="text-xs text-muted-foreground">{pct}% of project total</div>
    </div>
  );
}

function sumStats(rows: ProjectResearcherRun[]) {
  return rows.reduce(
    (sum, row) => ({
      protein_quant_count: sum.protein_quant_count + row.stats.protein_quant_count,
      peptide_quant_count: sum.peptide_quant_count + row.stats.peptide_quant_count,
      reported_protein_count: sum.reported_protein_count + row.stats.reported_protein_count,
      reported_peptide_count: sum.reported_peptide_count + row.stats.reported_peptide_count,
      reported_precursor_count: sum.reported_precursor_count + row.stats.reported_precursor_count,
      ms1_feature_count: sum.ms1_feature_count + row.stats.ms1_feature_count,
      ms2_spectra_count: sum.ms2_spectra_count + row.stats.ms2_spectra_count,
      indexed_ms1_spectra_count: sum.indexed_ms1_spectra_count + row.stats.indexed_ms1_spectra_count,
      indexed_ms2_spectra_count: sum.indexed_ms2_spectra_count + row.stats.indexed_ms2_spectra_count,
    }),
    {
      protein_quant_count: 0,
      peptide_quant_count: 0,
      reported_protein_count: 0,
      reported_peptide_count: 0,
      reported_precursor_count: 0,
      ms1_feature_count: 0,
      ms2_spectra_count: 0,
      indexed_ms1_spectra_count: 0,
      indexed_ms2_spectra_count: 0,
    },
  );
}

function metric(value: number) {
  return value ? numberFormat.format(value) : "-";
}

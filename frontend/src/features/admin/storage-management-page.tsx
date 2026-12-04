import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Archive, Check, Copy, HardDrive, RefreshCw, Server, ShieldAlert } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { MetricCard, PageHero } from "@/components/layout/page-section";
import { AdminTabs } from "@/features/admin/admin-tabs";
import { Breadcrumbs } from "@/components/ui/breadcrumb";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { StatusBadge } from "@/components/ui/status-badge";
import { fetchAdminStorage, fetchProjects, queryKeys } from "@/lib/api/queries";

const numberFormat = new Intl.NumberFormat();
const byteFormat = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 });

function bytes(value: number | null | undefined) {
  if (!value) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB", "PB"];
  let amount = value;
  let index = 0;
  while (amount >= 1024 && index < units.length - 1) {
    amount /= 1024;
    index += 1;
  }
  return `${byteFormat.format(amount)} ${units[index]}`;
}

function date(value: string | null) {
  return value ? new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date(value)) : "Not yet";
}

export default function StorageManagementPage() {
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const projectId = Number(searchParams.get("project")) || undefined;
  const [fileSearch, setFileSearch] = useState("");
  const [storageRole, setStorageRole] = useState<"archive" | "backup">("archive");
  const [hostPath, setHostPath] = useState("");
  const [containerPath, setContainerPath] = useState("");
  const [setupText, setSetupText] = useState("");
  const [copyState, setCopyState] = useState<"idle" | "copied" | "failed">("idle");

  const storageQuery = useQuery({ queryKey: queryKeys.adminStorage(projectId), queryFn: () => fetchAdminStorage(projectId) });
  const projectsQuery = useQuery({ queryKey: queryKeys.projects({ page_size: 200 }), queryFn: () => fetchProjects({ page_size: 200 }) });
  const storage = storageQuery.data;
  const archives = useMemo(() => {
    const search = fileSearch.trim().toLowerCase();
    return (storage?.archives.results ?? []).filter((item) => !search || `${item.filename} ${item.project_code} ${item.archive_path}`.toLowerCase().includes(search));
  }, [fileSearch, storage?.archives.results]);
  const archiveCount = Object.values(storage?.archives.counts_by_status ?? {}).reduce((total, count) => total + count, 0);
  const activeRoots = storage?.storage.filter((root) => root.role === "archive" || root.role === "backup") ?? [];
  const connectedNodes = storage?.remote_nodes.filter((node) => node.connected) ?? [];

  function prepareStorage() {
    const host = hostPath.trim().replace(/\/$/, "");
    const target = containerPath.trim().replace(/\/$/, "");
    const safePath = (value: string) => value.startsWith("/") && /^[A-Za-z0-9_./-]+$/.test(value) && !value.split("/").includes("..");
    if (!safePath(host) || !safePath(target) || host === "/" || target === "/") {
      setSetupText("Use absolute Unix paths with letters, numbers, dots, underscores, hyphens, and slashes, for example /srv/msconnect/archive-2 and /data/archive-2.");
      return;
    }
    const currentPaths = activeRoots.filter((root) => root.role === storageRole).map((root) => root.path);
    const envName = storageRole === "archive" ? "MSCONNECT_ARCHIVE_ROOTS" : "MSCONNECT_BACKUP_ROOTS";
    const mountLine = `      - ${host}:${target}`;
    setSetupText([
      `# Add the host mount to the archive-worker service in docker-compose.yml`,
      mountLine,
      `# Add or update this setting in .env`,
      `${envName}=${[...new Set([...currentPaths, target])].join(",")}`,
      `# Create the host directory and restart the worker after the device is mounted`,
      `sudo mkdir -p '${host}'`,
      `docker compose up -d --build archive-worker`,
    ].join("\n"));
    setCopyState("idle");
  }

  async function copySetup() {
    try {
      await navigator.clipboard.writeText(setupText);
      setCopyState("copied");
    } catch {
      setCopyState("failed");
    }
  }

  async function refreshStorage() {
    await queryClient.invalidateQueries({ queryKey: ["admin-storage"] });
  }

  return (
    <div className="space-y-5">
      <Breadcrumbs items={[{ label: "Administration", href: "/admin" }, { label: "Storage" }]} />
      <AdminTabs />
      <PageHero
        eyebrow="Storage administration"
        title="Storage & archives"
        description="Review server mounts, raw-file coverage, archive copies, project collections, and remote node connectivity. New files are picked up by the running archive worker after the server mount is configured."
        actions={<Button variant="secondary" onClick={() => void refreshStorage()} disabled={storageQuery.isFetching}><RefreshCw className={`h-4 w-4 ${storageQuery.isFetching ? "animate-spin" : ""}`} aria-hidden="true" />Refresh storage</Button>}
      />

      {storageQuery.isError ? <div role="alert" className="rounded-md border border-destructive/40 p-3 text-sm text-destructive">Could not load storage status: {storageQuery.error.message}</div> : null}
      {storageQuery.isLoading ? <p role="status" aria-live="polite" className="text-sm text-muted-foreground">Loading storage status…</p> : null}

      {storage ? <>
        <section aria-label="Storage summary" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <MetricCard label="Raw files" value={numberFormat.format(storage.files.count)} detail={`${bytes(storage.files.raw_size_bytes)} active raw footprint`} />
          <MetricCard label="Archive records" value={numberFormat.format(archiveCount)} detail={`${numberFormat.format(storage.archives.verified_copy_count)} verified physical copies`} />
          <MetricCard label="Remote nodes online" value={numberFormat.format(connectedNodes.length)} detail={`${numberFormat.format(storage.remote_nodes.length)} registered acquisition and processing nodes`} />
          <MetricCard label="Unmatched files" value={numberFormat.format(storage.files.unmatched)} detail="Raw files without a project run assignment" />
        </section>

        <section className="grid gap-4 xl:grid-cols-[minmax(0,1.5fr)_minmax(18rem,1fr)]">
          <Card>
            <CardHeader>
              <CardTitle>Server storage devices</CardTitle>
              <CardDescription>Capacity reflects the paths mounted inside the MSConnect server and archive worker containers.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              {storage.storage.map((root) => {
                const label = `${root.label} storage`;
                const pct = Math.min(100, Math.max(0, root.used_percent));
                return <article key={root.id} className="min-w-0 border-t pt-3 first:border-t-0 first:pt-0">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-2"><HardDrive className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" /><h3 className="font-semibold capitalize">{label}</h3><StatusBadge status={root.status} /></div>
                    <span className="tabular-nums text-sm text-muted-foreground">{root.exists ? `${root.used_percent.toFixed(1)}% used` : "Path unavailable"}</span>
                  </div>
                  <p className="mt-1 break-all font-mono text-xs text-muted-foreground">{root.path}</p>
                  <div className="mt-2 h-2 overflow-hidden rounded bg-muted" role="progressbar" aria-label={`${label} used capacity`} aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
                    <div className={`h-full ${root.status === "blocked" ? "bg-destructive" : root.status === "warning" ? "bg-amber-500" : "bg-primary"}`} style={{ width: `${pct}%` }} />
                  </div>
                  <p className="mt-1 text-xs text-muted-foreground">{root.exists ? `${bytes(root.free_bytes)} free of ${bytes(root.total_bytes)}` : "Check the host path and the Docker volume mount."}</p>
                </article>;
              })}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Remote collection nodes</CardTitle>
              <CardDescription>Heartbeat state for registered acquisition agents and processors. Archive hosts are not yet API agents.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              {storage.remote_nodes.length ? storage.remote_nodes.map((node) => <div key={`${node.kind}-${node.name}`} className="flex min-w-0 items-start justify-between gap-3 border-t pt-3 first:border-t-0 first:pt-0">
                <div className="min-w-0"><div className="flex items-center gap-2"><Server className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" /><span className="break-words font-medium">{node.name}</span></div><p className="mt-1 text-xs text-muted-foreground">{node.kind.replaceAll("_", " ")} · last seen {date(node.last_seen_at)}</p></div>
                <StatusBadge status={node.connected ? "connected" : "offline"} />
              </div>) : <p className="text-sm text-muted-foreground">No remote nodes are registered yet. <Link to="/admin/nodes" className="underline underline-offset-2">Manage nodes</Link></p>}
            </CardContent>
          </Card>
        </section>

        <Card>
          <CardHeader>
            <CardTitle>Add server storage</CardTitle>
              <CardDescription>Mount the device on the server, then add its bind mount and root setting below. New archive roots receive future archive jobs; adding a backup root fills in missing copies during later passes.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <label className="space-y-1 text-sm font-medium">Storage purpose<Select value={storageRole} onValueChange={(value) => setStorageRole(value as "archive" | "backup")}><SelectTrigger aria-label="Storage purpose"><SelectValue /></SelectTrigger><SelectContent><SelectItem value="archive">Archive destination</SelectItem><SelectItem value="backup">Backup copy</SelectItem></SelectContent></Select></label>
              <label className="space-y-1 text-sm font-medium">Mounted host path<Input name="storage-host-path" autoComplete="off" placeholder="/srv/msconnect/archive-2" value={hostPath} onChange={(event) => setHostPath(event.target.value)} /></label>
              <label className="space-y-1 text-sm font-medium">Container path<Input name="storage-container-path" autoComplete="off" placeholder="/data/archive-2" value={containerPath} onChange={(event) => setContainerPath(event.target.value)} /></label>
              <div className="flex items-end"><Button className="w-full" onClick={prepareStorage}>Prepare setup steps</Button></div>
            </div>
            <div className="flex items-start gap-2 rounded-md border bg-muted/40 p-3 text-sm text-muted-foreground"><ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" /><p>MSConnect cannot mount a physical drive from the web container. The server administrator must mount and permission the device on the host, then apply these Compose and environment changes. Mounted cold tiers work as filesystem roots; offline tape/cloud tiering is not implemented. Keep archive and backup roots on separate devices or sites for failure protection.</p></div>
            {setupText ? <div className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="text-sm font-semibold">Host setup</h3><Button size="sm" variant="secondary" onClick={() => void copySetup()}><Copy className="h-4 w-4" aria-hidden="true" />{copyState === "copied" ? "Copied" : "Copy setup"}</Button></div>
              <pre className="max-w-full overflow-x-auto rounded-md bg-muted p-3 text-xs leading-5"><code>{setupText}</code></pre>
              {copyState === "failed" ? <p role="status" aria-live="polite" className="text-xs text-destructive">Clipboard access failed. Select and copy the setup text.</p> : null}
            </div> : null}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div><CardTitle>Archive inventory</CardTitle><CardDescription>Latest 100 archive records. Copies show each configured destination and verification state.</CardDescription></div>
              <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row">
                <Select value={projectId ? String(projectId) : "all"} onValueChange={(value) => { const next = new URLSearchParams(searchParams); if (value === "all") next.delete("project"); else next.set("project", value); setSearchParams(next); }}>
                  <SelectTrigger className="w-full sm:w-56" aria-label="Filter archives by project"><SelectValue placeholder="All projects" /></SelectTrigger>
                  <SelectContent><SelectItem value="all">All projects</SelectItem>{(projectsQuery.data?.results ?? []).map((project) => <SelectItem key={project.id} value={String(project.id)}>{project.code} · {project.title}</SelectItem>)}</SelectContent>
                </Select>
                <Input aria-label="Search archive inventory" name="archive-search" autoComplete="off" placeholder="Search files or projects…" value={fileSearch} onChange={(event) => setFileSearch(event.target.value)} className="sm:w-60" />
              </div>
            </div>
          </CardHeader>
          <CardContent className="space-y-3">
            {storage.archives.truncated ? <p className="text-xs text-muted-foreground">Showing the newest 100 archive records. Narrow by project to inspect a collection.</p> : null}
            {archives.length ? archives.map((item) => <article key={item.id} className="grid min-w-0 gap-3 border-t pt-3 first:border-t-0 first:pt-0 md:grid-cols-[minmax(12rem,1.3fr)_minmax(10rem,0.8fr)_minmax(12rem,1fr)]">
              <div className="min-w-0"><div className="flex items-center gap-2"><Archive className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" /><h3 className="break-all font-medium">{item.filename}</h3></div><p className="mt-1 text-xs text-muted-foreground">{item.project_code} · raw {bytes(item.raw_size_bytes)} · archived {date(item.archived_at)}</p><p className="mt-1 break-all font-mono text-[11px] text-muted-foreground">{item.archive_path}</p></div>
              <div className="space-y-1"><StatusBadge status={item.status} /><p className="text-xs text-muted-foreground">ZIP {bytes(item.archive_size_bytes)} · restored {date(item.restored_at)}</p>{item.error_message ? <p className="break-words text-xs text-destructive">{item.error_message}</p> : null}</div>
              <div className="space-y-1">{item.copies.length ? item.copies.map((copy) => <div key={copy.id} className="flex min-w-0 items-center justify-between gap-2 text-xs"><span className="min-w-0 break-all"><span className="font-semibold capitalize">{copy.role}</span> · {copy.path}</span><StatusBadge status={copy.status} /></div>) : <p className="text-xs text-muted-foreground">No physical copies are recorded.</p>}</div>
            </article>) : <div className="rounded-md border border-dashed p-5 text-sm text-muted-foreground">{storageQuery.isFetching ? "Loading archive records…" : "No archive records match this project and search."}</div>}
            <div className="flex flex-wrap gap-2 border-t pt-3">
              <Button variant="secondary" size="sm" onClick={() => { setSetupText("docker compose up -d archive-worker\ndocker compose exec web python manage.py verify_archives --restore-test --limit 100"); setCopyState("idle"); }}><Check className="h-4 w-4" aria-hidden="true" />Show archive start & verification commands</Button>
              {setupText.startsWith("docker compose") ? <Button size="sm" variant="secondary" onClick={() => void copySetup()}><Copy className="h-4 w-4" aria-hidden="true" />{copyState === "copied" ? "Copied" : "Copy commands"}</Button> : null}
            </div>
          </CardContent>
        </Card>
      </> : null}
    </div>
  );
}

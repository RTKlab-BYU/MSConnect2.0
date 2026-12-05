import { useMutation, useQuery } from "@tanstack/react-query";
import { Check, Copy, KeyRound, Plus, RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";

import { PageHero } from "@/components/layout/page-section";
import { Breadcrumbs } from "@/components/ui/breadcrumb";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { AdminTabs } from "@/features/admin/admin-tabs";
import { createProvisionedAgent, deleteProvisionedAgent, fetchAgentProvisioning, fetchInstruments, queryKeys } from "@/lib/api/queries";
import { queryClient } from "@/lib/api/query-client";
import type { AgentProvisioningCreated, ProvisionedAgent } from "@/lib/api/queries";
import ProcessingAdminPage from "@/features/processing/processing-admin-page";

export default function AgentProvisioningPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const view = searchParams.get("view") === "compute" ? "compute" : "setup";
  const [createOpen, setCreateOpen] = useState(false);
  const [role, setRole] = useState<"acquisition_agent" | "processor">("acquisition_agent");
  const [processorRuntime, setProcessorRuntime] = useState<"docker" | "host">("docker");
  const [name, setName] = useState("");
  const [apiUrl, setApiUrl] = useState(`${window.location.origin}/api`);
  const [engine, setEngine] = useState("diann");
  const [instrumentId, setInstrumentId] = useState("");
  const [acquisitionSourceRoot, setAcquisitionSourceRoot] = useState("D:\\data");
  const [rawRoot, setRawRoot] = useState("/mnt/msconnect/raw");
  const [resultsRoot, setResultsRoot] = useState("/mnt/msconnect/results");
  const [sharedRoot, setSharedRoot] = useState("/mnt/msconnect/shared");
  const [sambaServer, setSambaServer] = useState("");
  const [rawShare, setRawShare] = useState("msconnect-raw");
  const [resultsShare, setResultsShare] = useState("msconnect-results");
  const [sharedShare, setSharedShare] = useState("msconnect-shared");
  const [created, setCreated] = useState<AgentProvisioningCreated | null>(null);
  const [copied, setCopied] = useState<"key" | "setup" | null>(null);
  const [copyError, setCopyError] = useState("");
  const agentsQuery = useQuery({ queryKey: ["agent-provisioning"], queryFn: fetchAgentProvisioning });
  const instrumentsQuery = useQuery({ queryKey: ["instruments", { page: 1, page_size: 500 }], queryFn: () => fetchInstruments({ page: 1, page_size: 500 }) });
  const instruments = (instrumentsQuery.data?.results ?? []).filter((item) => item.active && ["ms", "lcms"].includes(item.instrument_type));
  const createMutation = useMutation({
    mutationFn: () => createProvisionedAgent(role === "acquisition_agent"
      ? { role, name: name.trim(), api_url: apiUrl.trim(), ms_instrument: Number(instrumentId), source_root: acquisitionSourceRoot.trim(), spool_root: "C:\\MSConnect2\\spool" }
      : {
        role,
        name: name.trim(),
        api_url: apiUrl.trim(),
        engine,
        runtime: processorRuntime,
        raw_root: rawRoot.trim(),
        results_root: resultsRoot.trim(),
        shared_root: sharedRoot.trim(),
        ...(processorRuntime === "host" ? {
          samba_server: sambaServer.trim(),
          raw_share: rawShare.trim(),
          results_share: resultsShare.trim(),
          shared_share: sharedShare.trim(),
        } : {}),
      }),
    onSuccess: (value) => { setCreated(value); void agentsQuery.refetch(); },
  });
  const deleteMutation = useMutation({
    mutationFn: ({ role: targetRole, id }: { role: "acquisition_agent" | "processor"; id: number }) => deleteProvisionedAgent(targetRole, id),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["agent-provisioning"] }),
        queryClient.invalidateQueries({ queryKey: queryKeys.processingNodes() }),
      ]);
    },
  });
  const resetForm = () => { setCreated(null); setCopied(null); setCopyError(""); setName(""); setCreateOpen(false); };
  const copyValue = async (value: string, target: "key" | "setup") => {
    setCopyError("");
    const didCopy = await copyText(value);
    if (!didCopy) {
      setCopied(null);
      setCopyError("Your browser blocked clipboard access. Select the key or setup text and press Ctrl+C (or Command+C on Mac).");
      return;
    }
    setCopied(target);
    window.setTimeout(() => setCopied((current) => current === target ? null : current), 1600);
  };

  return <div className="grid min-w-0 gap-4">
    <Breadcrumbs items={[{ label: "Administration", href: "/admin" }, { label: "Nodes & compute" }, ...(view === "compute" ? [{ label: "Compute" }] : [])]} />
    <PageHero eyebrow="Machine access" title="Nodes & compute" description="Set up acquisition agents and processor computers, monitor their health, and manage processing capacity." actions={<><Button variant="secondary" onClick={() => void agentsQuery.refetch()}><RefreshCw className="h-4 w-4" />Refresh</Button><Button onClick={() => { setSearchParams({ view: "setup" }); setCreateOpen(true); }}><Plus className="h-4 w-4" />Add a new node</Button></>} />
    <AdminTabs />

    <nav aria-label="Nodes and compute sections" className="flex w-fit gap-1 border-b">
      <button type="button" aria-current={view === "setup" ? "page" : undefined} onClick={() => setSearchParams({ view: "setup" })} className={`px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${view === "setup" ? "border-b-2 border-primary font-semibold" : "text-muted-foreground hover:text-foreground"}`}>Node setup</button>
      <button type="button" aria-current={view === "compute" ? "page" : undefined} onClick={() => setSearchParams({ view: "compute", type: searchParams.get("type") || "processor" })} className={`px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${view === "compute" ? "border-b-2 border-primary font-semibold" : "text-muted-foreground hover:text-foreground"}`}>Compute controls</button>
    </nav>

    {view === "compute" ? <ProcessingAdminPage embedded /> : <>
    {created ? <ProvisioningSteps created={created} copied={copied} copyError={copyError} onCopy={copyValue} onClose={resetForm} /> : createOpen ? <Card>
      <CardHeader><CardTitle>Add a computer</CardTitle><CardDescription>Choose Acquisition agent for instrument data intake or Processor for analysis work.</CardDescription></CardHeader>
      <CardContent className="grid gap-4">
        <div className="grid gap-3 md:grid-cols-2">
          <label className="grid gap-1 text-sm font-medium">Computer type<select className="h-10 rounded-md border border-input bg-background px-3" value={role} onChange={(event) => setRole(event.target.value as "acquisition_agent" | "processor")}><option value="acquisition_agent">Acquisition agent · instrument data intake</option><option value="processor">Processor · analysis compute</option></select></label>
          <label className="grid gap-1 text-sm font-medium">Computer name<Input value={name} onChange={(event) => setName(event.target.value)} placeholder={role === "acquisition_agent" ? "ms-acquisition-01" : "diann-wsl-01"} autoComplete="off" /></label>
          <label className="grid gap-1 text-sm font-medium md:col-span-2">MSConnect server API address<Input value={apiUrl} onChange={(event) => setApiUrl(event.target.value)} placeholder="https://msconnect.example.org/api" autoComplete="url" /><span className="text-xs font-normal text-muted-foreground">Defaults to this page’s address. Override it when the node needs a different reachable address, such as http://10.55.69.67:8083/api.</span></label>
          {role === "acquisition_agent" ? <>
            <label className="grid gap-1 text-sm font-medium">Mass spectrometer assigned to this computer<select className="h-10 rounded-md border border-input bg-background px-3" value={instrumentId} onChange={(event) => setInstrumentId(event.target.value)}><option value="">Select a mass spectrometer</option>{instruments.map((item) => <option key={item.id} value={item.id}>{item.nickname} · {item.manufacturer} {item.model}</option>)}</select></label>
            <label className="grid gap-1 text-sm font-medium">Default acquisition data folder<Input value={acquisitionSourceRoot} onChange={(event) => setAcquisitionSourceRoot(event.target.value)} placeholder="D:\\data" /><span className="text-xs font-normal text-muted-foreground">Worklist paths can point anywhere the computer can read, including another drive or a temporary volume. This is only the fallback folder.</span></label>
            <p className="text-sm text-muted-foreground">The acquisition agent is assigned to this mass spectrometer. LC setup and method details are experiment metadata and belong on the worklist.</p>
          </> : <>
            <p className="text-sm text-muted-foreground md:col-span-2">Choose Docker for the pinned container. Choose Native WSL2 to use DiaNN installations already on the Windows computer. Both modes read inputs and write results through server shares mounted inside WSL.</p>
            <label className="grid gap-1 text-sm font-medium">Processor runtime<select className="h-10 rounded-md border border-input bg-background px-3" value={processorRuntime} onChange={(event) => setProcessorRuntime(event.target.value as "docker" | "host")}><option value="docker">Docker · DIA-NN 2.7</option><option value="host">Native WSL2 · installed versions</option></select></label>
            <label className="grid gap-1 text-sm font-medium">Processor engine<select className="h-10 rounded-md border border-input bg-background px-3" value={engine} onChange={(event) => setEngine(event.target.value)}><option value="diann">DIA-NN with Nextflow</option></select></label>
            <div className="hidden md:block" />
            <label className="grid gap-1 text-sm font-medium">WSL mount point for raw files<Input value={rawRoot} onChange={(event) => setRawRoot(event.target.value)} /></label>
            <label className="grid gap-1 text-sm font-medium">WSL mount point for results<Input value={resultsRoot} onChange={(event) => setResultsRoot(event.target.value)} /></label>
            <label className="grid gap-1 text-sm font-medium md:col-span-2">WSL mount point for references and workflow<Input value={sharedRoot} onChange={(event) => setSharedRoot(event.target.value)} /></label>
            {processorRuntime === "host" ? <>
              <div className="md:col-span-2 rounded-md border bg-muted/40 p-3 text-sm">
                <h3 className="font-semibold">Connect the Windows Processor to the Server’s Samba Shares</h3>
                <p className="mt-1 text-muted-foreground">The generated setup prompts for an SMB account, stores it in a root-only credentials file, adds persistent WSL CIFS mounts, and checks that raw/references are readable and results are writable. Allow SMB over TCP 445 from this computer to the Samba server. If no DiaNN CLI is found, setup downloads the official 2.7.0 Academia installer, verifies its SHA-256, and may ask for Windows administrator approval to install it.</p>
              </div>
              <label className="grid gap-1 text-sm font-medium md:col-span-2">Samba server DNS name or IP<Input value={sambaServer} onChange={(event) => setSambaServer(event.target.value)} placeholder="msconnect-server.tailnet-name.ts.net" autoComplete="off" /><span className="text-xs font-normal text-muted-foreground">Use a host reachable from WSL, such as the server’s Tailscale IP or MagicDNS name.</span></label>
              <label className="grid gap-1 text-sm font-medium">Raw share name<Input value={rawShare} onChange={(event) => setRawShare(event.target.value)} autoComplete="off" /></label>
              <label className="grid gap-1 text-sm font-medium">Results share name<Input value={resultsShare} onChange={(event) => setResultsShare(event.target.value)} autoComplete="off" /></label>
              <label className="grid gap-1 text-sm font-medium md:col-span-2">Shared references and workflow share name<Input value={sharedShare} onChange={(event) => setSharedShare(event.target.value)} autoComplete="off" /></label>
            </> : null}
          </>}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Button disabled={!name.trim() || (role === "acquisition_agent" && !instrumentId) || (role === "processor" && processorRuntime === "host" && !sambaServer.trim()) || createMutation.isPending} onClick={() => createMutation.mutate()}><KeyRound className="h-4 w-4" />{createMutation.isPending ? "Creating…" : "Create node and key"}</Button>
          <Button type="button" variant="ghost" onClick={() => setCreateOpen(false)}>Cancel</Button>
          <span className="text-xs text-muted-foreground">The new key is shown once. Copy it into the target computer’s local environment.</span>
        </div>
        {createMutation.error instanceof Error ? <p role="alert" className="text-sm text-destructive">{createMutation.error.message}</p> : null}
      </CardContent>
    </Card> : null}

    {!created && !createOpen ? <Card>
      <CardHeader><CardTitle>Registered computers</CardTitle><CardDescription>Provisioning status and latest check-in for each acquisition agent and processor.</CardDescription></CardHeader>
      <CardContent className="grid gap-5">
        {agentsQuery.isError ? <p role="alert" className="text-sm text-destructive">Could not load registered computers: {agentsQuery.error.message}</p> : null}
        {deleteMutation.error instanceof Error ? <p role="alert" className="text-sm text-destructive">Could not delete node: {deleteMutation.error.message}</p> : null}
        <AgentList title="Acquisition agents" icon="acquisition_agent" agents={agentsQuery.data?.acquisition_agents ?? agentsQuery.data?.watchers ?? []} busy={deleteMutation.isPending} onDelete={(agent) => { if (window.confirm(`Delete ${agent.name}? Its registered routes will also be removed.`)) deleteMutation.mutate({ role: "acquisition_agent", id: agent.id }); }} />
        <AgentList title="Processors" icon="processor" agents={agentsQuery.data?.processors ?? []} busy={deleteMutation.isPending} onDelete={(agent) => { if (window.confirm(`Delete ${agent.name}? Its node record and event history will be removed.`)) deleteMutation.mutate({ role: "processor", id: agent.id }); }} />
      </CardContent>
    </Card> : null}
    </>}
  </div>;
}

function ProvisioningSteps({ created, copied, copyError, onCopy, onClose }: { created: AgentProvisioningCreated; copied: "key" | "setup" | null; copyError: string; onCopy: (value: string, target: "key" | "setup") => void; onClose: () => void }) {
  const isProcessor = created.role === "processor";
  const isNativeDiann = isProcessor && created.instructions.runtime === "host";
  const commandTitle = isNativeDiann ? "Native processor setup · Ubuntu on WSL2" : isProcessor ? "Docker setup block · Ubuntu on WSL2" : "PowerShell setup block · MS acquisition computer";
  return <Card>
    <CardHeader><CardTitle>Set up {created.name}</CardTitle><CardDescription>{isProcessor
      ? isNativeDiann
        ? "On the Processor computer, open Ubuntu (WSL2). Copy the setup block below into the terminal. It configures the Samba mounts, installs Nextflow and the MSConnect agent, then securely prompts for the SMB password and one-time processor key. It reports DiaNN versions to this server and installs verified 2.7.0 Academia if none is found."
        : "On the Processor computer, open Ubuntu (WSL2). Copy the Bash block below and paste it into the terminal. When it asks for the key, copy the key from this page, paste it into the terminal, and press Enter. The script checks the connection and starts the Processor."
      : "On the mass spectrometer acquisition computer, open PowerShell. Copy the PowerShell block below and paste it into the window. When it asks for the key, copy the key from this page, paste it into PowerShell, and press Enter. The script checks the connection and starts the acquisition agent."}</CardDescription></CardHeader>
    <CardContent className="grid gap-4">
      <div className="grid gap-3 md:grid-cols-[1fr_auto] md:items-end">
        <div className="min-w-0"><div className="text-xs font-bold uppercase text-muted-foreground">One-time node key</div><code className="mt-1 block break-all rounded-md bg-muted p-3 text-sm">{created.token}</code></div>
        <Button variant="secondary" onClick={() => onCopy(created.token, "key")}>{copied === "key" ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}{copied === "key" ? "Copied" : "Copy key"}</Button>
      </div>
      <p className="text-sm text-warning">The key is shown once and is stored only as a hash. Keep this page open until you have pasted it into the setup prompt.</p>
      {isNativeDiann ? <SambaMountWalkthrough samba={created.instructions.samba} /> : null}
      <InstructionBlock title={commandTitle} value={created.instructions.install_and_check} copied={copied === "setup"} onCopy={() => onCopy(created.instructions.install_and_check, "setup")} />
      {copyError ? <p role="alert" aria-live="assertive" className="text-sm text-destructive">{copyError}</p> : null}
      <div className="rounded-md border bg-secondary/20 p-3 text-sm text-muted-foreground">{isNativeDiann ? "The key is active now. The setup block saves the Samba mounts and reports installed DiaNN versions. Add approved WSL executable paths to the shared version catalog before starting the hidden processor task." : "The key is active now. The setup block runs a connection check automatically; keep the acquisition agent PowerShell window open, or wait for the Processor setup to report that its service started."}</div>
      <Button variant="secondary" className="w-fit" onClick={onClose}>Return to Nodes & compute</Button>
    </CardContent>
  </Card>;
}

function InstructionBlock({ title, value, copied, onCopy }: { title: string; value: string; copied: boolean; onCopy: () => void }) {
  return <section className="grid min-w-0 gap-2"><div className="flex flex-wrap items-center justify-between gap-2"><h3 className="text-sm font-semibold">{title}</h3><Button size="sm" variant="secondary" onClick={onCopy}>{copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}{copied ? "Copied" : "Copy setup block"}</Button></div><pre className="max-h-96 overflow-auto whitespace-pre-wrap break-all rounded-md bg-slate-950 p-4 text-xs leading-5 text-slate-100"><code>{value}</code></pre></section>;
}

function SambaMountWalkthrough({ samba }: { samba: NonNullable<AgentProvisioningCreated["instructions"]["samba"]> | undefined }) {
  if (!samba) return null;
  const shareBlock = (key: "raw" | "results" | "shared", backingPath: string) => `[${samba.shares[key]}]\n  path = ${backingPath}\n  browseable = no\n  valid users = @msconnect-processors\n  read only = ${key !== "results" ? "yes" : "no"}\n  create mask = 0660\n  directory mask = 0770`;
  return <details className="rounded-md border bg-muted/30 p-3">
    <summary className="cursor-pointer font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">Samba Server Setup and WSL Mount Walkthrough</summary>
    <div className="mt-3 grid gap-4 text-sm">
      <ol className="ml-5 list-decimal space-y-2 text-muted-foreground">
        <li>On the Samba server, map these share names to the deployment’s actual raw, results, and shared-reference directories. Replace the example backing paths below.</li>
        <li>Use an existing SMB service account or create one with read access to raw/shared and write access to results. Ensure it has the same filesystem permissions; the example commands below create a dedicated local account and reload Samba.</li>
        <li>Allow TCP 445 only from the processor machines over the site network or tailnet. The processor setup prompts for the SMB username/password; it stores them in <code>/etc/samba/msconnect-credentials</code> owned by root with mode <code>0600</code>.</li>
        <li>The generated WSL setup writes persistent CIFS entries in <code>/etc/fstab</code>, mounts raw/shared read-only and results read/write, then checks readability and result write access. Keep these WSL paths identical to the paths used by the server.</li>
      </ol>
      <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-all rounded-md bg-slate-950 p-3 text-xs leading-5 text-slate-100"><code>{[
        shareBlock("raw", "/replace/with/server/raw-storage"),
        shareBlock("results", "/replace/with/server/results"),
        shareBlock("shared", "/replace/with/server/shared"),
      ].join("\n\n")}</code></pre>
      <pre className="overflow-auto whitespace-pre-wrap break-all rounded-md bg-slate-950 p-3 text-xs leading-5 text-slate-100"><code>{"sudo groupadd --system msconnect-processors\nsudo useradd --system --no-create-home --shell /usr/sbin/nologin --gid msconnect-processors msconnect-processor\nsudo smbpasswd -a msconnect-processor\nsudo systemctl reload smbd"}</code></pre>
      <p className="text-xs text-muted-foreground">The results share must be writable by the SMB account so Nextflow outputs, reports, logs, and manifests remain visible to the server for import.</p>
    </div>
  </details>;
}

function AgentList({ title, agents, icon, busy, onDelete }: { title: string; agents: ProvisionedAgent[]; icon: "acquisition_agent" | "processor"; busy: boolean; onDelete: (agent: ProvisionedAgent) => void }) {
  return <section className="grid gap-2"><h3 className="text-sm font-semibold">{title}</h3>{agents.length ? agents.map((agent) => <div key={`${icon}-${agent.id}`} className="grid min-w-0 gap-2 border-t py-2 sm:grid-cols-[minmax(0,1fr)_130px_180px_auto] sm:items-center"><div className="min-w-0"><div className="break-words font-medium">{agent.name}</div><div className="text-xs text-muted-foreground">{agent.node_type || (agent.active ? "Acquisition agent active" : "Acquisition agent inactive")}</div></div><span className={agent.provisioning_status === "ready" ? "text-sm font-medium text-success" : "text-sm font-medium text-warning"}>{agent.provisioning_status === "ready" ? "Ready" : "Setup pending"}</span><span className="text-xs text-muted-foreground">Last seen {formatAgentDate(agent.last_seen_at || agent.last_heartbeat_at)}</span><Button type="button" variant="destructive" size="sm" disabled={busy} onClick={() => onDelete(agent)}><Trash2 className="h-3.5 w-3.5" />Delete</Button></div>) : <div className="border border-dashed p-3 text-sm text-muted-foreground">No {title.toLowerCase()} registered.</div>}</section>;
}

function formatAgentDate(value?: string | null) {
  if (!value) return "never";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "never" : date.toLocaleString();
}

async function copyText(value: string) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(value);
      return true;
    }
  } catch {
    // Clipboard API is unavailable on plain HTTP origins in many browsers.
  }

  let fallback: HTMLTextAreaElement | null = null;
  try {
    fallback = document.createElement("textarea");
    fallback.value = value;
    fallback.setAttribute("readonly", "");
    fallback.style.position = "fixed";
    fallback.style.top = "0";
    fallback.style.left = "-9999px";
    document.body.appendChild(fallback);
    fallback.focus();
    fallback.select();
    fallback.setSelectionRange(0, value.length);
    return document.execCommand("copy");
  } catch {
    return false;
  } finally {
    fallback?.remove();
  }
}

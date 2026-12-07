import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { AdminTabs } from "@/features/admin/admin-tabs";
import {
  fetchAdminRuntimeSettings,
  fetchDeploymentSettings,
  fetchProcessingPipelines,
  fetchReferenceAssets,
  setReferenceAssetActive,
  queryKeys,
  sendNotificationTest,
  updateDeploymentSettings,
} from "@/lib/api/queries";

function objectValue(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value) ? value as Record<string, unknown> : {};
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return <label className="grid gap-1.5 text-sm font-medium"><span>{label}</span>{children}</label>;
}

const defaultPresetTemplate = {
  report: "diann-report.parquet",
  q_value: 0.01,
  matrices: true,
  individual_reports: false,
  individual_mass_acc: true,
  individual_windows: true,
  generate_speclib: false,
  fasta_search: false,
  out_library: "",
  options: ["--met-excision", "--cut", "K*,R*", "--missed-cleavages", "1", "--unimod4", "--rt-profiling"],
};

const defaultQcHyePreset = {
  ...defaultPresetTemplate,
  threads: 10,
  fasta: "/data/shared/reference-assets/diann-presets/fasta/HYE_Apr_2024_uniprot-reviewed.fasta",
  library: "/data/shared/reference-assets/diann-presets/speclib/report-lib_HYE.speclib",
  generate_speclib: false,
  fasta_search: true,
  options: [
    "--verbose", "1", "--min-fr-mz", "200", "--max-fr-mz", "1800", "--met-excision",
    "--min-pep-len", "7", "--max-pep-len", "30", "--min-pr-mz", "300", "--max-pr-mz", "1800",
    "--min-pr-charge", "1", "--max-pr-charge", "4", "--cut", "K*,R*", "--missed-cleavages", "1",
    "--unimod4", "--relaxed-prot-inf", "--rt-profiling",
  ],
};

function defaultGlobalDiannPresets() {
  return { real_sample: defaultPresetTemplate, qc_hye: defaultQcHyePreset, blank: defaultPresetTemplate, library: defaultPresetTemplate };
}

export default function AdminGlobalSettingsPage() {
  const queryClient = useQueryClient();
  const runtimeQuery = useQuery({ queryKey: queryKeys.adminRuntimeSettings(), queryFn: fetchAdminRuntimeSettings });
  const deploymentQuery = useQuery({ queryKey: queryKeys.deploymentSettings(), queryFn: fetchDeploymentSettings });
  const pipelinesQuery = useQuery({ queryKey: queryKeys.processingPipelines({ page: 1, page_size: 500 }), queryFn: () => fetchProcessingPipelines({ page: 1, page_size: 500 }) });
  const referenceAssetsQuery = useQuery({ queryKey: ["reference-assets", { page: 1, page_size: 500 }], queryFn: () => fetchReferenceAssets({ page: 1, page_size: 500 }) });
  const [defaultPresetsText, setDefaultPresetsText] = useState(JSON.stringify(defaultGlobalDiannPresets(), null, 2));
  const [qcPresetSettings, setQcPresetSettings] = useState<Record<string, unknown>>({ ...defaultQcHyePreset });
  const [prtcPipeline, setPrtcPipeline] = useState("");
  const [targetedPipeline, setTargetedPipeline] = useState("");
  const [primaryLabName, setPrimaryLabName] = useState("");
  const [recipients, setRecipients] = useState("");
  const [cooldown, setCooldown] = useState("3600");
  const [acquisitionExtensions, setAcquisitionExtensions] = useState(".raw, .mzML, .mzXML, .wiff, .scan, .d");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  const deployment = deploymentQuery.data;
  const metadata = objectValue(deployment?.metadata);
  const diann = objectValue(metadata.diann);
  const pipelines = useMemo(() => (pipelinesQuery.data?.results ?? []).filter((pipeline) => objectValue(pipeline.parameters).engine === "skyline" || pipeline.name.toLowerCase().includes("skyline")), [pipelinesQuery.data?.results]);

  useEffect(() => {
    const storedMetadata = objectValue(deployment?.metadata);
    const storedDiann = objectValue(storedMetadata.diann);
    const storedNotifications = objectValue(storedMetadata.notifications);
    const storedIdentity = objectValue(storedMetadata.instance_identity);
    const storedExtensions = storedMetadata.allowed_acquisition_extensions;
    setAcquisitionExtensions(Array.isArray(storedExtensions) ? storedExtensions.join(", ") : ".raw, .mzML, .mzXML, .wiff, .scan, .d");
    const savedPresets = objectValue(storedDiann.sample_type_presets);
    setDefaultPresetsText(JSON.stringify({
      ...(Object.keys(savedPresets).length ? savedPresets : defaultGlobalDiannPresets()),
      qc_hye: { ...defaultQcHyePreset, ...objectValue(savedPresets.qc_hye) },
    }, null, 2));
    setQcPresetSettings({ ...defaultQcHyePreset, ...objectValue(savedPresets.qc_hye) });
    setPrtcPipeline(deployment?.prtc_skyline_pipeline ? String(deployment.prtc_skyline_pipeline) : "");
    setTargetedPipeline(deployment?.targeted_skyline_pipeline ? String(deployment.targeted_skyline_pipeline) : "");
    setPrimaryLabName(String(storedIdentity.primary_lab_name ?? ""));
    setRecipients(Array.isArray(storedNotifications.recipients) ? storedNotifications.recipients.join(", ") : "");
    setCooldown(String(storedNotifications.cooldown_seconds ?? 3600));
  }, [deployment]);

  const saveMutation = useMutation({
    mutationFn: () => {
      const presets = objectValue(JSON.parse(defaultPresetsText));
      return updateDeploymentSettings({
        prtc_skyline_pipeline: prtcPipeline ? Number(prtcPipeline) : null,
        targeted_skyline_pipeline: targetedPipeline ? Number(targetedPipeline) : null,
        metadata: {
          ...metadata,
          diann: { ...diann, sample_type_presets: { ...presets, qc_hye: qcPresetSettings } },
          instance_identity: { ...objectValue(metadata.instance_identity), primary_lab_name: primaryLabName.trim() },
          notifications: { recipients: recipients.split(",").map((email) => email.trim()).filter(Boolean), cooldown_seconds: Number(cooldown) || 3600 },
          allowed_acquisition_extensions: acquisitionExtensions.split(",").map((extension) => extension.trim().toLowerCase()).filter(Boolean),
        },
      });
    },
    onSuccess: async () => {
      setNotice("Global settings saved.");
      setError("");
      await queryClient.invalidateQueries({ queryKey: queryKeys.deploymentSettings() });
      await queryClient.invalidateQueries({ queryKey: queryKeys.currentUser() });
    },
    onError: (reason) => { setError(reason instanceof Error ? reason.message : "Could not save global settings."); setNotice(""); },
  });
  const saveQcPresetMutation = useMutation({
    mutationFn: () => {
      let presets: Record<string, unknown>;
      try {
        presets = objectValue(JSON.parse(defaultPresetsText));
      } catch {
        throw new Error("Advanced global presets JSON must be valid before saving the QC / HYE preset.");
      }
      const nextPresets = { ...presets, qc_hye: qcPresetSettings };
      return updateDeploymentSettings({
        prtc_skyline_pipeline: prtcPipeline ? Number(prtcPipeline) : null,
        targeted_skyline_pipeline: targetedPipeline ? Number(targetedPipeline) : null,
        metadata: { ...metadata, diann: { ...diann, sample_type_presets: nextPresets } },
      });
    },
    onSuccess: async (saved) => {
      setDefaultPresetsText(JSON.stringify(objectValue(objectValue(saved.metadata).diann).sample_type_presets, null, 2));
      setNotice("Locked QC / HYE DIA-NN preset saved.");
      setError("");
      await queryClient.invalidateQueries({ queryKey: queryKeys.deploymentSettings() });
    },
    onError: (reason) => { setError(reason instanceof Error ? reason.message : "Could not save the QC / HYE preset."); setNotice(""); },
  });
  const testMutation = useMutation({
    mutationFn: sendNotificationTest,
    onSuccess: (result) => { setNotice(result.detail); setError(""); },
    onError: (reason) => { setError(reason instanceof Error ? reason.message : "Test email failed. Check SMTP and notification recipients."); setNotice(""); },
  });

  const runtime = runtimeQuery.data;
  const mail = runtime?.email;
  const qcThreadsValid = Number.isInteger(Number(qcPresetSettings.threads)) && Number(qcPresetSettings.threads) >= 1 && Number(qcPresetSettings.threads) <= 128;
  const qcOptions = Array.isArray(qcPresetSettings.options) ? qcPresetSettings.options.map(String) : [];
  const missedCleavagesIndex = qcOptions.indexOf("--missed-cleavages");
  const missedCleavages = missedCleavagesIndex >= 0 ? qcOptions[missedCleavagesIndex + 1] ?? "1" : "1";
  function updateQcOption(option: string, enabled: boolean) {
    setQcPresetSettings((current) => {
      const options = Array.isArray(current.options) ? current.options.map(String) : [];
      const nextOptions = options.filter((item) => item !== option);
      if (enabled) nextOptions.push(option);
      return { ...current, options: nextOptions };
    });
  }
  function updateMissedCleavages(value: string) {
    setQcPresetSettings((current) => {
      const options = Array.isArray(current.options) ? current.options.map(String) : [];
      const index = options.indexOf("--missed-cleavages");
      if (index < 0) options.push("--missed-cleavages", value);
      else options[index + 1] = value;
      return { ...current, options };
    });
  }
  const localRelayDefault = Boolean(mail && ["localhost", "127.0.0.1"].includes(mail.host.toLowerCase()) && mail.port === 25);
  const mailStatus = !mail?.host_configured || !mail.from_email || !mail.backend.toLowerCase().includes("smtp")
    ? "Needs configuration"
    : localRelayDefault ? "Local relay default · verify delivery" : "Settings loaded · send a test";

  return (
    <div className="mx-auto grid w-full max-w-6xl gap-5">
      <header>
        <p className="text-xs font-semibold uppercase tracking-[0.16em] text-muted-foreground">Administration</p>
        <h1 className="mt-1 text-2xl font-semibold tracking-tight">Global settings</h1>
        <p className="mt-1 max-w-3xl text-sm text-muted-foreground">Site-wide defaults and mail delivery. These controls affect the whole MSConnect instance, not one project.</p>
      </header>
      <AdminTabs />
      {error ? <div role="alert" className="break-words rounded-md border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">{error}</div> : null}
      {notice ? <div role="status" aria-live="polite" className="rounded-md border bg-secondary/40 px-4 py-3 text-sm">{notice}</div> : null}

      <Card>
        <CardHeader><CardTitle>Email delivery</CardTitle><CardDescription>Mail settings support notifications and existing verification flows. Admin-created account setup uses a shareable link and does not send email.</CardDescription></CardHeader>
        <CardContent className="grid gap-5 lg:grid-cols-[1fr_1fr]">
          {runtimeQuery.isLoading ? <p className="text-sm text-muted-foreground">Checking server configuration…</p> : runtimeQuery.isError ? <p role="alert" className="text-sm text-destructive">{runtimeQuery.error.message}</p> : (
            <div className="grid content-start gap-2 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b pb-2"><span>Mail transport</span><strong>{mailStatus}</strong></div>
              <div className="flex flex-wrap justify-between gap-2"><span className="text-muted-foreground">Backend</span><span className="max-w-full break-all text-right">{mail?.backend || "Not set"}</span></div>
              <div className="flex flex-wrap justify-between gap-2"><span className="text-muted-foreground">SMTP host / port</span><span>{mail?.host || "Not set"} {mail?.host ? `· ${mail.port}` : ""}</span></div>
              <div className="flex flex-wrap justify-between gap-2"><span className="text-muted-foreground">From address</span><span className="break-all text-right">{mail?.from_email || "Not set"}</span></div>
              <div className="flex flex-wrap justify-between gap-2"><span className="text-muted-foreground">TLS / credentials</span><span>{mail?.use_tls ? "TLS on" : "TLS off"} · {mail?.credentials_configured ? "credentials present" : "no credentials detected"}</span></div>
              <div className="flex flex-wrap justify-between gap-2"><span className="text-muted-foreground">Public signup</span><span>{runtime?.public_signup_enabled ? "Enabled" : "Disabled; invite users from this admin area"}</span></div>
            </div>
          )}
          <div className="rounded-md border bg-secondary/20 p-4 text-sm">
            <h2 className="font-semibold">Set up email</h2>
            <ol className="mt-2 list-inside list-decimal space-y-1.5 text-muted-foreground">
              <li>Set <code>EMAIL_HOST</code>, <code>EMAIL_PORT</code>, <code>EMAIL_HOST_USER</code>, <code>EMAIL_HOST_PASSWORD</code>, <code>EMAIL_USE_TLS</code>, and <code>DEFAULT_FROM_EMAIL</code> in the server’s private environment file.</li>
              <li>Recreate the web service so it loads the updated environment.</li>
              <li>Add notification recipients below, save, then send a test email.</li>
            </ol>
            <p className="mt-3 text-xs text-muted-foreground">Keep mail credentials out of projects, user profiles, and source control. Public signup is deployment-controlled; admin invitations work while it is disabled.</p>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Instance defaults</CardTitle><CardDescription>Applied across project preflight and site-level processing configuration.</CardDescription></CardHeader>
        <CardContent className="grid gap-4 md:grid-cols-2">
          <div className="rounded-md border p-3 text-sm text-muted-foreground">Local DIA-NN jobs use the selected processor node's thread count. Slurm jobs use the thread count in their pipeline preset. Temporary storage is an optional site-wide setting.</div>
          <Field label="Default PRTC Skyline pipeline"><PipelineSelect name="default_prtc_pipeline" value={prtcPipeline} onChange={setPrtcPipeline} pipelines={pipelines} /></Field>
          <Field label="Default targeted Skyline pipeline"><PipelineSelect name="default_targeted_pipeline" value={targetedPipeline} onChange={setTargetedPipeline} pipelines={pipelines} /></Field>
          <Field label="Notification recipients (comma-separated)"><Input name="global_notification_recipients" type="text" autoComplete="off" spellCheck={false} value={recipients} onChange={(event) => setRecipients(event.target.value)} placeholder="ops@example.org, pi@example.org" /></Field>
          <Field label="Notification cooldown (seconds)"><Input name="global_notification_cooldown" type="number" min="0" inputMode="numeric" value={cooldown} onChange={(event) => setCooldown(event.target.value)} /></Field>
          <Field label="Allowed mass spectrometry extensions (comma-separated)"><Input name="allowed_acquisition_extensions" value={acquisitionExtensions} onChange={(event) => setAcquisitionExtensions(event.target.value)} placeholder=".raw, .mzML, .d" /></Field>
          <div className="flex flex-wrap items-end gap-2 md:col-span-2">
            <Button variant="secondary" onClick={() => testMutation.mutate()} disabled={testMutation.isPending}>{testMutation.isPending ? "Sending test…" : "Send test email"}</Button>
            <Button onClick={() => saveMutation.mutate()} disabled={saveMutation.isPending || !qcThreadsValid}>{saveMutation.isPending ? "Saving…" : "Save global settings"}</Button>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Locked QC / HYE DIA-NN preset</CardTitle><CardDescription>Admin-managed starting settings for HYE quality-control runs. Researchers cannot edit this preset from a project.</CardDescription></CardHeader>
        <CardContent className="grid gap-4">
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            <Field label="Precursor q-value"><select className="h-10 rounded-md border border-input bg-background px-3" value={String(qcPresetSettings.q_value ?? 0.01)} onChange={(event) => setQcPresetSettings((current) => ({ ...current, q_value: Number(event.target.value) }))}><option value="0.001">0.001</option><option value="0.005">0.005</option><option value="0.01">0.01</option></select></Field>
            <Field label="Slurm threads"><Input type="number" min="1" max="128" step="1" value={Number(qcPresetSettings.threads ?? 10)} onChange={(event) => setQcPresetSettings((current) => ({ ...current, threads: Number(event.target.value) }))} /><span className="text-xs font-normal text-muted-foreground">Local processors use their per-node setting.</span></Field>
            <Field label="MS2 mass accuracy (ppm)"><Input type="number" min="1" max="100" step="1" value={Number(qcPresetSettings.mass_acc ?? 15)} onChange={(event) => setQcPresetSettings((current) => ({ ...current, mass_acc: Number(event.target.value) }))} /></Field>
            <Field label="MS1 mass accuracy (ppm)"><Input type="number" min="1" max="100" step="1" value={Number(qcPresetSettings.mass_acc_ms1 ?? 10)} onChange={(event) => setQcPresetSettings((current) => ({ ...current, mass_acc_ms1: Number(event.target.value) }))} /></Field>
            <Field label="Missed cleavages"><select className="h-10 rounded-md border border-input bg-background px-3" value={missedCleavages} onChange={(event) => updateMissedCleavages(event.target.value)}><option value="0">0</option><option value="1">1</option><option value="2">2</option><option value="3">3</option></select></Field>
          </div>
          <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
            {([['matrices', 'Generate matrices'], ['individual_mass_acc', 'Individual mass accuracy'], ['individual_windows', 'Individual windows'], ['individual_reports', 'Individual reports'], ['--met-excision', 'Methionine excision'], ['--unimod4', 'Carbamidomethylation'], ['--rt-profiling', 'RT profiling']] as const).map(([key, label]) => {
              const isOption = key.startsWith("--");
              const checked = isOption ? qcOptions.includes(key) : Boolean(qcPresetSettings[key]);
              return <label key={key} className="flex min-h-10 items-center gap-2 rounded-md border px-3 text-sm"><input type="checkbox" checked={checked} onChange={(event) => isOption ? updateQcOption(key, event.target.checked) : setQcPresetSettings((current) => ({ ...current, [key]: event.target.checked }))} />{label}</label>;
            })}
          </div>
          <div className="rounded-md bg-muted/50 p-3 text-xs text-muted-foreground">Uses the shared HYE FASTA and spectral library with the supplied search settings. Generation stays off, FASTA search stays on, local compute threads come from each processor node, and Slurm uses the configured value. Edit this preset or its references in Advanced global presets JSON.</div>
          <div className="flex flex-wrap items-center gap-3"><Button onClick={() => saveQcPresetMutation.mutate()} disabled={saveQcPresetMutation.isPending || !qcThreadsValid}>{saveQcPresetMutation.isPending ? "Saving…" : "Save locked QC / HYE preset"}</Button>{saveQcPresetMutation.error instanceof Error ? <span role="alert" className="text-sm text-destructive">{saveQcPresetMutation.error.message}</span> : null}</div>
          <details className="rounded-md border px-3 py-2"><summary className="cursor-pointer text-sm font-medium">Advanced global presets JSON</summary><div className="mt-3 grid gap-3"><textarea aria-label="Default DIA-NN presets JSON" className="min-h-48 rounded-md border bg-background px-3 py-2 font-mono text-xs" value={defaultPresetsText} onChange={(event) => { const value = event.target.value; setDefaultPresetsText(value); try { const parsed = objectValue(JSON.parse(value)); setQcPresetSettings({ ...defaultQcHyePreset, ...objectValue(parsed.qc_hye) }); } catch { /* Keep the JSON draft until it parses. */ } }} spellCheck={false} /><p className="text-xs text-muted-foreground">Edit defaults for real_sample, blank, library, or inspect the locked qc_hye settings. This editor is admin-only.</p><Button className="w-fit" onClick={() => { try { JSON.parse(defaultPresetsText); saveMutation.mutate(); } catch { setError("Default DIA-NN presets must be valid JSON."); } }} disabled={saveMutation.isPending || !qcThreadsValid}>{saveMutation.isPending ? "Saving…" : "Save global presets"}</Button></div></details>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Shared reference assets</CardTitle><CardDescription>Registered FASTA and spectral-library files, including their project scope, storage location, and checksum.</CardDescription></CardHeader>
        <CardContent>
          {referenceAssetsQuery.isError ? <p role="alert" className="text-sm text-destructive">{referenceAssetsQuery.error.message}</p> : null}
          <div className="divide-y rounded-md border">
            {(referenceAssetsQuery.data?.results ?? []).map((asset) => <div key={asset.id} className="grid gap-1 px-3 py-2 text-sm md:grid-cols-[1fr_auto]">
              <div className="min-w-0"><div className="font-medium">{String(asset.metadata.title || asset.filename)} <span className="font-normal text-muted-foreground">· {asset.asset_type.replaceAll("_", " ")}</span></div><div className="break-all text-xs text-muted-foreground">{asset.filename} · {asset.scope} scope · {String(asset.metadata.organisms || "Organism not tagged")}</div><div className="break-all text-xs text-muted-foreground">{asset.storage_path}</div><div className="break-all text-xs text-muted-foreground">SHA-256 {asset.checksum_sha256}</div></div>
              <div className="flex items-center gap-2 text-xs text-muted-foreground">{new Date(asset.created_at).toLocaleDateString()} · {asset.active ? "Active" : "Retired"}<Button size="sm" variant="secondary" onClick={() => setReferenceAssetActive(Number(asset.id), !asset.active).then(() => queryClient.invalidateQueries({ queryKey: ["reference-assets"] })).catch((reason) => setError(reason instanceof Error ? reason.message : "Could not update resource status."))}>{asset.active ? "Retire" : "Reactivate"}</Button></div>
            </div>)}
            {!referenceAssetsQuery.isLoading && !(referenceAssetsQuery.data?.results ?? []).length ? <div className="px-3 py-4 text-sm text-muted-foreground">No shared reference assets registered.</div> : null}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Instance identity</CardTitle><CardDescription>Set the primary lab or workspace name displayed beside MSConnect in the application header. The deployment profile remains deployment-managed.</CardDescription></CardHeader>
        <CardContent className="grid gap-4 text-sm sm:grid-cols-2">
          <Field label="Primary lab / workspace name">
            <Input name="primary_lab_name" value={primaryLabName} onChange={(event) => setPrimaryLabName(event.target.value)} placeholder="e.g. Kelly Lab" maxLength={80} />
          </Field>
          <div><span className="text-muted-foreground">Instance profile</span><div className="mt-1 font-medium">{runtime?.instance_profile ?? (runtimeQuery.isLoading ? "Loading…" : "Unavailable")}</div></div>
          <div><span className="text-muted-foreground">Default facility</span><div className="mt-1 font-medium">{runtime?.default_facility_slug || "Not set"}</div></div>
          <div className="flex items-end sm:col-span-2">
            <Button onClick={() => saveMutation.mutate()} disabled={saveMutation.isPending || deploymentQuery.isLoading}>
              {saveMutation.isPending ? "Saving…" : "Save global settings"}
            </Button>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

function PipelineSelect({ name, value, onChange, pipelines }: { name: string; value: string; onChange: (value: string) => void; pipelines: Array<{ id: number; name: string; version: string }> }) {
  return <select name={name} className="h-10 w-full rounded-md border border-input bg-background px-3 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" value={value} onChange={(event) => onChange(event.target.value)}><option value="">Unset</option>{pipelines.map((pipeline) => <option key={pipeline.id} value={pipeline.id}>{pipeline.name} · {pipeline.version}</option>)}</select>;
}

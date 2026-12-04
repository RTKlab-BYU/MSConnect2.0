import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";

import { PageHero } from "@/components/layout/page-section";
import { Breadcrumbs } from "@/components/ui/breadcrumb";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { AdminTabs } from "@/features/admin/admin-tabs";
import { createQcStandard, fetchQcStandards, queryKeys, updateQcStandard } from "@/lib/api/queries";
import { queryClient } from "@/lib/api/query-client";
import type { QcStandard } from "@/lib/api/types";

type StandardDraft = Omit<QcStandard, "id">;

const emptyDraft: StandardDraft = {
  code: "",
  name: "",
  version: "1.0",
  description: "",
  material_type: "other",
  matrix: "",
  application: "other",
  sample_mode: "either",
  quantification_method: "",
  analysis_type: "generic",
  processing_stage: "after_quantification",
  diann_required: true,
  downstream_tool: "",
  analytes: [],
  acceptance_criteria: {},
  processing_config: {},
  worklist_policy: {},
  active: true,
};

const examples = {
  analytes: '[\n  {"type":"peptide","sequence":"PEPTIDEK","precursor_charge":2,"label":"heavy","expected_concentration":10,"unit":"fmol/uL"}\n]',
  criteria: '{\n  "pass_relative_error": 0.2,\n  "warning_relative_error": 0.5,\n  "targets": {"Homo sapiens": {"a": 0.65, "b": 0.65}},\n  "output_unit": "fmol/uL"\n}',
  processing: '{\n  "input": "DIA-NN report.parquet",\n  "quantification_source": "precursor_quantity",\n  "post_processor": "Skyline"\n}',
};

function jsonText(value: unknown) {
  return JSON.stringify(value, null, 2);
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return <label className="grid min-w-0 gap-1.5 text-sm font-medium"><span>{label}</span>{children}</label>;
}

export default function AdminQcStandardsPage() {
  const standardsQuery = useQuery({ queryKey: queryKeys.qcStandards(), queryFn: () => fetchQcStandards() });
  const [draft, setDraft] = useState<StandardDraft>(emptyDraft);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [analytesText, setAnalytesText] = useState("[]");
  const [criteriaText, setCriteriaText] = useState("{}");
  const [processingText, setProcessingText] = useState("{}");
  const [worklistText, setWorklistText] = useState("{}");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const saveMutation = useMutation({
    mutationFn: async () => {
      const payload: Partial<QcStandard> = {
        ...draft,
        code: draft.code.trim().toLowerCase(),
        name: draft.name.trim(),
        analytes: JSON.parse(analytesText),
        acceptance_criteria: JSON.parse(criteriaText),
        processing_config: JSON.parse(processingText),
        worklist_policy: JSON.parse(worklistText),
      };
      return editingId ? updateQcStandard(editingId, payload) : createQcStandard(payload);
    },
    onSuccess: async (standard) => {
      setNotice(`${standard.name} saved.`);
      setError("");
      await queryClient.invalidateQueries({ queryKey: queryKeys.qcStandards() });
      await queryClient.invalidateQueries({ queryKey: ["qc"] });
      setEditingId(null);
      setDraft(emptyDraft);
      setAnalytesText("[]");
      setCriteriaText("{}");
      setProcessingText("{}");
      setWorklistText("{}");
    },
    onError: (reason) => { setError(reason instanceof Error ? reason.message : "Could not save the standard."); setNotice(""); },
  });

  function edit(standard: QcStandard) {
    const { id, ...values } = standard;
    setEditingId(Number(id));
    setDraft(values);
    setAnalytesText(jsonText(standard.analytes));
    setCriteriaText(jsonText(standard.acceptance_criteria));
    setProcessingText(jsonText(standard.processing_config));
    setWorklistText(jsonText(standard.worklist_policy));
    setError("");
    setNotice("");
  }

  function updateDraft<K extends keyof StandardDraft>(key: K, value: StandardDraft[K]) {
    setDraft((current) => ({ ...current, [key]: value }));
  }

  return (
    <div className="mx-auto grid w-full max-w-6xl gap-5">
      <Breadcrumbs items={[{ label: "Administration", href: "/admin" }, { label: "QC standards" }]} />
      <PageHero eyebrow="QC configuration" title="QC standards" description="Define the material, intended use, analytes, acceptance criteria, and downstream processing contract. Only active definitions appear on the QC page." />
      <AdminTabs />
      {error ? <div role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">{error}</div> : null}
      {notice ? <div role="status" aria-live="polite" className="rounded-md border bg-secondary/40 px-4 py-3 text-sm">{notice}</div> : null}

      <Card>
        <CardHeader>
          <CardTitle>{editingId ? "Edit standard definition" : "Add a standard"}</CardTitle>
          <CardDescription>Each version is snapshotted onto worklist entries so later definition changes do not rewrite the acquisition record. Use the codes `hye`, `prtc`, and `pq500` to connect their existing tags and generators. All standard raw files go through DIA-NN first; use the processing stage and JSON config for downstream Skyline, quantification, or identification steps.</CardDescription>
        </CardHeader>
        <CardContent>
          <form className="grid gap-4" onSubmit={(event) => { event.preventDefault(); saveMutation.mutate(); }}>
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <Field label="Code"><Input required pattern="[a-z0-9][a-z0-9-]*" value={draft.code} onChange={(event) => updateDraft("code", event.target.value)} placeholder="pq500" /></Field>
              <Field label="Display name"><Input required value={draft.name} onChange={(event) => updateDraft("name", event.target.value)} placeholder="PQ500 plasma peptides" /></Field>
              <Field label="Version"><Input required value={draft.version} onChange={(event) => updateDraft("version", event.target.value)} placeholder="1.0" /></Field>
              <Field label="Material type"><select className="h-10 rounded-md border bg-background px-3 text-sm" value={draft.material_type} onChange={(event) => updateDraft("material_type", event.target.value as StandardDraft["material_type"])}><option value="synthetic_peptide_mix">Synthetic peptide mix</option><option value="protein_mix">Protein mix</option><option value="matrix_matched">Matrix matched</option><option value="other">Other</option></select></Field>
              <Field label="Matrix"><Input value={draft.matrix} onChange={(event) => updateDraft("matrix", event.target.value)} placeholder="Human plasma, digest, buffer" /></Field>
              <Field label="Application"><select className="h-10 rounded-md border bg-background px-3 text-sm" value={draft.application} onChange={(event) => updateDraft("application", event.target.value as StandardDraft["application"])}><option value="system_suitability">System suitability</option><option value="relative_quantification">Relative quantification</option><option value="absolute_quantification">Absolute quantification</option><option value="process_control">Process control</option><option value="other">Other</option></select></Field>
              <Field label="Sample mode"><select className="h-10 rounded-md border bg-background px-3 text-sm" value={draft.sample_mode} onChange={(event) => updateDraft("sample_mode", event.target.value as StandardDraft["sample_mode"])}><option value="in_sample">Spiked into sample</option><option value="separate_injection">Separate injection</option><option value="either">Either</option></select></Field>
              <Field label="Quantification method"><Input value={draft.quantification_method} onChange={(event) => updateDraft("quantification_method", event.target.value)} placeholder="isotope dilution" /></Field>
              <Field label="Analysis adapter"><select className="h-10 rounded-md border bg-background px-3 text-sm" value={draft.analysis_type} onChange={(event) => updateDraft("analysis_type", event.target.value)}><option value="generic">Generic run tracking</option><option value="hye_ratio">HYE ratio analysis</option><option value="skyline_prtc">Skyline PRTC analysis</option></select></Field>
              <Field label="Processing stage"><select className="h-10 rounded-md border bg-background px-3 text-sm" value={draft.processing_stage} onChange={(event) => updateDraft("processing_stage", event.target.value as StandardDraft["processing_stage"])}><option value="after_diann">After DIA-NN identification</option><option value="after_quantification">After DIA-NN quantification</option><option value="combined">DIA-NN plus downstream analysis</option></select></Field>
              <Field label="Downstream tool"><Input value={draft.downstream_tool} onChange={(event) => updateDraft("downstream_tool", event.target.value)} placeholder="Skyline, DIA-NN, custom" /></Field>
              <label className="flex items-center gap-2 self-end pb-2 text-sm"><input type="checkbox" checked={draft.diann_required} onChange={(event) => updateDraft("diann_required", event.target.checked)} />DIA-NN required for raw files</label>
              <label className="flex items-center gap-2 self-end pb-2 text-sm"><input type="checkbox" checked={draft.active} onChange={(event) => updateDraft("active", event.target.checked)} />Active on QC page</label>
            </div>
            <Field label="Description"><Textarea value={draft.description} onChange={(event) => updateDraft("description", event.target.value)} placeholder="What the standard measures and how it is used" /></Field>
            <div className="grid gap-3 xl:grid-cols-2">
              <Field label="Expected analytes (JSON)"><Textarea className="min-h-56 font-mono text-xs" value={analytesText} onChange={(event) => setAnalytesText(event.target.value)} placeholder={examples.analytes} /><span className="text-xs font-normal text-muted-foreground">Capture stable identifiers, sequence or accession, charge/modification, isotope label, and known concentration with units.</span></Field>
              <Field label="Acceptance criteria (JSON)"><Textarea className="min-h-56 font-mono text-xs" value={criteriaText} onChange={(event) => setCriteriaText(event.target.value)} placeholder={examples.criteria} /><span className="text-xs font-normal text-muted-foreground">Capture target ratios or concentrations, calibration levels, expected range, and tolerance rules.</span></Field>
              <Field label="Processing configuration (JSON)"><Textarea className="min-h-56 font-mono text-xs" value={processingText} onChange={(event) => setProcessingText(event.target.value)} placeholder={examples.processing} /><span className="text-xs font-normal text-muted-foreground">Identify the DIA-NN input artifact, downstream tool and version, method, and calibration/reference assets.</span></Field>
              <Field label="Worklist placement policy (JSON)"><Textarea className="min-h-56 font-mono text-xs" value={worklistText} onChange={(event) => setWorklistText(event.target.value)} placeholder={'{\n  "frequency_samples": 10,\n  "placement": "between_blocks",\n  "paired_samples": ["HYE-A", "HYE-B"]\n}'} /><span className="text-xs font-normal text-muted-foreground">Describe how the generator should place or pair this control. Policy execution can be implemented by the generator as support grows.</span></Field>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button type="submit" disabled={saveMutation.isPending}>{saveMutation.isPending ? "Saving…" : editingId ? "Save changes" : "Add standard"}</Button>
              {editingId ? <Button type="button" variant="secondary" onClick={() => { setEditingId(null); setDraft(emptyDraft); setAnalytesText("[]"); setCriteriaText("{}"); setProcessingText("{}"); setWorklistText("{}"); }}>Cancel edit</Button> : null}
            </div>
          </form>
        </CardContent>
      </Card>

      <section className="grid gap-3" aria-labelledby="qc-standard-list-heading">
        <h2 id="qc-standard-list-heading" className="text-lg font-semibold">Configured standards</h2>
        {standardsQuery.isLoading ? <p className="text-sm text-muted-foreground">Loading standard definitions…</p> : null}
        {standardsQuery.isError ? <p role="alert" className="text-sm text-destructive">{standardsQuery.error.message}</p> : null}
        {(standardsQuery.data?.results ?? []).map((standard) => (
          <Card key={standard.id}>
            <CardContent className="flex flex-wrap items-center justify-between gap-3 p-4">
              <div className="min-w-0">
                <div className="font-semibold">{standard.name} <span className="font-normal text-muted-foreground">v{standard.version} · {standard.code}</span></div>
                <p className="mt-1 text-sm text-muted-foreground">{standard.application.replaceAll("_", " ")} · {standard.sample_mode.replaceAll("_", " ")} · {standard.downstream_tool || "No downstream tool set"}</p>
                <p className="mt-1 text-xs text-muted-foreground">{standard.analytes.length} analyte definitions · {standard.analysis_type.replaceAll("_", " ")}</p>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-sm">{standard.active ? "Active" : "Inactive"}</span>
                <Button type="button" size="sm" variant="secondary" onClick={() => edit(standard)}>Edit</Button>
                <Button type="button" size="sm" variant="secondary" disabled={saveMutation.isPending} onClick={() => updateQcStandard(Number(standard.id), { active: !standard.active }).then(async () => { await queryClient.invalidateQueries({ queryKey: queryKeys.qcStandards() }); await queryClient.invalidateQueries({ queryKey: ["qc"] }); }).catch((reason) => setError(reason instanceof Error ? reason.message : "Could not change standard status."))}>{standard.active ? "Deactivate" : "Activate"}</Button>
              </div>
            </CardContent>
          </Card>
        ))}
        {!standardsQuery.isLoading && !(standardsQuery.data?.results ?? []).length ? <Card><CardHeader><CardTitle>No standards configured</CardTitle><CardDescription>QC stays empty until an administrator adds and activates a standard definition.</CardDescription></CardHeader></Card> : null}
      </section>
    </div>
  );
}

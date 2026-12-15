import { useMutation, useQuery } from "@tanstack/react-query";
import { Bot, Plus, Send, X } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import {
  createProjectAssistantThread,
  fetchProjectAssistant,
  fetchProjectAssistantThread,
  sendProjectAssistantMessage,
} from "@/lib/api/queries";
import { queryClient } from "@/lib/api/query-client";

export function ProjectAssistantPanel({ projectId, experimentId, compact = false, onClose }: { projectId: number; experimentId?: number; compact?: boolean; onClose?: () => void }) {
  const [threadId, setThreadId] = useState<number | null>(null);
  const [modelIndex, setModelIndex] = useState(0);
  const [draft, setDraft] = useState("");
  useEffect(() => {
    setThreadId(null);
    setDraft("");
  }, [projectId, experimentId]);
  const indexQuery = useQuery({
    queryKey: ["project-assistant", projectId, "index", experimentId],
    queryFn: () => fetchProjectAssistant(projectId, experimentId),
  });
  const threadQuery = useQuery({
    queryKey: ["project-assistant", projectId, "thread", threadId],
    queryFn: () => fetchProjectAssistantThread(projectId, threadId!),
    enabled: threadId !== null,
  });
  const models = indexQuery.data?.models ?? [];
  const selectedModel = models[modelIndex] ?? models[0];
  const createMutation = useMutation({
    mutationFn: () => {
      if (!selectedModel) throw new Error("No assistant model is configured.");
      return createProjectAssistantThread(projectId, selectedModel.provider, selectedModel.model, experimentId);
    },
    onSuccess: async (thread) => {
      setThreadId(thread.id);
      await queryClient.invalidateQueries({ queryKey: ["project-assistant", projectId, "index", experimentId] });
    },
  });
  const sendMutation = useMutation({
    mutationFn: () => {
      if (threadId === null) throw new Error("Start a conversation first.");
      return sendProjectAssistantMessage(projectId, threadId, draft.trim());
    },
    onSuccess: async () => {
      setDraft("");
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["project-assistant", projectId, "thread", threadId] }),
        queryClient.invalidateQueries({ queryKey: ["project-assistant", projectId, "index", experimentId] }),
      ]);
    },
  });
  const threads = indexQuery.data?.threads ?? [];

  return (
    <Card className={compact ? "flex h-full min-h-0 flex-col overflow-hidden" : undefined}>
      <CardHeader className={compact ? "shrink-0" : undefined}>
        <div className="flex items-start justify-between gap-3">
          <div className="flex min-w-0 items-start gap-3">
            <div className="rounded-xl bg-primary/10 p-2 text-primary"><Bot className="h-5 w-5" /></div>
            <div className="min-w-0">
              <CardTitle>{experimentId ? "Experiment findings agent" : "Project assistant"}</CardTitle>
              <CardDescription className={compact ? "line-clamp-2" : undefined}>Private to your account. Readiness and previews use linked MSConnect data. Analysis, reports, and figures require your review.</CardDescription>
            </div>
          </div>
          {compact && onClose ? <Button type="button" variant="ghost" size="icon" aria-label="Close assistant chat" title="Close assistant chat" onClick={onClose}><X className="h-4 w-4" /></Button> : null}
        </div>
      </CardHeader>
      <CardContent className={`grid min-h-0 flex-1 gap-4 ${compact ? (experimentId ? "grid-rows-[auto_auto_minmax(0,1fr)] overflow-hidden" : "grid-rows-[auto_minmax(0,1fr)] overflow-hidden") : "lg:grid-cols-[220px_minmax(0,1fr)]"}`}>
        {experimentId && indexQuery.data?.readiness ? <section className="col-span-full rounded-lg border bg-muted/30 p-3" aria-label="Experiment readiness">
          <div className="text-sm font-semibold">What’s next · {indexQuery.data.readiness.experiment_name}</div>
          <p className="mt-1 text-sm text-muted-foreground">{indexQuery.data.readiness.what_next}</p>
          <ul className="mt-2 grid gap-1 sm:grid-cols-2">
            {indexQuery.data.readiness.checks.map((check) => <li key={check.id} className="text-xs text-muted-foreground">
              <span className="font-semibold text-foreground">{check.status.replace("_", " ")}</span> · {check.detail}
            </li>)}
          </ul>
        </section> : null}
        <aside className={`grid min-w-0 content-start gap-3 ${compact ? "max-h-36 overflow-y-auto" : ""}`}>
          {models.length ? (
            <>
              <label className="grid gap-1 text-xs font-bold uppercase text-muted-foreground">
                Model
                <select className="h-10 rounded-md border bg-background px-3 text-sm font-normal normal-case text-foreground" value={models.indexOf(selectedModel!)} onChange={(event) => setModelIndex(Number(event.target.value))}>
                  {models.map((item, index) => <option key={`${item.provider}:${item.model}`} value={index}>{item.provider} · {item.model}</option>)}
                </select>
              </label>
              <Button variant="secondary" onClick={() => createMutation.mutate()} disabled={createMutation.isPending}>
                <Plus className="h-4 w-4" /> New conversation
              </Button>
            </>
          ) : (
            <div className="rounded-lg border border-dashed p-3 text-sm text-muted-foreground">
              No assistant model is enabled. An administrator must configure a provider key and model allowlist.
            </div>
          )}
          <div className="grid gap-1">
            {threads.map((thread) => (
              <button key={thread.id} type="button" onClick={() => setThreadId(thread.id)} className={`rounded-lg px-3 py-2 text-left text-sm ${threadId === thread.id ? "bg-primary text-primary-foreground" : "hover:bg-secondary"}`}>
                <span className="block truncate font-semibold">{thread.title || "New conversation"}</span>
                <span className="block truncate text-xs opacity-75">{thread.provider} · {thread.model}</span>
              </button>
            ))}
          </div>
        </aside>
        <section className={`grid min-h-0 min-w-0 grid-rows-[minmax(0,1fr)_auto] gap-3 ${compact ? "" : "min-h-[420px]"}`}>
          <div className={`min-h-0 space-y-3 overflow-y-auto rounded-md border bg-muted/20 p-3 ${compact ? "" : "max-h-[520px] min-h-[260px] p-4"}`} aria-live="polite">
            {threadQuery.data?.messages?.map((message) => (
              <div key={message.id} className={`max-w-[90%] whitespace-pre-wrap rounded-xl px-4 py-3 text-sm leading-6 ${message.role === "user" ? "ml-auto bg-primary text-primary-foreground" : "border bg-card"}`}>
                <div className="mb-1 text-[10px] font-bold uppercase tracking-wide opacity-70">{message.role === "assistant" ? `${message.provider} · ${message.model}` : "You"}</div>
                {message.content}
              </div>
            ))}
            {!threadId ? <div className="grid h-full place-items-center text-center text-sm text-muted-foreground">Start a conversation to review readiness and decide the next step for this {experimentId ? "experiment" : "project"}.</div> : null}
            {threadQuery.isFetching ? <div className="text-xs text-muted-foreground">Updating conversation…</div> : null}
          </div>
          <form className="grid gap-2" onSubmit={(event) => { event.preventDefault(); if (draft.trim()) sendMutation.mutate(); }}>
            <Textarea value={draft} onChange={(event) => setDraft(event.target.value)} placeholder="Ask a question about this project…" maxLength={12000} disabled={!threadId || sendMutation.isPending} className="min-h-24 resize-y" />
            <div className="flex items-center justify-between gap-3">
              <span className="text-xs text-muted-foreground">Project context only · {draft.length}/12,000</span>
              <Button type="submit" disabled={!threadId || !draft.trim() || sendMutation.isPending}><Send className="h-4 w-4" />{sendMutation.isPending ? "Thinking…" : "Send"}</Button>
            </div>
            {sendMutation.error instanceof Error ? <div role="alert" className="text-sm text-destructive">{sendMutation.error.message}</div> : null}
          </form>
        </section>
      </CardContent>
    </Card>
  );
}

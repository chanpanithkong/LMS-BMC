"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
// PG-22 Communications: message log with dispatch and retry, and the SMS / email templates (FR-NTF-001..006).
import React, { Suspense, useCallback, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Mail, Send } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { errorText, fmtDateTime, statusLabel } from "@/lib/lms";
import { Badge, Button, Card, Input, Modal, PageHeader, Select } from "@/components/ui";
import { Field, Tabs } from "@/components/lms-ui";
import { Alert, Empty, TableHead } from "@/components/servicing";
import { MessageTable } from "@/components/lifecycle";

type TabKey = "messages" | "templates";
const STATUSES = ["QUEUED", "SENT", "FAILED", "BLOCKED"];

function Messages() {
  const { tr, can } = useAuth();
  const [rows, setRows] = useState<any[]>([]);
  const [status, setStatus] = useState("");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const load = useCallback(() => apiFetch<any[]>(`/communications${status ? `?status=${status}` : ""}`).then((r) => { setRows(r); setErr(""); }).catch((e) => setErr(errorText(e))), [status]);
  useEffect(() => { load(); }, [load]);
  return (
    <div className="space-y-4">
      <Alert err={err} msg={msg} />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Select className="w-44" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">{tr("All statuses")}</option>{STATUSES.map((s) => <option key={s} value={s}>{tr(statusLabel(s))}</option>)}</Select>
        {can("communications", "process") && <Button variant="outline" onClick={async () => {
          try { const s = await apiFetch<any>("/communications/dispatch", { method: "POST" }); setMsg(`${tr("Dispatch run")}: ${tr("sent")} ${s.sent ?? 0}, ${tr("to retry")} ${s.retry ?? 0}, ${tr("failed")} ${s.failed ?? 0}, ${tr("blocked")} ${s.blocked ?? 0}`); load(); } catch (e) { setErr(errorText(e)); }
        }}><Send className="size-4" /> {tr("Send queued messages")}</Button>}
      </div>
      <Card className="overflow-hidden"><MessageTable rows={rows} showLoan onChanged={(m) => { setMsg(m); load(); }} onError={setErr} /></Card>
      <p className="text-[11px] text-muted-foreground khmer-safe">{tr("Messages are sent only with the borrower's consent, except mandatory notices. Failed messages are retried after 1, 5 and 15 minutes; a message blocked because no provider is configured can be queued again once one is set up.")}</p>
    </div>
  );
}

function Templates() {
  const { tr, can } = useAuth();
  const [rows, setRows] = useState<any[]>([]);
  const [edit, setEdit] = useState<any>(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const load = useCallback(() => apiFetch<any[]>("/message-templates").then(setRows).catch((e) => setErr(errorText(e))), []);
  useEffect(() => { load(); }, [load]);
  const manage = can("communications", "manage");
  return (
    <div className="space-y-4">
      <Alert err={err} msg={msg} />
      <Card className="overflow-hidden"><div className="overflow-x-auto">
        <table className="w-full min-w-[820px] text-left text-sm">
          <TableHead cols={["Message", "Channel", "Language", "Text", "Version", "Status", ""]} />
          <tbody className="divide-y divide-border">
            {rows.map((t) => (
              <tr key={t.id}>
                <td className="px-2 py-2 text-xs font-medium">{tr(statusLabel(t.code))}{t.mandatory && <Badge tone="amber" className="ml-1">{tr("Mandatory")}</Badge>}</td>
                <td className="px-2 py-2 text-xs khmer-safe">{tr(statusLabel(t.channel))}</td><td className="px-2 py-2 text-xs">{tr(statusLabel(t.language))}</td>
                <td className="max-w-md px-2 py-2 text-xs khmer-safe">{t.subject && <div className="font-semibold">{t.subject}</div>}<div className="line-clamp-2 text-muted-foreground">{t.body}</div></td>
                <td className="px-2 py-2 text-xs">v{t.version_no}</td>
                <td className="px-2 py-2"><Badge tone={t.is_active ? "emerald" : "slate"}>{tr(t.is_active ? "Active" : "Inactive")}</Badge></td>
                <td className="px-2 py-2 text-right">{manage && <Button size="sm" variant="outline" onClick={() => setEdit({ ...t, subject: t.subject ?? "" })}>{tr("Edit")}</Button>}</td>
              </tr>
            ))}
            {rows.length === 0 && <Empty cols={7} />}
          </tbody>
        </table>
      </div></Card>
      <p className="text-[11px] text-muted-foreground khmer-safe">{tr("Placeholders")}: {"{{name}} {{account_no}} {{amount}} {{currency}} {{due_date}} {{value_date}} {{dpd}} {{receipt_no}}"}</p>
      <Modal open={!!edit} onClose={() => setEdit(null)} title="Edit message template">
        {edit && (
          <div className="space-y-3">
            <p className="text-sm">{tr(statusLabel(edit.code))} · {edit.channel} · {tr(statusLabel(edit.language))}</p>
            {edit.channel === "EMAIL" && <Field label="Subject"><Input value={edit.subject} onChange={(e) => setEdit({ ...edit, subject: e.target.value })} /></Field>}
            <Field label="Text" required><textarea className="min-h-32 w-full rounded-lg border border-input bg-background p-2 text-sm khmer-safe" value={edit.body} onChange={(e) => setEdit({ ...edit, body: e.target.value })} /></Field>
            <label className="flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={edit.mandatory} onChange={(e) => setEdit({ ...edit, mandatory: e.target.checked })} />{tr("Mandatory notice (sent without marketing consent)")}</label>
            <label className="flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={edit.is_active} onChange={(e) => setEdit({ ...edit, is_active: e.target.checked })} />{tr("Active")}</label>
            {edit.err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{edit.err}</div>}
            <div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setEdit(null)}>{tr("Cancel")}</Button>
              <Button onClick={async () => {
                try { await apiFetch(`/message-templates/${edit.id}`, { method: "PUT", body: JSON.stringify({ subject: edit.subject || null, body: edit.body, mandatory: edit.mandatory, is_active: edit.is_active }) }); setEdit(null); setMsg(tr("Template saved")); load(); }
                catch (e) { setEdit({ ...edit, err: errorText(e) }); }
              }}>{tr("Save")}</Button></div>
          </div>
        )}
      </Modal>
    </div>
  );
}

function CommunicationsInner() {
  const { tr } = useAuth();
  const sp = useSearchParams();
  const router = useRouter();
  const tab = (sp.get("tab") as TabKey) || "messages";
  return (
    <div className="space-y-5">
      <PageHeader title={tr("Communications")} subtitle={tr("Reminders and notices sent to borrowers by SMS and email")} icon={Mail} />
      <Tabs tabs={[{ key: "messages", label: "Message log" }, { key: "templates", label: "Message templates" }] as { key: TabKey; label: string }[]}
        value={tab} onChange={(k) => router.replace(`/communications?tab=${k}`)} />
      {tab === "messages" ? <Messages /> : <Templates />}
    </div>
  );
}

export default function CommunicationsPage() {
  return <Suspense fallback={null}><CommunicationsInner /></Suspense>;
}

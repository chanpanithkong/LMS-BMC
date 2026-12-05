"use client";
// PG-23 Document templates: versioned bilingual templates with maker-checker approval (FR-AGR-002).
import React, { useCallback, useEffect, useState } from "react";
import { CheckCircle2, FileStack, Pencil, Plus, Send, XCircle } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { errorText, fmtDateTime, statusLabel } from "@/lib/lms";
import { Button, Card, Input, Modal, PageHeader, Select } from "@/components/ui";
import { Field, ReasonModal, StatusBadge } from "@/components/lms-ui";

interface Tpl {
  id: string; doc_type: string; language: string; version_no: number; title_en: string; title_km?: string; body_en: string; body_km: string;
  status: string; created_by?: string; submitted_by?: string; approved_by?: string; approved_at?: string; decision_reason?: string; created_at: string;
}

export default function TemplatesPage() {
  const { tr, can } = useAuth();
  const [rows, setRows] = useState<Tpl[]>([]);
  const [types, setTypes] = useState<string[]>([]);
  const [ph, setPh] = useState<string[]>([]);
  const [docType, setDocType] = useState("");
  const [showOld, setShowOld] = useState(false);
  const [err, setErr] = useState("");
  const [edit, setEdit] = useState<(Partial<Tpl> & { mode: "new" | "edit" }) | null>(null);
  const [mErr, setMErr] = useState("");
  const [rejecting, setRejecting] = useState<Tpl | null>(null);

  const load = useCallback(async () => {
    try { setRows(await apiFetch<Tpl[]>(`/document-templates${docType ? `?doc_type=${docType}` : ""}`)); setErr(""); } catch (e) { setErr(errorText(e)); }
  }, [docType]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    apiFetch<{ placeholders: string[]; document_types: string[] }>("/document-templates/placeholders").then((r) => { setPh(r.placeholders); setTypes(r.document_types); }).catch(() => undefined);
  }, []);

  const act = async (path: string, body: unknown = {}) => {
    try { await apiFetch(`/document-templates/${path}`, { method: "POST", body: JSON.stringify(body) }); await load(); } catch (e) { setErr(errorText(e)); }
  };
  const save = async () => {
    if (!edit) return;
    setMErr("");
    try {
      if (edit.mode === "new") {
        await apiFetch("/document-templates", { method: "POST", body: JSON.stringify({ doc_type: edit.doc_type, language: edit.language, title_en: edit.title_en, title_km: edit.title_km || undefined, body_en: edit.body_en ?? "", body_km: edit.body_km ?? "" }) });
      } else {
        await apiFetch(`/document-templates/${edit.id}`, { method: "PUT", body: JSON.stringify({ title_en: edit.title_en, title_km: edit.title_km, body_en: edit.body_en, body_km: edit.body_km }) });
      }
      setEdit(null); await load();
    } catch (e) { setMErr(errorText(e)); }
  };

  const visible = rows.filter((t) => showOld || !["RETIRED", "REJECTED"].includes(t.status));

  return (
    <div className="space-y-5">
      <PageHeader icon={FileStack} title="Document Templates" subtitle="Bilingual agreement templates; a new version is used only after another user approves it"
        action={can("templates", "create") && <Button onClick={() => { setMErr(""); setEdit({ mode: "new", doc_type: "LOAN_AGREEMENT", language: "BILINGUAL", title_en: "", body_en: "", body_km: "" }); }}><Plus className="size-4" /> {tr("New template version")}</Button>} />
      <Card className="p-4">
        <div className="mb-3 flex flex-wrap items-center gap-3">
          <Select className="w-72" value={docType} onChange={(e) => setDocType(e.target.value)}>
            <option value="">{tr("All document types")}</option>
            {types.map((t) => <option key={t} value={t}>{tr(statusLabel(t))}</option>)}
          </Select>
          <label className="inline-flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={showOld} onChange={(e) => setShowOld(e.target.checked)} /> {tr("Show retired and rejected versions")}</label>
        </div>
        {err && <div className="mb-3 rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
        <table className="w-full text-left text-sm">
          <thead><tr className="border-b border-border text-xs font-semibold uppercase text-muted-foreground khmer-safe">
            <th className="px-2 py-2">{tr("Document")}</th><th className="px-2 py-2">{tr("Language")}</th><th className="px-2 py-2">{tr("Version")}</th>
            <th className="px-2 py-2">{tr("Title")}</th><th className="px-2 py-2">{tr("Maker / checker")}</th><th className="px-2 py-2">{tr("Status")}</th>
            <th className="px-2 py-2 text-right">{tr("Actions")}</th></tr></thead>
          <tbody className="divide-y divide-border">
            {visible.map((t) => (
              <tr key={t.id}>
                <td className="px-2 py-2 khmer-safe">{tr(statusLabel(t.doc_type))}</td>
                <td className="px-2 py-2 text-xs khmer-safe">{tr(statusLabel(t.language))}</td>
                <td className="px-2 py-2 text-xs">v{t.version_no}</td>
                <td className="px-2 py-2 text-xs khmer-safe">{t.title_en}{t.title_km ? ` · ${t.title_km}` : ""}</td>
                <td className="px-2 py-2 text-xs text-muted-foreground">{t.created_by ?? "—"} / {t.approved_by ?? "—"}{t.approved_at ? ` · ${fmtDateTime(t.approved_at)}` : ""}
                  {t.decision_reason && <div className="khmer-safe">{t.decision_reason}</div>}</td>
                <td className="px-2 py-2"><StatusBadge status={t.status} /></td>
                <td className="px-2 py-2 text-right">
                  <div className="flex justify-end gap-1">
                    {["DRAFT", "REJECTED"].includes(t.status) && can("templates", "update") && <Button size="sm" variant="outline" tooltip={tr("Edit")} onClick={() => { setMErr(""); setEdit({ ...t, mode: "edit" }); }}><Pencil className="size-3.5" /></Button>}
                    {t.status === "DRAFT" && can("templates", "update") && <Button size="sm" variant="outline" tooltip={tr("Submit for approval")} onClick={() => act(`${t.id}/submit`)}><Send className="size-3.5" /></Button>}
                    {t.status === "PENDING_APPROVAL" && can("templates", "approve") && <Button size="sm" tooltip={tr("Approve")} onClick={() => act(`${t.id}/approve`)}><CheckCircle2 className="size-3.5" /></Button>}
                    {t.status === "PENDING_APPROVAL" && can("templates", "approve") && <Button size="sm" variant="danger" tooltip={tr("Reject")} onClick={() => setRejecting(t)}><XCircle className="size-3.5" /></Button>}
                    {t.status === "APPROVED" && can("templates", "create") && <Button size="sm" variant="ghost" onClick={() => { setMErr(""); setEdit({ mode: "new", doc_type: t.doc_type, language: t.language, title_en: t.title_en, title_km: t.title_km, body_en: t.body_en, body_km: t.body_km }); }}>{tr("New version")}</Button>}
                  </div>
                </td>
              </tr>
            ))}
            {visible.length === 0 && <tr><td colSpan={7} className="py-8 text-center text-sm text-muted-foreground">{tr("No records found")}</td></tr>}
          </tbody>
        </table>
      </Card>

      <Modal open={!!edit} onClose={() => setEdit(null)} title={edit?.mode === "new" ? "New template version" : "Edit template"} maxWidth="max-w-4xl">
        {edit && (
          <div className="space-y-3">
            <div className="grid gap-3 md:grid-cols-2">
              <Field label="Document type"><Select disabled={edit.mode === "edit"} value={edit.doc_type} onChange={(e) => setEdit({ ...edit, doc_type: e.target.value })}>
                {types.map((t) => <option key={t} value={t}>{tr(statusLabel(t))}</option>)}</Select></Field>
              <Field label="Language"><Select disabled={edit.mode === "edit"} value={edit.language} onChange={(e) => setEdit({ ...edit, language: e.target.value })}>
                {["BILINGUAL", "KM", "EN"].map((x) => <option key={x} value={x}>{tr(statusLabel(x))}</option>)}</Select></Field>
              <Field label="Title (English)" required><Input value={edit.title_en ?? ""} onChange={(e) => setEdit({ ...edit, title_en: e.target.value })} /></Field>
              <Field label="Title (Khmer)"><Input value={edit.title_km ?? ""} onChange={(e) => setEdit({ ...edit, title_km: e.target.value })} /></Field>
              {edit.language !== "KM" && <Field label="Body (English)" className="md:col-span-2"><textarea className="min-h-[160px] w-full rounded-lg border border-input bg-background p-2 font-mono text-xs" value={edit.body_en ?? ""} onChange={(e) => setEdit({ ...edit, body_en: e.target.value })} /></Field>}
              {edit.language !== "EN" && <Field label="Body (Khmer)" className="md:col-span-2"><textarea className="min-h-[160px] w-full rounded-lg border border-input bg-background p-2 text-sm khmer-safe" value={edit.body_km ?? ""} onChange={(e) => setEdit({ ...edit, body_km: e.target.value })} /></Field>}
            </div>
            <div className="text-[11px] text-muted-foreground khmer-safe">{tr("Placeholders")}: {ph.map((p) => <code key={p} className="mr-1 rounded bg-muted px-1">{`{{${p}}}`}</code>)}</div>
            <p className="text-[11px] text-muted-foreground khmer-safe">{tr("Key terms, the repayment schedule and signature blocks are added automatically.")}</p>
            {mErr && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setEdit(null)}>{tr("Cancel")}</Button>
              <Button onClick={save}>{tr("Save draft")}</Button>
            </div>
          </div>
        )}
      </Modal>

      <ReasonModal open={!!rejecting} title="Reject template" danger confirm="Reject" onClose={() => setRejecting(null)}
        onSubmit={async (reason) => { await apiFetch(`/document-templates/${rejecting?.id}/reject`, { method: "POST", body: JSON.stringify({ reason }) }); await load(); }} />
    </div>
  );
}

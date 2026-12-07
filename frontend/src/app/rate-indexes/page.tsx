"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
// Rate indexes (phase 9, FR-CALC-013): reference rates for variable-rate products. A new index value is proposed by the
// Accountant and approved by another user (Owner); on its effective date every active loan on a variable product that
// names the index is repriced to index + margin within the product's minimum and maximum rate, on the same due dates.
import React, { useCallback, useEffect, useState } from "react";
import { Eye, Plus } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { errorText, fmtDate, fmtDateTime } from "@/lib/lms";
import { Badge, Button, Card, Input, Modal, PageHeader, Select } from "@/components/ui";
import { Field, ReasonModal, StatusBadge } from "@/components/lms-ui";
import { Alert, Empty, TableHead, todayIso } from "@/components/servicing";

const td = "px-2 py-2";

function IndexModal({ onClose, onDone }: { onClose: () => void; onDone: (m: string) => void }) {
  const { tr } = useAuth();
  const [f, setF] = useState({ code: "", name_en: "", name_km: "", currency: "USD" });
  const [err, setErr] = useState("");
  const set = (k: string, v: string) => setF((x) => ({ ...x, [k]: v }));
  return (
    <Modal open onClose={onClose} title="New rate index" maxWidth="max-w-xl">
      <div className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Code" required hint="Capital letters, digits, - or _"><Input value={f.code} onChange={(e) => set("code", e.target.value.toUpperCase())} /></Field>
          <Field label="Currency"><Select value={f.currency} onChange={(e) => set("currency", e.target.value)}>
            <option value="USD">USD</option><option value="KHR">KHR</option><option value="">{tr("Any")}</option></Select></Field>
          <Field label="Name (English)" required><Input value={f.name_en} onChange={(e) => set("name_en", e.target.value)} /></Field>
          <Field label="Name (Khmer)"><Input value={f.name_km} onChange={(e) => set("name_km", e.target.value)} /></Field>
        </div>
        <p className="text-xs text-muted-foreground khmer-safe">{tr("Variable-rate product versions name this code as their index and add a margin.")}</p>
        {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger khmer-safe">{err}</div>}
        <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>{tr("Cancel")}</Button>
          <Button disabled={f.code.length < 2 || f.name_en.length < 2} onClick={async () => {
            try {
              await apiFetch("/rate-indexes", { method: "POST", body: JSON.stringify({ ...f, name_km: f.name_km || null, currency: f.currency || null }) });
              onDone(tr("Rate index created"));
            } catch (e) { setErr(errorText(e)); }
          }}>{tr("Create")}</Button></div>
      </div>
    </Modal>
  );
}

function ValueModal({ idx, onClose, onDone }: { idx: any; onClose: () => void; onDone: (m: string) => void }) {
  const { tr } = useAuth();
  const [f, setF] = useState({ effective_from: todayIso(), value_pct: "", note: "" });
  const [err, setErr] = useState("");
  return (
    <Modal open onClose={onClose} title="Propose index value" maxWidth="max-w-xl">
      <div className="space-y-3">
        <p className="text-sm font-medium">{idx.code} · {idx.name_en}</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Effective from" required><Input type="date" min={todayIso()} value={f.effective_from} onChange={(e) => setF({ ...f, effective_from: e.target.value })} /></Field>
          <Field label="Value % per year" required><Input type="number" min="0" max="100" step="0.0001" value={f.value_pct} onChange={(e) => setF({ ...f, value_pct: e.target.value })} /></Field>
        </div>
        <Field label="Note"><Input value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} /></Field>
        <p className="text-xs text-muted-foreground khmer-safe">{tr("Changes are prospective only. Another user approves the value; loans are repriced on the effective date (at once if it is today, otherwise at end of day).")}</p>
        {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger khmer-safe">{err}</div>}
        <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>{tr("Cancel")}</Button>
          <Button disabled={f.value_pct === ""} onClick={async () => {
            try {
              await apiFetch(`/rate-indexes/${idx.id}/values`, { method: "POST", body: JSON.stringify({ ...f, note: f.note || null }) });
              onDone(tr("Index value proposed"));
            } catch (e) { setErr(errorText(e)); }
          }}>{tr("Submit for approval")}</Button></div>
      </div>
    </Modal>
  );
}

function PreviewModal({ v, onClose }: { v: any; onClose: () => void }) {
  const { tr } = useAuth();
  const [p, setP] = useState<any>(null);
  const [err, setErr] = useState("");
  useEffect(() => { apiFetch<any>(`/rate-index-values/${v.id}/preview`).then(setP).catch((e) => setErr(errorText(e))); }, [v.id]);
  const s = v.applied_summary;
  return (
    <Modal open onClose={onClose} title={s ? "Repricing result" : "Repricing preview"} maxWidth="max-w-3xl">
      <div className="space-y-3">
        {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger khmer-safe">{err}</div>}
        {s ? (
          <>
            <p className="text-sm khmer-safe">{tr("Repriced")}: <b>{s.repriced.length}</b> · {tr("Unchanged")}: <b>{s.unchanged}</b> · {tr("Skipped")}: <b>{s.skipped.length}</b></p>
            <table className="w-full text-left text-sm">
              <TableHead cols={["Loan", ["From", "r"], ["To", "r"], "Effective", "Modification"]} />
              <tbody className="divide-y divide-border">
                {s.repriced.map((r: any) => (
                  <tr key={r.loan_id}><td className={`${td} font-mono text-xs`}>{r.account_no}</td><td className={`${td} text-right font-mono text-xs`}>{Number(r.from)} %</td>
                    <td className={`${td} text-right font-mono text-xs font-semibold`}>{Number(r.to)} %</td><td className={`${td} text-xs`}>{fmtDate(r.effective)}</td>
                    <td className={`${td} font-mono text-xs`}>{r.modification}</td></tr>
                ))}
                {s.repriced.length === 0 && <Empty cols={5} text="No loans repriced" />}
              </tbody>
            </table>
            {s.skipped.length > 0 && (
              <div className="rounded-lg bg-warning-soft p-2 text-xs text-warning khmer-safe">
                <div className="mb-1 font-semibold">{tr("Skipped")}</div>
                {s.skipped.map((k: any) => <div key={k.account_no}>{k.account_no}: {k.reason}</div>)}
              </div>
            )}
          </>
        ) : (
          <table className="w-full text-left text-sm">
            <TableHead cols={["Loan", ["Current rate", "r"], ["Margin", "r"], ["New rate", "r"], ""]} />
            <tbody className="divide-y divide-border">
              {(p?.loans ?? []).map((l: any) => (
                <tr key={l.loan_id}><td className={`${td} font-mono text-xs`}>{l.account_no}</td><td className={`${td} text-right font-mono text-xs`}>{Number(l.current_rate)} %</td>
                  <td className={`${td} text-right font-mono text-xs`}>{Number(l.margin)} %</td><td className={`${td} text-right font-mono text-xs font-semibold`}>{Number(l.new_rate)} %</td>
                  <td className={td}>{l.changes ? <Badge tone="indigo">{tr("Changes")}</Badge> : <span className="text-xs text-muted-foreground">{tr("No change")}</span>}</td></tr>
              ))}
              {p && p.loans.length === 0 && <Empty cols={5} text="No active loans on this index" />}
            </tbody>
          </table>
        )}
        <div className="flex justify-end"><Button variant="outline" onClick={onClose}>{tr("Close")}</Button></div>
      </div>
    </Modal>
  );
}

export default function RateIndexesPage() {
  const { tr, lang } = useAuth();
  const [data, setData] = useState<any>(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [newIdx, setNewIdx] = useState(false);
  const [propose, setPropose] = useState<any>(null);
  const [preview, setPreview] = useState<any>(null);
  const [reject, setReject] = useState<any>(null);
  const load = useCallback(() => { apiFetch<any>("/rate-indexes").then(setData).catch((e) => setErr(errorText(e))); }, []);
  useEffect(() => { load(); }, [load]);
  const indexes: any[] = data?.indexes ?? [];
  const canCreate = !!data?.can_create;
  const approve = async (v: any) => {
    setErr("");
    try { await apiFetch(`/rate-index-values/${v.id}/approve`, { method: "POST", body: JSON.stringify({}) }); setMsg(tr("Index value approved")); load(); }
    catch (e) { setErr(errorText(e)); }
  };
  return (
    <div className="space-y-5">
      <PageHeader title={tr("Rate indexes")} subtitle={tr("Reference rates for variable-rate products, with maker-checker approval and prospective repricing")}
        action={canCreate ? <Button onClick={() => setNewIdx(true)}><Plus className="size-4" /> {tr("New rate index")}</Button> : undefined} />
      <Alert err={err} msg={msg} />
      {indexes.length === 0 && data && <Card className="p-6 text-center text-sm text-muted-foreground khmer-safe">{tr("No rate indexes yet")}</Card>}
      {indexes.map((idx) => (
        <Card key={idx.id} className="overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border p-4">
            <div>
              <div className="flex items-center gap-2"><span className="font-mono text-sm font-semibold">{idx.code}</span>{idx.currency && <Badge tone="slate">{idx.currency}</Badge>}</div>
              <div className="text-sm khmer-safe">{lang === "km" && idx.name_km ? idx.name_km : idx.name_en}</div>
            </div>
            <div className="flex flex-wrap items-center gap-5 text-sm">
              <div><div className="text-xs text-muted-foreground">{tr("Current value")}</div><div className="font-mono font-semibold">{idx.current_value ? `${Number(idx.current_value)} %` : "—"}</div>
                {idx.current_from && <div className="text-[11px] text-muted-foreground">{tr("from")} {fmtDate(idx.current_from)}</div>}</div>
              <div><div className="text-xs text-muted-foreground">{tr("Products")}</div><div className="font-semibold">{idx.products}</div></div>
              <div><div className="text-xs text-muted-foreground">{tr("Active loans")}</div><div className="font-semibold">{idx.active_loans}</div></div>
              {canCreate && <Button size="sm" variant="outline" onClick={() => setPropose(idx)}><Plus className="size-3.5" /> {tr("Propose value")}</Button>}
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[860px] text-left text-sm">
              <TableHead cols={["Effective from", ["Value", "r"], "Note", "Status", "Proposed by", "Decided by", ["Actions", "r"]]} />
              <tbody className="divide-y divide-border">
                {idx.values.map((v: any) => (
                  <tr key={v.id} className="align-top hover:bg-muted/40">
                    <td className={`${td} text-xs`}>{fmtDate(v.effective_from)}</td>
                    <td className={`${td} text-right font-mono text-xs font-semibold`}>{Number(v.value_pct)} %</td>
                    <td className={`${td} text-xs`}>{v.note || "—"}</td>
                    <td className={td}><StatusBadge status={v.status} />{v.applied_summary && <div className="text-[11px] text-muted-foreground">{tr("Repriced")}: {v.applied_summary.repriced.length}{v.applied_summary.skipped.length > 0 ? ` · ${tr("Skipped")}: ${v.applied_summary.skipped.length}` : ""}</div>}</td>
                    <td className={`${td} text-xs`}>{v.created_by}<div className="text-[11px] text-muted-foreground">{fmtDateTime(v.created_at)}</div></td>
                    <td className={`${td} text-xs`}>{v.decided_by ?? "—"}{v.decision_note && <div className="text-[11px] text-muted-foreground">{v.decision_note}</div>}</td>
                    <td className={`${td} text-right`}>
                      <div className="flex justify-end gap-1.5">
                        {v.status !== "REJECTED" && <Button size="sm" variant="outline" tooltip={tr(v.applied_summary ? "Repricing result" : "Repricing preview")} onClick={() => setPreview(v)}><Eye className="size-3.5" /></Button>}
                        {v.can_decide && <><Button size="sm" onClick={() => approve(v)}>{tr("Approve")}</Button><Button size="sm" variant="ghost" onClick={() => setReject(v)}>{tr("Reject")}</Button></>}
                      </div>
                    </td>
                  </tr>
                ))}
                {idx.values.length === 0 && <Empty cols={7} text="No values yet" />}
              </tbody>
            </table>
          </div>
        </Card>
      ))}
      {newIdx && <IndexModal onClose={() => setNewIdx(false)} onDone={(m) => { setNewIdx(false); setMsg(m); load(); }} />}
      {propose && <ValueModal idx={propose} onClose={() => setPropose(null)} onDone={(m) => { setPropose(null); setMsg(m); load(); }} />}
      {preview && <PreviewModal v={preview} onClose={() => setPreview(null)} />}
      <ReasonModal open={!!reject} title="Reject index value" danger onClose={() => setReject(null)} onSubmit={async (reason) => {
        try { await apiFetch(`/rate-index-values/${reject.id}/reject`, { method: "POST", body: JSON.stringify({ reason }) }); setMsg(tr("Index value rejected")); load(); }
        catch (e) { setErr(errorText(e)); }
        setReject(null);
      }} />
    </div>
  );
}

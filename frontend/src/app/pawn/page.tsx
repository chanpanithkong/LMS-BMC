"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
// PG-17 Pawn: inspection and valuation, ticket issue, redemption, renewal, the unredeemed-item process
// (notice -> holding -> disposal approval -> sale), custody movements, incidents and vault counts (FR-PWN-001..007, WF-14).
import React, { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Download, Plus, Search, Trash2 } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch, apiFetchPage, downloadFile } from "@/lib/api";
import { errorText, fmtDate, fmtDateTime, fmtMoney, idem, statusLabel } from "@/lib/lms";
import { Button, Card, Input, Modal, PageHeader, Section, Select } from "@/components/ui";
import { Field, KV, ReasonModal, StatusBadge, Tabs } from "@/components/lms-ui";
import { Alert, Empty, TableHead } from "@/components/servicing";

type TabKey = "tickets" | "inspections" | "disposals" | "vault" | "incidents";
const td = "px-2 py-2";
const METHODS = ["CASH", "BANK_TRANSFER", "WALLET"];

function useStaff() {
  const [staff, setStaff] = useState<any[]>([]);
  useEffect(() => { apiFetch<any[]>("/pawn/staff").then(setStaff).catch(() => setStaff([])); }, []);
  return staff;
}

function StaffSelect({ value, onChange, staff }: { value: string; onChange: (v: string) => void; staff: any[] }) {
  const { tr } = useAuth();
  return (
    <Select value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{tr("Choose")}</option>
      {staff.map((s) => <option key={s.id} value={s.id}>{s.name ?? s.username} ({s.username})</option>)}
    </Select>
  );
}

/* ------------------------------------------------------------------ inspections (FR-PWN-001) */
const blankItem = () => ({ category: "JEWELLERY", description: "", serial: "", weight_g: "", purity: "", condition: "", proposed_value: "" });

function NewInspection({ open, onClose, onDone, cfg }: { open: boolean; onClose: () => void; onDone: (m: string) => void; cfg: any }) {
  const { tr, lang } = useAuth();
  const [bq, setBq] = useState("");
  const [opts, setOpts] = useState<any[]>([]);
  const [b, setB] = useState<any>(null);
  const [currency, setCurrency] = useState("USD");
  const [items, setItems] = useState<any[]>([blankItem()]);
  const [notes, setNotes] = useState("");
  const [err, setErr] = useState("");
  useEffect(() => {
    if (!open) { setB(null); setItems([blankItem()]); setNotes(""); setErr(""); setBq(""); return; }
    const t = setTimeout(() => {
      const sp = new URLSearchParams({ page_size: "8" });
      if (bq) sp.set("q", bq);
      apiFetchPage<any>(`/borrowers?${sp}`).then((r) => setOpts(r.data)).catch(() => setOpts([]));
    }, 250);
    return () => clearTimeout(t);
  }, [bq, open]);
  const set = (i: number, k: string, v: string) => setItems(items.map((x, j) => (j === i ? { ...x, [k]: v } : x)));
  const submit = async () => {
    try {
      await apiFetch("/pawn/inspections", { method: "POST", body: JSON.stringify({
        borrower_id: b.id, currency, notes: notes || null,
        items: items.map((x) => ({ ...x, serial: x.serial || null, purity: x.purity || null, weight_g: x.weight_g || null })),
      }) });
      onDone(tr("Inspection recorded; waiting for valuation approval"));
    } catch (e) { setErr(errorText(e)); }
  };
  return (
    <Modal open={open} onClose={onClose} title="New pawn inspection" maxWidth="max-w-4xl">
      <div className="space-y-4">
        {!b ? (
          <div className="space-y-2">
            <div className="relative"><Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input className="pl-9" placeholder="Search borrower by name, code or phone..." value={bq} onChange={(e) => setBq(e.target.value)} /></div>
            <div className="divide-y divide-border rounded-lg border border-border">
              {opts.map((o) => (
                <button key={o.id} type="button" className="flex w-full justify-between px-3 py-2 text-left text-sm hover:bg-muted/50" onClick={() => setB(o)}>
                  <span className="khmer-safe">{lang === "km" && o.name_km ? o.name_km : o.name_en}</span><span className="font-mono text-xs text-muted-foreground">{o.customer_code} · {o.phone}</span>
                </button>
              ))}
              {opts.length === 0 && <div className="p-3 text-center text-xs text-muted-foreground khmer-safe">{tr("No borrowers found")}</div>}
            </div>
          </div>
        ) : (
          <div className="flex items-center justify-between rounded-lg bg-muted/50 px-3 py-2 text-sm">
            <span className="khmer-safe">{tr("Pledger")}: <b>{b.name_en}</b> · {b.customer_code}</span>
            <Button size="sm" variant="outline" onClick={() => setB(null)}>{tr("Change")}</Button>
          </div>
        )}
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Currency"><Select value={currency} onChange={(e) => setCurrency(e.target.value)}><option value="USD">USD</option><option value="KHR">KHR</option></Select></Field>
          <Field label="Notes" className="sm:col-span-2"><Input value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
        </div>
        {items.map((x, i) => (
          <Card key={i} className="space-y-2 p-3">
            <div className="flex items-center justify-between text-xs font-semibold khmer-safe">{tr("Item")} {i + 1}
              {items.length > 1 && <Button size="sm" variant="outline" tooltip={tr("Remove")} onClick={() => setItems(items.filter((_, j) => j !== i))}><Trash2 className="size-3.5" /></Button>}</div>
            <div className="grid gap-2 sm:grid-cols-4">
              <Field label="Category"><Select value={x.category} onChange={(e) => set(i, "category", e.target.value)}>
                {(cfg?.categories ?? []).map((c: string) => <option key={c} value={c}>{tr(statusLabel(c))}</option>)}</Select></Field>
              <Field label="Description" required className="sm:col-span-3"><Input value={x.description} onChange={(e) => set(i, "description", e.target.value)} /></Field>
              <Field label="Serial or mark"><Input value={x.serial} onChange={(e) => set(i, "serial", e.target.value)} /></Field>
              <Field label="Weight (g)"><Input type="number" step="0.001" value={x.weight_g} onChange={(e) => set(i, "weight_g", e.target.value)} /></Field>
              <Field label="Purity"><Input value={x.purity} onChange={(e) => set(i, "purity", e.target.value)} /></Field>
              <Field label="Proposed value" required><Input type="number" step="0.01" value={x.proposed_value} onChange={(e) => set(i, "proposed_value", e.target.value)} /></Field>
              <Field label="Condition" required className="sm:col-span-4"><Input value={x.condition} onChange={(e) => set(i, "condition", e.target.value)} /></Field>
            </div>
          </Card>
        ))}
        <Button variant="outline" onClick={() => setItems([...items, blankItem()])}><Plus className="size-4" /> {tr("Add item")}</Button>
        {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
        <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>{tr("Cancel")}</Button>
          <Button disabled={!b} onClick={submit}>{tr("Save inspection")}</Button></div>
      </div>
    </Modal>
  );
}

function ValueModal({ insp, onClose, onDone }: { insp: any; onClose: () => void; onDone: (m: string) => void }) {
  const { tr } = useAuth();
  const [vals, setVals] = useState<Record<string, string>>({});
  const [note, setNote] = useState("");
  const [err, setErr] = useState("");
  useEffect(() => { if (insp) setVals(Object.fromEntries(insp.items.map((x: any) => [x.asset_id, x.proposed_value]))); }, [insp]);
  if (!insp) return null;
  return (
    <Modal open onClose={onClose} title="Approve valuation">
      <div className="space-y-3">
        <p className="text-sm">{insp.number} · {insp.borrower_name}</p>
        {insp.items.map((x: any) => (
          <div key={x.asset_id} className="grid grid-cols-3 items-center gap-2 text-sm">
            <span className="col-span-2 khmer-safe">{x.description}<div className="text-xs text-muted-foreground">{tr("Proposed")}: {fmtMoney(x.proposed_value, insp.currency)}</div></span>
            <Input type="number" step="0.01" value={vals[x.asset_id] ?? ""} onChange={(e) => setVals({ ...vals, [x.asset_id]: e.target.value })} />
          </div>
        ))}
        <Field label="Note"><Input value={note} onChange={(e) => setNote(e.target.value)} /></Field>
        {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
        <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>{tr("Cancel")}</Button>
          <Button onClick={async () => {
            try { await apiFetch(`/pawn/inspections/${insp.id}/valuation`, { method: "POST", body: JSON.stringify({ values: vals, note: note || null }) }); onDone(tr("Valuation approved")); }
            catch (e) { setErr(errorText(e)); }
          }}>{tr("Approve valuation")}</Button></div>
      </div>
    </Modal>
  );
}

function IssueTicket({ insp, cfg, onClose, onDone }: { insp: any; cfg: any; onClose: () => void; onDone: (m: string, t: any) => void }) {
  const { tr } = useAuth();
  const staff = useStaff();
  const p = cfg?.products?.[0];
  const max = insp ? (Number(insp.approved_total) * Number(p?.ltv_pct ?? 70) / 100).toFixed(2) : "0";
  const [f, setF] = useState<any>({ amount: "", term_months: "1", seal_no: "", vault_location: "Vault A", second_custodian_id: "", method: "CASH", persons: [] as any[] });
  const [key] = useState(() => idem());
  const [err, setErr] = useState("");
  if (!insp) return null;
  return (
    <Modal open onClose={onClose} title="Issue pawn ticket">
      <div className="space-y-3">
        <KV rows={[["Inspection", insp.number], ["Pledger", insp.borrower_name], ["Approved value", fmtMoney(insp.approved_total, insp.currency)],
          ["Maximum loan", `${fmtMoney(max, insp.currency)} (${p?.ltv_pct ?? 70} %)`], ["Interest rate", p ? `${p.rate} % ${tr(statusLabel(p.rate_unit))}` : "—"]]} />
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Loan amount" required><Input type="number" step="0.01" value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} /></Field>
          <Field label="Term (months)" required><Input type="number" min={p?.min_term ?? 1} max={p?.max_term ?? 6} value={f.term_months} onChange={(e) => setF({ ...f, term_months: e.target.value })} /></Field>
          <Field label="Seal number" required><Input value={f.seal_no} onChange={(e) => setF({ ...f, seal_no: e.target.value })} /></Field>
          <Field label="Vault location" required><Input value={f.vault_location} onChange={(e) => setF({ ...f, vault_location: e.target.value })} /></Field>
          <Field label="Second custodian" required hint="Dual control: another staff member witnesses the sealing"><StaffSelect staff={staff} value={f.second_custodian_id} onChange={(v) => setF({ ...f, second_custodian_id: v })} /></Field>
          <Field label="Payment method"><Select value={f.method} onChange={(e) => setF({ ...f, method: e.target.value })}>{METHODS.map((m) => <option key={m} value={m}>{tr(statusLabel(m))}</option>)}</Select></Field>
        </div>
        <div className="space-y-2">
          <div className="text-xs font-semibold khmer-safe">{tr("Authorised persons who may redeem")}</div>
          {f.persons.map((x: any, i: number) => (
            <div key={i} className="grid grid-cols-3 gap-2">
              <Input placeholder="Name" value={x.name} onChange={(e) => setF({ ...f, persons: f.persons.map((y: any, j: number) => j === i ? { ...y, name: e.target.value } : y) })} />
              <Input placeholder="Relationship" value={x.relationship} onChange={(e) => setF({ ...f, persons: f.persons.map((y: any, j: number) => j === i ? { ...y, relationship: e.target.value } : y) })} />
              <Input placeholder="ID number" value={x.id_number} onChange={(e) => setF({ ...f, persons: f.persons.map((y: any, j: number) => j === i ? { ...y, id_number: e.target.value } : y) })} />
            </div>
          ))}
          {f.persons.length < 3 && <Button size="sm" variant="outline" onClick={() => setF({ ...f, persons: [...f.persons, { name: "", relationship: "", id_number: "" }] })}><Plus className="size-3.5" /> {tr("Add person")}</Button>}
        </div>
        {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
        <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>{tr("Cancel")}</Button>
          <Button disabled={!f.amount || !f.seal_no || !f.second_custodian_id} onClick={async () => {
            try {
              const t = await apiFetch<any>("/pawn/tickets", { method: "POST", headers: key, body: JSON.stringify({
                inspection_id: insp.id, amount: f.amount, term_months: Number(f.term_months), seal_no: f.seal_no, vault_location: f.vault_location,
                second_custodian_id: f.second_custodian_id, method: f.method, authorised_persons: f.persons.filter((x: any) => x.name) }) });
              onDone(`${tr("Ticket issued")} ${t.number}`, t);
            } catch (e) { setErr(errorText(e)); }
          }}>{tr("Issue ticket and pay out")}</Button></div>
      </div>
    </Modal>
  );
}

function Inspections({ cfg, onTicket }: { cfg: any; onTicket: (t: any) => void }) {
  const { tr, can } = useAuth();
  const [rows, setRows] = useState<any[]>([]);
  const [status, setStatus] = useState("INSPECTED,VALUED");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState<any>(null);
  const [issue, setIssue] = useState<any>(null);
  const [reject, setReject] = useState<any>(null);
  const load = useCallback(() => apiFetch<any[]>(`/pawn/inspections${status ? `?status=${status}` : ""}`).then((r) => { setRows(r); setErr(""); }).catch((e) => setErr(errorText(e))), [status]);
  useEffect(() => { load(); }, [load]);
  const done = (m: string) => { setMsg(m); setOpen(false); setValue(null); setIssue(null); load(); };
  return (
    <div className="space-y-4">
      <Alert err={err} msg={msg} />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Select className="w-52" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="INSPECTED,VALUED">{tr("Open")}</option>{["INSPECTED", "VALUED", "TICKETED", "REJECTED"].map((s) => <option key={s} value={s}>{tr(statusLabel(s))}</option>)}<option value="">{tr("All")}</option></Select>
        {can("pawn", "create") && <Button disabled={!cfg?.enabled} onClick={() => setOpen(true)}><Plus className="size-4" /> {tr("New inspection")}</Button>}
      </div>
      <Card className="overflow-hidden"><div className="overflow-x-auto">
        <table className="w-full min-w-[900px] text-left text-sm">
          <TableHead cols={["Number", "Pledger", "Items", ["Proposed", "r"], ["Approved", "r"], "Inspector", "Status", ""]} />
          <tbody className="divide-y divide-border">
            {rows.map((i) => (
              <tr key={i.id} className="hover:bg-muted/40">
                <td className={`${td} font-mono text-xs`}>{i.number}<div className="text-muted-foreground">{fmtDateTime(i.created_at)}</div></td>
                <td className={`${td} text-xs khmer-safe`}>{i.borrower_name}</td>
                <td className={`${td} text-xs khmer-safe`}>{i.items.map((x: any) => x.description).join("; ")}</td>
                <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(i.proposed_total, i.currency)}</td>
                <td className={`${td} text-right font-mono text-xs`}>{i.approved_total ? fmtMoney(i.approved_total, i.currency) : "—"}</td>
                <td className={`${td} text-xs`}>{i.inspector}{i.valued_by && <div className="text-muted-foreground">{tr("Valued by")} {i.valued_by}</div>}</td>
                <td className={`${td}`}><StatusBadge status={i.status} /></td>
                <td className={`${td} space-x-1 text-right whitespace-nowrap`}>
                  {i.actions.includes("value") && <Button size="sm" onClick={() => setValue(i)}>{tr("Value")}</Button>}
                  {i.actions.includes("reject") && <Button size="sm" variant="outline" onClick={() => setReject(i)}>{tr("Reject")}</Button>}
                  {i.actions.includes("issue_ticket") && <Button size="sm" onClick={() => setIssue(i)}>{tr("Issue ticket")}</Button>}
                </td>
              </tr>
            ))}
            {rows.length === 0 && <Empty cols={8} text="No inspections" />}
          </tbody>
        </table>
      </div></Card>
      <NewInspection open={open} onClose={() => setOpen(false)} onDone={done} cfg={cfg} />
      <ValueModal insp={value} onClose={() => setValue(null)} onDone={done} />
      <IssueTicket insp={issue} cfg={cfg} onClose={() => setIssue(null)} onDone={(m, t) => { done(m); onTicket(t); }} />
      <ReasonModal open={!!reject} title="Reject inspection" danger onClose={() => setReject(null)} onSubmit={async (reason) => {
        await apiFetch(`/pawn/inspections/${reject.id}/reject`, { method: "POST", body: JSON.stringify({ reason }) }); setReject(null); done(tr("Inspection rejected"));
      }} />
    </div>
  );
}

/* ------------------------------------------------------------------ tickets (FR-PWN-002..006) */
function RedeemModal({ t, onClose, onDone }: { t: any; onClose: () => void; onDone: (m: string) => void }) {
  const { tr } = useAuth();
  const staff = useStaff();
  const [q, setQ] = useState<any>(null);
  const [f, setF] = useState<any>({ redeemer_name: "", redeemer_id_number: "", second_custodian_id: "", method: "CASH", acknowledged: false, item_ids: [] as string[] });
  const [key] = useState(() => idem());
  const [err, setErr] = useState("");
  useEffect(() => { apiFetch<any>(`/pawn/tickets/${t.id}/redemption-quote`).then(setQ).catch((e) => setErr(errorText(e))); }, [t.id]);
  const held = t.items.filter((x: any) => x.status === "IN_CUSTODY");
  const partial = f.item_ids.length > 0 && f.item_ids.length < held.length;
  const due = Number(q?.total ?? t.owing);
  return (
    <Modal open onClose={onClose} title="Redeem pawned items">
      <div className="space-y-3">
        <KV rows={[["Ticket", t.number], ["Amount to redeem today", q ? fmtMoney(q.total, t.currency) : "…"]]} />
        <div className="space-y-1">
          <div className="text-xs font-semibold khmer-safe">{tr("Items to release")}</div>
          {held.map((x: any) => (
            <label key={x.asset_id} className="flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={f.item_ids.includes(x.asset_id)}
              onChange={(e) => setF({ ...f, item_ids: e.target.checked ? [...f.item_ids, x.asset_id] : f.item_ids.filter((y: string) => y !== x.asset_id) })} />
              {x.code} · {x.description}</label>
          ))}
          <div className="text-[11px] text-muted-foreground khmer-safe">{tr("Leave all unticked to release every item. A partial release needs the items kept to cover the debt.")}</div>
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Redeemer name" required><Input value={f.redeemer_name} onChange={(e) => setF({ ...f, redeemer_name: e.target.value })} /></Field>
          <Field label="Redeemer ID number" required hint="Must match the pledger or an authorised person"><Input value={f.redeemer_id_number} onChange={(e) => setF({ ...f, redeemer_id_number: e.target.value })} /></Field>
          <Field label="Second custodian" required><StaffSelect staff={staff} value={f.second_custodian_id} onChange={(v) => setF({ ...f, second_custodian_id: v })} /></Field>
          {!partial && due > 0 && <Field label="Payment method"><Select value={f.method} onChange={(e) => setF({ ...f, method: e.target.value })}>{METHODS.map((m) => <option key={m} value={m}>{tr(statusLabel(m))}</option>)}</Select></Field>}
        </div>
        <label className="flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={f.acknowledged} onChange={(e) => setF({ ...f, acknowledged: e.target.checked })} />{tr("The redeemer checked the items and acknowledges receipt")}</label>
        {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
        <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>{tr("Cancel")}</Button>
          <Button disabled={!f.acknowledged || !f.second_custodian_id || !f.redeemer_id_number} onClick={async () => {
            try {
              const r = await apiFetch<any>(`/pawn/tickets/${t.id}/redeem`, { method: "POST", headers: key, body: JSON.stringify({
                redeemer_name: f.redeemer_name, redeemer_id_number: f.redeemer_id_number, acknowledged: f.acknowledged, second_custodian_id: f.second_custodian_id,
                item_ids: f.item_ids.length ? f.item_ids : null,
                payment: !partial && due > 0 ? { amount: q?.total ?? t.owing, method: f.method } : null }) });
              onDone(`${tr("Items released")}${r.receipt ? ` · ${tr("Receipt")} ${r.receipt}` : ""}`);
            } catch (e) { setErr(errorText(e)); }
          }}>{tr("Redeem")}</Button></div>
      </div>
    </Modal>
  );
}

function ExtendModal({ t, onClose, onDone }: { t: any; onClose: () => void; onDone: (m: string) => void }) {
  const { tr } = useAuth();
  const [months, setMonths] = useState(1);
  const [method, setMethod] = useState("CASH");
  const [q, setQ] = useState<any>(null);
  const [key] = useState(() => idem());
  const [err, setErr] = useState("");
  useEffect(() => { apiFetch<any>(`/pawn/tickets/${t.id}/extension-quote?months=${months}`).then((x) => { setQ(x); setErr(""); }).catch((e) => setErr(errorText(e))); }, [t.id, months]);
  return (
    <Modal open onClose={onClose} title="Renew pawn ticket">
      <div className="space-y-3">
        <Field label="Months"><Input type="number" min={1} max={12} value={months} onChange={(e) => setMonths(Number(e.target.value) || 1)} /></Field>
        {q && <KV single rows={[["Interest to date", fmtMoney(q.interest_to_date, t.currency)], ["Fees", fmtMoney(q.fees, t.currency)], ["Penalties", fmtMoney(q.penalties, t.currency)],
          ["Extension fee", fmtMoney(q.extension_fee, t.currency)], ["Total to pay now", <b key="t">{fmtMoney(q.total, t.currency)}</b>], ["Principal stays", fmtMoney(q.principal, t.currency)],
          ["New maturity", fmtDate(q.new_maturity)], ["Renewals used", `${q.extensions_used} / ${q.max_extensions}`]]} />}
        <Field label="Payment method"><Select value={method} onChange={(e) => setMethod(e.target.value)}>{METHODS.map((m) => <option key={m} value={m}>{tr(statusLabel(m))}</option>)}</Select></Field>
        {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
        <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>{tr("Cancel")}</Button>
          <Button disabled={!q} onClick={async () => {
            try { await apiFetch(`/pawn/tickets/${t.id}/extend`, { method: "POST", headers: key, body: JSON.stringify({ months, method, expected_total: q.total }) }); onDone(tr("Ticket renewed")); }
            catch (e) { setErr(errorText(e)); }
          }}>{tr("Collect and renew")}</Button></div>
      </div>
    </Modal>
  );
}

function SimpleForm({ title, fields, submit, onClose, onDone, ok }: { title: string; fields: [string, string, string?][]; submit: (v: Record<string, string>) => Promise<unknown>; onClose: () => void; onDone: (m: string) => void; ok: string }) {
  const { tr } = useAuth();
  const staff = useStaff();
  const [v, setV] = useState<Record<string, string>>({});
  const [err, setErr] = useState("");
  return (
    <Modal open onClose={onClose} title={title}>
      <div className="space-y-3">
        {fields.map(([k, label, kind]) => (
          <Field key={k} label={label}>
            {kind === "staff" ? <StaffSelect staff={staff} value={v[k] ?? ""} onChange={(x) => setV({ ...v, [k]: x })} />
              : kind?.startsWith("opts:") ? <Select value={v[k] ?? ""} onChange={(e) => setV({ ...v, [k]: e.target.value })}><option value="">{tr("Choose")}</option>{kind.slice(5).split(",").map((o) => { const [val, lbl] = o.split("="); return <option key={val} value={val}>{lbl ?? tr(statusLabel(val))}</option>; })}</Select>
              : kind === "text" ? <textarea className="min-h-20 w-full rounded-lg border border-input bg-background p-2 text-sm" value={v[k] ?? ""} onChange={(e) => setV({ ...v, [k]: e.target.value })} />
              : <Input type={kind === "number" ? "number" : "text"} value={v[k] ?? ""} onChange={(e) => setV({ ...v, [k]: e.target.value })} />}
          </Field>
        ))}
        {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
        <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>{tr("Cancel")}</Button>
          <Button onClick={async () => { try { await submit(v); onDone(tr(ok)); } catch (e) { setErr(errorText(e)); } }}>{tr("Confirm")}</Button></div>
      </div>
    </Modal>
  );
}

function TicketDetail({ id, onClose, onChanged }: { id: string; onClose: () => void; onChanged: () => void }) {
  const { tr, lang, can } = useAuth();
  const [t, setT] = useState<any>(null);
  const [moves, setMoves] = useState<any[]>([]);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [dlg, setDlg] = useState<string>("");
  const load = useCallback(() => {
    apiFetch<any>(`/pawn/tickets/${id}`).then(setT).catch((e) => setErr(errorText(e)));
    apiFetch<any[]>(`/pawn/tickets/${id}/movements`).then(setMoves).catch(() => setMoves([]));
  }, [id]);
  useEffect(() => { load(); }, [load]);
  const done = (m: string) => { setDlg(""); setMsg(m); setErr(""); load(); onChanged(); };
  if (!t) return <Modal open onClose={onClose} title="Pawn ticket"><Alert err={err} /></Modal>;
  const sale = t.disposals.find((d: any) => d.actions.includes("sell"));
  return (
    <Modal open onClose={onClose} title={`${tr("Pawn ticket")} ${t.number}`} maxWidth="max-w-5xl">
      <div className="space-y-4">
        <Alert err={err} msg={msg} />
        <div className="flex flex-wrap items-center gap-2">
          <StatusBadge status={t.status} />
          {t.overdue_days > 0 && ["ACTIVE", "NOTICE_SENT", "DISPOSAL_PENDING"].includes(t.status) && <span className="text-xs font-semibold text-danger">{t.overdue_days} {tr("days past maturity")}</span>}
          <div className="ml-auto flex flex-wrap gap-1">
            {t.actions.includes("redeem") && <Button size="sm" onClick={() => setDlg("redeem")}>{tr("Redeem")}</Button>}
            {t.actions.includes("extend") && <Button size="sm" variant="outline" onClick={() => setDlg("extend")}>{tr("Renew")}</Button>}
            {t.actions.includes("notice") && <Button size="sm" variant="outline" onClick={() => setDlg("notice")}>{tr("Send notice")}</Button>}
            {t.actions.includes("dispose") && <Button size="sm" variant="danger" onClick={() => setDlg("dispose")}>{tr("Request disposal")}</Button>}
            {sale && <Button size="sm" variant="danger" onClick={() => setDlg("sale")}>{tr("Record sale")}</Button>}
            {can("pawn", "update") && ["ACTIVE", "NOTICE_SENT", "DISPOSAL_PENDING", "DISPOSAL_APPROVED"].includes(t.status) && <Button size="sm" variant="outline" onClick={() => setDlg("move")}>{tr("Move")}</Button>}
            {can("pawn", "update") && <Button size="sm" variant="outline" onClick={() => setDlg("incident")}>{tr("Report incident")}</Button>}
            <Button size="sm" variant="outline" tooltip={tr("Print ticket")} onClick={() => downloadFile(`/pawn/tickets/${t.id}/ticket.pdf?lang=${lang}`, `${t.number}.pdf`).catch((e) => setErr(errorText(e)))}><Download className="size-3.5" /></Button>
          </div>
        </div>
        <KV rows={[["Pledger", lang === "km" && t.borrower_name_km ? t.borrower_name_km : t.borrower_name], ["Loan account", <Link key="l" href={`/loans/${t.loan_id}`} className="text-primary hover:underline">{t.account_no}</Link>],
          ["Principal", fmtMoney(t.principal, t.currency)], ["Owing today", fmtMoney(t.owing, t.currency)], ["Appraised value", fmtMoney(t.appraised_value, t.currency)],
          ["Loan-to-value", `${t.ltv_pct} %`], ["Issue date", fmtDate(t.issue_date)], ["Maturity date", fmtDate(t.maturity_date)], ["Renewals", t.extensions],
          ["Seal number", t.seal_no], ["Vault location", t.vault_location], ["Notice sent", t.notice_sent_on ? `${fmtDate(t.notice_sent_on)} · ${tr(statusLabel(t.notice_channel))}` : "—"],
          ["Holding period ends", t.holding_until ? fmtDate(t.holding_until) : "—"], ["Issued by", t.issued_by]]} />
        <Section title="Items" flush>
          <table className="w-full text-left text-sm">
            <TableHead cols={["Code", "Item", "Serial or mark", "Condition", ["Value", "r"], "Location", "Status"]} />
            <tbody className="divide-y divide-border">
              {t.items.map((x: any) => (
                <tr key={x.asset_id}><td className={`${td} font-mono text-xs`}>{x.code}</td><td className={`${td} text-xs khmer-safe`}>{tr(statusLabel(x.category))} · {x.description}{x.weight_g && <span className="text-muted-foreground"> · {x.weight_g} g {x.purity ?? ""}</span>}</td>
                  <td className={`${td} text-xs`}>{x.serial ?? x.identifier}</td><td className={`${td} text-xs`}>{x.condition}</td>
                  <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(x.value, t.currency)}</td><td className={`${td} text-xs`}>{x.location}</td><td className={td}><StatusBadge status={x.status} /></td></tr>
              ))}
            </tbody>
          </table>
        </Section>
        {t.authorised_persons.length > 0 && <Section title="Authorised persons"><div className="text-sm">{t.authorised_persons.map((p: any) => `${p.name} (${p.relationship}, …${p.id_last4})`).join("; ")}</div></Section>}
        {t.disposals.length > 0 && <Section title="Disposals" flush><DisposalTable rows={t.disposals} currency={t.currency} onChanged={done} onError={setErr} /></Section>}
        <div className="grid gap-4 lg:grid-cols-2">
          <Section title="Custody movements" flush>
            <table className="w-full text-left text-sm"><TableHead cols={["When", "Item", "From → to", "By"]} />
              <tbody className="divide-y divide-border">{moves.map((m: any) => (
                <tr key={`${m.item}-${m.at}`}><td className={`${td} text-xs`}>{fmtDateTime(m.at)}</td><td className={`${td} font-mono text-xs`}>{m.item}</td><td className={`${td} text-xs`}>{m.from ?? "—"} → {m.to}</td><td className={`${td} text-xs`}>{m.responsible}</td></tr>))}
                {moves.length === 0 && <Empty cols={4} />}</tbody></table>
          </Section>
          <Section title="History" flush>
            <div className="divide-y divide-border">{[...t.history].reverse().map((h: any, i: number) => (
              <div key={i} className="px-4 py-2 text-xs"><b>{tr(statusLabel(h.event))}</b> · {fmtDateTime(h.at)} · {h.by}
                <div className="text-muted-foreground">{Object.entries(h).filter(([k]) => !["at", "event", "by"].includes(k)).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(" · ")}</div></div>))}
              {t.history.length === 0 && <div className="p-4 text-center text-xs text-muted-foreground">—</div>}</div>
          </Section>
        </div>
      </div>
      {dlg === "redeem" && <RedeemModal t={t} onClose={() => setDlg("")} onDone={done} />}
      {dlg === "extend" && <ExtendModal t={t} onClose={() => setDlg("")} onDone={done} />}
      {dlg === "notice" && <SimpleForm title="Send notice to the pledger" ok="Notice recorded" onClose={() => setDlg("")} onDone={done}
        fields={[["channel", "Channel", "opts:LETTER,SMS,PHONE,VISIT"], ["note", "Note", "text"]]}
        submit={(v) => apiFetch(`/pawn/tickets/${t.id}/notice`, { method: "POST", body: JSON.stringify({ channel: v.channel, note: v.note || null }) })} />}
      {dlg === "dispose" && <SimpleForm title="Request disposal" ok="Disposal requested; waiting for approval" onClose={() => setDlg("")} onDone={done}
        fields={[["reason", "Reason", "text"], ["minimum_price", "Minimum sale price", "number"]]}
        submit={(v) => apiFetch(`/pawn/tickets/${t.id}/dispose`, { method: "POST", body: JSON.stringify({ reason: v.reason, minimum_price: v.minimum_price || null }) })} />}
      {dlg === "sale" && sale && <SaleForm d={sale} currency={t.currency} onClose={() => setDlg("")} onDone={done} />}
      {dlg === "move" && <SimpleForm title="Move items" ok="Movement recorded" onClose={() => setDlg("")} onDone={done}
        fields={[["to_location", "New location"], ["second_custodian_id", "Second custodian", "staff"], ["note", "Note"]]}
        submit={(v) => apiFetch(`/pawn/tickets/${t.id}/move`, { method: "POST", body: JSON.stringify({ to_location: v.to_location, second_custodian_id: v.second_custodian_id, note: v.note || null }) })} />}
      {dlg === "incident" && <SimpleForm title="Report incident" ok="Incident reported" onClose={() => setDlg("")} onDone={done}
        fields={[["asset_id", "Item", `opts:${t.items.map((x: any) => `${x.asset_id}=${x.code}`).join(",")}`], ["kind", "Kind", "opts:MISSING,DAMAGED"], ["description", "Description", "text"]]}
        submit={(v) => apiFetch("/pawn/incidents", { method: "POST", body: JSON.stringify(v) })} />}
    </Modal>
  );
}

function SaleForm({ d, currency, onClose, onDone }: { d: any; currency: string; onClose: () => void; onDone: (m: string) => void }) {
  const [key] = useState(() => idem());
  return <SimpleForm title={`Record sale · ${d.number}`} ok="Sale recorded" onClose={onClose} onDone={onDone}
    fields={[["sale_amount", `Sale amount (${currency})`, "number"], ["buyer", "Buyer"], ["method", "Payment method", `opts:${METHODS.join(",")}`], ["second_custodian_id", "Second custodian", "staff"]]}
    submit={(v) => apiFetch(`/pawn/disposals/${d.id}/sale`, { method: "POST", headers: key, body: JSON.stringify({ ...v, method: v.method || "CASH" }) })} />;
}

function DisposalTable({ rows, currency, showTicket, onChanged, onError }: { rows: any[]; currency?: string; showTicket?: boolean; onChanged: (m: string) => void; onError: (e: string) => void }) {
  const { tr } = useAuth();
  const [rej, setRej] = useState<any>(null);
  const [sell, setSell] = useState<any>(null);
  return (
    <>
      <table className="w-full text-left text-sm">
        <TableHead cols={["Number", ...(showTicket ? ["Ticket"] : []), "Reason", ["Owing at request", "r"], ["Minimum price", "r"], ["Sale", "r"], ["Surplus", "r"], ["Deficit", "r"], "Status", ""]} />
        <tbody className="divide-y divide-border">
          {rows.map((d) => { const c = d.currency ?? currency; return (
            <tr key={d.id}>
              <td className={`${td} font-mono text-xs`}>{d.number}<div className="text-muted-foreground">{d.requested_by}</div></td>
              {showTicket && <td className={`${td} font-mono text-xs`}>{d.ticket_number}</td>}
              <td className={`${td} text-xs`}>{d.reason}{d.decision_note && <div className="text-muted-foreground">{d.decided_by}: {d.decision_note}</div>}</td>
              <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(d.outstanding_at_request, c)}</td>
              <td className={`${td} text-right font-mono text-xs`}>{d.minimum_price ? fmtMoney(d.minimum_price, c) : "—"}</td>
              <td className={`${td} text-right font-mono text-xs`}>{d.sale_amount ? <>{fmtMoney(d.sale_amount, c)}<div className="text-muted-foreground">{d.buyer} · {fmtDate(d.sale_date)}</div></> : "—"}</td>
              <td className={`${td} text-right font-mono text-xs`}>{d.surplus ? fmtMoney(d.surplus, c) : "—"}</td>
              <td className={`${td} text-right font-mono text-xs ${Number(d.deficit) > 0 ? "text-danger" : ""}`}>{d.deficit ? fmtMoney(d.deficit, c) : "—"}</td>
              <td className={td}><StatusBadge status={d.status} /></td>
              <td className={`${td} space-x-1 text-right whitespace-nowrap`}>
                {d.actions.includes("approve") && <Button size="sm" onClick={async () => { try { await apiFetch(`/pawn/disposals/${d.id}/approve`, { method: "POST", body: "{}" }); onChanged(tr("Disposal approved")); } catch (e) { onError(errorText(e)); } }}>{tr("Approve")}</Button>}
                {d.actions.includes("reject") && <Button size="sm" variant="outline" onClick={() => setRej(d)}>{tr("Reject")}</Button>}
                {showTicket && d.actions.includes("sell") && <Button size="sm" variant="danger" onClick={() => setSell(d)}>{tr("Record sale")}</Button>}
              </td>
            </tr>); })}
          {rows.length === 0 && <Empty cols={showTicket ? 10 : 9} text="No disposals" />}
        </tbody>
      </table>
      <ReasonModal open={!!rej} title="Reject disposal" danger onClose={() => setRej(null)} onSubmit={async (comment) => {
        await apiFetch(`/pawn/disposals/${rej.id}/reject`, { method: "POST", body: JSON.stringify({ comment }) }); setRej(null); onChanged(tr("Disposal rejected"));
      }} />
      {sell && <SaleForm d={sell} currency={sell.currency} onClose={() => setSell(null)} onDone={(m) => { setSell(null); onChanged(m); }} />}
    </>
  );
}

function Tickets({ openId, setOpenId }: { openId: string; setOpenId: (id: string) => void }) {
  const { tr, lang } = useAuth();
  const [rows, setRows] = useState<any[]>([]);
  const [status, setStatus] = useState("ACTIVE,NOTICE_SENT,DISPOSAL_PENDING,DISPOSAL_APPROVED");
  const [q, setQ] = useState("");
  const [overdue, setOverdue] = useState(false);
  const [err, setErr] = useState("");
  const load = useCallback(() => {
    const sp = new URLSearchParams();
    if (status) sp.set("status", status);
    if (q) sp.set("q", q);
    if (overdue) sp.set("overdue", "true");
    apiFetch<any[]>(`/pawn/tickets?${sp}`).then((r) => { setRows(r); setErr(""); }).catch((e) => setErr(errorText(e)));
  }, [status, q, overdue]);
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [load]);
  return (
    <div className="space-y-4">
      <Alert err={err} />
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative"><Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input className="w-72 pl-9" placeholder="Ticket, seal, pledger or loan..." value={q} onChange={(e) => setQ(e.target.value)} /></div>
        <Select className="w-52" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="ACTIVE,NOTICE_SENT,DISPOSAL_PENDING,DISPOSAL_APPROVED">{tr("Open")}</option>
          {["ACTIVE", "NOTICE_SENT", "DISPOSAL_PENDING", "DISPOSAL_APPROVED", "REDEEMED", "DISPOSED"].map((s) => <option key={s} value={s}>{tr(statusLabel(s))}</option>)}<option value="">{tr("All")}</option></Select>
        <label className="flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={overdue} onChange={(e) => setOverdue(e.target.checked)} />{tr("Past maturity")}</label>
      </div>
      <Card className="overflow-hidden"><div className="overflow-x-auto">
        <table className="w-full min-w-[1000px] text-left text-sm">
          <TableHead cols={["Ticket", "Pledger", ["Principal", "r"], ["Appraised", "r"], "Issued", "Maturity", "Seal", "Status"]} />
          <tbody className="divide-y divide-border">
            {rows.map((t) => (
              <tr key={t.id} className="cursor-pointer hover:bg-muted/40" onClick={() => setOpenId(t.id)}>
                <td className={`${td} font-mono text-xs font-semibold text-primary`}>{t.number}<div className="font-normal text-muted-foreground">{t.account_no}</div></td>
                <td className={`${td} text-xs khmer-safe`}>{lang === "km" && t.borrower_name_km ? t.borrower_name_km : t.borrower_name}</td>
                <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(t.principal, t.currency)}</td>
                <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(t.appraised_value, t.currency)}</td>
                <td className={`${td} text-xs`}>{fmtDate(t.issue_date)}</td>
                <td className={`${td} text-xs`}>{fmtDate(t.maturity_date)}{t.overdue_days > 0 && ["ACTIVE", "NOTICE_SENT", "DISPOSAL_PENDING"].includes(t.status) && <div className="font-semibold text-danger">+{t.overdue_days} {tr("days")}</div>}</td>
                <td className={`${td} font-mono text-xs`}>{t.seal_no}</td>
                <td className={td}><StatusBadge status={t.status} /></td>
              </tr>
            ))}
            {rows.length === 0 && <Empty cols={8} text="No pawn tickets" />}
          </tbody>
        </table>
      </div></Card>
      {openId && <TicketDetail id={openId} onClose={() => setOpenId("")} onChanged={load} />}
    </div>
  );
}

function Disposals() {
  const { tr } = useAuth();
  const [rows, setRows] = useState<any[]>([]);
  const [status, setStatus] = useState("PENDING_APPROVAL,APPROVED");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const load = useCallback(() => apiFetch<any[]>(`/pawn/disposals${status ? `?status=${status}` : ""}`).then((r) => { setRows(r); setErr(""); }).catch((e) => setErr(errorText(e))), [status]);
  useEffect(() => { load(); }, [load]);
  return (
    <div className="space-y-4">
      <Alert err={err} msg={msg} />
      <Select className="w-52" value={status} onChange={(e) => setStatus(e.target.value)}>
        <option value="PENDING_APPROVAL,APPROVED">{tr("Open")}</option>{["PENDING_APPROVAL", "APPROVED", "SOLD", "REJECTED"].map((s) => <option key={s} value={s}>{tr(statusLabel(s))}</option>)}<option value="">{tr("All")}</option></Select>
      <Card className="overflow-hidden"><div className="overflow-x-auto"><DisposalTable rows={rows} showTicket onChanged={(m) => { setMsg(m); load(); }} onError={setErr} /></div></Card>
    </div>
  );
}

function Vault() {
  const { tr, can } = useAuth();
  const staff = useStaff();
  const [rows, setRows] = useState<any[]>([]);
  const [seals, setSeals] = useState("");
  const [second, setSecond] = useState("");
  const [note, setNote] = useState("");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const load = useCallback(() => apiFetch<any[]>("/pawn/vault-counts").then(setRows).catch((e) => setErr(errorText(e))), []);
  useEffect(() => { load(); }, [load]);
  return (
    <div className="space-y-4">
      <Alert err={err} msg={msg} />
      {can("pawn", "approve") && (
        <Section title="Record a vault count" description="Enter every seal number found in the vault, one per line; the system compares them with open tickets.">
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Seal numbers counted" className="sm:col-span-2"><textarea className="min-h-28 w-full rounded-lg border border-input bg-background p-2 font-mono text-sm" value={seals} onChange={(e) => setSeals(e.target.value)} /></Field>
            <div className="space-y-3">
              <Field label="Second counter" required><StaffSelect staff={staff} value={second} onChange={setSecond} /></Field>
              <Field label="Note"><Input value={note} onChange={(e) => setNote(e.target.value)} /></Field>
              <Button disabled={!second} onClick={async () => {
                try {
                  const r = await apiFetch<any>("/pawn/vault-counts", { method: "POST", body: JSON.stringify({ seals_counted: seals.split(/[\s,;]+/).filter(Boolean), second_counter_id: second, note: note || null }) });
                  setMsg(r.status === "MATCHED" ? tr("Vault count matches the open tickets") : tr("Differences found; the owner has been notified")); setErr(""); setSeals(""); load();
                } catch (e) { setErr(errorText(e)); }
              }}>{tr("Save count")}</Button>
            </div>
          </div>
        </Section>
      )}
      <Card className="overflow-hidden"><table className="w-full text-left text-sm">
        <TableHead cols={["Date", "Counted by", ["Expected", "r"], ["Counted", "r"], "Missing", "Unexpected", "Status"]} />
        <tbody className="divide-y divide-border">
          {rows.map((c) => (
            <tr key={c.id}><td className={`${td} text-xs`}>{fmtDate(c.count_date)}</td><td className={`${td} text-xs`}>{c.counted_by} + {c.second}</td>
              <td className={`${td} text-right text-xs`}>{c.expected.length}</td><td className={`${td} text-right text-xs`}>{c.counted.length}</td>
              <td className={`${td} font-mono text-xs text-danger`}>{c.missing.join(", ") || "—"}</td><td className={`${td} font-mono text-xs text-warning`}>{c.unexpected.join(", ") || "—"}</td>
              <td className={td}><StatusBadge status={c.status} /></td></tr>
          ))}
          {rows.length === 0 && <Empty cols={7} text="No vault counts" />}
        </tbody>
      </table></Card>
    </div>
  );
}

function Incidents() {
  const { tr, can } = useAuth();
  const [rows, setRows] = useState<any[]>([]);
  const [err, setErr] = useState("");
  const [res, setRes] = useState<any>(null);
  const load = useCallback(() => apiFetch<any[]>("/pawn/incidents").then(setRows).catch((e) => setErr(errorText(e))), []);
  useEffect(() => { load(); }, [load]);
  return (
    <div className="space-y-4">
      <Alert err={err} />
      <Card className="overflow-hidden"><table className="w-full text-left text-sm">
        <TableHead cols={["When", "Item", "Kind", "Description", "Reported by", "Status", ""]} />
        <tbody className="divide-y divide-border">
          {rows.map((i) => (
            <tr key={i.id}><td className={`${td} text-xs`}>{fmtDateTime(i.at)}</td><td className={`${td} text-xs`}><span className="font-mono">{i.item}</span> · {i.description_item}</td>
              <td className={td}><StatusBadge status={i.kind} /></td><td className={`${td} text-xs`}>{i.description}{i.resolution && <div className="text-muted-foreground">{i.resolved_by}: {i.resolution}</div>}</td>
              <td className={`${td} text-xs`}>{i.reported_by}</td><td className={td}><StatusBadge status={i.status} /></td>
              <td className={`${td} text-right`}>{i.status === "OPEN" && can("pawn", "approve") && <Button size="sm" variant="outline" onClick={() => setRes(i)}>{tr("Resolve")}</Button>}</td></tr>
          ))}
          {rows.length === 0 && <Empty cols={7} text="No incidents" />}
        </tbody>
      </table></Card>
      <ReasonModal open={!!res} title="Resolve incident" label="Resolution" onClose={() => setRes(null)} onSubmit={async (resolution) => {
        await apiFetch(`/pawn/incidents/${res.id}/resolve`, { method: "POST", body: JSON.stringify({ resolution }) }); setRes(null); load();
      }} />
    </div>
  );
}

function PawnInner() {
  const { tr } = useAuth();
  const sp = useSearchParams();
  const router = useRouter();
  const [cfg, setCfg] = useState<any>(null);
  const [err, setErr] = useState("");
  useEffect(() => { apiFetch<any>("/pawn/config").then(setCfg).catch((e) => setErr(errorText(e))); }, []);
  const tab = (sp.get("tab") as TabKey) || "tickets";
  const ticket = sp.get("ticket") ?? "";
  const go = (k: TabKey, t?: string) => router.replace(`/pawn?tab=${k}${t ? `&ticket=${t}` : ""}`);
  const tabs: { key: TabKey; label: string }[] = [{ key: "tickets", label: "Tickets" }, { key: "inspections", label: "Inspections" },
    { key: "disposals", label: "Disposals" }, { key: "vault", label: "Vault counts" }, { key: "incidents", label: "Incidents" }];
  return (
    <div className="space-y-5">
      <PageHeader title={tr("Pawn")} subtitle={tr("Pledged items, pawn tickets, redemption, renewal and disposal of unredeemed items")} />
      <Alert err={err} />
      {cfg && !cfg.enabled && <Card className="border-warning/40 bg-warning-soft p-4 text-sm text-warning khmer-safe">{tr("The pawn module is switched off. The owner can switch it on in Organisation → Feature modules.")}</Card>}
      {cfg?.enabled && !cfg.legal_process_verified && <Card className="p-3 text-xs text-muted-foreground khmer-safe">{tr("Disposal of unredeemed items stays blocked until the legal disposal process is marked as verified in the settings.")}</Card>}
      <Tabs tabs={tabs} value={tab} onChange={(k) => go(k)} />
      {tab === "tickets" && <Tickets openId={ticket} setOpenId={(id) => go("tickets", id)} />}
      {tab === "inspections" && <Inspections cfg={cfg} onTicket={(t) => go("tickets", t.id)} />}
      {tab === "disposals" && <Disposals />}
      {tab === "vault" && <Vault />}
      {tab === "incidents" && <Incidents />}
    </div>
  );
}

export default function PawnPage() {
  return <Suspense fallback={null}><PawnInner /></Suspense>;
}

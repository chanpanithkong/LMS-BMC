"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
// Phase 5 loan panels: collections (contacts, promises, DPD history), charges and waivers, settlement / prepayment /
// closure / refunds, modifications and schedule versions, statement, borrower consent.
import React, { useCallback, useEffect, useState } from "react";
import { Ban, CheckCircle2, Download, FileText, Phone, Plus, RefreshCw, Wallet, XCircle } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch, downloadFile } from "@/lib/api";
import { errorText, fmtDate, fmtDateTime, fmtMoney, idem, statusLabel } from "@/lib/lms";
import { Badge, Button, Input, Modal, Section, Select } from "@/components/ui";
import { Field, KV, ReasonModal, StatusBadge } from "@/components/lms-ui";
import { Alert, Empty, TableHead, todayIso } from "@/components/servicing";

const td = "px-2 py-2";
const num = `${td} text-right font-mono text-xs`;
export const CONTACT_CHANNELS = ["PHONE", "VISIT", "SMS", "LETTER", "EMAIL", "OTHER"];
export const CONTACT_PERSONS = ["BORROWER", "CO_BORROWER", "GUARANTOR", "REFERENCE", "OTHER"];
export const CONTACT_OUTCOMES = ["REACHED", "NO_ANSWER", "PROMISE", "REFUSED", "WRONG_NUMBER", "PAID", "OTHER"];
const METHODS = ["CASH", "BANK_TRANSFER", "WALLET"];

function useLoader<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [err, setErr] = useState("");
  const load = useCallback(async () => {
    if (!path) return;
    try { setData(await apiFetch<T>(path)); setErr(""); } catch (e) { setErr(errorText(e)); }
  }, [path]);
  useEffect(() => { load(); }, [load]);
  return { data, err, setErr, load };
}

function nowLocal(): string {
  const d = new Date();
  d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
  return d.toISOString().slice(0, 16);
}

// ============================================================================ collections
export function LoanCollectionsPanel({ loan }: { loan: any }) {
  const { tr, can } = useAuth();
  const { data, err, setErr, load } = useLoader<any>(`/loans/${loan.id}/collections`);
  const [msg, setMsg] = useState("");
  const [contact, setContact] = useState<any>(null);
  const [promise, setPromise] = useState<any>(null);
  const [cancelOf, setCancelOf] = useState<any>(null);
  const cur = loan.currency;
  if (!data) return <><Alert err={err} /><div className="p-6 text-center text-sm text-muted-foreground">{tr("Loading...")}</div></>;
  const open = data.cases.find((c: any) => c.status === "OPEN");
  const canWrite = can("collections", "create") && loan.status === "ACTIVE";

  const saveContact = async () => {
    try {
      const body: any = { ...contact, contacted_at: new Date(contact.contacted_at).toISOString() };
      for (const k of ["person_name", "notes", "next_follow_up", "promise_date"]) if (!body[k]) delete body[k];
      if (!body.promise_amount) delete body.promise_amount;
      await apiFetch(`/loans/${loan.id}/collection-contacts`, { method: "POST", body: JSON.stringify(body) });
      setContact(null); setMsg(tr("Contact recorded")); load();
    } catch (e) { setContact((c: any) => ({ ...c, err: errorText(e) })); }
  };
  const savePromise = async () => {
    try {
      await apiFetch(`/loans/${loan.id}/promises`, { method: "POST", body: JSON.stringify({ amount: promise.amount, promised_date: promise.promised_date, note: promise.note || null }) });
      setPromise(null); setMsg(tr("Promise to pay recorded")); load();
    } catch (e) { setPromise((p: any) => ({ ...p, err: errorText(e) })); }
  };

  return (
    <div className="space-y-5">
      <Alert err={err} msg={msg} />
      <Section title="Collection case" description={tr("Contact hours {a}:00–{b}:00, at most {n} contacts a day", { a: data.safeguards.contact_hours[0], b: data.safeguards.contact_hours[1], n: data.safeguards.max_contacts_per_day })}
        actions={canWrite ? <div className="flex gap-2">
          <Button variant="outline" onClick={() => setPromise({ amount: "", promised_date: todayIso(), note: "" })}><Plus className="size-4" /> {tr("Promise to pay")}</Button>
          <Button onClick={() => setContact({ channel: "PHONE", contacted_at: nowLocal(), person_type: "BORROWER", person_name: "", outcome: "REACHED", notes: "", next_follow_up: "", third_party_consent: false, override_hours: false, promise_amount: "", promise_date: "" })}><Phone className="size-4" /> {tr("Record contact")}</Button>
        </div> : undefined}>
        {open ? (
          <KV rows={[["Status", <StatusBadge key="s" status={open.status} />], ["Days past due", <b key="d" className="text-danger">{open.dpd}</b>],
            ["Bucket", open.bucket], ["Highest DPD", String(open.max_dpd)], ["Escalation level", String(open.escalation_level)],
            ["Assigned to", open.assigned_name ?? "—"], ["Opened", fmtDate(open.opened_on)], ["Next follow-up", fmtDate(open.next_follow_up)]]} />
        ) : <p className="text-sm text-muted-foreground khmer-safe">{tr("No open collection case. A case opens automatically when the loan becomes overdue.")}</p>}
        {!data.references_consent && <p className="mt-2 text-[11px] text-muted-foreground khmer-safe">{tr("The borrower has not consented to contact with references; record consent on the borrower profile first.")}</p>}
      </Section>

      <Section title="Contact history" flush>
        <div className="overflow-x-auto"><table className="w-full min-w-[820px] text-left text-sm">
          <TableHead cols={["Date", "Channel", "Person", "Outcome", "Notes", "Next follow-up", "Officer"]} />
          <tbody className="divide-y divide-border">
            {data.contacts.map((c: any) => (
              <tr key={c.id}><td className={`${td} text-xs`}>{fmtDateTime(c.contacted_at)}{c.outside_hours && <Badge tone="amber" className="ml-1">{tr("Outside hours")}</Badge>}</td>
                <td className={`${td} text-xs`}>{tr(statusLabel(c.channel))}</td>
                <td className={`${td} text-xs khmer-safe`}>{tr(statusLabel(c.person_type))}{c.person_name ? ` · ${c.person_name}` : ""}</td>
                <td className={td}><StatusBadge status={c.outcome} /></td>
                <td className={`${td} max-w-xs text-xs khmer-safe`}>{c.notes}</td>
                <td className={`${td} text-xs`}>{fmtDate(c.next_follow_up)}</td><td className={`${td} text-xs`}>{c.officer}</td></tr>
            ))}
            {data.contacts.length === 0 && <Empty cols={7} />}
          </tbody>
        </table></div>
      </Section>

      <div className="grid gap-5 lg:grid-cols-2">
        <Section title="Promises to pay" flush>
          <table className="w-full text-left text-sm">
            <TableHead cols={["Promised date", ["Amount", "r"], ["Paid", "r"], "Status", ""]} />
            <tbody className="divide-y divide-border">
              {data.promises.map((p: any) => (
                <tr key={p.id}><td className={`${td} text-xs`}>{fmtDate(p.promised_date)}<div className="text-[11px] text-muted-foreground">{p.officer} · {fmtDate(p.made_on)}</div></td>
                  <td className={num}>{fmtMoney(p.amount, p.currency)}</td><td className={num}>{fmtMoney(p.paid_amount, p.currency)}</td>
                  <td className={td}><StatusBadge status={p.status} /></td>
                  <td className={`${td} text-right`}>{p.status === "PENDING" && can("collections", "update") && <Button size="sm" variant="ghost" onClick={() => setCancelOf(p)}>{tr("Cancel")}</Button>}</td></tr>
              ))}
              {data.promises.length === 0 && <Empty cols={5} />}
            </tbody>
          </table>
        </Section>
        <Section title="DPD history" flush>
          <div className="max-h-72 overflow-y-auto"><table className="w-full text-left text-sm">
            <TableHead cols={["Date", ["Days past due", "r"], ["Amount overdue", "r"]]} />
            <tbody className="divide-y divide-border">
              {data.dpd_history.map((h: any) => (
                <tr key={h.date}><td className={`${td} text-xs`}>{fmtDate(h.date)}</td><td className={`${num} ${h.dpd > 0 ? "text-danger" : ""}`}>{h.dpd}</td><td className={num}>{fmtMoney(h.amount_overdue, cur)}</td></tr>
              ))}
              {data.dpd_history.length === 0 && <Empty cols={3} text="No end-of-day snapshots yet" />}
            </tbody>
          </table></div>
        </Section>
      </div>

      <Modal open={!!contact} onClose={() => setContact(null)} title="Record contact">
        {contact && (
          <div className="space-y-3">
            <div className="grid gap-3 md:grid-cols-2">
              <Field label="Channel"><Select value={contact.channel} onChange={(e) => setContact({ ...contact, channel: e.target.value })}>{CONTACT_CHANNELS.map((x) => <option key={x} value={x}>{tr(statusLabel(x))}</option>)}</Select></Field>
              <Field label="Date and time" required><Input type="datetime-local" value={contact.contacted_at} onChange={(e) => setContact({ ...contact, contacted_at: e.target.value })} /></Field>
              <Field label="Person contacted"><Select value={contact.person_type} onChange={(e) => setContact({ ...contact, person_type: e.target.value })}>{CONTACT_PERSONS.map((x) => <option key={x} value={x}>{tr(statusLabel(x))}</option>)}</Select></Field>
              <Field label="Name"><Input value={contact.person_name} onChange={(e) => setContact({ ...contact, person_name: e.target.value })} /></Field>
              <Field label="Outcome"><Select value={contact.outcome} onChange={(e) => setContact({ ...contact, outcome: e.target.value })}>{CONTACT_OUTCOMES.map((x) => <option key={x} value={x}>{tr(statusLabel(x))}</option>)}</Select></Field>
              <Field label="Next follow-up"><Input type="date" value={contact.next_follow_up} onChange={(e) => setContact({ ...contact, next_follow_up: e.target.value })} /></Field>
            </div>
            <Field label="Notes"><Input value={contact.notes} onChange={(e) => setContact({ ...contact, notes: e.target.value })} /></Field>
            {contact.outcome === "PROMISE" && (
              <div className="grid gap-3 md:grid-cols-2">
                <Field label="Promised amount" required><Input type="number" step="0.01" value={contact.promise_amount} onChange={(e) => setContact({ ...contact, promise_amount: e.target.value })} /></Field>
                <Field label="Promised date" required><Input type="date" value={contact.promise_date} onChange={(e) => setContact({ ...contact, promise_date: e.target.value })} /></Field>
              </div>
            )}
            {["REFERENCE", "OTHER"].includes(contact.person_type) && (
              <label className="flex items-center gap-2 text-xs khmer-safe"><input type="checkbox" checked={contact.third_party_consent} onChange={(e) => setContact({ ...contact, third_party_consent: e.target.checked })} />{tr("The borrower consented to this third-party contact")}</label>
            )}
            {can("collections", "approve") && (
              <label className="flex items-center gap-2 text-xs khmer-safe"><input type="checkbox" checked={contact.override_hours} onChange={(e) => setContact({ ...contact, override_hours: e.target.checked })} />{tr("Allow contact outside permitted hours (recorded)")}</label>
            )}
            <p className="text-[11px] text-muted-foreground khmer-safe">{tr("Do not threaten, shame or disclose the debt to third parties. Every contact is recorded.")}</p>
            {contact.err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{contact.err}</div>}
            <div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setContact(null)}>{tr("Cancel")}</Button><Button onClick={saveContact}>{tr("Save")}</Button></div>
          </div>
        )}
      </Modal>
      <Modal open={!!promise} onClose={() => setPromise(null)} title="Promise to pay">
        {promise && (
          <div className="space-y-3">
            <div className="grid gap-3 md:grid-cols-2">
              <Field label="Amount" required><Input type="number" step="0.01" value={promise.amount} onChange={(e) => setPromise({ ...promise, amount: e.target.value })} /></Field>
              <Field label="Promised date" required><Input type="date" min={todayIso()} value={promise.promised_date} onChange={(e) => setPromise({ ...promise, promised_date: e.target.value })} /></Field>
            </div>
            <Field label="Note"><Input value={promise.note} onChange={(e) => setPromise({ ...promise, note: e.target.value })} /></Field>
            {promise.err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{promise.err}</div>}
            <div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setPromise(null)}>{tr("Cancel")}</Button><Button disabled={!promise.amount} onClick={savePromise}>{tr("Save")}</Button></div>
          </div>
        )}
      </Modal>
      <ReasonModal open={!!cancelOf} title="Cancel promise" onClose={() => setCancelOf(null)}
        onSubmit={async (reason) => { await apiFetch(`/promises/${cancelOf.id}/cancel`, { method: "POST", body: JSON.stringify({ reason }) }); setErr(""); load(); }} />
    </div>
  );
}

// ============================================================================ charges and waivers
export function WaiverTable({ rows, showLoan, onChanged, onError }: { rows: any[]; showLoan?: boolean; onChanged: (m: string) => void; onError: (e: string) => void }) {
  const { tr } = useAuth();
  const [rejectOf, setRejectOf] = useState<any>(null);
  return (
    <>
      <div className="overflow-x-auto"><table className="w-full min-w-[820px] text-left text-sm">
        <TableHead cols={["Number", ...(showLoan ? ["Loan"] : []), "Installment", "Component", ["Amount", "r"], "Reason", "Requested", "Status", ""]} />
        <tbody className="divide-y divide-border">
          {rows.map((w) => (
            <tr key={w.id}>
              <td className={`${td} font-mono text-xs`}>{w.number}</td>
              {showLoan && <td className={`${td} font-mono text-xs`}><a href={`/loans/${w.loan_id}`} className="text-primary hover:underline">{w.account_no}</a></td>}
              <td className={`${td} text-xs`}>#{w.installment_no}</td><td className={`${td} text-xs`}>{tr(statusLabel(w.component))}</td>
              <td className={num}>{fmtMoney(w.amount, w.currency)}</td><td className={`${td} max-w-xs text-xs khmer-safe`}>{w.reason}</td>
              <td className={`${td} text-xs`}>{w.requested_by}<div className="text-muted-foreground">{fmtDateTime(w.requested_at)}</div></td>
              <td className={td}><StatusBadge status={w.status} />{w.decided_by && <div className="text-[11px] text-muted-foreground">{w.decided_by}</div>}</td>
              <td className={`${td} text-right`}>{w.can_decide && <div className="flex justify-end gap-1">
                <Button size="sm" onClick={async () => { try { await apiFetch(`/waivers/${w.id}/approve`, { method: "POST", body: JSON.stringify({}) }); onChanged(tr("Waiver approved")); } catch (e) { onError(errorText(e)); } }}><CheckCircle2 className="size-3.5" /> {tr("Approve")}</Button>
                <Button size="sm" variant="outline" onClick={() => setRejectOf(w)}><XCircle className="size-3.5" /></Button></div>}</td>
            </tr>
          ))}
          {rows.length === 0 && <Empty cols={showLoan ? 9 : 8} />}
        </tbody>
      </table></div>
      <ReasonModal open={!!rejectOf} title="Reject waiver" danger confirm="Reject" onClose={() => setRejectOf(null)}
        onSubmit={async (reason) => { await apiFetch(`/waivers/${rejectOf.id}/reject`, { method: "POST", body: JSON.stringify({ reason }) }); onChanged(tr("Waiver rejected")); }} />
    </>
  );
}

export function LoanChargesPanel({ loan }: { loan: any }) {
  const { tr, can } = useAuth();
  const { data, err, setErr, load } = useLoader<any>(`/loans/${loan.id}/charges`);
  const [waivers, setWaivers] = useState<any[]>([]);
  const [msg, setMsg] = useState("");
  const [req, setReq] = useState<any>(null);
  const cur = loan.currency;
  const loadW = useCallback(() => apiFetch<any[]>(`/waivers?status=&loan_id=${loan.id}`).then(setWaivers).catch(() => setWaivers([])), [loan.id]);
  useEffect(() => { loadW(); }, [loadW]);
  if (!data) return <><Alert err={err} /><div className="p-6 text-center text-sm text-muted-foreground">{tr("Loading...")}</div></>;
  const r = data.rule;
  const refresh = (m: string) => { setMsg(m); setErr(""); load(); loadW(); };

  return (
    <div className="space-y-5">
      <Alert err={err} msg={msg} />
      <Section title="Penalty rule" description="From the loan's approved terms"
        actions={can("charges", "approve") && loan.status === "ACTIVE" ? <Button variant="outline" onClick={async () => {
          try { const x = await apiFetch<any>(`/loans/${loan.id}/charges/recalculate`, { method: "POST" }); refresh(`${tr("Penalties recalculated")}: ${fmtMoney(x.net_posted, cur)}`); } catch (e) { setErr(errorText(e)); }
        }}><RefreshCw className="size-4" /> {tr("Recalculate")}</Button> : undefined}>
        {Number(r.daily_rate_pct) > 0 ? <KV rows={[["Daily penalty rate", `${Number(r.daily_rate_pct)} %`], ["Penalty base", tr(statusLabel(r.base))],
          ["Grace days", String(r.grace_days)], ["Cap (% of installment)", r.cap_pct_installment ? `${r.cap_pct_installment} %` : "—"]]} /> : <p className="text-sm text-muted-foreground khmer-safe">{tr("No penalty rule on this loan")}</p>}
        {data.my_waiver_limit_usd !== undefined && <p className="mt-2 text-[11px] text-muted-foreground khmer-safe">{tr("Your waiver approval limit")}: {data.my_waiver_limit_usd === null ? tr("No limit") : fmtMoney(data.my_waiver_limit_usd, "USD")}</p>}
      </Section>
      <Section title="Fees and penalties by installment" flush
        actions={can("charges", "create") && loan.status === "ACTIVE" && data.installments.length > 0 ? <Button size="sm" onClick={() => setReq({ installment_no: data.installments[0].no, component: "PENALTY", amount: "", reason: "" })}>{tr("Request waiver")}</Button> : undefined}>
        <div className="overflow-x-auto"><table className="w-full min-w-[700px] text-left text-sm">
          <TableHead cols={["#", "Due date", ["Fee", "r"], ["Fee unpaid", "r"], ["Penalty", "r"], ["Penalty paid", "r"], ["Penalty unpaid", "r"]]} />
          <tbody className="divide-y divide-border">
            {data.installments.map((i: any) => (
              <tr key={i.no}><td className={`${td} text-xs`}>{i.no}</td><td className={`${td} text-xs`}>{fmtDate(i.due_date)}</td>
                <td className={num}>{fmtMoney(i.fee, cur)}</td><td className={num}>{fmtMoney(i.fee_unpaid, cur)}</td>
                <td className={num}>{fmtMoney(i.penalty, cur)}</td><td className={num}>{fmtMoney(i.penalty_paid, cur)}</td>
                <td className={`${num} font-semibold`}>{fmtMoney(i.penalty_unpaid, cur)}</td></tr>
            ))}
            {data.installments.length === 0 && <Empty cols={7} text="No fees or penalties charged" />}
          </tbody>
        </table></div>
      </Section>
      <Section title="Waivers" flush><WaiverTable rows={waivers} onChanged={refresh} onError={setErr} /></Section>

      <Modal open={!!req} onClose={() => setReq(null)} title="Request waiver">
        {req && (
          <div className="space-y-3">
            <div className="grid gap-3 md:grid-cols-3">
              <Field label="Installment"><Select value={req.installment_no} onChange={(e) => setReq({ ...req, installment_no: Number(e.target.value) })}>{data.installments.map((i: any) => <option key={i.no} value={i.no}>#{i.no} · {fmtDate(i.due_date)}</option>)}</Select></Field>
              <Field label="Component"><Select value={req.component} onChange={(e) => setReq({ ...req, component: e.target.value })}><option value="PENALTY">{tr("Penalty")}</option><option value="FEE">{tr("Fee")}</option></Select></Field>
              <Field label="Amount" required><Input type="number" step="0.01" value={req.amount} onChange={(e) => setReq({ ...req, amount: e.target.value })} /></Field>
            </div>
            {(() => { const i = data.installments.find((x: any) => x.no === req.installment_no); return i ? <p className="text-xs text-muted-foreground">{tr("Unpaid")}: {fmtMoney(req.component === "FEE" ? i.fee_unpaid : i.penalty_unpaid, cur)}</p> : null; })()}
            <Field label="Reason" required><Input value={req.reason} onChange={(e) => setReq({ ...req, reason: e.target.value })} /></Field>
            <p className="text-[11px] text-muted-foreground khmer-safe">{tr("A different user approves the waiver within their limit; the waiver is posted to the ledger when approved.")}</p>
            {req.err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{req.err}</div>}
            <div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setReq(null)}>{tr("Cancel")}</Button>
              <Button disabled={!req.amount || req.reason.trim().length < 5} onClick={async () => {
                try { await apiFetch(`/loans/${loan.id}/waivers`, { method: "POST", body: JSON.stringify({ ...req, err: undefined }) }); setReq(null); refresh(tr("Waiver requested")); } catch (e) { setReq((x: any) => ({ ...x, err: errorText(e) })); }
              }}>{tr("Submit")}</Button></div>
          </div>
        )}
      </Modal>
    </div>
  );
}

// ============================================================================ settlement, prepayment, closure, refunds
const QUOTE_LINES: [string, string][] = [["principal", "Principal"], ["interest_due", "Interest due"], ["interest_current_period", "Interest for the current period"],
  ["fees", "Fees"], ["penalties", "Penalties"], ["early_settlement_fee", "Early settlement fee"], ["unapplied_credit", "Unapplied credit"]];

export function QuoteLines({ q }: { q: any }) {
  const { tr } = useAuth();
  return (
    <table className="w-full text-sm">
      <tbody className="divide-y divide-border">
        {QUOTE_LINES.map(([k, label]) => <tr key={k}><td className="py-1.5 khmer-safe">{tr(label)}</td><td className="py-1.5 text-right font-mono">{fmtMoney(q.components[k], q.currency)}</td></tr>)}
        <tr className="font-semibold"><td className="py-2 khmer-safe">{tr("Total to settle")}</td><td className="py-2 text-right font-mono">{fmtMoney(q.total, q.currency)}</td></tr>
      </tbody>
    </table>
  );
}

export function RefundTable({ rows, showLoan, onChanged, onError }: { rows: any[]; showLoan?: boolean; onChanged: (m: string) => void; onError: (e: string) => void }) {
  const { tr } = useAuth();
  const [rejectOf, setRejectOf] = useState<any>(null);
  const [payOf, setPayOf] = useState<any>(null);
  const post = async (path: string, body: any, ok: string) => { try { await apiFetch(path, { method: "POST", body: JSON.stringify(body), headers: idem() }); onChanged(tr(ok)); } catch (e) { onError(errorText(e)); } };
  return (
    <>
      <div className="overflow-x-auto"><table className="w-full min-w-[760px] text-left text-sm">
        <TableHead cols={["Number", ...(showLoan ? ["Loan"] : []), ["Amount", "r"], "Method", "Reason", "Requested", "Status", ""]} />
        <tbody className="divide-y divide-border">
          {rows.map((r) => (
            <tr key={r.id}><td className={`${td} font-mono text-xs`}>{r.number}</td>
              {showLoan && <td className={`${td} font-mono text-xs`}><a href={`/loans/${r.loan_id}`} className="text-primary hover:underline">{r.account_no}</a></td>}
              <td className={num}>{fmtMoney(r.amount, r.currency)}</td><td className={`${td} text-xs`}>{tr(statusLabel(r.method))}</td>
              <td className={`${td} max-w-xs text-xs khmer-safe`}>{r.reason}</td><td className={`${td} text-xs`}>{r.requested_by} · {fmtDate(r.requested_at)}</td>
              <td className={td}><StatusBadge status={r.status} /></td>
              <td className={`${td} text-right`}><div className="flex justify-end gap-1">
                {r.actions?.includes("approve") && <Button size="sm" onClick={() => post(`/refunds/${r.id}/approve`, {}, "Refund approved")}>{tr("Approve")}</Button>}
                {r.actions?.includes("reject") && <Button size="sm" variant="outline" onClick={() => setRejectOf(r)}>{tr("Reject")}</Button>}
                {r.actions?.includes("pay") && <Button size="sm" onClick={() => setPayOf({ ...r, ref: "" })}><Wallet className="size-3.5" /> {tr("Pay")}</Button>}
              </div></td></tr>
          ))}
          {rows.length === 0 && <Empty cols={showLoan ? 8 : 7} />}
        </tbody>
      </table></div>
      <ReasonModal open={!!rejectOf} title="Reject refund" danger confirm="Reject" onClose={() => setRejectOf(null)}
        onSubmit={async (reason) => { await apiFetch(`/refunds/${rejectOf.id}/reject`, { method: "POST", body: JSON.stringify({ reason }) }); onChanged(tr("Refund rejected")); }} />
      <Modal open={!!payOf} onClose={() => setPayOf(null)} title="Pay refund">
        {payOf && (
          <div className="space-y-3">
            <p className="text-sm">{payOf.number} · {fmtMoney(payOf.amount, payOf.currency)} · {tr(statusLabel(payOf.method))}</p>
            {payOf.method !== "CASH" && <Field label="Transfer reference" required><Input value={payOf.ref} onChange={(e) => setPayOf({ ...payOf, ref: e.target.value })} /></Field>}
            {payOf.method === "CASH" && <p className="text-[11px] text-muted-foreground khmer-safe">{tr("Cash refunds are paid from your open cashier session.")}</p>}
            <div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setPayOf(null)}>{tr("Cancel")}</Button>
              <Button onClick={async () => { await post(`/refunds/${payOf.id}/pay`, { external_reference: payOf.ref || null }, "Refund paid"); setPayOf(null); }}>{tr("Pay")}</Button></div>
          </div>
        )}
      </Modal>
    </>
  );
}

export function LoanSettlementPanel({ loan, onChanged }: { loan: any; onChanged: () => void }) {
  const { tr, can } = useAuth();
  const active = loan.status === "ACTIVE";
  const [quoteDate, setQuoteDate] = useState(todayIso());
  const [treatment, setTreatment] = useState("");
  const [preview, setPreview] = useState<any>(null);
  const [quotes, setQuotes] = useState<any[]>([]);
  const [check, setCheck] = useState<any>(null);
  const [refunds, setRefunds] = useState<any[]>([]);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [settle, setSettle] = useState<any>(null);
  const [prepay, setPrepay] = useState<any>(null);
  const [closeOpen, setCloseOpen] = useState(false);
  const [refund, setRefund] = useState<any>(null);
  const cur = loan.currency;

  const load = useCallback(async () => {
    const [q, c, r] = await Promise.all([
      can("settlements", "view") ? apiFetch<any[]>(`/loans/${loan.id}/settlement-quotes`).catch(() => []) : Promise.resolve([]),
      apiFetch<any>(`/loans/${loan.id}/closure-check`).catch(() => null),
      can("settlements", "view") ? apiFetch<any[]>(`/refunds?status=&loan_id=${loan.id}`).catch(() => []) : Promise.resolve([])]);
    setQuotes(q); setCheck(c); setRefunds(r);
  }, [loan.id, can]);
  useEffect(() => { load(); }, [load]);
  const done = (m: string) => { setMsg(m); setErr(""); load(); onChanged(); };

  const runPreview = async () => {
    try { setPreview(await apiFetch<any>(`/loans/${loan.id}/settlement-quote?quote_date=${quoteDate}${treatment ? `&treatment=${treatment}` : ""}`)); setErr(""); } catch (e) { setErr(errorText(e)); }
  };
  const issue = async () => {
    try { await apiFetch(`/loans/${loan.id}/settlement-quotes`, { method: "POST", body: JSON.stringify({ quote_date: quoteDate, treatment: treatment || null }) }); setPreview(null); done(tr("Settlement quote issued")); } catch (e) { setErr(errorText(e)); }
  };
  const unapplied = Number(check?.outstanding?.unapplied ?? 0);

  return (
    <div className="space-y-5">
      <Alert err={err} msg={msg} />
      {active && can("settlements", "view") && (
        <Section title="Early settlement quote" description="Amount to close the loan in full on the quote date"
          actions={<div className="flex flex-wrap items-end gap-2">
            <Input type="date" className="w-40" value={quoteDate} min={todayIso()} onChange={(e) => setQuoteDate(e.target.value)} aria-label={tr("Quote date")} />
            <Select className="w-52" value={treatment} onChange={(e) => setTreatment(e.target.value)}>
              <option value="">{tr("Product default")}</option><option value="ACCRUED_TO_DATE">{tr("Interest accrued to date")}</option><option value="FULL_PERIOD">{tr("Interest for the full period")}</option></Select>
            <Button variant="outline" onClick={runPreview}>{tr("Calculate")}</Button>
            {can("settlements", "process") && <Button variant="outline" onClick={() => setPrepay({ amount: "", value_date: todayIso(), option: "REDUCE_TERM", method: "CASH", external_reference: "", preview: null })}>{tr("Partial prepayment")}</Button>}
          </div>}>
          {preview ? (
            <div className="space-y-3">
              <QuoteLines q={preview} />
              <p className="text-[11px] text-muted-foreground khmer-safe">{tr("Interest is calculated with {d} from {s}.", { d: preview.day_count, s: fmtDate(preview.period_start) })}</p>
              {can("settlements", "create") && <div className="flex justify-end"><Button onClick={issue}><FileText className="size-4" /> {tr("Issue quote")}</Button></div>}
            </div>
          ) : <p className="text-sm text-muted-foreground khmer-safe">{tr("Choose a date and calculate to see the settlement amount.")}</p>}
        </Section>
      )}

      {quotes.length > 0 && (
        <Section title="Issued quotes" flush>
          <div className="overflow-x-auto"><table className="w-full min-w-[700px] text-left text-sm">
            <TableHead cols={["Number", "Quote date", "Valid until", ["Total", "r"], "Status", "Issued by", ""]} />
            <tbody className="divide-y divide-border">
              {quotes.map((q) => (
                <tr key={q.id}><td className={`${td} font-mono text-xs`}>{q.number}</td><td className={`${td} text-xs`}>{fmtDate(q.quote_date)}</td>
                  <td className={`${td} text-xs`}>{fmtDate(q.valid_until)}</td><td className={`${num} font-semibold`}>{fmtMoney(q.total, q.currency)}</td>
                  <td className={td}><StatusBadge status={q.status} /></td><td className={`${td} text-xs`}>{q.created_by}</td>
                  <td className={`${td} text-right`}><div className="flex justify-end gap-1">
                    <Button size="sm" variant="outline" tooltip={tr("Download")} onClick={() => downloadFile(`/settlement-quotes/${q.id}/pdf`, `${q.number}.pdf`).catch((e) => setErr(errorText(e)))}><Download className="size-3.5" /></Button>
                    {q.status === "ISSUED" && active && can("settlements", "process") && <Button size="sm" onClick={() => setSettle({ q, method: "CASH", external_reference: "", payer_name: "", key: idem() })}>{tr("Settle")}</Button>}
                  </div></td></tr>
              ))}
            </tbody>
          </table></div>
        </Section>
      )}

      <Section title="Closure" actions={<div className="flex gap-2">
        {check?.can_close && can("settlements", "process") && <Button variant="outline" onClick={() => setCloseOpen(true)}>{tr("Close loan")}</Button>}
        {loan.status.startsWith("CLOSED") && <Button variant="outline" onClick={() => downloadFile(`/loans/${loan.id}/closure-letter`, `${loan.account_no}-closure.pdf`).catch((e) => setErr(errorText(e)))}><Download className="size-4" /> {tr("Closure letter")}</Button>}
        {unapplied > 0 && can("settlements", "create") && <Button variant="outline" onClick={() => setRefund({ amount: String(unapplied), method: "CASH", reason: "" })}>{tr("Request refund")}</Button>}
      </div>}>
        {check ? <KV rows={[["Status", <StatusBadge key="s" status={check.status} />],
          ...Object.entries(check.outstanding).map(([k, v]) => [statusLabel(k.toUpperCase()), fmtMoney(v as string, cur)] as [string, React.ReactNode])]} /> : <p className="text-sm text-muted-foreground">—</p>}
        <p className="mt-2 text-[11px] text-muted-foreground khmer-safe">{tr("A loan closes automatically when everything is paid. Collateral is then authorised for release and guarantees end.")}</p>
      </Section>

      {refunds.length > 0 && <Section title="Refunds" flush><RefundTable rows={refunds} onChanged={done} onError={setErr} /></Section>}

      <Modal open={!!settle} onClose={() => setSettle(null)} title="Settle loan">
        {settle && (
          <div className="space-y-3">
            <QuoteLines q={settle.q} />
            <div className="grid gap-3 md:grid-cols-2">
              <Field label="Method"><Select value={settle.method} onChange={(e) => setSettle({ ...settle, method: e.target.value })}>{METHODS.map((m) => <option key={m} value={m}>{tr(statusLabel(m))}</option>)}</Select></Field>
              <Field label="Payer name"><Input value={settle.payer_name} onChange={(e) => setSettle({ ...settle, payer_name: e.target.value })} /></Field>
              {settle.method !== "CASH" && <Field label="Transfer reference" required><Input value={settle.external_reference} onChange={(e) => setSettle({ ...settle, external_reference: e.target.value })} /></Field>}
            </div>
            <p className="text-[11px] text-muted-foreground khmer-safe">{tr("Settlement is accepted only on the quote date; collect the exact total.")}</p>
            {settle.err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{settle.err}</div>}
            <div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setSettle(null)}>{tr("Cancel")}</Button>
              <Button onClick={async () => {
                try {
                  const r = await apiFetch<any>(`/settlement-quotes/${settle.q.id}/settle`, { method: "POST", headers: settle.key, body: JSON.stringify({ method: settle.method, external_reference: settle.external_reference || null, payer_name: settle.payer_name || null }) });
                  setSettle(null); done(`${tr("Loan settled")} · ${r.receipt_no}`);
                } catch (e) { setSettle((s: any) => ({ ...s, err: errorText(e) })); }
              }}><CheckCircle2 className="size-4" /> {tr("Confirm settlement")}</Button></div>
          </div>
        )}
      </Modal>

      <Modal open={!!prepay} onClose={() => setPrepay(null)} title="Partial prepayment" maxWidth="max-w-3xl">
        {prepay && (
          <div className="space-y-3">
            <div className="grid gap-3 md:grid-cols-3">
              <Field label="Amount" required><Input type="number" step="0.01" value={prepay.amount} onChange={(e) => setPrepay({ ...prepay, amount: e.target.value, preview: null })} /></Field>
              <Field label="Value date"><Input type="date" max={todayIso()} value={prepay.value_date} onChange={(e) => setPrepay({ ...prepay, value_date: e.target.value, preview: null })} /></Field>
              <Field label="Apply to"><Select value={prepay.option} onChange={(e) => setPrepay({ ...prepay, option: e.target.value, preview: null })}>
                <option value="REDUCE_TERM">{tr("Shorten the term")}</option><option value="REDUCE_INSTALLMENT">{tr("Lower the installment")}</option></Select></Field>
              <Field label="Method"><Select value={prepay.method} onChange={(e) => setPrepay({ ...prepay, method: e.target.value })}>{METHODS.map((m) => <option key={m} value={m}>{tr(statusLabel(m))}</option>)}</Select></Field>
              {prepay.method !== "CASH" && <Field label="Transfer reference" required><Input value={prepay.external_reference} onChange={(e) => setPrepay({ ...prepay, external_reference: e.target.value })} /></Field>}
            </div>
            {prepay.preview && (
              <div className="grid gap-3 md:grid-cols-2">
                <KV single rows={[["Before", ""], ["Remaining installments", String(prepay.preview.before.installments)], ["Next installment", fmtMoney(prepay.preview.before.next_installment, cur)], ["Principal", fmtMoney(prepay.preview.before.principal, cur)]]} />
                <KV single rows={[["After", ""], ["Remaining installments", String(prepay.preview.after.installments)], ["Next installment", fmtMoney(prepay.preview.after.next_installment, cur)], ["Principal", fmtMoney(prepay.preview.after.principal, cur)], ["Prepayment fee", fmtMoney(prepay.preview.fee, cur)]]} />
              </div>
            )}
            <p className="text-[11px] text-muted-foreground khmer-safe">{tr("Amounts already due are paid first; the rest reduces principal and a new schedule version is created.")}</p>
            {prepay.err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{prepay.err}</div>}
            <div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setPrepay(null)}>{tr("Cancel")}</Button>
              <Button variant="outline" disabled={!prepay.amount} onClick={async () => {
                try { const p = await apiFetch<any>(`/loans/${loan.id}/prepayments/preview`, { method: "POST", body: JSON.stringify({ amount: prepay.amount, value_date: prepay.value_date, option: prepay.option, method: prepay.method }) }); setPrepay({ ...prepay, preview: p, err: "" }); } catch (e) { setPrepay({ ...prepay, err: errorText(e) }); }
              }}>{tr("Preview")}</Button>
              <Button disabled={!prepay.preview} onClick={async () => {
                try {
                  const r = await apiFetch<any>(`/loans/${loan.id}/prepayments`, { method: "POST", headers: idem(), body: JSON.stringify({ amount: prepay.amount, value_date: prepay.value_date, option: prepay.option, method: prepay.method, external_reference: prepay.external_reference || null }) });
                  setPrepay(null); done(`${tr("Prepayment recorded")} · ${r.receipt_no}`);
                } catch (e) { setPrepay({ ...prepay, err: errorText(e) }); }
              }}>{tr("Confirm prepayment")}</Button></div>
          </div>
        )}
      </Modal>

      <ReasonModal open={closeOpen} title="Close loan" label="Closure note" confirm="Close loan" onClose={() => setCloseOpen(false)}
        onSubmit={async (reason) => { await apiFetch(`/loans/${loan.id}/close`, { method: "POST", body: JSON.stringify({ reason }) }); done(tr("Loan closed")); }} />
      <Modal open={!!refund} onClose={() => setRefund(null)} title="Request refund">
        {refund && (
          <div className="space-y-3">
            <div className="grid gap-3 md:grid-cols-2">
              <Field label="Amount" required hint="Up to the unapplied credit"><Input type="number" step="0.01" value={refund.amount} onChange={(e) => setRefund({ ...refund, amount: e.target.value })} /></Field>
              <Field label="Method"><Select value={refund.method} onChange={(e) => setRefund({ ...refund, method: e.target.value })}>{METHODS.map((m) => <option key={m} value={m}>{tr(statusLabel(m))}</option>)}</Select></Field>
            </div>
            <Field label="Reason" required><Input value={refund.reason} onChange={(e) => setRefund({ ...refund, reason: e.target.value })} /></Field>
            {refund.err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{refund.err}</div>}
            <div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setRefund(null)}>{tr("Cancel")}</Button>
              <Button disabled={!refund.amount || refund.reason.trim().length < 3} onClick={async () => {
                try { await apiFetch(`/loans/${loan.id}/refunds`, { method: "POST", body: JSON.stringify({ amount: refund.amount, method: refund.method, reason: refund.reason }) }); setRefund(null); done(tr("Refund requested")); } catch (e) { setRefund({ ...refund, err: errorText(e) }); }
              }}>{tr("Submit")}</Button></div>
          </div>
        )}
      </Modal>
    </div>
  );
}

// ============================================================================ modifications and schedule versions
const MOD_TYPES = ["RESCHEDULE", "EXTENSION", "RATE_AMENDMENT", "RESTRUCTURE"];

function Comparison({ m, cur }: { m: any; cur: string }) {
  const { tr } = useAuth();
  const c = m.comparison ?? {};
  const b = c.before ?? {}, a = c.after ?? {};
  const rows: [string, string, string][] = [["Interest rate", `${Number(b.rate ?? 0)} %`, `${Number(a.rate ?? 0)} %`],
    ["Remaining installments", String(b.remaining_installments ?? "—"), String(a.installments ?? "—")],
    ["Installment", fmtMoney(b.installment, cur), fmtMoney(a.regular_installment ?? a.installment, cur)], ["Maturity", fmtDate(b.maturity), fmtDate(a.maturity)],
    ["Remaining interest", fmtMoney(b.remaining_interest, cur), fmtMoney(a.total_interest, cur)]];
  return (
    <div className="space-y-2">
      <table className="w-full text-sm"><thead><tr className="text-xs text-muted-foreground"><th className="py-1 text-left">{tr("Item")}</th><th className="py-1 text-right">{tr("Current")}</th><th className="py-1 text-right">{tr("Proposed")}</th></tr></thead>
        <tbody className="divide-y divide-border">{rows.map(([l, x, y]) => <tr key={l}><td className="py-1.5 khmer-safe">{tr(l)}</td><td className="py-1.5 text-right font-mono">{x}</td><td className="py-1.5 text-right font-mono font-semibold">{y}</td></tr>)}</tbody></table>
      {(c.policy_exceptions ?? []).map((p: any) => <div key={p.code} className="rounded-lg bg-warning-soft p-2 text-xs text-warning khmer-safe">{tr("Policy exception")}: {p.message}</div>)}
      {b.dpd > 0 && <p className="text-[11px] text-muted-foreground khmer-safe">{tr("Days past due before the change")}: {b.dpd} · {tr("Overdue")}: {fmtMoney(b.amount_overdue, cur)}</p>}
    </div>
  );
}

export function ModificationTable({ rows, showLoan, onChanged, onError }: { rows: any[]; showLoan?: boolean; onChanged: (m: string) => void; onError: (e: string) => void }) {
  const { tr } = useAuth();
  const [view, setView] = useState<any>(null);
  const [rejectOf, setRejectOf] = useState<any>(null);
  const [cancelOf, setCancelOf] = useState<any>(null);
  const [accept, setAccept] = useState<any>(null);
  const post = async (path: string, body: any, ok: string) => { try { await apiFetch(path, { method: "POST", body: JSON.stringify(body) }); setView(null); onChanged(tr(ok)); } catch (e) { onError(errorText(e)); } };
  return (
    <>
      <div className="overflow-x-auto"><table className="w-full min-w-[820px] text-left text-sm">
        <TableHead cols={["Number", ...(showLoan ? ["Loan"] : []), "Type", "Effective", "Overdue treatment", "Requested", "Status", ""]} />
        <tbody className="divide-y divide-border">
          {rows.map((m) => (
            <tr key={m.id}><td className={`${td} font-mono text-xs`}>{m.number}</td>
              {showLoan && <td className={`${td} font-mono text-xs`}><a href={`/loans/${m.loan_id}`} className="text-primary hover:underline">{m.account_no}</a></td>}
              <td className={`${td} text-xs`}>{tr(statusLabel(m.mod_type))}</td><td className={`${td} text-xs`}>{fmtDate(m.effective_date)}</td>
              <td className={`${td} text-xs`}>{tr(statusLabel(m.overdue_treatment))}</td><td className={`${td} text-xs`}>{m.requested_by} · {fmtDate(m.requested_at)}</td>
              <td className={td}><StatusBadge status={m.status} /></td>
              <td className={`${td} text-right`}><Button size="sm" variant="outline" onClick={() => setView(m)}>{tr("Open")}</Button></td></tr>
          ))}
          {rows.length === 0 && <Empty cols={showLoan ? 8 : 7} />}
        </tbody>
      </table></div>
      <Modal open={!!view} onClose={() => setView(null)} title={view ? `${view.number} · ${tr(statusLabel(view.mod_type))}` : ""} maxWidth="max-w-3xl">
        {view && (
          <div className="space-y-4">
            <KV rows={[["Status", <StatusBadge key="s" status={view.status} />], ["Effective date", fmtDate(view.effective_date)], ["New installments", String(view.new_installments)],
              ["Grace periods", String(view.grace_periods)], ["Overdue treatment", tr(statusLabel(view.overdue_treatment))], ["Reason", view.reason],
              ["Decided by", view.decided_by ?? "—"], ["Accepted", view.accepted_on ? `${fmtDate(view.accepted_on)} · ${tr(statusLabel(view.acceptance_method))}` : "—"],
              ["Executed", view.executed_at ? `${fmtDateTime(view.executed_at)} · v${view.from_version} → v${view.to_version}` : "—"]]} />
            <Comparison m={view} cur={view.currency ?? "USD"} />
            {(view.comparison?.schedule ?? []).length > 0 && (
              <div className="max-h-60 overflow-y-auto rounded-lg border border-border"><table className="w-full text-right text-xs">
                <thead><tr className="text-muted-foreground"><th className="px-2 py-1 text-left">#</th><th className="px-2 py-1 text-left">{tr("Due date")}</th><th className="px-2 py-1">{tr("Principal")}</th><th className="px-2 py-1">{tr("Interest")}</th></tr></thead>
                <tbody className="divide-y divide-border font-mono">{view.comparison.schedule.filter((r: any) => !r.kept).map((r: any) => <tr key={r.no}><td className="px-2 py-1 text-left">{r.no}</td><td className="px-2 py-1 text-left">{fmtDate(r.due_date)}</td><td className="px-2 py-1">{fmtMoney(r.principal, view.currency)}</td><td className="px-2 py-1">{fmtMoney(r.interest, view.currency)}</td></tr>)}</tbody>
              </table></div>
            )}
            <div className="flex flex-wrap justify-end gap-2">
              {["APPROVED", "ACCEPTED", "EXECUTED"].includes(view.status) && <Button variant="outline" onClick={() => downloadFile(`/modifications/${view.id}/agreement`, `${view.number}.pdf`).catch((e) => onError(errorText(e)))}><Download className="size-4" /> {tr("Amendment agreement")}</Button>}
              {view.actions?.includes("cancel") && <Button variant="outline" onClick={() => setCancelOf(view)}><Ban className="size-4" /> {tr("Cancel")}</Button>}
              {view.actions?.includes("reject") && <Button variant="outline" onClick={() => setRejectOf(view)}>{tr("Reject")}</Button>}
              {view.actions?.includes("approve") && <Button onClick={() => post(`/modifications/${view.id}/approve`, {}, "Modification approved")}><CheckCircle2 className="size-4" /> {tr("Approve")}</Button>}
              {view.actions?.includes("accept") && <Button onClick={() => setAccept({ m: view, accepted_on: todayIso(), method: "WET_SIGNATURE" })}>{tr("Record borrower acceptance")}</Button>}
            </div>
          </div>
        )}
      </Modal>
      <ReasonModal open={!!rejectOf} title="Reject modification" danger confirm="Reject" onClose={() => setRejectOf(null)}
        onSubmit={async (reason) => { await apiFetch(`/modifications/${rejectOf.id}/reject`, { method: "POST", body: JSON.stringify({ reason }) }); setView(null); onChanged(tr("Modification rejected")); }} />
      <ReasonModal open={!!cancelOf} title="Cancel modification" danger confirm="Cancel modification" onClose={() => setCancelOf(null)}
        onSubmit={async (reason) => { await apiFetch(`/modifications/${cancelOf.id}/cancel`, { method: "POST", body: JSON.stringify({ reason }) }); setView(null); onChanged(tr("Modification cancelled")); }} />
      <Modal open={!!accept} onClose={() => setAccept(null)} title="Record borrower acceptance">
        {accept && (
          <div className="space-y-3">
            <div className="grid gap-3 md:grid-cols-2">
              <Field label="Accepted on" required><Input type="date" max={todayIso()} value={accept.accepted_on} onChange={(e) => setAccept({ ...accept, accepted_on: e.target.value })} /></Field>
              <Field label="Method"><Select value={accept.method} onChange={(e) => setAccept({ ...accept, method: e.target.value })}>
                {["WET_SIGNATURE", "ELECTRONIC", "THUMBPRINT"].map((x) => <option key={x} value={x}>{tr(statusLabel(x))}</option>)}</Select></Field>
            </div>
            <p className="text-[11px] text-muted-foreground khmer-safe">{tr("The new schedule takes effect on the effective date; if that date has come it is applied now.")}</p>
            <div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setAccept(null)}>{tr("Cancel")}</Button>
              <Button onClick={async () => { await post(`/modifications/${accept.m.id}/accept`, { accepted_on: accept.accepted_on, method: accept.method }, "Acceptance recorded"); setAccept(null); }}>{tr("Save")}</Button></div>
          </div>
        )}
      </Modal>
    </>
  );
}

export function LoanModificationsPanel({ loan, onChanged }: { loan: any; onChanged: () => void }) {
  const { tr, can } = useAuth();
  const [mods, setMods] = useState<any[]>([]);
  const [versions, setVersions] = useState<any>(null);
  const [open, setOpen] = useState<number | null>(null);
  const [req, setReq] = useState<any>(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const cur = loan.currency;
  const load = useCallback(async () => {
    const [m, v] = await Promise.all([can("modifications", "view") ? apiFetch<any[]>(`/loans/${loan.id}/modifications`).catch(() => []) : Promise.resolve([]),
      apiFetch<any>(`/loans/${loan.id}/schedule-versions`).catch(() => null)]);
    setMods(m); setVersions(v);
  }, [loan.id, can]);
  useEffect(() => { load(); }, [load]);
  const done = (m: string) => { setMsg(m); setErr(""); load(); onChanged(); };

  return (
    <div className="space-y-5">
      <Alert err={err} msg={msg} />
      <Section title="Rescheduling and amendments" flush
        actions={loan.status === "ACTIVE" && can("modifications", "create") ? <Button onClick={() => setReq({ mod_type: "RESCHEDULE", reason: "", effective_date: todayIso(), new_installments: 12, new_rate: "", grace_periods: 0, overdue_treatment: "SPREAD" })}><Plus className="size-4" /> {tr("Request modification")}</Button> : undefined}>
        <ModificationTable rows={mods} onChanged={done} onError={setErr} />
      </Section>
      {versions && (
        <Section title="Schedule versions" description={`${tr("Terms version")} ${versions.terms_version}`} flush>
          <ul className="divide-y divide-border">
            {versions.versions.map((v: any) => (
              <li key={v.version} className="px-4 py-2">
                <button type="button" className="flex w-full flex-wrap items-center justify-between gap-2 text-left text-sm" onClick={() => setOpen(open === v.version ? null : v.version)}>
                  <span className="khmer-safe">v{v.version} · {tr(v.source)} · {fmtDateTime(v.created_at)} {v.current && <Badge tone="emerald">{tr("Current")}</Badge>}</span>
                  <span className="font-mono text-xs">{v.installments.length} · {fmtMoney(v.total_principal, cur)} + {fmtMoney(v.total_interest, cur)}</span>
                </button>
                {open === v.version && (
                  <div className="mt-2 overflow-x-auto"><table className="w-full text-right text-xs">
                    <thead><tr className="text-muted-foreground"><th className="px-2 py-1 text-left">#</th><th className="px-2 py-1 text-left">{tr("Due date")}</th><th className="px-2 py-1">{tr("Principal")}</th><th className="px-2 py-1">{tr("Interest")}</th><th className="px-2 py-1">{tr("Total")}</th><th className="px-2 py-1">{tr("Paid")}</th></tr></thead>
                    <tbody className="divide-y divide-border font-mono">{v.installments.map((r: any) => <tr key={r.no}><td className="px-2 py-1 text-left">{r.no}</td><td className="px-2 py-1 text-left">{fmtDate(r.due_date)}</td><td className="px-2 py-1">{fmtMoney(r.principal, cur)}</td><td className="px-2 py-1">{fmtMoney(r.interest, cur)}</td><td className="px-2 py-1">{fmtMoney(r.total, cur)}</td><td className="px-2 py-1">{fmtMoney(r.paid, cur)}</td></tr>)}</tbody>
                  </table></div>
                )}
              </li>
            ))}
          </ul>
        </Section>
      )}
      <Modal open={!!req} onClose={() => setReq(null)} title="Request modification" maxWidth="max-w-2xl">
        {req && (
          <div className="space-y-3">
            <div className="grid gap-3 md:grid-cols-2">
              <Field label="Type"><Select value={req.mod_type} onChange={(e) => setReq({ ...req, mod_type: e.target.value })}>{MOD_TYPES.map((x) => <option key={x} value={x}>{tr(statusLabel(x))}</option>)}</Select></Field>
              <Field label="Effective date" required><Input type="date" min={todayIso()} value={req.effective_date} onChange={(e) => setReq({ ...req, effective_date: e.target.value })} /></Field>
              <Field label="Remaining installments" required><Input type="number" min={1} value={req.new_installments} onChange={(e) => setReq({ ...req, new_installments: Number(e.target.value) })} /></Field>
              <Field label="New rate (blank keeps current)"><Input type="number" step="0.0001" value={req.new_rate} onChange={(e) => setReq({ ...req, new_rate: e.target.value })} /></Field>
              <Field label="Grace periods"><Input type="number" min={0} max={12} value={req.grace_periods} onChange={(e) => setReq({ ...req, grace_periods: Number(e.target.value) })} /></Field>
              <Field label="Overdue amounts"><Select value={req.overdue_treatment} onChange={(e) => setReq({ ...req, overdue_treatment: e.target.value })}>
                <option value="SPREAD">{tr("Spread over the new schedule")}</option><option value="KEEP_DUE">{tr("Keep due now")}</option><option value="CAPITALISE">{tr("Capitalise (restructure only)")}</option></Select></Field>
            </div>
            {req.overdue_treatment === "CAPITALISE" && <p className="text-[11px] text-warning khmer-safe">{tr("Overdue interest is added to principal. Allowed only in a restructuring, and only after the Owner switches on capitalisation in Organisation -> Feature modules.")}</p>}
            <p className="text-[11px] text-muted-foreground khmer-safe">{tr("To refinance, create a new loan application that names this loan; its disbursement pays this loan off.")}</p>
            <Field label="Reason" required><Input value={req.reason} onChange={(e) => setReq({ ...req, reason: e.target.value })} /></Field>
            <p className="text-[11px] text-muted-foreground khmer-safe">{tr("Rescheduling does not cure arrears by itself; DPD history and the original schedule are kept.")}</p>
            {req.err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{req.err}</div>}
            <div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setReq(null)}>{tr("Cancel")}</Button>
              <Button disabled={req.reason.trim().length < 5} onClick={async () => {
                try {
                  const body = { ...req, new_rate: req.new_rate === "" ? null : req.new_rate, err: undefined };
                  await apiFetch(`/loans/${loan.id}/modifications`, { method: "POST", body: JSON.stringify(body) }); setReq(null); done(tr("Modification requested"));
                } catch (e) { setReq({ ...req, err: errorText(e) }); }
              }}>{tr("Submit for approval")}</Button></div>
          </div>
        )}
      </Modal>
    </div>
  );
}

// ============================================================================ statement
export function LoanStatementPanel({ loan }: { loan: any }) {
  const { tr } = useAuth();
  const [from, setFrom] = useState(loan.disbursement_date ?? "");
  const [to, setTo] = useState(todayIso());
  const [st, setSt] = useState<any>(null);
  const [err, setErr] = useState("");
  const cur = loan.currency;
  const q = `date_from=${from}&date_to=${to}`;
  const load = useCallback(async () => { try { setSt(await apiFetch<any>(`/loans/${loan.id}/statement?${q}`)); setErr(""); } catch (e) { setErr(errorText(e)); } }, [loan.id, q]);
  useEffect(() => { if (from) load(); }, [load, from]);
  return (
    <Section title="Loan statement" flush actions={<div className="flex flex-wrap items-center gap-2">
      <Input type="date" className="w-40" value={from} onChange={(e) => setFrom(e.target.value)} aria-label={tr("From")} />
      <Input type="date" className="w-40" value={to} max={todayIso()} onChange={(e) => setTo(e.target.value)} aria-label={tr("To")} />
      <Button variant="outline" onClick={() => downloadFile(`/loans/${loan.id}/statement?${q}&format=pdf`, `statement-${loan.account_no}.pdf`).catch((e) => setErr(errorText(e)))}><Download className="size-4" /> PDF</Button>
    </div>}>
      <Alert err={err} />
      {st && (
        <div className="overflow-x-auto"><table className="w-full min-w-[760px] text-left text-sm">
          <TableHead cols={["Date", "Transaction", "Reference", ["Amount", "r"], ["Principal balance", "r"], ["Total owed", "r"]]} />
          <tbody className="divide-y divide-border">
            <tr className="bg-muted/40"><td className={`${td} text-xs`} colSpan={5}>{tr("Opening balance owed")}</td><td className={num}>{fmtMoney(st.opening_total, cur)}</td></tr>
            {st.rows.map((r: any, i: number) => (
              <tr key={i}><td className={`${td} text-xs`}>{fmtDate(r.date)}</td><td className={`${td} text-xs khmer-safe`}>{tr(r.type)}{r.installment ? ` #${r.installment}` : ""}</td><td className={`${td} font-mono text-xs`}>{r.reference}</td>
                <td className={num}>{fmtMoney(r.amount, cur)}</td><td className={num}>{fmtMoney(r.principal_balance, cur)}</td><td className={num}>{fmtMoney(r.total_balance, cur)}</td></tr>
            ))}
            <tr className="bg-muted/40 font-semibold"><td className={`${td} text-xs`} colSpan={5}>{tr("Closing balance owed")}</td><td className={num}>{fmtMoney(st.closing_total, cur)}</td></tr>
          </tbody>
        </table></div>
      )}
    </Section>
  );
}

// ============================================================================ borrower consent
export function BorrowerConsentPanel({ borrowerId }: { borrowerId: string }) {
  const { tr, can } = useAuth();
  const { data, err, setErr, load } = useLoader<any>(`/borrowers/${borrowerId}/consent`);
  const [edit, setEdit] = useState<any>(null);
  const [msgs, setMsgs] = useState<any[]>([]);
  useEffect(() => { if (can("communications", "view")) apiFetch<any[]>(`/communications?borrower_id=${borrowerId}`).then(setMsgs).catch(() => setMsgs([])); }, [borrowerId, can]);
  if (!data) return <Alert err={err} />;
  const yes = (v: boolean) => <Badge tone={v ? "emerald" : "slate"}>{tr(v ? "Yes" : "No")}</Badge>;
  return (
    <div className="space-y-5">
      <Alert err={err} />
      <Section title="Communication preferences and consent" actions={can("communications", "update") ? <Button variant="outline" onClick={() => setEdit({ ...data, consent_on: data.consent_on ?? todayIso(), evidence: data.evidence ?? "" })}>{tr("Edit")}</Button> : undefined}>
        <KV rows={[["Preferred language", tr(statusLabel(data.language))], ["SMS", yes(data.sms_opt_in)], ["Email", yes(data.email_opt_in)],
          ["Opted out of reminders", yes(data.reminders_opt_out)], ["Consent to contact references", yes(data.references_consent)],
          ["Consent date", fmtDate(data.consent_on)], ["Evidence", data.evidence ?? "—"]]} />
        {!data.recorded && <p className="mt-2 text-[11px] text-muted-foreground khmer-safe">{tr("No consent recorded: only mandatory notices are sent.")}</p>}
      </Section>
      {msgs.length > 0 && (
        <Section title="Messages sent" flush>
          <MessageTable rows={msgs} onChanged={() => undefined} onError={setErr} />
        </Section>
      )}
      <Modal open={!!edit} onClose={() => setEdit(null)} title="Communication preferences and consent">
        {edit && (
          <div className="space-y-3">
            <Field label="Preferred language"><Select value={edit.language} onChange={(e) => setEdit({ ...edit, language: e.target.value })}><option value="KM">{tr("Khmer")}</option><option value="EN">{tr("English")}</option></Select></Field>
            {([["sms_opt_in", "Agrees to SMS messages"], ["email_opt_in", "Agrees to email messages"], ["reminders_opt_out", "Opted out of reminders"], ["references_consent", "Consents to contact with references"]] as [string, string][]).map(([k, l]) => (
              <label key={k} className="flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={!!edit[k]} onChange={(e) => setEdit({ ...edit, [k]: e.target.checked })} />{tr(l)}</label>
            ))}
            <div className="grid gap-3 md:grid-cols-2">
              <Field label="Consent date"><Input type="date" max={todayIso()} value={edit.consent_on} onChange={(e) => setEdit({ ...edit, consent_on: e.target.value })} /></Field>
              <Field label="Evidence (form number, document)"><Input value={edit.evidence} onChange={(e) => setEdit({ ...edit, evidence: e.target.value })} /></Field>
            </div>
            {edit.err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{edit.err}</div>}
            <div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setEdit(null)}>{tr("Cancel")}</Button>
              <Button onClick={async () => {
                try {
                  const { language, sms_opt_in, email_opt_in, reminders_opt_out, references_consent, consent_on, evidence } = edit;
                  await apiFetch(`/borrowers/${borrowerId}/consent`, { method: "PUT", body: JSON.stringify({ language, sms_opt_in, email_opt_in, reminders_opt_out, references_consent, consent_on, evidence: evidence || null }) });
                  setEdit(null); setErr(""); load();
                } catch (e) { setEdit({ ...edit, err: errorText(e) }); }
              }}>{tr("Save")}</Button></div>
          </div>
        )}
      </Modal>
    </div>
  );
}

export function MessageTable({ rows, showLoan, onChanged, onError }: { rows: any[]; showLoan?: boolean; onChanged: (m: string) => void; onError: (e: string) => void }) {
  const { tr, can } = useAuth();
  const [view, setView] = useState<any>(null);
  return (
    <>
      <div className="overflow-x-auto"><table className="w-full min-w-[820px] text-left text-sm">
        <TableHead cols={["Created", ...(showLoan ? ["Loan"] : []), "Message", "Channel", "Recipient", "Status", ["Attempts", "r"], ""]} />
        <tbody className="divide-y divide-border">
          {rows.map((m) => (
            <tr key={m.id}><td className={`${td} text-xs`}>{fmtDateTime(m.created_at)}</td>
              {showLoan && <td className={`${td} font-mono text-xs`}>{m.loan_id ? <a href={`/loans/${m.loan_id}`} className="text-primary hover:underline">{m.account_no}</a> : "—"}</td>}
              <td className={`${td} text-xs`}>{tr(statusLabel(m.template_code))} · {m.language}</td><td className={`${td} text-xs khmer-safe`}>{tr(statusLabel(m.channel))}</td>
              <td className={`${td} font-mono text-xs`}>{m.recipient ?? "—"}</td>
              <td className={td}><StatusBadge status={m.status} />{m.last_error && <div className="max-w-[220px] truncate text-[11px] text-muted-foreground" title={tr(m.last_error)}>{tr(m.last_error)}</div>}</td>
              <td className={num}>{m.attempts}</td>
              <td className={`${td} text-right`}><div className="flex justify-end gap-1">
                <Button size="sm" variant="outline" onClick={() => setView(m)}>{tr("View")}</Button>
                {can("communications", "process") && (m.status === "FAILED" || (m.status === "BLOCKED" && (m.last_error ?? "").includes("provider"))) &&
                  <Button size="sm" onClick={async () => { try { await apiFetch(`/communications/${m.id}/retry`, { method: "POST" }); onChanged(tr("Message queued again")); } catch (e) { onError(errorText(e)); } }}><RefreshCw className="size-3.5" /></Button>}
              </div></td></tr>
          ))}
          {rows.length === 0 && <Empty cols={showLoan ? 8 : 7} />}
        </tbody>
      </table></div>
      <Modal open={!!view} onClose={() => setView(null)} title="Message">
        {view && <div className="space-y-2 text-sm">{view.subject && <p className="font-semibold">{view.subject}</p>}<p className="whitespace-pre-wrap khmer-safe">{view.body}</p>
          <p className="text-xs text-muted-foreground">{view.sent_at ? `${tr("Sent")} ${fmtDateTime(view.sent_at)}` : view.next_attempt_at ? `${tr("Next attempt")} ${fmtDateTime(view.next_attempt_at)}` : ""}</p></div>}
      </Modal>
    </>
  );
}

"use client";
// Phase 4 shared pieces: disbursement actions, repayment entry with allocation preview, reversal request,
// and the loan-detail panels (disbursement, servicing, ledger). Financial commands send an Idempotency-Key.
import React, { useCallback, useEffect, useState } from "react";
import { Ban, CheckCircle2, CircleAlert, Eye, Printer, RotateCcw, Send, ShieldCheck, Wallet, XCircle } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch, downloadFile } from "@/lib/api";
import { LABELS, errorText, fmtDate, fmtDateTime, fmtMoney, idem, statusLabel } from "@/lib/lms";
import { Badge, Button, Input, Modal, Section, Select } from "@/components/ui";
import { Field, KV, ReasonModal, StatusBadge } from "@/components/lms-ui";

export function todayIso(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

const th = "px-2 py-2";
const td = "px-2 py-2";

export function Th({ children, right }: { children: React.ReactNode; right?: boolean }) {
  const { tr } = useAuth();
  return <th className={`${th} ${right ? "text-right" : ""}`}>{typeof children === "string" ? tr(children) : children}</th>;
}

export function TableHead({ cols }: { cols: (string | [string, "r"])[] }) {
  return (
    <thead>
      <tr className="border-b border-border text-xs font-semibold uppercase text-muted-foreground khmer-safe">
        {cols.map((c) => (Array.isArray(c) ? <Th key={c[0]} right>{c[0]}</Th> : <Th key={c}>{c}</Th>))}
      </tr>
    </thead>
  );
}

export function Empty({ cols, text = "No records found" }: { cols: number; text?: string }) {
  const { tr } = useAuth();
  return <tr><td colSpan={cols} className="py-8 text-center text-sm text-muted-foreground khmer-safe">{tr(text)}</td></tr>;
}

export function Alert({ err, msg }: { err?: string; msg?: string }) {
  return (
    <>
      {err && <div className="rounded-lg bg-danger-soft p-2 text-sm text-danger khmer-safe">{err}</div>}
      {msg && <div className="rounded-lg bg-success-soft p-2 text-sm text-success khmer-safe">{msg}</div>}
    </>
  );
}

export async function printReceipt(r: { id: string; receipt_no: string }) {
  await downloadFile(`/repayments/${r.id}/receipt`, `${r.receipt_no}.pdf`);
}

// ----------------------------------------------------------------------------- disbursement actions
type Prompt = { title: string; label: string; required: boolean; path: string; field: string; danger?: boolean; confirm: string; done: string };

export function DisbursementActions({ d, onDone }: { d: any; onDone: (msg: string) => void }) {
  const { tr } = useAuth();
  const [prompt, setPrompt] = useState<Prompt | null>(null);
  const acts: string[] = d.actions || [];
  const base = `/disbursements/${d.id}`;
  const confirmBody = d.method === "BANK_TRANSFER" && d.status === "TRANSFER_PENDING";
  return (
    <div className="flex flex-wrap justify-end gap-1.5">
      {acts.includes("authorise") && <Button size="sm" onClick={() => setPrompt({ title: "Authorise disbursement", label: "Comment", required: false, path: `${base}/authorise`, field: "comment", confirm: "Authorise", done: "Disbursement authorised" })}>
        <ShieldCheck className="size-3.5" /> {tr("Authorise")}</Button>}
      {acts.includes("execute") && <Button size="sm" onClick={() => setPrompt({ title: "Send bank transfer", label: "Bank transfer reference", required: false, path: `${base}/execute`, field: "external_reference", confirm: "Mark as sent", done: "Transfer marked as sent" })}>
        <Send className="size-3.5" /> {tr("Send transfer")}</Button>}
      {acts.includes("confirm") && <Button size="sm" onClick={() => setPrompt({ title: confirmBody ? "Confirm bank transfer" : "Pay out cash", label: confirmBody ? "Bank confirmation reference" : "Note", required: false, path: `${base}/confirm`, field: "external_reference", confirm: "Confirm disbursement", done: "Disbursement confirmed; the loan is active" })}>
        <CheckCircle2 className="size-3.5" /> {tr("Confirm")}</Button>}
      {acts.includes("fail") && <Button size="sm" variant="outline" onClick={() => setPrompt({ title: "Mark disbursement failed", label: "Reason", required: true, path: `${base}/fail`, field: "reason", danger: true, confirm: "Mark failed", done: "Disbursement marked failed" })}>
        <XCircle className="size-3.5" /> {tr("Failed")}</Button>}
      {acts.includes("cancel") && <Button size="sm" variant="outline" onClick={() => setPrompt({ title: "Cancel disbursement", label: "Reason", required: true, path: `${base}/cancel`, field: "reason", danger: true, confirm: "Cancel disbursement", done: "Disbursement cancelled" })}>
        <Ban className="size-3.5" /> {tr("Cancel")}</Button>}
      {acts.includes("request_reversal") && <Button size="sm" variant="outline" onClick={() => setPrompt({ title: "Request disbursement reversal", label: "Reason", required: true, path: `${base}/reversal-request`, field: "reason", danger: true, confirm: "Request reversal", done: "Reversal requested" })}>
        <RotateCcw className="size-3.5" /> {tr("Request reversal")}</Button>}
      {acts.includes("approve_reversal") && <Button size="sm" variant="danger" onClick={() => setPrompt({ title: "Approve disbursement reversal", label: "Comment", required: false, path: `${base}/reverse`, field: "comment", danger: true, confirm: "Reverse disbursement", done: "Disbursement reversed" })}>
        <RotateCcw className="size-3.5" /> {tr("Reverse")}</Button>}
      {prompt && (
        <ReasonModal open title={prompt.title} label={prompt.label} required={prompt.required} danger={prompt.danger} confirm={prompt.confirm}
          onClose={() => setPrompt(null)}
          onSubmit={async (v) => {
            try {
              await apiFetch(prompt.path, { method: "POST", headers: idem(), body: JSON.stringify(v ? { [prompt.field]: v } : {}) });
            } catch (e) { throw new Error(errorText(e)); }
            onDone(prompt.done);
          }} />
      )}
    </div>
  );
}

export function DisbursementDetail({ d }: { d: any }) {
  const { tr } = useAuth();
  const cur = d.currency;
  return (
    <div className="space-y-3 text-sm">
      <KV rows={[
        ["Gross amount", fmtMoney(d.amount, cur)], ["Fees deducted", fmtMoney(d.fee_total, cur)],
        ...(Number(d.payoff_amount) > 0 ? [["Refinanced loan payoff", fmtMoney(d.payoff_amount, cur)] as [string, React.ReactNode]] : []),
        ["Net paid out", <b key="n">{fmtMoney(d.net_amount, cur)}</b>],
        ["Method", tr(statusLabel(d.method))], ["Value date", fmtDate(d.value_date)], ["Recipient", [d.recipient_name, d.recipient_bank, d.recipient_account].filter(Boolean).join(" · ") || "—"],
        ["Requested by", `${d.requested_by ?? "—"} · ${fmtDateTime(d.requested_at)}`], ["Authorised by", d.authorised_by ? `${d.authorised_by} · ${fmtDateTime(d.authorised_at)}` : "—"],
        ["Transfer reference", d.external_reference || "—"], ["Confirmed by", d.confirmed_by ? `${d.confirmed_by} · ${fmtDateTime(d.confirmed_at)}` : "—"],
        ...(d.failure_reason ? [["Failure reason", d.failure_reason] as [string, React.ReactNode]] : []),
        ...(d.reversal_reason ? [["Reversal reason", `${d.reversal_reason} (${d.reversal_requested_by ?? ""})`] as [string, React.ReactNode]] : []),
        ...(d.reversed_by ? [["Reversed by", `${d.reversed_by} · ${fmtDateTime(d.reversed_at)}`] as [string, React.ReactNode]] : []),
      ]} />
      {d.fees?.length > 0 && (
        <div className="rounded-lg border border-border p-2 text-xs">
          <div className="mb-1 font-semibold khmer-safe">{tr("Fees deducted at disbursement")}</div>
          {d.fees.map((f: any) => <div key={f.code} className="flex justify-between"><span>{f.code} {f.basis === "PERCENT" ? `(${Number(f.rate)} %)` : ""}</span><span className="font-mono">{fmtMoney(f.amount, cur)}</span></div>)}
        </div>
      )}
    </div>
  );
}

// ----------------------------------------------------------------------------- loan: disbursement tab
export function LoanDisbursementPanel({ loan, onChanged }: { loan: any; onChanged: () => void }) {
  const { tr, lang } = useAuth();
  const [chk, setChk] = useState<any>(null);
  const [rows, setRows] = useState<any[]>([]);
  const [form, setForm] = useState<any>(null);
  const [view, setView] = useState<any>(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const cur = loan.currency;

  const load = useCallback(async () => {
    try {
      const [c, list] = await Promise.all([apiFetch<any>(`/loans/${loan.id}/disbursement-checks`), apiFetch<any[]>(`/disbursements?loan_id=${loan.id}&page_size=50`)]);
      setChk(c); setRows(list); setErr("");
    } catch (e) { setErr(errorText(e)); }
  }, [loan.id]);
  useEffect(() => { load(); }, [load]);

  const canRequest = (loan.actions || []).includes("request_disbursement");
  const openForm = () => {
    const proposed = chk?.proposed_date && chk.proposed_date <= todayIso() ? chk.proposed_date : todayIso();
    setForm({ amount: chk?.remaining ?? loan.principal, method: "CASH", value_date: proposed, recipient_name: loan.borrower_name_en ?? "", recipient_account: "", recipient_bank: "", note: "", key: idem()["Idempotency-Key"] });
  };
  const submit = async () => {
    setBusy(true); setErr("");
    try {
      const { key, ...body } = form;
      await apiFetch(`/loans/${loan.id}/disbursements`, { method: "POST", headers: idem(key), body: JSON.stringify({ ...body, recipient_account: body.recipient_account || null, recipient_bank: body.recipient_bank || null }) });
      setForm(null); setMsg(tr("Disbursement requested")); await load(); onChanged();
    } catch (e) { setForm((f: any) => ({ ...f, err: errorText(e) })); } finally { setBusy(false); }
  };

  return (
    <div className="space-y-5">
      <Alert err={err} msg={msg} />
      {chk && (
        <Section title="Disbursement checks" description="All checks must pass before a disbursement can be requested"
          actions={canRequest && <Button disabled={!chk.passed || Number(chk.remaining) <= 0} onClick={openForm}><Wallet className="size-4" /> {tr("Request disbursement")}</Button>}>
          <div className="grid gap-4 lg:grid-cols-2">
            <ul className="space-y-1.5 text-sm">
              {chk.items.map((i: any) => (
                <li key={i.code} className="flex items-start gap-2 khmer-safe">
                  {i.ok ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success" /> : <CircleAlert className="mt-0.5 size-4 shrink-0 text-danger" />}
                  <span>{lang === "km" ? i.message_km : i.message}
                    {Array.isArray(i.detail) && i.detail.length > 0 && <span className="block text-xs text-muted-foreground">{i.detail.join("; ")}</span>}</span>
                </li>
              ))}
            </ul>
            <KV single rows={[["Contractual principal", fmtMoney(chk.contractual_principal, cur)], ["Disbursed", fmtMoney(chk.disbursed, cur)],
              ["In progress", fmtMoney(chk.pending, cur)], ["Remaining", <b key="r">{fmtMoney(chk.remaining, cur)}</b>],
              ["Approval date", fmtDate(chk.approval_date)], ["Planned disbursement date", fmtDate(chk.proposed_date)],
              ...(chk.tranches_supported ? [["Tranches", `${chk.tranches_confirmed} / ${chk.max_tranches}`] as [string, React.ReactNode]] : []),
              ...(chk.refinances ? [["Refinances", `${chk.refinances.account_no} · ${tr(statusLabel(chk.refinances.status))}`] as [string, React.ReactNode]] : [])]} />
          </div>
        </Section>
      )}
      <Section title="Disbursements" flush>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[820px] text-left text-sm">
            <TableHead cols={["Reference", "Value date", "Method", ["Gross", "r"], ["Fees", "r"], ["Net", "r"], "Status", ["Actions", "r"]]} />
            <tbody className="divide-y divide-border">
              {rows.map((d) => (
                <tr key={d.id} className="hover:bg-muted/40">
                  <td className={`${td} font-mono text-xs font-semibold`}>{d.reference}</td>
                  <td className={`${td} text-xs`}>{fmtDate(d.value_date)}</td>
                  <td className={`${td} text-xs khmer-safe`}>{tr(statusLabel(d.method))}</td>
                  <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(d.amount, d.currency)}</td>
                  <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(d.fee_total, d.currency)}</td>
                  <td className={`${td} text-right font-mono text-xs font-semibold`}>{fmtMoney(d.net_amount, d.currency)}</td>
                  <td className={td}><StatusBadge status={d.status} />{d.reversal_requested_by && d.status === "CONFIRMED" && <Badge tone="amber" className="ml-1">Reversal requested</Badge>}</td>
                  <td className={`${td} text-right`}>
                    <div className="flex justify-end gap-1.5">
                      <Button size="sm" variant="outline" tooltip={tr("Details")} onClick={() => setView(d)}><Eye className="size-3.5" /></Button>
                      <DisbursementActions d={d} onDone={(m) => { setMsg(tr(m)); load(); onChanged(); }} />
                    </div>
                  </td>
                </tr>
              ))}
              {rows.length === 0 && <Empty cols={8} text="No disbursements yet" />}
            </tbody>
          </table>
        </div>
      </Section>

      <Modal open={!!form} onClose={() => setForm(null)} title="Request disbursement" maxWidth="max-w-2xl">
        {form && (
          <div className="space-y-3">
            <div className="grid gap-3 md:grid-cols-3">
              <Field label="Amount" required hint={chk?.tranches_supported && !chk?.refinances ? "Up to the remaining commitment; tranches allowed before the first repayment" : "Full contractual principal"}><Input type="number" step="0.01" value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} /></Field>
              <Field label="Method" required><Select value={form.method} onChange={(e) => setForm({ ...form, method: e.target.value })}>
                <option value="CASH">{tr("Cash")}</option><option value="BANK_TRANSFER">{tr("Bank transfer")}</option></Select></Field>
              <Field label="Value date" required><Input type="date" value={form.value_date} max={todayIso()} onChange={(e) => setForm({ ...form, value_date: e.target.value })} /></Field>
            </div>
            <div className="grid gap-3 md:grid-cols-3">
              <Field label="Recipient name"><Input value={form.recipient_name} onChange={(e) => setForm({ ...form, recipient_name: e.target.value })} /></Field>
              <Field label="Bank" required={form.method === "BANK_TRANSFER"}><Input value={form.recipient_bank} onChange={(e) => setForm({ ...form, recipient_bank: e.target.value })} /></Field>
              <Field label="Account number" required={form.method === "BANK_TRANSFER"}><Input value={form.recipient_account} onChange={(e) => setForm({ ...form, recipient_account: e.target.value })} /></Field>
            </div>
            <Field label="Note"><Input value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} /></Field>
            {chk?.fees?.length > 0 && (
              <div className="rounded-lg border border-border p-2 text-xs khmer-safe">
                <div className="mb-1 font-semibold">{tr("Fees deducted at disbursement")}</div>
                {chk.fees.map((f: any) => <div key={f.code} className="flex justify-between"><span>{f.code}</span><span className="font-mono">{fmtMoney(f.amount, cur)}</span></div>)}
                <div className="mt-1 flex justify-between border-t border-border pt-1 font-semibold"><span>{tr("Net paid out")}</span>
                  <span className="font-mono">{fmtMoney(Number(form.amount || 0) - chk.fees.reduce((s: number, f: any) => s + Number(f.amount), 0), cur)}</span></div>
              </div>
            )}
            {chk?.refinances && <p className="rounded-lg bg-warning-soft p-2 text-xs khmer-safe">{tr("This loan refinances")} <b>{chk.refinances.account_no}</b>. {tr("Its early-settlement amount on the value date is deducted from the proceeds and the old loan is closed when the cashier confirms. The value date must be today.")}</p>}
            <p className="text-[11px] text-muted-foreground khmer-safe">{tr("A different person must authorise the request. If the value date differs from the planned date, the schedule is re-anchored.")}</p>
            {form.err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{form.err}</div>}
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setForm(null)}>{tr("Cancel")}</Button>
              <Button disabled={busy} onClick={submit}><Wallet className="size-4" /> {tr("Request disbursement")}</Button>
            </div>
          </div>
        )}
      </Modal>
      <Modal open={!!view} onClose={() => setView(null)} title={view ? `${view.reference}` : ""}>{view && <DisbursementDetail d={view} />}</Modal>
    </div>
  );
}

// ----------------------------------------------------------------------------- repayment entry (PG-14)
export function RepaymentModal({ loan, open, onClose, onDone }: { loan: { id: string; account_no: string; currency: string; borrower?: string } | null; open: boolean; onClose: () => void; onDone: (rep: any) => void }) {
  const { tr } = useAuth();
  const blank = () => ({ amount: "", method: "CASH", value_date: todayIso(), external_reference: "", payer_name: "", note: "", backdate_approval_id: "", key: idem()["Idempotency-Key"] });
  const [f, setF] = useState<any>(blank);
  const [preview, setPreview] = useState<any>(null);
  const [approvals, setApprovals] = useState<any[]>([]);
  const [done, setDone] = useState<any>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open || !loan) return;
    setF(blank()); setPreview(null); setDone(null); setErr("");
    apiFetch<any[]>(`/loans/${loan.id}/backdate-approvals`).then((a) => setApprovals(a.filter((x) => !x.used && x.valid_until >= todayIso()))).catch(() => setApprovals([]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, loan?.id]);

  if (!loan) return null;
  const cur = loan.currency;
  const set = (patch: any) => { setF({ ...f, ...patch, key: idem()["Idempotency-Key"] }); setPreview(null); };
  const runPreview = async () => {
    setErr("");
    try { setPreview(await apiFetch(`/loans/${loan.id}/repayments/preview`, { method: "POST", body: JSON.stringify({ amount: f.amount, value_date: f.value_date }) })); }
    catch (e) { setErr(errorText(e)); }
  };
  const submit = async () => {
    setBusy(true); setErr("");
    try {
      const { key, ...b } = f;
      const rep = await apiFetch<any>(`/loans/${loan.id}/repayments`, { method: "POST", headers: idem(key), body: JSON.stringify({
        ...b, external_reference: b.external_reference || null, payer_name: b.payer_name || null, note: b.note || null, backdate_approval_id: b.backdate_approval_id || null }) });
      setDone(rep); onDone(rep);
    } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };
  const usable = approvals.filter((a) => a.value_date === f.value_date);

  return (
    <Modal open={open} onClose={onClose} title="Record repayment" maxWidth="max-w-3xl">
      {done ? (
        <div className="space-y-3">
          <div className="rounded-lg bg-success-soft p-3 text-sm text-success khmer-safe">{tr("Repayment recorded")} · <b className="font-mono">{done.receipt_no}</b> · {fmtMoney(done.amount, cur)}</div>
          <AllocationTable rows={done.allocations} currency={cur} />
          {Number(done.unapplied_amount) > 0 && <p className="text-xs khmer-safe">{tr("Held as unapplied credit")}: <b>{fmtMoney(done.unapplied_amount, cur)}</b></p>}
          {done.balances_after && <KV rows={[["Principal outstanding", fmtMoney(done.balances_after.principal_outstanding, cur)], ["Amount overdue", fmtMoney(done.balances_after.amount_overdue, cur)],
            ["Days past due", done.balances_after.dpd], ["Unapplied credit", fmtMoney(done.balances_after.unapplied, cur)]]} />}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={onClose}>{tr("Close")}</Button>
            <Button onClick={() => printReceipt(done).catch((e) => setErr(errorText(e)))}><Printer className="size-4" /> {tr("Print receipt")}</Button>
          </div>
          {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
        </div>
      ) : (
        <div className="space-y-3">
          <p className="text-sm khmer-safe"><span className="font-mono font-semibold">{loan.account_no}</span>{loan.borrower ? ` · ${loan.borrower}` : ""}</p>
          <div className="grid gap-3 md:grid-cols-3">
            <Field label="Amount" required><Input type="number" step="0.01" min="0" value={f.amount} onChange={(e) => set({ amount: e.target.value })} autoFocus /></Field>
            <Field label="Method" required><Select value={f.method} onChange={(e) => set({ method: e.target.value })}>
              <option value="CASH">{tr("Cash")}</option><option value="BANK_TRANSFER">{tr("Bank transfer")}</option><option value="WALLET">{tr("Mobile wallet")}</option></Select></Field>
            <Field label="Value date" required><Input type="date" max={todayIso()} value={f.value_date} onChange={(e) => set({ value_date: e.target.value, backdate_approval_id: "" })} /></Field>
          </div>
          <div className="grid gap-3 md:grid-cols-3">
            <Field label="Reference" required={f.method !== "CASH"} hint={f.method !== "CASH" ? "Bank or wallet transaction ID" : undefined}><Input value={f.external_reference} onChange={(e) => set({ external_reference: e.target.value })} /></Field>
            <Field label="Paid by"><Input value={f.payer_name} onChange={(e) => set({ payer_name: e.target.value })} /></Field>
            <Field label="Note"><Input value={f.note} onChange={(e) => set({ note: e.target.value })} /></Field>
          </div>
          {preview?.needs_backdate_approval && (
            <div className="rounded-lg border border-warning/40 bg-warning-soft p-2 text-xs khmer-safe">
              {tr("This value date is outside the backdating window and needs a manager's approval")} ({preview.backdate_window_days} {tr("days")}).
              {usable.length > 0 ? (
                <Select className="mt-2" value={f.backdate_approval_id} onChange={(e) => setF({ ...f, backdate_approval_id: e.target.value })}>
                  <option value="">{tr("Select approval")}</option>
                  {usable.map((a) => <option key={a.id} value={a.id}>{fmtDate(a.value_date)} · {a.approved_by} · {a.reason}</option>)}
                </Select>
              ) : <div className="mt-1 font-semibold">{tr("No approval found for this date.")}</div>}
            </div>
          )}
          {preview && (
            <div className="space-y-2 rounded-lg border border-border p-3">
              <div className="flex flex-wrap justify-between gap-2 text-xs khmer-safe"><span>{tr("Total due on value date")}: <b>{fmtMoney(preview.total_due, cur)}</b></span>
                <span>{tr("Unapplied credit already held")}: <b>{fmtMoney(preview.unapplied_held, cur)}</b></span></div>
              <AllocationTable rows={preview.allocations} currency={cur} />
              {Number(preview.unapplied) > 0 && <p className="text-xs khmer-safe">{tr("Held as unapplied credit")}: <b>{fmtMoney(preview.unapplied, cur)}</b></p>}
            </div>
          )}
          {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={onClose}>{tr("Cancel")}</Button>
            <Button variant="outline" disabled={!(Number(f.amount) > 0)} onClick={runPreview}><Eye className="size-4" /> {tr("Preview allocation")}</Button>
            <Button disabled={busy || !preview || (preview.needs_backdate_approval && !f.backdate_approval_id)} onClick={submit}><CheckCircle2 className="size-4" /> {tr("Confirm payment")}</Button>
          </div>
        </div>
      )}
    </Modal>
  );
}

export function AllocationTable({ rows: all, currency }: { rows: any[]; currency: string }) {
  const { tr } = useAuth();
  const rows = (all || []).filter((a) => a.component !== "UNAPPLIED" && a.installment_no != null);
  if (!rows.length) return <p className="text-xs text-muted-foreground khmer-safe">{tr("Nothing is due; the full amount is held as unapplied credit.")}</p>;
  return (
    <table className="w-full text-left text-xs">
      <TableHead cols={["Installment", "Component", ["Amount", "r"]]} />
      <tbody className="divide-y divide-border">
        {rows.map((a, i) => (
          <tr key={i} className={a.reversed ? "text-muted-foreground line-through" : ""}>
            <td className={td}>#{a.installment_no}</td><td className={`${td} khmer-safe`}>{tr(statusLabel(a.component))}</td>
            <td className={`${td} text-right font-mono`}>{fmtMoney(a.amount, currency)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export const REVERSAL_REASONS = ["WRONG_LOAN", "WRONG_AMOUNT", "RETURNED", "DUPLICATE", "OTHER"];

export function ReversalRequestModal({ rep, onClose, onDone }: { rep: any; onClose: () => void; onDone: () => void }) {
  const { tr } = useAuth();
  const [code, setCode] = useState("WRONG_AMOUNT");
  const [reason, setReason] = useState("");
  const [err, setErr] = useState("");
  if (!rep) return null;
  return (
    <Modal open onClose={onClose} title="Request repayment reversal">
      <div className="space-y-3">
        <p className="text-sm khmer-safe"><span className="font-mono font-semibold">{rep.receipt_no}</span> · {fmtMoney(rep.amount, rep.currency)} · {fmtDate(rep.value_date)}</p>
        <Field label="Reason code" required><Select value={code} onChange={(e) => setCode(e.target.value)}>
          {REVERSAL_REASONS.map((c) => <option key={c} value={c}>{tr(statusLabel(c))}</option>)}</Select></Field>
        <Field label="Reason" required><Input value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
        <p className="text-[11px] text-muted-foreground khmer-safe">{tr("A second person approves the reversal. Later payments are re-allocated automatically.")}</p>
        {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>{tr("Cancel")}</Button>
          <Button variant="danger" disabled={reason.trim().length < 3} onClick={async () => {
            try { await apiFetch(`/repayments/${rep.id}/reversal-requests`, { method: "POST", body: JSON.stringify({ reason_code: code, reason: reason.trim() }) }); onDone(); onClose(); }
            catch (e) { setErr(errorText(e)); }
          }}><RotateCcw className="size-4" /> {tr("Request reversal")}</Button>
        </div>
      </div>
    </Modal>
  );
}

// ----------------------------------------------------------------------------- loan: servicing tab
export function LoanServicingPanel({ loan }: { loan: any }) {
  const { tr, can } = useAuth();
  const [sv, setSv] = useState<any>(null);
  const [reps, setReps] = useState<any[]>([]);
  const [asOf, setAsOf] = useState("");
  const [payOpen, setPayOpen] = useState(false);
  const [revOf, setRevOf] = useState<any>(null);
  const [bdOpen, setBdOpen] = useState(false);
  const [bdDate, setBdDate] = useState("");
  const [bdReason, setBdReason] = useState("");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const cur = loan.currency;

  const load = useCallback(async () => {
    try {
      const [s, r] = await Promise.all([apiFetch<any>(`/loans/${loan.id}/servicing${asOf ? `?as_of=${asOf}` : ""}`),
        can("repayments", "view") ? apiFetch<any[]>(`/loans/${loan.id}/repayments`) : Promise.resolve([])]);
      setSv(s); setReps(r); setErr("");
    } catch (e) { setErr(errorText(e)); }
  }, [loan.id, asOf, can]);
  useEffect(() => { load(); }, [load]);

  if (!sv) return <><Alert err={err} /><div className="p-6 text-center text-sm text-muted-foreground">{tr("Loading...")}</div></>;
  const b = sv.balances;
  const has = (x: string) => sv.actions.includes(x);

  return (
    <div className="space-y-5">
      <Alert err={err} msg={msg} />
      <Section title="Balances" description={b.accrued_to ? `${tr("Interest accrued to")} ${fmtDate(b.accrued_to)}` : undefined}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Input type="date" className="w-40" value={asOf} max={todayIso()} onChange={(e) => setAsOf(e.target.value)} aria-label={tr("As of date")} />
            {has("approve_backdate") && <Button variant="outline" onClick={() => setBdOpen(true)}>{tr("Approve backdated payment")}</Button>}
            {has("record_repayment") && <Button onClick={() => setPayOpen(true)}><Wallet className="size-4" /> {tr("Record repayment")}</Button>}
          </div>}>
        <KV rows={[
          ["Principal disbursed", fmtMoney(b.principal_disbursed, cur)], ["Principal outstanding", <b key="p">{fmtMoney(b.principal_outstanding, cur)}</b>],
          ["Interest accrued (not yet due)", fmtMoney(b.interest_accrued, cur)], ["Interest due", fmtMoney(b.interest_due, cur)],
          ["Fees outstanding", fmtMoney(b.fees_outstanding, cur)], ["Penalties outstanding", fmtMoney(b.penalties_outstanding, cur)],
          ["Amount overdue", <span key="o" className={Number(b.amount_overdue) > 0 ? "text-danger" : ""}>{fmtMoney(b.amount_overdue, cur)}</span>],
          ["Days past due", <span key="d" className={b.dpd > 0 ? "font-semibold text-danger" : ""}>{b.dpd}</span>],
          ["Unapplied credit", fmtMoney(b.unapplied, cur)], ["Payoff estimate", fmtMoney(b.payoff_estimate, cur)],
          ...(b.next_installment ? [["Next installment", `#${b.next_installment.no} · ${fmtDate(b.next_installment.due_date)} · ${fmtMoney(b.next_installment.amount, cur)}`] as [string, React.ReactNode]] : []),
          ...(b.amount_received !== undefined ? [["Total received", fmtMoney(b.amount_received, cur)] as [string, React.ReactNode]] : []),
        ]} />
        {asOf && <p className="mt-2 text-[11px] text-muted-foreground khmer-safe">{tr("Balances recomputed from the loan ledger as of the selected date.")}</p>}
      </Section>

      <Section title="Installments" flush>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[900px] text-left text-sm">
            <TableHead cols={["#", "Due date", ["Principal", "r"], ["Interest", "r"], ["Fees and penalties", "r"], ["Paid", "r"], ["Unpaid", "r"], "Status"]} />
            <tbody className="divide-y divide-border">
              {sv.installments.map((i: any) => {
                const paid = Number(i.principal_paid) + Number(i.interest_paid) + Number(i.fee_paid) + Number(i.penalty_paid);
                return (
                  <tr key={i.no} className="hover:bg-muted/40">
                    <td className={`${td} text-xs`}>{i.no}</td>
                    <td className={`${td} text-xs`}>{fmtDate(i.due_date)}</td>
                    <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(i.principal, cur)}</td>
                    <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(i.interest, cur)}{!i.billed && Number(i.interest_accrued) > 0 && <div className="text-[10px] text-muted-foreground">{tr("accrued")} {fmtMoney(i.interest_accrued, cur)}</div>}</td>
                    <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(Number(i.fee) + Number(i.penalty), cur)}</td>
                    <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(paid, cur)}</td>
                    <td className={`${td} text-right font-mono text-xs font-semibold`}>{fmtMoney(i.total_unpaid, cur)}</td>
                    <td className={td}><StatusBadge status={i.status} />{i.days_overdue > 0 && <span className="ml-1 text-[11px] text-danger">{i.days_overdue} {tr("days")}</span>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Section>

      {can("repayments", "view") && (
        <Section title="Repayments" flush>
          <RepaymentTable rows={reps} showLoan={false} onReverse={setRevOf} onError={setErr} />
        </Section>
      )}

      <RepaymentModal open={payOpen} loan={{ id: loan.id, account_no: loan.account_no, currency: cur, borrower: loan.borrower_name_en }} onClose={() => setPayOpen(false)} onDone={() => load()} />
      <ReversalRequestModal rep={revOf} onClose={() => setRevOf(null)} onDone={() => { setMsg(tr("Reversal requested")); load(); }} />
      <Modal open={bdOpen} onClose={() => setBdOpen(false)} title="Approve backdated payment">
        <div className="space-y-3">
          <Field label="Value date to approve" required><Input type="date" max={todayIso()} value={bdDate} onChange={(e) => setBdDate(e.target.value)} /></Field>
          <Field label="Reason" required><Input value={bdReason} onChange={(e) => setBdReason(e.target.value)} /></Field>
          <p className="text-[11px] text-muted-foreground khmer-safe">{tr("The cashier can then record one payment with this value date until the end of tomorrow.")}</p>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setBdOpen(false)}>{tr("Cancel")}</Button>
            <Button disabled={!bdDate || bdReason.trim().length < 3} onClick={async () => {
              try {
                await apiFetch(`/loans/${loan.id}/backdate-approvals`, { method: "POST", body: JSON.stringify({ value_date: bdDate, reason: bdReason.trim() }) });
                setMsg(tr("Backdated payment approved")); setBdOpen(false); setBdDate(""); setBdReason("");
              } catch (e) { setErr(errorText(e)); setBdOpen(false); }
            }}>{tr("Approve")}</Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

export function RepaymentTable({ rows, showLoan, onReverse, onError }: { rows: any[]; showLoan: boolean; onReverse: (r: any) => void; onError: (e: string) => void }) {
  const { tr, can, lang } = useAuth();
  const [view, setView] = useState<any>(null);
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[860px] text-left text-sm">
        <TableHead cols={["Receipt", ...(showLoan ? ["Loan"] : []), "Value date", "Method", "Reference", ["Amount", "r"], ["Unapplied", "r"], "Cashier", "Status", ["Actions", "r"]]} />
        <tbody className="divide-y divide-border">
          {rows.map((r) => (
            <tr key={r.id} className="hover:bg-muted/40">
              <td className={`${td} font-mono text-xs font-semibold`}>{r.receipt_no}</td>
              {showLoan && <td className={`${td} text-xs khmer-safe`}><a href={`/loans/${r.loan_id}`} className="font-mono text-primary hover:underline">{r.account_no}</a>
                <div className="text-muted-foreground">{lang === "km" && r.borrower_name_km ? r.borrower_name_km : r.borrower_name_en}</div></td>}
              <td className={`${td} text-xs`}>{fmtDate(r.value_date)}</td>
              <td className={`${td} text-xs khmer-safe`}>{tr(statusLabel(r.method))}</td>
              <td className={`${td} font-mono text-xs`}>{r.external_reference || "—"}</td>
              <td className={`${td} text-right font-mono text-xs font-semibold`}>{fmtMoney(r.amount, r.currency)}</td>
              <td className={`${td} text-right font-mono text-xs`}>{Number(r.unapplied_amount) > 0 ? fmtMoney(r.unapplied_amount, r.currency) : "—"}</td>
              <td className={`${td} text-xs`}>{r.cashier}</td>
              <td className={td}><StatusBadge status={r.status} />{r.reversal_pending && <Badge tone="amber" className="ml-1">Reversal requested</Badge>}</td>
              <td className={`${td} text-right`}>
                <div className="flex justify-end gap-1.5">
                  <Button size="sm" variant="outline" tooltip={tr("Allocation")} onClick={() => setView(r)}><Eye className="size-3.5" /></Button>
                  {r.method !== "UNAPPLIED" && <Button size="sm" variant="outline" tooltip={r.print_count > 0 ? tr("Reprint receipt (marked COPY)") : tr("Print receipt")}
                    onClick={() => printReceipt(r).catch((e) => onError(errorText(e)))}><Printer className="size-3.5" /></Button>}
                  {r.status === "COMPLETED" && r.method !== "UNAPPLIED" && !r.reversal_pending && can("repayments", "reverse") &&
                    <Button size="sm" variant="outline" tooltip={tr("Request reversal")} onClick={() => onReverse(r)}><RotateCcw className="size-3.5" /></Button>}
                </div>
              </td>
            </tr>
          ))}
          {rows.length === 0 && <Empty cols={showLoan ? 10 : 9} text="No repayments yet" />}
        </tbody>
      </table>
      <Modal open={!!view} onClose={() => setView(null)} title={view ? view.receipt_no : ""}>
        {view && (
          <div className="space-y-3">
            <KV rows={[["Amount", fmtMoney(view.amount, view.currency)], ["Value date", fmtDate(view.value_date)], ["Method", tr(statusLabel(view.method))],
              ["Recorded", fmtDateTime(view.created_at)], ["Paid by", view.payer_name || "—"], ["Status", <StatusBadge key="s" status={view.status} />]]} />
            <AllocationTable rows={view.allocations} currency={view.currency} />
            {Number(view.unapplied_amount) > 0 && <p className="text-xs khmer-safe">{tr("Held as unapplied credit")}: <b>{fmtMoney(view.unapplied_amount, view.currency)}</b></p>}
          </div>
        )}
      </Modal>
    </div>
  );
}

// ----------------------------------------------------------------------------- loan: ledger tab (FR-LOAN-004)
export function LoanLedgerPanel({ loanId }: { loanId: string }) {
  const { tr } = useAuth();
  const [rows, setRows] = useState<any[]>([]);
  const [err, setErr] = useState("");
  useEffect(() => { apiFetch<any[]>(`/loans/${loanId}/transactions`).then(setRows).catch((e) => setErr(errorText(e))); }, [loanId]);
  return (
    <Section title="Loan transaction ledger" description="Append-only; corrections appear as reversing entries" flush>
      {err && <div className="m-3 rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[900px] text-left text-sm">
          <TableHead cols={["#", "Value date", "Posted", "Type", "Component", "Inst.", ["Amount", "r"], "Source", "Journal", "By"]} />
          <tbody className="divide-y divide-border">
            {rows.map((r) => (
              <tr key={r.id} className={`hover:bg-muted/40 ${r.reversal_of_id ? "text-muted-foreground" : ""}`}>
                <td className={`${td} text-xs`}>{r.seq}</td>
                <td className={`${td} text-xs`}>{fmtDate(r.value_date)}</td>
                <td className={`${td} text-xs`}>{fmtDate(r.posting_date)}</td>
                <td className={`${td} text-xs khmer-safe`}>{tr(statusLabel(r.txn_type))}{r.reversal_of_id && <Badge tone="rose" className="ml-1">Reversal</Badge>}</td>
                <td className={`${td} text-xs khmer-safe`}>{tr(LABELS[r.component] ?? statusLabel(r.component))}</td>
                <td className={`${td} text-xs`}>{r.installment_no ?? "—"}</td>
                <td className={`${td} text-right font-mono text-xs ${Number(r.amount) < 0 ? "text-danger" : ""}`}>{fmtMoney(r.amount, r.currency)}</td>
                <td className={`${td} font-mono text-xs`}>{r.source_ref ?? r.source_type}</td>
                <td className={`${td} font-mono text-xs`}>{r.journal ?? "—"}</td>
                <td className={`${td} text-xs`}>{r.by}</td>
              </tr>
            ))}
            {rows.length === 0 && <Empty cols={10} />}
          </tbody>
        </table>
      </div>
    </Section>
  );
}

"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
// Write-off and recovery (WF-15, FR-ACC-003, RPT-30): loan panel with the criteria check, proposal, recoveries,
// and the approval table used on the loan and on /write-offs.
import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { errorText, fmtDate, fmtDateTime, fmtMoney, idem, statusLabel } from "@/lib/lms";
import { Button, Card, Input, Modal, Section, Select } from "@/components/ui";
import { Field, KV, ReasonModal, StatusBadge } from "@/components/lms-ui";
import { Alert, Empty, TableHead } from "@/components/servicing";

const td = "px-2 py-2";
const PARTS: [string, string][] = [["principal", "Principal"], ["interest_accrued", "Accrued interest"], ["interest_due", "Interest due"], ["fees", "Fees"], ["penalties", "Penalties"]];

export function WriteOffTable({ rows, showLoan, onChanged, onError }: { rows: any[]; showLoan?: boolean; onChanged: (m: string) => void; onError: (e: string) => void }) {
  const { tr } = useAuth();
  const [act, setAct] = useState<{ kind: "approve" | "reject" | "cancel"; w: any } | null>(null);
  const [view, setView] = useState<any>(null);
  const [key, setKey] = useState(() => idem());
  return (
    <>
      <table className="w-full text-left text-sm">
        <TableHead cols={["Number", ...(showLoan ? ["Loan"] : []), ["DPD", "r"], "Method", ["Amount", "r"], "Proposed by", "Decision", "Status", ""]} />
        <tbody className="divide-y divide-border">
          {rows.map((w) => {
            const amt = w.total ?? w.proposed_amounts?.total;
            return (
              <tr key={w.id} className="hover:bg-muted/40">
                <td className={`${td} font-mono text-xs`}><button type="button" className="font-semibold text-primary hover:underline" onClick={() => setView(w)}>{w.number}</button></td>
                {showLoan && <td className={`${td} font-mono text-xs`}><Link href={`/loans/${w.loan_id}`} className="text-primary hover:underline">{w.account_no}</Link></td>}
                <td className={`${td} text-right text-xs ${w.below_threshold ? "text-warning" : ""}`}>{w.dpd} / {w.threshold_days}</td>
                <td className={`${td} text-xs`}>{tr(statusLabel(w.method))}</td>
                <td className={`${td} text-right font-mono text-xs`}>{amt ? fmtMoney(amt, w.currency) : "—"}</td>
                <td className={`${td} text-xs`}>{w.proposed_by}<div className="text-muted-foreground">{fmtDateTime(w.proposed_at)}</div></td>
                <td className={`${td} text-xs`}>{w.decided_by ? <>{w.decided_by} · {fmtDateTime(w.decided_at)}{w.decision_note && <div className="text-muted-foreground">{w.decision_note}</div>}</> : "—"}</td>
                <td className={td}><StatusBadge status={w.status} /></td>
                <td className={`${td} space-x-1 text-right whitespace-nowrap`}>
                  {w.actions.includes("approve") && <Button size="sm" onClick={() => { setKey(idem()); setAct({ kind: "approve", w }); }}>{tr("Approve")}</Button>}
                  {w.actions.includes("reject") && <Button size="sm" variant="outline" onClick={() => setAct({ kind: "reject", w })}>{tr("Reject")}</Button>}
                  {w.actions.includes("cancel") && <Button size="sm" variant="outline" onClick={() => setAct({ kind: "cancel", w })}>{tr("Cancel")}</Button>}
                </td>
              </tr>
            );
          })}
          {rows.length === 0 && <Empty cols={showLoan ? 9 : 8} text="No write-offs" />}
        </tbody>
      </table>
      <ReasonModal open={!!act} title={act?.kind === "approve" ? "Approve write-off" : act?.kind === "reject" ? "Reject write-off" : "Cancel write-off"}
        label={act?.kind === "approve" ? "Comment" : "Reason"} required={act?.kind !== "approve"} danger={act?.kind !== "approve"}
        confirm={act?.kind === "approve" ? "Approve and post" : "Confirm"} onClose={() => setAct(null)}
        onSubmit={async (text) => {
          if (!act) return;
          const body = act.kind === "approve" ? { comment: text || null } : { reason: text };
          try {
            await apiFetch(`/write-offs/${act.w.id}/${act.kind}`, { method: "POST", headers: act.kind === "approve" ? key : undefined, body: JSON.stringify(body) });
            onChanged(tr(act.kind === "approve" ? "Loan written off" : act.kind === "reject" ? "Write-off rejected" : "Write-off cancelled"));
          } catch (e) { onError(errorText(e)); }
          setAct(null);
        }} />
      <Modal open={!!view} onClose={() => setView(null)} title={view ? `${tr("Write-off")} ${view.number}` : ""}>
        {view && (
          <div className="space-y-4">
            <p className="text-sm khmer-safe">{view.reason}</p>
            {view.below_threshold && <div className="rounded-lg bg-warning-soft p-2 text-xs text-warning khmer-safe">{tr("Days past due are below the product's write-off threshold.")}</div>}
            <Section title={view.amounts ? "Amounts written off" : "Amounts at proposal"}>
              <KV single rows={[...PARTS.map(([k, l]) => [l, fmtMoney((view.amounts ?? view.proposed_amounts)?.[k], view.currency)] as [string, React.ReactNode]),
                ...(view.amounts?.unapplied_offset && Number(view.amounts.unapplied_offset) > 0 ? [["Unapplied credit set against principal", fmtMoney(view.amounts.unapplied_offset, view.currency)] as [string, React.ReactNode]] : []),
                ["Total", <b key="t">{fmtMoney(view.total ?? view.proposed_amounts?.total, view.currency)}</b>]]} />
            </Section>
            <Section title="Collection history">
              <KV rows={[["Case opened", fmtDate(view.collection_history?.case_opened_on)], ["Highest DPD", view.collection_history?.max_dpd ?? "—"],
                ["Escalation level", view.collection_history?.escalation_level ?? "—"], ["Contacts", view.collection_history?.contacts ?? 0],
                ["Last contact", fmtDateTime(view.collection_history?.last_contact_at)], ["Last payment", fmtDate(view.collection_history?.last_payment_date)],
                ["Promises", Object.entries(view.collection_history?.promises ?? {}).map(([k, v]) => `${tr(statusLabel(k))}: ${v}`).join(", ") || "—"]]} />
            </Section>
          </div>
        )}
      </Modal>
    </>
  );
}

export function LoanWriteOffPanel({ loan, onChanged }: { loan: any; onChanged: () => void }) {
  const { tr } = useAuth();
  const [s, setS] = useState<any>(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [propose, setPropose] = useState<any>(null);
  const [rec, setRec] = useState<any>(null);
  const load = useCallback(() => apiFetch<any>(`/loans/${loan.id}/write-off`).then((x) => { setS(x); }).catch((e) => setErr(errorText(e))), [loan.id]);
  useEffect(() => { load(); }, [load]);
  const done = (m: string) => { setMsg(m); setErr(""); setPropose(null); setRec(null); load(); onChanged(); };
  if (!s) return <Alert err={err} />;
  const c = loan.currency;
  return (
    <div className="space-y-5">
      <Alert err={err} msg={msg} />
      <div className="grid gap-5 lg:grid-cols-2">
        <Section title="Write-off criteria" actions={s.can_propose ? <Button size="sm" variant="danger" onClick={() => setPropose({ reason: "", method: s.method })}>{tr("Propose write-off")}</Button> : undefined}>
          <KV single rows={[["Days past due", <span key="d" className={s.meets_criteria ? "text-danger" : ""}>{s.dpd}</span>], ["Product threshold (days)", s.threshold_days],
            ["Meets the criteria", s.meets_criteria ? tr("Yes") : tr("No")], ["Default method", tr(statusLabel(s.method))],
            ...PARTS.map(([k, l]) => [l, fmtMoney(s.outstanding[k], c)] as [string, React.ReactNode]),
            ["Unapplied credit", fmtMoney(s.outstanding.unapplied, c)], ["Total to write off", <b key="t">{fmtMoney(s.outstanding.total, c)}</b>]]} />
        </Section>
        <Section title="Recoveries" actions={s.can_record_recovery ? <Button size="sm" onClick={() => setRec({ amount: "", method: "CASH", payer_name: "", external_reference: "", note: "", key: idem() })}>{tr("Record recovery")}</Button> : undefined}>
          <KV single rows={[["Written off (memo)", fmtMoney(s.written_off, c)], ["Recovered", fmtMoney(s.recovered, c)]]} />
          <table className="mt-3 w-full text-left text-sm">
            <TableHead cols={["Receipt", "Date", "Method", ["Amount", "r"], "Status"]} />
            <tbody className="divide-y divide-border">
              {s.recoveries.map((r: any) => (
                <tr key={r.id}><td className={`${td} font-mono text-xs`}>{r.receipt_no}</td><td className={`${td} text-xs`}>{fmtDate(r.value_date)}</td>
                  <td className={`${td} text-xs`}>{tr(statusLabel(r.method))}</td><td className={`${td} text-right font-mono text-xs`}>{fmtMoney(r.amount, r.currency)}</td><td className={td}><StatusBadge status={r.status} /></td></tr>
              ))}
              {s.recoveries.length === 0 && <Empty cols={5} text="No recoveries" />}
            </tbody>
          </table>
        </Section>
      </div>
      <Card className="overflow-hidden"><WriteOffTable rows={s.write_offs} onChanged={done} onError={setErr} /></Card>
      <Modal open={!!propose} onClose={() => setPropose(null)} title="Propose write-off">
        {propose && (
          <div className="space-y-3">
            {!s.meets_criteria && <div className="rounded-lg bg-warning-soft p-2 text-xs text-warning khmer-safe">{tr("Days past due are below the product's write-off threshold.")}</div>}
            <Field label="Method"><Select value={propose.method} onChange={(e) => setPropose({ ...propose, method: e.target.value })}>
              <option value="ALLOWANCE">{tr("Allowance method")}</option><option value="DIRECT">{tr("Direct write-off")}</option></Select></Field>
            <Field label="Reason" required hint="At least 10 characters"><textarea className="min-h-24 w-full rounded-lg border border-input bg-background p-2 text-sm" value={propose.reason} onChange={(e) => setPropose({ ...propose, reason: e.target.value })} /></Field>
            {propose.err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{propose.err}</div>}
            <div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setPropose(null)}>{tr("Cancel")}</Button>
              <Button variant="danger" onClick={async () => {
                try { await apiFetch(`/loans/${loan.id}/write-offs`, { method: "POST", body: JSON.stringify({ reason: propose.reason, method: propose.method }) }); done(tr("Write-off proposed; waiting for the owner's approval")); }
                catch (e) { setPropose({ ...propose, err: errorText(e) }); }
              }}>{tr("Submit proposal")}</Button></div>
          </div>
        )}
      </Modal>
      <Modal open={!!rec} onClose={() => setRec(null)} title="Record recovery">
        {rec && (
          <div className="space-y-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Amount" required><Input type="number" step="0.01" value={rec.amount} onChange={(e) => setRec({ ...rec, amount: e.target.value })} /></Field>
              <Field label="Payment method"><Select value={rec.method} onChange={(e) => setRec({ ...rec, method: e.target.value })}>{["CASH", "BANK_TRANSFER", "WALLET"].map((m) => <option key={m} value={m}>{tr(statusLabel(m))}</option>)}</Select></Field>
              <Field label="Payer name"><Input value={rec.payer_name} onChange={(e) => setRec({ ...rec, payer_name: e.target.value })} /></Field>
              <Field label="External reference"><Input value={rec.external_reference} onChange={(e) => setRec({ ...rec, external_reference: e.target.value })} /></Field>
            </div>
            <Field label="Note"><Input value={rec.note} onChange={(e) => setRec({ ...rec, note: e.target.value })} /></Field>
            {rec.err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{rec.err}</div>}
            <div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setRec(null)}>{tr("Cancel")}</Button>
              <Button disabled={!rec.amount} onClick={async () => {
                try {
                  const r = await apiFetch<any>(`/loans/${loan.id}/recoveries`, { method: "POST", headers: rec.key, body: JSON.stringify({
                    amount: rec.amount, method: rec.method, payer_name: rec.payer_name || null, external_reference: rec.external_reference || null, note: rec.note || null }) });
                  done(`${tr("Recovery recorded")} ${r.receipt_no ?? ""}`);
                } catch (e) { setRec({ ...rec, err: errorText(e) }); }
              }}>{tr("Record recovery")}</Button></div>
          </div>
        )}
      </Modal>
    </div>
  );
}

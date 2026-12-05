"use client";
// Cashier sessions (§12.6, FR-PAY-013): open with a float, take cash, count and close, supervisor review of variances.
import React, { useCallback, useEffect, useState } from "react";
import { CheckCircle2, Lock, Vault, Unlock } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { errorText, fmtDate, fmtDateTime, fmtMoney } from "@/lib/lms";
import { Button, Card, Input, Modal, PageHeader, Section, Select } from "@/components/ui";
import { Field, KV, ReasonModal, StatusBadge } from "@/components/lms-ui";
import { Alert, Empty, TableHead } from "@/components/servicing";

export default function CashierPage() {
  const { tr, can } = useAuth();
  const [mine, setMine] = useState<any[]>([]);
  const [rows, setRows] = useState<any[]>([]);
  const [status, setStatus] = useState("");
  const [open, setOpen] = useState<{ currency: string; opening_float: string } | null>(null);
  const [closing, setClosing] = useState<any>(null);
  const [review, setReview] = useState<any>(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const load = useCallback(async () => {
    try {
      const [m, all] = await Promise.all([apiFetch<any[]>("/cashier-sessions/current"), apiFetch<any[]>(`/cashier-sessions${status ? `?status=${status}` : ""}`)]);
      setMine(m); setRows(all); setErr("");
    } catch (e) { setErr(errorText(e)); }
  }, [status]);
  useEffect(() => { load(); }, [load]);

  const canOpen = can("cashier", "create");
  const openCurrencies = mine.map((s) => s.currency);

  return (
    <div className="space-y-5">
      <PageHeader icon={Vault} title="Cashier sessions" subtitle="Open a till, take payments, count and close"
        action={canOpen && openCurrencies.length < 2 && <Button onClick={() => setOpen({ currency: openCurrencies.includes("USD") ? "KHR" : "USD", opening_float: "0" })}><Unlock className="size-4" /> {tr("Open session")}</Button>} />
      <Alert err={err} msg={msg} />

      {mine.length > 0 ? (
        <div className="grid gap-4 lg:grid-cols-2">
          {mine.map((s) => (
            <Section key={s.id} title={`${tr("My open session")} · ${s.currency}`} description={`${s.reference} · ${fmtDate(s.business_date)}`}
              actions={s.actions.includes("close") && <Button variant="outline" onClick={() => setClosing({ s, counted: "", note: "" })}><Lock className="size-4" /> {tr("Count and close")}</Button>}>
              <KV single rows={[["Opening float", fmtMoney(s.opening_float, s.currency)], ["Cash received", `${fmtMoney(s.cash_in, s.currency)} (${s.repayments})`],
                ["Cash paid out", `${fmtMoney(s.cash_out, s.currency)} (${s.disbursements})`], ["Expected cash in drawer", <b key="e">{fmtMoney(s.expected_now, s.currency)}</b>]]} />
            </Section>
          ))}
        </div>
      ) : canOpen && (
        <Card className="p-6 text-center text-sm text-muted-foreground khmer-safe">{tr("You have no open session. Open one before taking cash payments or paying out cash disbursements.")}</Card>
      )}

      <Section title="Sessions" flush actions={
        <Select className="w-48" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">{tr("All statuses")}</option>
          {["OPEN", "PENDING_REVIEW", "CLOSED"].map((s) => <option key={s} value={s}>{tr(s === "PENDING_REVIEW" ? "Pending review" : s === "OPEN" ? "Open" : "Closed")}</option>)}
        </Select>}>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[980px] text-left text-sm">
            <TableHead cols={["Session", "Cashier", "Date", ["Float", "r"], ["In", "r"], ["Out", "r"], ["Expected", "r"], ["Counted", "r"], ["Variance", "r"], "Status", ["Actions", "r"]]} />
            <tbody className="divide-y divide-border">
              {rows.map((s) => (
                <tr key={s.id} className="hover:bg-muted/40">
                  <td className="px-2 py-3 font-mono text-xs font-semibold">{s.reference}<div className="font-sans font-normal text-muted-foreground">{s.currency}</div></td>
                  <td className="px-2 py-3 text-xs">{s.cashier}</td>
                  <td className="px-2 py-3 text-xs">{fmtDate(s.business_date)}<div className="text-muted-foreground">{s.closed_at ? fmtDateTime(s.closed_at) : ""}</div></td>
                  <td className="px-2 py-3 text-right font-mono text-xs">{fmtMoney(s.opening_float, s.currency)}</td>
                  <td className="px-2 py-3 text-right font-mono text-xs">{fmtMoney(s.cash_in, s.currency)}</td>
                  <td className="px-2 py-3 text-right font-mono text-xs">{fmtMoney(s.cash_out, s.currency)}</td>
                  <td className="px-2 py-3 text-right font-mono text-xs">{fmtMoney(s.expected ?? s.expected_now, s.currency)}</td>
                  <td className="px-2 py-3 text-right font-mono text-xs">{s.counted != null ? fmtMoney(s.counted, s.currency) : "—"}</td>
                  <td className={`px-2 py-3 text-right font-mono text-xs ${s.variance && Number(s.variance) !== 0 ? "font-semibold text-danger" : ""}`}>{s.variance != null ? fmtMoney(s.variance, s.currency) : "—"}</td>
                  <td className="px-2 py-3"><StatusBadge status={s.status} />{s.reviewed_by && <div className="text-[11px] text-muted-foreground">{s.reviewed_by}</div>}</td>
                  <td className="px-2 py-3 text-right">
                    {s.actions.includes("close") && <Button size="sm" variant="outline" onClick={() => setClosing({ s, counted: "", note: "" })}><Lock className="size-3.5" /> {tr("Close")}</Button>}
                    {s.actions.includes("review") && <Button size="sm" onClick={() => setReview(s)}><CheckCircle2 className="size-3.5" /> {tr("Review")}</Button>}
                  </td>
                </tr>
              ))}
              {rows.length === 0 && <Empty cols={11} />}
            </tbody>
          </table>
        </div>
      </Section>

      <Modal open={!!open} onClose={() => setOpen(null)} title="Open cashier session" maxWidth="max-w-md">
        {open && (
          <div className="space-y-3">
            <Field label="Currency" required><Select value={open.currency} onChange={(e) => setOpen({ ...open, currency: e.target.value })}>
              {["USD", "KHR"].filter((c) => !openCurrencies.includes(c)).map((c) => <option key={c} value={c}>{c}</option>)}</Select></Field>
            <Field label="Opening float" required><Input type="number" step="0.01" min="0" value={open.opening_float} onChange={(e) => setOpen({ ...open, opening_float: e.target.value })} /></Field>
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setOpen(null)}>{tr("Cancel")}</Button>
              <Button onClick={async () => {
                try { await apiFetch("/cashier-sessions", { method: "POST", body: JSON.stringify(open) }); setOpen(null); setMsg(tr("Session opened")); load(); }
                catch (e) { setErr(errorText(e)); setOpen(null); }
              }}><Unlock className="size-4" /> {tr("Open session")}</Button>
            </div>
          </div>
        )}
      </Modal>

      <Modal open={!!closing} onClose={() => setClosing(null)} title="Count and close session" maxWidth="max-w-md">
        {closing && (
          <div className="space-y-3">
            <KV single rows={[["Session", closing.s.reference], ["Expected cash in drawer", fmtMoney(closing.s.expected_now, closing.s.currency)]]} />
            <Field label="Counted cash" required><Input type="number" step="0.01" min="0" autoFocus value={closing.counted} onChange={(e) => setClosing({ ...closing, counted: e.target.value })} /></Field>
            {closing.counted !== "" && (
              <p className={`text-sm khmer-safe ${Number(closing.counted) !== Number(closing.s.expected_now) ? "font-semibold text-danger" : "text-success"}`}>
                {tr("Variance")}: {fmtMoney(Number(closing.counted) - Number(closing.s.expected_now), closing.s.currency)}
                {Number(closing.counted) !== Number(closing.s.expected_now) && <span className="block text-xs font-normal">{tr("A supervisor must review this session before it closes.")}</span>}
              </p>
            )}
            <Field label="Note"><Input value={closing.note} onChange={(e) => setClosing({ ...closing, note: e.target.value })} /></Field>
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setClosing(null)}>{tr("Cancel")}</Button>
              <Button disabled={closing.counted === ""} onClick={async () => {
                try {
                  const r = await apiFetch<any>(`/cashier-sessions/${closing.s.id}/close`, { method: "POST", body: JSON.stringify({ counted: closing.counted, note: closing.note || null }) });
                  setClosing(null); setMsg(tr(r.status === "CLOSED" ? "Session closed" : "Session sent for supervisor review")); load();
                } catch (e) { setErr(errorText(e)); setClosing(null); }
              }}><Lock className="size-4" /> {tr("Close session")}</Button>
            </div>
          </div>
        )}
      </Modal>

      <ReasonModal open={!!review} title={review ? `${tr("Review variance")} · ${review.reference} · ${fmtMoney(review.variance, review.currency)}` : ""} label="Comment" required={false} confirm="Accept and post variance"
        onClose={() => setReview(null)}
        onSubmit={async (comment) => {
          try { await apiFetch(`/cashier-sessions/${review.id}/review`, { method: "POST", body: JSON.stringify({ comment: comment || null }) }); }
          catch (e) { throw new Error(errorText(e)); }
          setMsg(tr("Session closed")); load();
        }} />
    </div>
  );
}

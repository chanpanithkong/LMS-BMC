"use client";
// Small shared pieces for LMS pages: labelled field, tab strip, key/value rows, reason prompt.
import React, { useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { Badge, Button, Input, Modal } from "@/components/ui";
import { fmtDate, fmtMoney, lmsTone, statusLabel } from "@/lib/lms";

export function Field({ label, required, children, className, hint }: { label: string; required?: boolean; children: React.ReactNode; className?: string; hint?: string }) {
  const { tr } = useAuth();
  return (
    <label className={`block text-xs font-medium text-muted-foreground khmer-safe ${className ?? ""}`}>
      {tr(label)}{required && <span className="text-danger"> *</span>}
      <div className="mt-1">{children}</div>
      {hint && <div className="mt-0.5 text-[11px] font-normal">{tr(hint)}</div>}
    </label>
  );
}

export function Tabs<K extends string>({ tabs, value, onChange }: { tabs: { key: K; label: string; count?: number }[]; value: K; onChange: (k: K) => void }) {
  const { tr } = useAuth();
  return (
    <div className="flex flex-wrap gap-1 border-b border-border">
      {tabs.map((t) => (
        <button key={t.key} type="button" onClick={() => onChange(t.key)}
          className={`-mb-px inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-sm font-medium khmer-safe ${value === t.key ? "border-primary text-primary" : "border-transparent text-muted-foreground hover:text-foreground"}`}>
          {tr(t.label)}
          {t.count !== undefined && t.count > 0 && <span className="rounded-full bg-muted px-1.5 text-[11px]">{t.count}</span>}
        </button>
      ))}
    </div>
  );
}

export function KV({ rows, single }: { rows: [string, React.ReactNode][]; single?: boolean }) {
  const { tr } = useAuth();
  return (
    <dl className={`grid gap-x-6 gap-y-2 text-sm ${single ? "" : "sm:grid-cols-2"}`}>
      {rows.map(([k, v]) => (
        <div key={k} className="flex justify-between gap-3 border-b border-border/60 pb-1.5">
          <dt className="text-muted-foreground khmer-safe">{tr(k)}</dt>
          <dd className="text-right font-medium khmer-safe">{v ?? "—"}</dd>
        </div>
      ))}
    </dl>
  );
}

export function StatusBadge({ status }: { status?: string | null }) {
  const { tr } = useAuth();
  if (!status) return null;
  return <Badge tone={lmsTone(status)} dot>{tr(statusLabel(status))}</Badge>;
}

/** Modal asking for a reason before running an action (reject, withdraw, cancel ...). */
export function ReasonModal({ open, title, label = "Reason", required = true, confirm = "Confirm", danger, onClose, onSubmit }: {
  open: boolean; title: string; label?: string; required?: boolean; confirm?: string; danger?: boolean;
  onClose: () => void; onSubmit: (reason: string) => Promise<void>;
}) {
  const { tr } = useAuth();
  const [reason, setReason] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <Modal open={open} onClose={onClose} title={title}>
      <form className="space-y-3" onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true); setErr("");
        try { await onSubmit(reason.trim()); setReason(""); onClose(); } catch (ex) { setErr(ex instanceof Error ? ex.message : String(ex)); } finally { setBusy(false); }
      }}>
        <Field label={label} required={required}><Input value={reason} onChange={(e) => setReason(e.target.value)} autoFocus /></Field>
        {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onClose}>{tr("Cancel")}</Button>
          <Button type="submit" variant={danger ? "danger" : "primary"} disabled={busy || (required && reason.trim().length < 3)}>{tr(confirm)}</Button>
        </div>
      </form>
    </Modal>
  );
}

/* eslint-disable @typescript-eslint/no-explicit-any */
export function ScheduleTable({ schedule, currency }: { schedule: any; currency: string }) {
  const { tr } = useAuth();
  if (!schedule) return null;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-right text-xs">
        <thead>
          <tr className="border-b border-border text-muted-foreground khmer-safe">
            <th className="px-3 py-2 text-left">#</th><th className="px-3 py-2 text-left">{tr("Due date")}</th><th className="px-3 py-2">{tr("Principal")}</th>
            <th className="px-3 py-2">{tr("Interest")}</th><th className="px-3 py-2">{tr("Installment")}</th><th className="px-3 py-2">{tr("Balance")}</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border font-mono">
          {schedule.installments.map((r: any) => (
            <tr key={r.no}><td className="px-3 py-1.5 text-left">{r.no}</td><td className="px-3 py-1.5 text-left">{fmtDate(r.due_date)}</td>
              <td className="px-3 py-1.5">{fmtMoney(r.principal, currency)}</td><td className="px-3 py-1.5">{fmtMoney(r.interest, currency)}</td>
              <td className="px-3 py-1.5 font-semibold">{fmtMoney(r.total, currency)}</td><td className="px-3 py-1.5">{fmtMoney(r.closing ?? r.closing_balance, currency)}</td></tr>
          ))}
        </tbody>
        <tfoot>
          <tr className="border-t border-border font-semibold"><td className="px-3 py-2 text-left" colSpan={3}>{tr("Total interest")}: {fmtMoney(schedule.total_interest, currency)}</td>
            <td className="px-3 py-2" colSpan={3}>{tr("Total repayment")}: {fmtMoney(schedule.total_payment, currency)}</td></tr>
        </tfoot>
      </table>
    </div>
  );
}

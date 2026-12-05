"use client";
// Renders a schedule returned by the backend engine. No calculation happens here.
import React from "react";
import { AlertTriangle } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { fmtDate, fmtMoney } from "@/lib/lms";
import { Badge, Card } from "@/components/ui";

export interface ScheduleRow { no: number; due_date: string; payment_due_date: string; days: number; opening: string; principal: string; interest: string; total: string; closing: string }
export interface ScheduleResult {
  installments: ScheduleRow[]; total_principal: string; total_interest: string; total_payment: string; regular_installment: string;
  maturity_date: string; effective_rate_per_period: string; effective_rate_nominal_annual: string; engine_version: string; warnings: string[];
  holiday_calendar?: { code: string; missing_years: number[] };
  policy_exceptions?: { code: string; message: string; message_km: string }[];
  inputs?: Record<string, string | number | null>;
}

export function ScheduleView({ s, currency }: { s: ScheduleResult; currency: string }) {
  const { tr, lang } = useAuth();
  const m = (v: string) => fmtMoney(v, currency);
  return (
    <div className="space-y-4">
      {s.warnings.includes("HOLIDAY_CALENDAR_MISSING") && (
        <div className="flex items-start gap-2 rounded-lg border border-warning/40 bg-warning-soft p-3 text-sm khmer-safe">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" />
          <span>
            <b>HOLIDAY_CALENDAR_MISSING</b> — {tr("Holidays for")} {s.holiday_calendar?.missing_years.join(", ")} {tr("are not confirmed in calendar")} {s.holiday_calendar?.code}.{" "}
            {tr("Payment dates in those years only skip weekends; confirm the calendar before approval.")}
          </span>
        </div>
      )}
      {!!s.policy_exceptions?.length && (
        <div className="rounded-lg border border-danger/30 bg-danger-soft p-3 text-sm">
          <div className="mb-1 font-semibold text-danger khmer-safe">{tr("Outside product policy")}</div>
          <ul className="list-disc pl-5 text-xs khmer-safe">
            {s.policy_exceptions.map((p) => <li key={p.code}>{lang === "km" ? p.message_km : p.message}</li>)}
          </ul>
        </div>
      )}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        {[
          ["Installment", m(s.regular_installment)],
          ["Total interest", m(s.total_interest)],
          ["Total repayment", m(s.total_payment)],
          ["Maturity", fmtDate(s.maturity_date)],
          ["Effective rate (APR)", `${s.effective_rate_nominal_annual} %`],
        ].map(([k, v]) => (
          <Card key={k} className="p-3">
            <div className="text-xs text-muted-foreground khmer-safe">{tr(k)}</div>
            <div className="mt-1 text-lg font-semibold tabular-nums">{v}</div>
          </Card>
        ))}
      </div>
      <div className="overflow-x-auto rounded-xl border border-border">
        <table className="w-full text-right text-sm tabular-nums">
          <thead className="bg-muted/50">
            <tr className="text-xs font-semibold uppercase text-muted-foreground khmer-safe">
              <th className="px-2 py-2 text-left">#</th>
              <th className="px-2 py-2 text-left">{tr("Due date")}</th>
              <th className="px-2 py-2 text-left">{tr("Pay by")}</th>
              <th className="px-2 py-2">{tr("Days")}</th>
              <th className="px-2 py-2">{tr("Opening")}</th>
              <th className="px-2 py-2">{tr("Principal")}</th>
              <th className="px-2 py-2">{tr("Interest")}</th>
              <th className="px-2 py-2">{tr("Payment")}</th>
              <th className="px-2 py-2">{tr("Closing")}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {s.installments.map((r) => (
              <tr key={r.no} className="hover:bg-muted/30">
                <td className="px-2 py-1.5 text-left">{r.no}</td>
                <td className="px-2 py-1.5 text-left">{fmtDate(r.due_date)}</td>
                <td className="px-2 py-1.5 text-left">
                  {fmtDate(r.payment_due_date)} {r.payment_due_date !== r.due_date && <Badge tone="amber">moved</Badge>}
                </td>
                <td className="px-2 py-1.5">{r.days}</td>
                <td className="px-2 py-1.5">{m(r.opening)}</td>
                <td className="px-2 py-1.5">{m(r.principal)}</td>
                <td className="px-2 py-1.5">{m(r.interest)}</td>
                <td className="px-2 py-1.5 font-semibold">{m(r.total)}</td>
                <td className="px-2 py-1.5">{m(r.closing)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot className="bg-muted/50 font-semibold">
            <tr>
              <td colSpan={5} className="px-2 py-2 text-left khmer-safe">{tr("Total")}</td>
              <td className="px-2 py-2">{m(s.total_principal)}</td>
              <td className="px-2 py-2">{m(s.total_interest)}</td>
              <td className="px-2 py-2">{m(s.total_payment)}</td>
              <td />
            </tr>
          </tfoot>
        </table>
      </div>
      <p className="text-[11px] text-muted-foreground khmer-safe">
        {tr("Calculated on the server")} · {s.engine_version} · {tr("effective rate per period")} {s.effective_rate_per_period} %
      </p>
    </div>
  );
}

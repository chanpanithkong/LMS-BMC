"use client";
// PG-08 Approval queue and policy exceptions (FR-CRA-007..012).
import React, { useEffect, useState } from "react";
import Link from "next/link";
import { AlertTriangle, Gavel, ShieldAlert } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { errorText, fmtDate, fmtDateTime, fmtMoney, statusLabel } from "@/lib/lms";
import { Badge, Button, Card, PageHeader, Select } from "@/components/ui";
import { StatusBadge, Tabs } from "@/components/lms-ui";

interface QueueRow {
  id: string; reference: string; borrower_code?: string; borrower_name_en?: string; borrower_name_km?: string; product_code?: string;
  amount: string; approved_amount?: string; currency: string; term: number; branch_code?: string; required_role?: string; approval_level: number;
  can_decide: boolean; blocked_reason?: string; within_limit: boolean; recommendation?: string; dsr_pct?: string; risk_grade?: string;
  pending_exceptions: number; updated_at: string;
}
interface ExcRow {
  id: string; application_id: string; reference: string; application_status: string; amount: string; currency: string; code: string;
  message: string; message_km?: string; status: string; justification?: string; decided_by?: string; created_at: string;
}

export default function ApprovalsPage() {
  const { tr, can, lang } = useAuth();
  const [tab, setTab] = useState<"queue" | "exceptions">("queue");
  const [rows, setRows] = useState<QueueRow[]>([]);
  const [exc, setExc] = useState<ExcRow[]>([]);
  const [excStatus, setExcStatus] = useState("PENDING");
  const [err, setErr] = useState("");

  useEffect(() => {
    if (!can("approvals", "view")) return;
    apiFetch<QueueRow[]>("/approvals/queue").then((r) => { setRows(r); setErr(""); }).catch((e) => setErr(errorText(e)));
  }, [can]);
  useEffect(() => {
    if (!can("exceptions", "view")) return;
    apiFetch<ExcRow[]>(`/policy-exceptions${excStatus ? `?status=${excStatus}` : "?status="}`).then(setExc).catch((e) => setErr(errorText(e)));
  }, [can, excStatus]);

  const tabs: { key: "queue" | "exceptions"; label: string; count?: number }[] = [];
  if (can("approvals", "view")) tabs.push({ key: "queue", label: "Approval queue", count: rows.length });
  if (can("exceptions", "view")) tabs.push({ key: "exceptions", label: "Policy exceptions", count: excStatus === "PENDING" ? exc.length : undefined });
  const active = tabs.find((t) => t.key === tab) ? tab : tabs[0]?.key;

  return (
    <div className="space-y-5">
      <PageHeader icon={Gavel} title="Approvals" subtitle="Applications waiting for a credit decision within your approval limit" />
      {tabs.length > 1 && <Tabs tabs={tabs} value={active ?? "queue"} onChange={setTab} />}
      {err && <div className="rounded-lg bg-danger-soft p-2 text-sm text-danger">{err}</div>}

      {active === "queue" && (
        <Card className="p-4">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-border text-xs font-semibold uppercase text-muted-foreground khmer-safe">
                  <th className="px-2 py-2">{tr("Reference")}</th><th className="px-2 py-2">{tr("Borrower")}</th>
                  <th className="px-2 py-2 text-right">{tr("Amount")}</th><th className="px-2 py-2">{tr("Level")}</th>
                  <th className="px-2 py-2">{tr("Recommendation")}</th><th className="px-2 py-2">DSR</th><th className="px-2 py-2">{tr("Grade")}</th>
                  <th className="px-2 py-2">{tr("Waiting since")}</th><th className="px-2 py-2 text-right">{tr("Actions")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {rows.map((r) => (
                  <tr key={r.id} className="hover:bg-muted/40">
                    <td className="px-2 py-3 font-mono text-xs font-semibold"><Link href={`/applications/${r.id}`} className="text-primary hover:underline">{r.reference}</Link></td>
                    <td className="px-2 py-3 khmer-safe">{lang === "km" && r.borrower_name_km ? r.borrower_name_km : r.borrower_name_en}
                      <div className="font-mono text-xs text-muted-foreground">{r.borrower_code} · {r.product_code} · {r.branch_code}</div></td>
                    <td className="px-2 py-3 text-right font-mono text-xs">{fmtMoney(r.approved_amount ?? r.amount, r.currency)}<div className="text-muted-foreground">{r.term}</div></td>
                    <td className="px-2 py-3 text-xs">{r.approval_level + 1}{r.required_role ? ` · ${r.required_role}` : ""}</td>
                    <td className="px-2 py-3 text-xs khmer-safe">{r.recommendation ? tr(statusLabel(r.recommendation)) : "—"}</td>
                    <td className="px-2 py-3 text-xs">{r.dsr_pct ? `${r.dsr_pct} %` : "—"}</td>
                    <td className="px-2 py-3 text-xs">{r.risk_grade ?? "—"}</td>
                    <td className="px-2 py-3 text-xs text-muted-foreground">{fmtDate(r.updated_at)}</td>
                    <td className="px-2 py-3 text-right">
                      <div className="flex flex-wrap justify-end gap-1">
                        {r.pending_exceptions > 0 && <Badge tone="amber"><AlertTriangle className="mr-1 inline size-3" />{r.pending_exceptions} {tr("exceptions")}</Badge>}
                        {!r.within_limit && <Badge tone="indigo">{tr("Above my limit")}</Badge>}
                        {r.can_decide ? (
                          <Link href={`/applications/${r.id}`}><Button size="sm">{tr("Review")}</Button></Link>
                        ) : (
                          <Badge tone="rose">{tr("Not allowed")}</Badge>
                        )}
                      </div>
                      {!r.can_decide && r.blocked_reason && <div className="mt-1 text-[11px] text-muted-foreground">{r.blocked_reason}</div>}
                    </td>
                  </tr>
                ))}
                {rows.length === 0 && <tr><td colSpan={9} className="py-8 text-center text-sm text-muted-foreground">{tr("Nothing is waiting for approval")}</td></tr>}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {active === "exceptions" && (
        <Card className="p-4">
          <div className="mb-3 flex items-center gap-3">
            <ShieldAlert className="size-4 text-warning" />
            <Select className="w-44" value={excStatus} onChange={(e) => setExcStatus(e.target.value)}>
              <option value="PENDING">{tr("Pending")}</option><option value="APPROVED">{tr("Approved")}</option>
              <option value="REJECTED">{tr("Rejected")}</option><option value="">{tr("All statuses")}</option>
            </Select>
          </div>
          <ul className="divide-y divide-border text-sm">
            {exc.map((e) => (
              <li key={e.id} className="flex flex-wrap items-start justify-between gap-2 py-2">
                <div>
                  <Link href={`/applications/${e.application_id}`} className="font-mono text-xs font-semibold text-primary hover:underline">{e.reference}</Link>
                  <span className="ml-2 font-mono text-xs">{e.code}</span>
                  <div className="khmer-safe">{lang === "km" && e.message_km ? e.message_km : e.message}</div>
                  <div className="text-xs text-muted-foreground khmer-safe">{fmtMoney(e.amount, e.currency)} · {tr(statusLabel(e.application_status))} · {fmtDateTime(e.created_at)}
                    {e.justification ? ` · ${tr("Justification")}: ${e.justification}` : ""}{e.decided_by ? ` · ${e.decided_by}` : ""}</div>
                </div>
                <StatusBadge status={e.status} />
              </li>
            ))}
            {exc.length === 0 && <li className="py-6 text-center text-xs text-muted-foreground">{tr("No records found")}</li>}
          </ul>
        </Card>
      )}
    </div>
  );
}

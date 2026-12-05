"use client";
// PG-12 Disbursement queue: request → authorise (different user) → execute/confirm, failures, cancellation, reversal.
import React, { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Eye, HandCoins, Search } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetchPage, PageMeta } from "@/lib/api";
import { errorText, fmtDate, fmtMoney, statusLabel } from "@/lib/lms";
import { Badge, Button, Card, Input, Modal, PageHeader, PaginationBar, Select } from "@/components/ui";
import { StatusBadge } from "@/components/lms-ui";
import { Alert, DisbursementActions, DisbursementDetail, Empty, TableHead } from "@/components/servicing";

const STATUSES = ["REQUESTED", "AUTHORISED", "TRANSFER_PENDING", "CONFIRMED", "FAILED", "CANCELLED", "REVERSED"];

function DisbursementsInner() {
  const { tr, lang } = useAuth();
  const params = useSearchParams();
  const [rows, setRows] = useState<any[]>([]);
  const [meta, setMeta] = useState<PageMeta>({ page: 1, page_size: 25, total: 0 });
  const [q, setQ] = useState(params.get("q") || "");
  const [status, setStatus] = useState(params.get("status") || "");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [view, setView] = useState<any>(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const load = useCallback(async () => {
    const sp = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
    if (q) sp.set("q", q);
    if (status) sp.set("status", status);
    const r = await apiFetchPage<any>(`/disbursements?${sp}`);
    setRows(r.data); setMeta(r.meta);
  }, [q, status, page, pageSize]);
  useEffect(() => {
    const t = setTimeout(() => load().then(() => setErr("")).catch((e) => setErr(errorText(e))), 250);
    return () => clearTimeout(t);
  }, [load]);

  return (
    <div className="space-y-5">
      <PageHeader icon={HandCoins} title="Disbursements" subtitle="Requests, authorisation, pay-out and reversal of loan disbursements" />
      <Card className="p-4">
        <div className="mb-4 flex flex-wrap items-center gap-3">
          <div className="relative min-w-[260px] flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input className="pl-9" placeholder="Reference, account number or borrower..." value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
          </div>
          <Select className="w-56" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
            <option value="">{tr("All statuses")}</option>
            {STATUSES.map((s) => <option key={s} value={s}>{tr(statusLabel(s))}</option>)}
          </Select>
        </div>
        <div className="mb-3 space-y-2"><Alert err={err} msg={msg} /></div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[1000px] text-left text-sm">
            <TableHead cols={["Reference", "Loan", "Value date", "Method", ["Gross", "r"], ["Net", "r"], "Requested by", "Status", ["Actions", "r"]]} />
            <tbody className="divide-y divide-border">
              {rows.map((d) => (
                <tr key={d.id} className="hover:bg-muted/40">
                  <td className="px-2 py-3 font-mono text-xs font-semibold">{d.reference}</td>
                  <td className="px-2 py-3 text-xs khmer-safe"><Link href={`/loans/${d.loan_id}`} className="font-mono text-primary hover:underline">{d.account_no}</Link>
                    <div className="text-muted-foreground">{lang === "km" && d.borrower_name_km ? d.borrower_name_km : d.borrower_name_en}</div></td>
                  <td className="px-2 py-3 text-xs">{fmtDate(d.value_date)}</td>
                  <td className="px-2 py-3 text-xs khmer-safe">{tr(statusLabel(d.method))}</td>
                  <td className="px-2 py-3 text-right font-mono text-xs">{fmtMoney(d.amount, d.currency)}</td>
                  <td className="px-2 py-3 text-right font-mono text-xs font-semibold">{fmtMoney(d.net_amount, d.currency)}</td>
                  <td className="px-2 py-3 text-xs">{d.requested_by}</td>
                  <td className="px-2 py-3"><StatusBadge status={d.status} />{d.reversal_requested_by && d.status === "CONFIRMED" && <Badge tone="amber" className="ml-1">Reversal requested</Badge>}</td>
                  <td className="px-2 py-3 text-right">
                    <div className="flex justify-end gap-1.5">
                      <Button size="sm" variant="outline" tooltip={tr("Details")} onClick={() => setView(d)}><Eye className="size-3.5" /></Button>
                      <DisbursementActions d={d} onDone={(m) => { setMsg(tr(m)); load().catch((e) => setErr(errorText(e))); }} />
                    </div>
                  </td>
                </tr>
              ))}
              {rows.length === 0 && <Empty cols={9} />}
            </tbody>
          </table>
        </div>
        <PaginationBar page={meta.page} totalPages={Math.max(1, Math.ceil(meta.total / meta.page_size))} totalItems={meta.total}
          pageSize={meta.page_size} onPageChange={setPage} onPageSizeChange={(s) => { setPageSize(s); setPage(1); }} />
      </Card>
      <Modal open={!!view} onClose={() => setView(null)} title={view ? view.reference : ""}>{view && <DisbursementDetail d={view} />}</Modal>
    </div>
  );
}

export default function DisbursementsPage() {
  return (
    <Suspense fallback={null}>
      <DisbursementsInner />
    </Suspense>
  );
}

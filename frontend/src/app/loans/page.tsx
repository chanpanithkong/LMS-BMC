"use client";
// PG-09 Loan accounts list (phase 3: approved loans awaiting acceptance and disbursement).
import React, { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Eye, Landmark, Search } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetchPage, PageMeta } from "@/lib/api";
import { LABELS, errorText, fmtDate, fmtMoney, statusLabel } from "@/lib/lms";
import { Button, Card, Input, PageHeader, PaginationBar, Select } from "@/components/ui";
import { StatusBadge } from "@/components/lms-ui";

interface Row {
  id: string; account_no: string; status: string; borrower_id: string; borrower_code?: string; borrower_name_en?: string; borrower_name_km?: string;
  branch_code?: string; product_code?: string; principal: string; currency: string; term: number; frequency: string; rate: string; rate_unit: string;
  regular_installment?: string; maturity_date?: string; created_at: string;
}
const STATUSES = ["PENDING_ACCEPTANCE", "ACCEPTED", "CANCELLED"];

function LoansInner() {
  const { tr, lang } = useAuth();
  const params = useSearchParams();
  const [rows, setRows] = useState<Row[]>([]);
  const [meta, setMeta] = useState<PageMeta>({ page: 1, page_size: 25, total: 0 });
  const [q, setQ] = useState(params.get("q") || "");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [err, setErr] = useState("");

  const load = useCallback(async () => {
    const sp = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
    if (q) sp.set("q", q);
    if (status) sp.set("status", status);
    const r = await apiFetchPage<Row>(`/loans?${sp}`);
    setRows(r.data); setMeta(r.meta);
  }, [q, status, page, pageSize]);
  useEffect(() => {
    const t = setTimeout(() => load().then(() => setErr("")).catch((e) => setErr(errorText(e))), 250);
    return () => clearTimeout(t);
  }, [load]);

  return (
    <div className="space-y-5">
      <PageHeader icon={Landmark} title="Loans" subtitle="Approved loans, agreements and acceptance" />
      <Card className="p-4">
        <div className="mb-4 flex flex-wrap items-center gap-3">
          <div className="relative min-w-[260px] flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input className="pl-9" placeholder="Account number, customer code or borrower name..." value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
          </div>
          <Select className="w-56" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
            <option value="">{tr("All statuses")}</option>
            {STATUSES.map((s) => <option key={s} value={s}>{tr(statusLabel(s))}</option>)}
          </Select>
        </div>
        {err && <div className="mb-3 rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-border text-xs font-semibold uppercase text-muted-foreground khmer-safe">
                <th className="px-2 py-2">{tr("Account")}</th><th className="px-2 py-2">{tr("Borrower")}</th><th className="px-2 py-2">{tr("Product")}</th>
                <th className="px-2 py-2 text-right">{tr("Principal")}</th><th className="px-2 py-2">{tr("Terms")}</th>
                <th className="px-2 py-2 text-right">{tr("Installment")}</th><th className="px-2 py-2">{tr("Maturity")}</th>
                <th className="px-2 py-2">{tr("Status")}</th><th className="px-2 py-2 text-right">{tr("Actions")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rows.map((l) => (
                <tr key={l.id} className="hover:bg-muted/40">
                  <td className="px-2 py-3 font-mono text-xs font-semibold"><Link href={`/loans/${l.id}`} className="text-primary hover:underline">{l.account_no}</Link></td>
                  <td className="px-2 py-3 khmer-safe">{lang === "km" && l.borrower_name_km ? l.borrower_name_km : l.borrower_name_en}
                    <div className="font-mono text-xs text-muted-foreground">{l.borrower_code} · {l.branch_code}</div></td>
                  <td className="px-2 py-3 text-xs">{l.product_code}</td>
                  <td className="px-2 py-3 text-right font-mono text-xs">{fmtMoney(l.principal, l.currency)}</td>
                  <td className="px-2 py-3 text-xs khmer-safe">{l.term} · {tr(LABELS[l.frequency] ?? l.frequency)} · {Number(l.rate)} %</td>
                  <td className="px-2 py-3 text-right font-mono text-xs">{fmtMoney(l.regular_installment, l.currency)}</td>
                  <td className="px-2 py-3 text-xs">{fmtDate(l.maturity_date)}</td>
                  <td className="px-2 py-3"><StatusBadge status={l.status} /></td>
                  <td className="px-2 py-3 text-right"><Link href={`/loans/${l.id}`}><Button size="sm" variant="outline" tooltip={tr("Open loan")}><Eye className="size-3.5" /></Button></Link></td>
                </tr>
              ))}
              {rows.length === 0 && <tr><td colSpan={9} className="py-8 text-center text-sm text-muted-foreground">{tr("No records found")}</td></tr>}
            </tbody>
          </table>
        </div>
        <PaginationBar page={meta.page} totalPages={Math.max(1, Math.ceil(meta.total / meta.page_size))} totalItems={meta.total}
          pageSize={meta.page_size} onPageChange={setPage} onPageSizeChange={(s) => { setPageSize(s); setPage(1); }} />
      </Card>
    </div>
  );
}

export default function LoansPage() {
  return (
    <Suspense fallback={null}>
      <LoansInner />
    </Suspense>
  );
}

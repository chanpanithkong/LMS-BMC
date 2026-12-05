"use client";
// PG-14 Repayment collection: find a loan, preview the waterfall, confirm, print the receipt;
// repayment search; reversal requests with maker-checker approval.
import React, { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { CheckCircle2, Coins, Search, Wallet, XCircle } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch, apiFetchPage, PageMeta } from "@/lib/api";
import { errorText, fmtDate, fmtDateTime, fmtMoney, idem, statusLabel } from "@/lib/lms";
import { Button, Card, Input, Modal, PageHeader, PaginationBar, Select } from "@/components/ui";
import { ReasonModal, StatusBadge, Tabs } from "@/components/lms-ui";
import { Alert, Empty, RepaymentModal, RepaymentTable, ReversalRequestModal, TableHead } from "@/components/servicing";

type TabKey = "list" | "reversals";

function FindLoanModal({ open, onClose, onPick }: { open: boolean; onClose: () => void; onPick: (l: any) => void }) {
  const { tr, lang } = useAuth();
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<any[]>([]);
  useEffect(() => {
    if (!open) return;
    const t = setTimeout(() => {
      const sp = new URLSearchParams({ status: "ACTIVE", page_size: "10" });
      if (q) sp.set("q", q);
      apiFetchPage<any>(`/loans?${sp}`).then((r) => setRows(r.data)).catch(() => setRows([]));
    }, 250);
    return () => clearTimeout(t);
  }, [q, open]);
  return (
    <Modal open={open} onClose={onClose} title="Find loan">
      <div className="space-y-3">
        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input className="pl-9" autoFocus placeholder="Account number, customer code or borrower name..." value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <ul className="divide-y divide-border rounded-lg border border-border">
          {rows.map((l) => (
            <li key={l.id}>
              <button type="button" className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-sm hover:bg-muted/50" onClick={() => onPick(l)}>
                <span className="khmer-safe"><span className="font-mono font-semibold">{l.account_no}</span> · {lang === "km" && l.borrower_name_km ? l.borrower_name_km : l.borrower_name_en}
                  <span className="block text-xs text-muted-foreground">{l.borrower_code} · {l.product_code} · {l.branch_code}</span></span>
                <span className="font-mono text-xs">{fmtMoney(l.principal, l.currency)}</span>
              </button>
            </li>
          ))}
          {rows.length === 0 && <li className="p-4 text-center text-sm text-muted-foreground khmer-safe">{tr("No active loans found")}</li>}
        </ul>
      </div>
    </Modal>
  );
}

function RepaymentsInner() {
  const { tr, can } = useAuth();
  const params = useSearchParams();
  const [tab, setTab] = useState<TabKey>(params.get("tab") === "reversals" ? "reversals" : "list");
  const [rows, setRows] = useState<any[]>([]);
  const [meta, setMeta] = useState<PageMeta>({ page: 1, page_size: 25, total: 0 });
  const [q, setQ] = useState(params.get("q") || "");
  const [status, setStatus] = useState("");
  const [method, setMethod] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [revStatus, setRevStatus] = useState("PENDING");
  const [revs, setRevs] = useState<any[]>([]);
  const [find, setFind] = useState(params.get("create") === "1");
  const [loan, setLoan] = useState<any>(null);
  const [revOf, setRevOf] = useState<any>(null);
  const [reject, setReject] = useState<any>(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const load = useCallback(async () => {
    const sp = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
    if (q) sp.set("q", q);
    if (status) sp.set("status", status);
    if (method) sp.set("method", method);
    if (from) sp.set("date_from", from);
    if (to) sp.set("date_to", to);
    const r = await apiFetchPage<any>(`/repayments?${sp}`);
    setRows(r.data); setMeta(r.meta);
  }, [q, status, method, from, to, page, pageSize]);
  const loadRevs = useCallback(async () => {
    setRevs(await apiFetch<any[]>(`/reversal-requests${revStatus ? `?status=${revStatus}` : "?status="}`));
  }, [revStatus]);
  useEffect(() => {
    const t = setTimeout(() => load().then(() => setErr("")).catch((e) => setErr(errorText(e))), 250);
    return () => clearTimeout(t);
  }, [load]);
  useEffect(() => { loadRevs().catch((e) => setErr(errorText(e))); }, [loadRevs]);

  const approve = async (x: any) => {
    setErr(""); setMsg("");
    try {
      const r = await apiFetch<any>(`/reversal-requests/${x.id}/approve`, { method: "POST", headers: idem(), body: JSON.stringify({}) });
      setMsg(`${tr("Repayment reversed")} · ${r.receipt_no}${r.reallocated?.length ? ` · ${tr("Re-allocated")}: ${r.reallocated.join(", ")}` : ""}`);
      await Promise.all([load(), loadRevs()]);
    } catch (e) { setErr(errorText(e)); }
  };

  return (
    <div className="space-y-5">
      <PageHeader icon={Coins} title="Repayments" subtitle="Collect repayments, print receipts and handle reversals"
        action={can("repayments", "create") && <Button onClick={() => setFind(true)}><Wallet className="size-4" /> {tr("Record repayment")}</Button>} />
      <Tabs tabs={[{ key: "list", label: "Repayments" }, { key: "reversals", label: "Reversal requests", count: revStatus === "PENDING" ? revs.length : undefined }]} value={tab} onChange={setTab} />
      <Alert err={err} msg={msg} />

      {tab === "list" && (
        <Card className="p-4">
          <div className="mb-4 flex flex-wrap items-center gap-3">
            <div className="relative min-w-[240px] flex-1">
              <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input className="pl-9" placeholder="Receipt, reference, account or borrower..." value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
            </div>
            <Select className="w-40" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
              <option value="">{tr("All statuses")}</option>
              {["COMPLETED", "REVERSED"].map((s) => <option key={s} value={s}>{tr(statusLabel(s))}</option>)}
            </Select>
            <Select className="w-44" value={method} onChange={(e) => { setMethod(e.target.value); setPage(1); }}>
              <option value="">{tr("All methods")}</option>
              {["CASH", "BANK_TRANSFER", "WALLET"].map((s) => <option key={s} value={s}>{tr(statusLabel(s))}</option>)}
            </Select>
            <Input type="date" className="w-40" value={from} onChange={(e) => { setFrom(e.target.value); setPage(1); }} aria-label={tr("From")} />
            <Input type="date" className="w-40" value={to} onChange={(e) => { setTo(e.target.value); setPage(1); }} aria-label={tr("To")} />
          </div>
          <RepaymentTable rows={rows} showLoan onReverse={setRevOf} onError={setErr} />
          <PaginationBar page={meta.page} totalPages={Math.max(1, Math.ceil(meta.total / meta.page_size))} totalItems={meta.total}
            pageSize={meta.page_size} onPageChange={setPage} onPageSizeChange={(s) => { setPageSize(s); setPage(1); }} />
        </Card>
      )}

      {tab === "reversals" && (
        <Card className="p-4">
          <div className="mb-4 flex gap-3">
            <Select className="w-48" value={revStatus} onChange={(e) => setRevStatus(e.target.value)}>
              <option value="PENDING">{tr("Pending")}</option><option value="APPROVED">{tr("Approved")}</option><option value="REJECTED">{tr("Rejected")}</option>
              <option value="">{tr("All statuses")}</option>
            </Select>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[960px] text-left text-sm">
              <TableHead cols={["Receipt", "Loan", "Value date", ["Amount", "r"], "Reason", "Requested by", "Status", ["Actions", "r"]]} />
              <tbody className="divide-y divide-border">
                {revs.map((x) => (
                  <tr key={x.id} className="hover:bg-muted/40">
                    <td className="px-2 py-3 font-mono text-xs font-semibold">{x.receipt_no}</td>
                    <td className="px-2 py-3 text-xs"><Link href={`/loans/${x.loan_id}`} className="font-mono text-primary hover:underline">{x.account_no}</Link></td>
                    <td className="px-2 py-3 text-xs">{fmtDate(x.value_date)}</td>
                    <td className="px-2 py-3 text-right font-mono text-xs">{fmtMoney(x.amount, x.currency)}</td>
                    <td className="px-2 py-3 text-xs khmer-safe"><b>{tr(statusLabel(x.reason_code))}</b> · {x.reason}</td>
                    <td className="px-2 py-3 text-xs">{x.requested_by}<div className="text-muted-foreground">{fmtDateTime(x.requested_at)}</div></td>
                    <td className="px-2 py-3"><StatusBadge status={x.status} />{x.decided_by && <div className="text-[11px] text-muted-foreground">{x.decided_by}{x.decision_note ? ` · ${x.decision_note}` : ""}</div>}</td>
                    <td className="px-2 py-3 text-right">
                      {x.can_decide && (
                        <div className="flex justify-end gap-1.5">
                          <Button size="sm" variant="danger" onClick={() => approve(x)}><CheckCircle2 className="size-3.5" /> {tr("Approve reversal")}</Button>
                          <Button size="sm" variant="outline" onClick={() => setReject(x)}><XCircle className="size-3.5" /> {tr("Reject")}</Button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
                {revs.length === 0 && <Empty cols={8} />}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      <FindLoanModal open={find} onClose={() => setFind(false)} onPick={(l) => { setFind(false); setLoan({ id: l.id, account_no: l.account_no, currency: l.currency, borrower: l.borrower_name_en }); }} />
      <RepaymentModal open={!!loan} loan={loan} onClose={() => setLoan(null)} onDone={() => load().catch(() => undefined)} />
      <ReversalRequestModal rep={revOf} onClose={() => setRevOf(null)} onDone={() => { setMsg(tr("Reversal requested")); load(); loadRevs(); }} />
      <ReasonModal open={!!reject} title="Reject reversal request" label="Reason" danger confirm="Reject" onClose={() => setReject(null)}
        onSubmit={async (reason) => {
          try { await apiFetch(`/reversal-requests/${reject.id}/reject`, { method: "POST", body: JSON.stringify({ reason }) }); }
          catch (e) { throw new Error(errorText(e)); }
          setMsg(tr("Reversal request rejected")); await loadRevs();
        }} />
    </div>
  );
}

export default function RepaymentsPage() {
  return (
    <Suspense fallback={null}>
      <RepaymentsInner />
    </Suspense>
  );
}

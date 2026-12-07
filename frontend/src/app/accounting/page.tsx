"use client";
// Accounting (§12.5, FR-ACC): journals (automatic and manual with maker-checker), trial balance, chart of accounts
// and posting rules, periods, subledger reconciliation and end of day.
import React, { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { BookOpen, CheckCircle2, CircleAlert, Download, Eye, Lock, Play, Plus, RotateCcw, Search, Trash2, Unlock, XCircle } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch, apiFetchPage, downloadFile, PageMeta } from "@/lib/api";
import { errorText, fmtDate, fmtDateTime, fmtMoney, idem, statusLabel } from "@/lib/lms";
import { Badge, Button, Card, Input, Modal, PageHeader, PaginationBar, Section, Select } from "@/components/ui";
import { Field, KV, ReasonModal, StatusBadge, Tabs } from "@/components/lms-ui";
import { Alert, Empty, TableHead, todayIso } from "@/components/servicing";

type TabKey = "journals" | "trial" | "accounts" | "periods" | "recon" | "eod";
const SOURCES = ["DISBURSEMENT", "DISBURSEMENT_REVERSAL", "REPAYMENT", "REPAYMENT_REVERSAL", "ACCRUAL", "BILLING", "FEE_CHARGED", "PENALTY_CHARGED", "CASH_VARIANCE", "MANUAL"];
const ACCOUNT_TYPES = ["ASSET", "CONTRA_ASSET", "LIABILITY", "EQUITY", "REVENUE", "EXPENSE", "MEMO"];
const firstOfMonth = () => `${todayIso().slice(0, 8)}01`;

// ----------------------------------------------------------------------------- journals
function JournalView({ j, accounts, onDone, onClose }: { j: any; accounts: Record<string, any>; onDone: (m: string) => void; onClose: () => void }) {
  const { tr, lang } = useAuth();
  const [reason, setReason] = useState<null | "reject" | "reverse">(null);
  const [err, setErr] = useState("");
  const td = j.lines.reduce((s: number, l: any) => s + Number(l.debit), 0);
  const tc = j.lines.reduce((s: number, l: any) => s + Number(l.credit), 0);
  return (
    <div className="space-y-3">
      <KV rows={[["Entry date", fmtDate(j.entry_date)], ["Value date", fmtDate(j.value_date)], ["Period", j.period_code], ["Source", tr(statusLabel(j.source_type))],
        ["Status", <StatusBadge key="s" status={j.status} />], ["Created by", `${j.created_by ?? "—"} · ${fmtDateTime(j.created_at)}`],
        ...(j.approved_by ? [["Decided by", `${j.approved_by}${j.decision_reason ? ` · ${j.decision_reason}` : ""}`] as [string, React.ReactNode]] : []),
        ...(j.loan_id ? [["Loan", <Link key="l" href={`/loans/${j.loan_id}`} className="text-primary hover:underline">{tr("Open loan")}</Link>] as [string, React.ReactNode]] : [])]} />
      <p className="text-sm khmer-safe">{j.description}</p>
      <table className="w-full text-left text-xs">
        <TableHead cols={["Account", "Memo", ["Debit", "r"], ["Credit", "r"]]} />
        <tbody className="divide-y divide-border">
          {j.lines.map((l: any) => (
            <tr key={l.line_no}>
              <td className="px-2 py-1.5 khmer-safe"><span className="font-mono">{l.account_code}</span> {accounts[l.account_code] ? (lang === "km" && accounts[l.account_code].name_km ? accounts[l.account_code].name_km : accounts[l.account_code].name_en) : ""}</td>
              <td className="px-2 py-1.5">{l.memo}</td>
              <td className="px-2 py-1.5 text-right font-mono">{Number(l.debit) ? fmtMoney(l.debit, j.currency) : ""}</td>
              <td className="px-2 py-1.5 text-right font-mono">{Number(l.credit) ? fmtMoney(l.credit, j.currency) : ""}</td>
            </tr>
          ))}
          <tr className="font-semibold"><td className="px-2 py-1.5" colSpan={2}>{tr("Total")}</td>
            <td className="px-2 py-1.5 text-right font-mono">{fmtMoney(td, j.currency)}</td><td className="px-2 py-1.5 text-right font-mono">{fmtMoney(tc, j.currency)}</td></tr>
        </tbody>
      </table>
      {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
      {j.actions.length > 0 && (
        <div className="flex justify-end gap-2">
          {j.actions.includes("reject") && <Button variant="outline" onClick={() => setReason("reject")}><XCircle className="size-4" /> {tr("Reject")}</Button>}
          {j.actions.includes("approve") && <Button onClick={async () => {
            try { await apiFetch(`/accounting/journals/${j.id}/approve`, { method: "POST", headers: idem(), body: JSON.stringify({}) }); onDone("Journal approved and posted"); onClose(); }
            catch (e) { setErr(errorText(e)); }
          }}><CheckCircle2 className="size-4" /> {tr("Approve and post")}</Button>}
          {j.actions.includes("reverse") && <Button variant="danger" onClick={() => setReason("reverse")}><RotateCcw className="size-4" /> {tr("Reverse")}</Button>}
        </div>
      )}
      <ReasonModal open={!!reason} title={reason === "reject" ? "Reject journal" : "Reverse journal"} label="Reason" danger confirm={reason === "reject" ? "Reject" : "Reverse"}
        onClose={() => setReason(null)}
        onSubmit={async (r) => {
          try { await apiFetch(`/accounting/journals/${j.id}/${reason}`, { method: "POST", headers: idem(), body: JSON.stringify({ reason: r }) }); }
          catch (e) { throw new Error(errorText(e)); }
          onDone(reason === "reject" ? "Journal rejected" : "Journal reversed"); onClose();
        }} />
    </div>
  );
}

function ManualJournalModal({ open, accounts, onClose, onDone }: { open: boolean; accounts: any[]; onClose: () => void; onDone: () => void }) {
  const { tr, lang } = useAuth();
  const blankLine = () => ({ account_code: "", debit: "", credit: "", memo: "" });
  const [f, setF] = useState<any>({ entry_date: todayIso(), currency: "USD", description: "", lines: [blankLine(), blankLine()] });
  const [err, setErr] = useState("");
  const [key, setKey] = useState(() => idem()["Idempotency-Key"]);
  useEffect(() => { if (open) { setF({ entry_date: todayIso(), currency: "USD", description: "", lines: [blankLine(), blankLine()] }); setErr(""); setKey(idem()["Idempotency-Key"]); } }, [open]);
  const td = f.lines.reduce((s: number, l: any) => s + Number(l.debit || 0), 0);
  const tc = f.lines.reduce((s: number, l: any) => s + Number(l.credit || 0), 0);
  const balanced = td > 0 && Math.abs(td - tc) < 0.005;
  const setLine = (i: number, patch: any) => { setF({ ...f, lines: f.lines.map((l: any, j: number) => (j === i ? { ...l, ...patch } : l)) }); setKey(idem()["Idempotency-Key"]); };
  const postable = accounts.filter((a) => a.postable && a.is_active);
  return (
    <Modal open={open} onClose={onClose} title="New manual journal" maxWidth="max-w-4xl">
      <div className="space-y-3">
        <div className="grid gap-3 md:grid-cols-4">
          <Field label="Entry date" required><Input type="date" value={f.entry_date} onChange={(e) => setF({ ...f, entry_date: e.target.value })} /></Field>
          <Field label="Currency" required><Select value={f.currency} onChange={(e) => setF({ ...f, currency: e.target.value })}><option>USD</option><option>KHR</option></Select></Field>
          <Field label="Description" required className="md:col-span-2"><Input value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></Field>
        </div>
        <table className="w-full text-left text-xs">
          <TableHead cols={["Account", "Memo", ["Debit", "r"], ["Credit", "r"], ""]} />
          <tbody>
            {f.lines.map((l: any, i: number) => (
              <tr key={i}>
                <td className="py-1 pr-2"><Select searchable value={l.account_code} onChange={(e) => setLine(i, { account_code: e.target.value })}>
                  <option value="">{tr("Select account")}</option>
                  {postable.map((a) => <option key={a.code} value={a.code}>{a.code} · {lang === "km" && a.name_km ? a.name_km : a.name_en}</option>)}</Select></td>
                <td className="py-1 pr-2"><Input value={l.memo} onChange={(e) => setLine(i, { memo: e.target.value })} /></td>
                <td className="w-32 py-1 pr-2"><Input type="number" step="0.01" min="0" className="text-right" value={l.debit} onChange={(e) => setLine(i, { debit: e.target.value, credit: e.target.value ? "" : l.credit })} /></td>
                <td className="w-32 py-1 pr-2"><Input type="number" step="0.01" min="0" className="text-right" value={l.credit} onChange={(e) => setLine(i, { credit: e.target.value, debit: e.target.value ? "" : l.debit })} /></td>
                <td className="w-10 py-1">{f.lines.length > 2 && <Button size="sm" variant="ghost" onClick={() => setF({ ...f, lines: f.lines.filter((_: any, j: number) => j !== i) })}><Trash2 className="size-3.5" /></Button>}</td>
              </tr>
            ))}
            <tr className="font-semibold">
              <td className="py-1"><Button size="sm" variant="ghost" onClick={() => setF({ ...f, lines: [...f.lines, blankLine()] })}><Plus className="size-3.5" /> {tr("Add line")}</Button></td>
              <td className="py-1 text-right khmer-safe">{tr("Total")}</td>
              <td className="py-1 pr-2 text-right font-mono">{fmtMoney(td, f.currency)}</td><td className="py-1 pr-2 text-right font-mono">{fmtMoney(tc, f.currency)}</td><td />
            </tr>
          </tbody>
        </table>
        {!balanced && td + tc > 0 && <p className="text-xs text-danger khmer-safe">{tr("Debits and credits must be equal")} ({fmtMoney(td - tc, f.currency)})</p>}
        <p className="text-[11px] text-muted-foreground khmer-safe">{tr("Manual journals are posted only after a second person approves them.")}</p>
        {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>{tr("Cancel")}</Button>
          <Button disabled={!balanced || f.description.trim().length < 3 || f.lines.some((l: any) => !l.account_code && (l.debit || l.credit))} onClick={async () => {
            setErr("");
            try {
              const lines = f.lines.filter((l: any) => l.account_code && (Number(l.debit) || Number(l.credit)))
                .map((l: any) => ({ account_code: l.account_code, debit: l.debit || "0", credit: l.credit || "0", memo: l.memo || null }));
              await apiFetch("/accounting/journals", { method: "POST", headers: idem(key), body: JSON.stringify({ ...f, description: f.description.trim(), lines }) });
              onDone(); onClose();
            } catch (e) { setErr(errorText(e)); }
          }}>{tr("Submit for approval")}</Button>
        </div>
      </div>
    </Modal>
  );
}

function JournalsTab({ accounts, setMsg, setErr }: { accounts: any[]; setMsg: (m: string) => void; setErr: (m: string) => void }) {
  const { tr, can } = useAuth();
  const params = useSearchParams();
  const [rows, setRows] = useState<any[]>([]);
  const [meta, setMeta] = useState<PageMeta>({ page: 1, page_size: 25, total: 0 });
  const [q, setQ] = useState(params.get("q") || "");
  const [status, setStatus] = useState("");
  const [source, setSource] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [view, setView] = useState<any>(null);
  const [create, setCreate] = useState(false);
  const byCode = useMemo(() => Object.fromEntries(accounts.map((a) => [a.code, a])), [accounts]);

  const load = useCallback(async () => {
    const sp = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
    if (q) sp.set("q", q);
    if (status) sp.set("status", status);
    if (source) sp.set("source_type", source);
    if (from) sp.set("date_from", from);
    if (to) sp.set("date_to", to);
    const r = await apiFetchPage<any>(`/accounting/journals?${sp}`);
    setRows(r.data); setMeta(r.meta);
  }, [q, status, source, from, to, page, pageSize]);
  useEffect(() => {
    const t = setTimeout(() => load().catch((e) => setErr(errorText(e))), 250);
    return () => clearTimeout(t);
  }, [load, setErr]);

  return (
    <Card className="p-4">
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <div className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input className="pl-9" placeholder="Journal number or description..." value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
        </div>
        <Select className="w-44" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
          <option value="">{tr("All statuses")}</option>
          {["PENDING_APPROVAL", "POSTED", "REVERSED", "REJECTED"].map((s) => <option key={s} value={s}>{tr(statusLabel(s))}</option>)}
        </Select>
        <Select className="w-48" value={source} onChange={(e) => { setSource(e.target.value); setPage(1); }}>
          <option value="">{tr("All sources")}</option>
          {SOURCES.map((s) => <option key={s} value={s}>{tr(statusLabel(s))}</option>)}
        </Select>
        <Input type="date" className="w-40" value={from} onChange={(e) => { setFrom(e.target.value); setPage(1); }} aria-label={tr("From")} />
        <Input type="date" className="w-40" value={to} onChange={(e) => { setTo(e.target.value); setPage(1); }} aria-label={tr("To")} />
        {can("accounting", "export") && <Button variant="outline" onClick={() => downloadFile(`/accounting/journals/export?date_from=${from || firstOfMonth()}&date_to=${to || todayIso()}`, `journals-${from || firstOfMonth()}-${to || todayIso()}.csv`).catch((e) => setErr(errorText(e)))}>
          <Download className="size-4" /> {tr("Export CSV")}</Button>}
        {can("accounting", "create") && <Button onClick={() => setCreate(true)}><Plus className="size-4" /> {tr("Manual journal")}</Button>}
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[960px] text-left text-sm">
          <TableHead cols={["Journal", "Entry date", "Period", "Source", "Description", ["Amount", "r"], "Status", ["Actions", "r"]]} />
          <tbody className="divide-y divide-border">
            {rows.map((j) => (
              <tr key={j.id} className="hover:bg-muted/40">
                <td className="px-2 py-2.5 font-mono text-xs font-semibold">{j.number}{j.manual && <Badge tone="indigo" className="ml-1">Manual</Badge>}</td>
                <td className="px-2 py-2.5 text-xs">{fmtDate(j.entry_date)}{j.value_date !== j.entry_date && <div className="text-muted-foreground">{tr("value")} {fmtDate(j.value_date)}</div>}</td>
                <td className="px-2 py-2.5 font-mono text-xs">{j.period_code}</td>
                <td className="px-2 py-2.5 text-xs khmer-safe">{tr(statusLabel(j.source_type))}</td>
                <td className="max-w-[320px] truncate px-2 py-2.5 text-xs" title={j.description}>{j.description}</td>
                <td className="px-2 py-2.5 text-right font-mono text-xs">{fmtMoney(j.total, j.currency)}</td>
                <td className="px-2 py-2.5"><StatusBadge status={j.status} /></td>
                <td className="px-2 py-2.5 text-right"><Button size="sm" variant={j.actions.length ? "primary" : "outline"} onClick={() => setView(j)}><Eye className="size-3.5" />{j.actions.includes("approve") && ` ${tr("Review")}`}</Button></td>
              </tr>
            ))}
            {rows.length === 0 && <Empty cols={8} />}
          </tbody>
        </table>
      </div>
      <PaginationBar page={meta.page} totalPages={Math.max(1, Math.ceil(meta.total / meta.page_size))} totalItems={meta.total}
        pageSize={meta.page_size} onPageChange={setPage} onPageSizeChange={(s) => { setPageSize(s); setPage(1); }} />
      <Modal open={!!view} onClose={() => setView(null)} title={view ? view.number : ""} maxWidth="max-w-3xl">
        {view && <JournalView j={view} accounts={byCode} onClose={() => setView(null)} onDone={(m) => { setMsg(tr(m)); load(); }} />}
      </Modal>
      <ManualJournalModal open={create} accounts={accounts} onClose={() => setCreate(false)} onDone={() => { setMsg(tr("Manual journal submitted for approval")); load(); }} />
    </Card>
  );
}

// ----------------------------------------------------------------------------- trial balance
function TrialBalanceTab({ setErr }: { setErr: (m: string) => void }) {
  const { tr, lang } = useAuth();
  const [asOf, setAsOf] = useState(todayIso());
  const [currency, setCurrency] = useState("USD");
  const [tb, setTb] = useState<any>(null);
  useEffect(() => { apiFetch<any>(`/accounting/trial-balance?as_of=${asOf}&currency=${currency}`).then(setTb).catch((e) => setErr(errorText(e))); }, [asOf, currency, setErr]);
  return (
    <Section title="Trial balance" actions={
      <div className="flex gap-2">
        <Input type="date" className="w-40" value={asOf} onChange={(e) => setAsOf(e.target.value)} aria-label={tr("As of date")} />
        <Select className="w-28" value={currency} onChange={(e) => setCurrency(e.target.value)}><option>USD</option><option>KHR</option></Select>
      </div>} flush>
      {tb && (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] text-left text-sm">
            <TableHead cols={["Account", "Type", ["Total debits", "r"], ["Total credits", "r"], ["Debit balance", "r"], ["Credit balance", "r"]]} />
            <tbody className="divide-y divide-border">
              {tb.rows.map((r: any) => (
                <tr key={r.code} className="hover:bg-muted/40">
                  <td className="px-2 py-2 text-xs khmer-safe"><span className="font-mono font-semibold">{r.code}</span> {lang === "km" && r.name_km ? r.name_km : r.name_en}</td>
                  <td className="px-2 py-2 text-xs khmer-safe">{tr(statusLabel(r.account_type))}</td>
                  <td className="px-2 py-2 text-right font-mono text-xs text-muted-foreground">{fmtMoney(r.total_debit, currency)}</td>
                  <td className="px-2 py-2 text-right font-mono text-xs text-muted-foreground">{fmtMoney(r.total_credit, currency)}</td>
                  <td className="px-2 py-2 text-right font-mono text-xs">{Number(r.debit) ? fmtMoney(r.debit, currency) : ""}</td>
                  <td className="px-2 py-2 text-right font-mono text-xs">{Number(r.credit) ? fmtMoney(r.credit, currency) : ""}</td>
                </tr>
              ))}
              {tb.rows.length === 0 && <Empty cols={6} />}
              <tr className="font-semibold">
                <td className="px-2 py-2 text-xs khmer-safe" colSpan={4}>{tr("Total")} {tb.balanced ? <Badge tone="emerald" dot>Balanced</Badge> : <Badge tone="rose" dot>Out of balance</Badge>}</td>
                <td className="px-2 py-2 text-right font-mono text-xs">{fmtMoney(tb.total_debit, currency)}</td>
                <td className="px-2 py-2 text-right font-mono text-xs">{fmtMoney(tb.total_credit, currency)}</td>
              </tr>
            </tbody>
          </table>
        </div>
      )}
    </Section>
  );
}

// ----------------------------------------------------------------------------- chart of accounts and mappings
function AccountsTab({ accounts, reload, setMsg, setErr }: { accounts: any[]; reload: () => void; setMsg: (m: string) => void; setErr: (m: string) => void }) {
  const { tr, lang, can } = useAuth();
  const [maps, setMaps] = useState<any>(null);
  const [products, setProducts] = useState<any[]>([]);
  const [form, setForm] = useState<any>(null);
  const [override, setOverride] = useState<any>(null);
  const [ledger, setLedger] = useState<any>(null);
  const loadMaps = useCallback(() => apiFetch<any>("/accounting/mappings").then(setMaps).catch((e) => setErr(errorText(e))), [setErr]);
  useEffect(() => { loadMaps(); apiFetch<any[]>("/loan-products").then(setProducts).catch(() => setProducts([])); }, [loadMaps]);
  const canEdit = can("accounting", "update");
  const name = (a: any) => (lang === "km" && a.name_km ? a.name_km : a.name_en);
  const postable = accounts.filter((a) => a.postable && a.is_active);
  const putMap = async (body: any) => {
    try { await apiFetch("/accounting/mappings", { method: "PUT", body: JSON.stringify(body) }); setMsg(tr("Posting rule saved")); loadMaps(); }
    catch (e) { setErr(errorText(e)); }
  };
  const openLedger = async (code: string) => {
    try { setLedger(await apiFetch<any>(`/accounting/accounts/${code}/ledger?date_from=${firstOfMonth()}`)); } catch (e) { setErr(errorText(e)); }
  };

  return (
    <div className="space-y-5">
      <Section title="Chart of accounts" flush actions={can("accounting", "create") && <Button onClick={() => setForm({ code: "", name_en: "", name_km: "", account_type: "ASSET", parent_code: "", currency: "", postable: true })}><Plus className="size-4" /> {tr("New account")}</Button>}>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[820px] text-left text-sm">
            <TableHead cols={["Code", "Name", "Type", "Parent", ["Balance", "r"], "Status", ["Actions", "r"]]} />
            <tbody className="divide-y divide-border">
              {accounts.map((a) => (
                <tr key={a.code} className={`hover:bg-muted/40 ${a.is_active ? "" : "text-muted-foreground"}`}>
                  <td className={`px-2 py-2 font-mono text-xs ${a.postable ? "" : "font-bold"}`}>{a.code}</td>
                  <td className="px-2 py-2 text-xs khmer-safe">{name(a)}{!a.postable && <Badge tone="slate" className="ml-1">Header</Badge>}</td>
                  <td className="px-2 py-2 text-xs khmer-safe">{tr(statusLabel(a.account_type))}</td>
                  <td className="px-2 py-2 font-mono text-xs">{a.parent_code ?? ""}</td>
                  <td className="px-2 py-2 text-right font-mono text-xs">{Object.entries(a.balances || {}).map(([c, v]) => <div key={c}>{fmtMoney(v as string, c)}</div>)}</td>
                  <td className="px-2 py-2"><StatusBadge status={a.is_active ? "ACTIVE" : "INACTIVE"} /></td>
                  <td className="px-2 py-2 text-right">
                    <div className="flex justify-end gap-1.5">
                      {a.postable && <Button size="sm" variant="outline" tooltip={tr("Account ledger")} onClick={() => openLedger(a.code)}><BookOpen className="size-3.5" /></Button>}
                      {canEdit && <Button size="sm" variant="outline" onClick={async () => {
                        try { await apiFetch(`/accounting/accounts/${a.code}`, { method: "PATCH", body: JSON.stringify({ is_active: !a.is_active }) }); reload(); }
                        catch (e) { setErr(errorText(e)); }
                      }}>{tr(a.is_active ? "Deactivate" : "Activate")}</Button>}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>

      {maps && (
        <Section title="Posting rules" description="Which GL account each event posts to; a product or branch rule overrides the default" flush
          actions={canEdit && <Button variant="outline" onClick={() => setOverride({ key: maps.keys[0]?.key, account_code: "", product_id: "" })}><Plus className="size-4" /> {tr("Product rule")}</Button>}>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-left text-sm">
              <TableHead cols={["Rule", "Description", "Default account", "Overrides"]} />
              <tbody className="divide-y divide-border">
                {maps.keys.map((k: any) => {
                  const def = maps.mappings.find((m: any) => m.key === k.key && !m.product_id && !m.branch_id);
                  const others = maps.mappings.filter((m: any) => m.key === k.key && (m.product_id || m.branch_id));
                  return (
                    <tr key={k.key}>
                      <td className="px-2 py-2 font-mono text-xs font-semibold">{k.key}</td>
                      <td className="px-2 py-2 text-xs khmer-safe">{tr(k.description)}</td>
                      <td className="px-2 py-2 text-xs">
                        {canEdit ? (
                          <Select compact searchable value={def?.account_code ?? ""} onChange={(e) => e.target.value && putMap({ key: k.key, account_code: e.target.value })}>
                            <option value="">{tr("Not mapped")}</option>
                            {postable.map((a) => <option key={a.code} value={a.code}>{a.code} · {name(a)}</option>)}
                          </Select>
                        ) : def ? <span className="font-mono">{def.account_code}</span> : <Badge tone="rose">Not mapped</Badge>}
                      </td>
                      <td className="px-2 py-2 text-xs">
                        {others.map((m: any) => (
                          <div key={m.id} className="flex items-center gap-1.5">
                            <span>{m.product_code ?? m.branch_code}: <span className="font-mono">{m.account_code}</span></span>
                            {canEdit && <button type="button" className="text-danger" aria-label={tr("Remove")} onClick={async () => {
                              try { await apiFetch(`/accounting/mappings/${m.id}`, { method: "DELETE" }); loadMaps(); } catch (e) { setErr(errorText(e)); }
                            }}><Trash2 className="size-3" /></button>}
                          </div>
                        ))}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Section>
      )}

      <Modal open={!!form} onClose={() => setForm(null)} title="New GL account" maxWidth="max-w-xl">
        {form && (
          <div className="space-y-3">
            <div className="grid gap-3 md:grid-cols-2">
              <Field label="Code" required><Input value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} /></Field>
              <Field label="Type" required><Select value={form.account_type} onChange={(e) => setForm({ ...form, account_type: e.target.value })}>
                {ACCOUNT_TYPES.map((t) => <option key={t} value={t}>{tr(statusLabel(t))}</option>)}</Select></Field>
              <Field label="Name (English)" required><Input value={form.name_en} onChange={(e) => setForm({ ...form, name_en: e.target.value })} /></Field>
              <Field label="Name (Khmer)"><Input value={form.name_km} onChange={(e) => setForm({ ...form, name_km: e.target.value })} /></Field>
              <Field label="Parent account"><Select value={form.parent_code} onChange={(e) => setForm({ ...form, parent_code: e.target.value })}>
                <option value="">—</option>{accounts.filter((a) => !a.postable).map((a) => <option key={a.code} value={a.code}>{a.code} · {name(a)}</option>)}</Select></Field>
              <Field label="Currency"><Select value={form.currency} onChange={(e) => setForm({ ...form, currency: e.target.value })}><option value="">{tr("Any")}</option><option>USD</option><option>KHR</option></Select></Field>
            </div>
            <label className="flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={form.postable} onChange={(e) => setForm({ ...form, postable: e.target.checked })} /> {tr("Postable (not a header account)")}</label>
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setForm(null)}>{tr("Cancel")}</Button>
              <Button onClick={async () => {
                try {
                  await apiFetch("/accounting/accounts", { method: "POST", body: JSON.stringify({ ...form, name_km: form.name_km || null, parent_code: form.parent_code || null, currency: form.currency || null }) });
                  setForm(null); setMsg(tr("Account created")); reload();
                } catch (e) { setForm((f: any) => f); setErr(errorText(e)); setForm(null); }
              }}>{tr("Save")}</Button>
            </div>
          </div>
        )}
      </Modal>

      <Modal open={!!override} onClose={() => setOverride(null)} title="Product posting rule" maxWidth="max-w-xl">
        {override && maps && (
          <div className="space-y-3">
            <Field label="Rule" required><Select value={override.key} onChange={(e) => setOverride({ ...override, key: e.target.value })}>
              {maps.keys.map((k: any) => <option key={k.key} value={k.key}>{k.key}</option>)}</Select></Field>
            <Field label="Product" required><Select value={override.product_id} onChange={(e) => setOverride({ ...override, product_id: e.target.value })}>
              <option value="">{tr("Select product")}</option>{products.map((p) => <option key={p.id} value={p.id}>{p.code} · {lang === "km" && p.name_km ? p.name_km : p.name_en}</option>)}</Select></Field>
            <Field label="Account" required><Select searchable value={override.account_code} onChange={(e) => setOverride({ ...override, account_code: e.target.value })}>
              <option value="">{tr("Select account")}</option>{postable.map((a) => <option key={a.code} value={a.code}>{a.code} · {name(a)}</option>)}</Select></Field>
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setOverride(null)}>{tr("Cancel")}</Button>
              <Button disabled={!override.product_id || !override.account_code} onClick={async () => { await putMap(override); setOverride(null); }}>{tr("Save")}</Button>
            </div>
          </div>
        )}
      </Modal>

      <Modal open={!!ledger} onClose={() => setLedger(null)} title={ledger ? `${ledger.account.code} · ${name(ledger.account)}` : ""} maxWidth="max-w-4xl">
        {ledger && (
          <div className="space-y-2">
            <p className="text-xs text-muted-foreground khmer-safe">{tr("From")} {fmtDate(firstOfMonth())} · {tr("Opening balance")}: {Object.entries(ledger.opening).map(([c, v]) => fmtMoney(v as string, c)).join(" · ") || "0"}</p>
            <table className="w-full text-left text-xs">
              <TableHead cols={["Date", "Journal", "Description", ["Debit", "r"], ["Credit", "r"], ["Balance", "r"]]} />
              <tbody className="divide-y divide-border">
                {ledger.lines.map((l: any, i: number) => (
                  <tr key={i}>
                    <td className="px-2 py-1.5">{fmtDate(l.entry_date)}</td><td className="px-2 py-1.5 font-mono">{l.number}</td>
                    <td className="max-w-[280px] truncate px-2 py-1.5" title={l.description}>{l.memo || l.description}</td>
                    <td className="px-2 py-1.5 text-right font-mono">{Number(l.debit) ? fmtMoney(l.debit, l.currency) : ""}</td>
                    <td className="px-2 py-1.5 text-right font-mono">{Number(l.credit) ? fmtMoney(l.credit, l.currency) : ""}</td>
                    <td className="px-2 py-1.5 text-right font-mono">{fmtMoney(l.balance, l.currency)}</td>
                  </tr>
                ))}
                {ledger.lines.length === 0 && <Empty cols={6} />}
              </tbody>
            </table>
          </div>
        )}
      </Modal>
    </div>
  );
}

// ----------------------------------------------------------------------------- periods
function PeriodsTab({ setMsg, setErr }: { setMsg: (m: string) => void; setErr: (m: string) => void }) {
  const { tr, can, lang } = useAuth();
  const [rows, setRows] = useState<any[]>([]);
  const [checks, setChecks] = useState<any>(null);
  const [reopen, setReopen] = useState<any>(null);
  const load = useCallback(() => apiFetch<any[]>("/accounting/periods").then(setRows).catch((e) => setErr(errorText(e))), [setErr]);
  useEffect(() => { load(); }, [load]);
  return (
    <Section title="Accounting periods" description="Closing a period locks posting; later entries for that date move to the next open period" flush>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[720px] text-left text-sm">
          <TableHead cols={["Period", "From", "To", "Status", "Closed by", ["Actions", "r"]]} />
          <tbody className="divide-y divide-border">
            {rows.map((p) => (
              <tr key={p.code} className="hover:bg-muted/40">
                <td className="px-2 py-2 font-mono text-xs font-semibold">{p.code}</td>
                <td className="px-2 py-2 text-xs">{fmtDate(p.start_date)}</td><td className="px-2 py-2 text-xs">{fmtDate(p.end_date)}</td>
                <td className="px-2 py-2"><StatusBadge status={p.status} />{p.reopen_reason && <div className="text-[11px] text-muted-foreground">{tr("Reopened")}: {p.reopen_reason}</div>}</td>
                <td className="px-2 py-2 text-xs">{p.closed_by ? `${p.closed_by} · ${fmtDateTime(p.closed_at)}` : "—"}</td>
                <td className="px-2 py-2 text-right">
                  {p.status === "OPEN" && can("accounting", "process") && <Button size="sm" variant="outline" onClick={async () => {
                    try { setChecks({ p, items: await apiFetch<any[]>(`/accounting/periods/${p.code}/checks`) }); } catch (e) { setErr(errorText(e)); }
                  }}><Lock className="size-3.5" /> {tr("Close period")}</Button>}
                  {p.status === "CLOSED" && can("accounting", "approve") && <Button size="sm" variant="outline" onClick={() => setReopen(p)}><Unlock className="size-3.5" /> {tr("Reopen")}</Button>}
                </td>
              </tr>
            ))}
            {rows.length === 0 && <Empty cols={6} />}
          </tbody>
        </table>
      </div>
      <Modal open={!!checks} onClose={() => setChecks(null)} title={checks ? `${tr("Close period")} ${checks.p.code}` : ""} maxWidth="max-w-lg">
        {checks && (
          <div className="space-y-3">
            <ul className="space-y-1.5 text-sm">
              {checks.items.map((i: any) => (
                <li key={i.code} className="flex items-start gap-2 khmer-safe">
                  {i.ok ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success" /> : <CircleAlert className="mt-0.5 size-4 shrink-0 text-danger" />}{lang === "km" && i.message_km ? i.message_km : i.message}
                </li>
              ))}
            </ul>
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setChecks(null)}>{tr("Cancel")}</Button>
              <Button disabled={!checks.items.every((i: any) => i.ok)} onClick={async () => {
                try { await apiFetch(`/accounting/periods/${checks.p.code}/close`, { method: "POST" }); setChecks(null); setMsg(tr("Period closed")); load(); }
                catch (e) { setErr(errorText(e)); setChecks(null); }
              }}><Lock className="size-4" /> {tr("Close period")}</Button>
            </div>
          </div>
        )}
      </Modal>
      <ReasonModal open={!!reopen} title={reopen ? `${tr("Reopen period")} ${reopen.code}` : ""} label="Reason" danger confirm="Reopen" onClose={() => setReopen(null)}
        onSubmit={async (reason) => {
          try { await apiFetch(`/accounting/periods/${reopen.code}/reopen`, { method: "POST", body: JSON.stringify({ reason }) }); }
          catch (e) { throw new Error(errorText(e)); }
          setMsg(tr("Period reopened")); load();
        }} />
    </Section>
  );
}

// ----------------------------------------------------------------------------- reconciliation
function ReconTab({ setErr }: { setErr: (m: string) => void }) {
  const { tr } = useAuth();
  const [r, setR] = useState<any>(null);
  const load = useCallback(() => apiFetch<any>("/accounting/reconciliation").then(setR).catch((e) => setErr(errorText(e))), [setErr]);
  useEffect(() => { load(); }, [load]);
  if (!r) return null;
  return (
    <div className="space-y-5">
      <div className={`flex items-center gap-2 rounded-lg p-3 text-sm khmer-safe ${r.balanced ? "bg-success-soft text-success" : "bg-danger-soft text-danger"}`}>
        {r.balanced ? <CheckCircle2 className="size-4" /> : <CircleAlert className="size-4" />}
        {r.balanced ? tr("Loan subledger agrees with the general ledger") : tr("Differences found between the loan subledger and the general ledger")} · {r.loans} {tr("loans")}
        <Button size="sm" variant="outline" className="ml-auto" onClick={load}><RotateCcw className="size-3.5" /> {tr("Refresh")}</Button>
      </div>
      <Section title="Control accounts" flush>
        <table className="w-full text-left text-sm">
          <TableHead cols={["Account", "Covers", "Currency", ["Loan subledger", "r"], ["General ledger", "r"], ["Difference", "r"]]} />
          <tbody className="divide-y divide-border">
            {r.control_accounts.map((i: any) => (
              <tr key={i.account_code + i.currency}>
                <td className="px-2 py-2 font-mono text-xs font-semibold">{i.account_code}</td>
                <td className="px-2 py-2 font-mono text-[11px]">{i.roles.join(", ")}</td>
                <td className="px-2 py-2 text-xs">{i.currency}</td>
                <td className="px-2 py-2 text-right font-mono text-xs">{fmtMoney(i.subledger, i.currency)}</td>
                <td className="px-2 py-2 text-right font-mono text-xs">{fmtMoney(i.general_ledger, i.currency)}</td>
                <td className={`px-2 py-2 text-right font-mono text-xs ${Number(i.difference) ? "font-semibold text-danger" : "text-success"}`}>{fmtMoney(i.difference, i.currency)}</td>
              </tr>
            ))}
            {r.control_accounts.length === 0 && <Empty cols={6} />}
          </tbody>
        </table>
      </Section>
      {r.missing_mappings.length > 0 && <Section title="Missing posting rules"><p className="font-mono text-sm text-danger">{r.missing_mappings.join(", ")}</p></Section>}
      {r.cache_differences.length > 0 && (
        <Section title="Balance cache differences" flush>
          <table className="w-full text-left text-sm">
            <TableHead cols={["Loan", "Component", ["Cache", "r"], ["Ledger", "r"]]} />
            <tbody className="divide-y divide-border">
              {r.cache_differences.map((d: any, i: number) => (
                <tr key={i}><td className="px-2 py-2 font-mono text-xs">{d.loan}</td><td className="px-2 py-2 text-xs khmer-safe">{tr(statusLabel(d.component))}</td>
                  <td className="px-2 py-2 text-right font-mono text-xs">{d.cache}</td><td className="px-2 py-2 text-right font-mono text-xs">{d.ledger}</td></tr>
              ))}
            </tbody>
          </table>
        </Section>
      )}
    </div>
  );
}

// ----------------------------------------------------------------------------- end of day
function EodTab({ setMsg, setErr }: { setMsg: (m: string) => void; setErr: (m: string) => void }) {
  const { tr, can } = useAuth();
  const [data, setData] = useState<any>(null);
  const [date, setDate] = useState(todayIso());
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => apiFetch<any>("/accounting/eod").then(setData).catch((e) => setErr(errorText(e))), [setErr]);
  useEffect(() => { load(); }, [load]);
  return (
    <Section title="End of day" description="Accrues interest, bills installments that fall due, applies held credit, snapshots balances, expires stale applications and reconciles"
      actions={can("accounting", "process") && (
        <div className="flex gap-2">
          <Input type="date" className="w-40" max={todayIso()} value={date} onChange={(e) => setDate(e.target.value)} aria-label={tr("Business date")} />
          <Button disabled={busy} onClick={async () => {
            setBusy(true); setErr("");
            try { const runs = await apiFetch<any[]>("/accounting/eod", { method: "POST", body: JSON.stringify({ business_date: date }) }); setMsg(`${tr("End of day completed")} · ${runs.length} ${tr("days")}`); load(); }
            catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
          }}><Play className="size-4" /> {busy ? tr("Running...") : tr("Run end of day")}</Button>
        </div>)} flush>
      {data && (
        <>
          <p className="px-5 pb-3 text-xs text-muted-foreground khmer-safe">{tr("Last completed business date")}: <b>{data.last_completed ? fmtDate(data.last_completed) : "—"}</b>. {tr("Missed days are caught up in order.")}</p>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[860px] text-left text-sm">
              <TableHead cols={["Business date", "Status", ["Loans", "r"], "Interest accrued", ["Billed", "r"], ["Credit applied", "r"], "Reconciled", "Run by"]} />
              <tbody className="divide-y divide-border">
                {data.runs.map((r: any) => (
                  <tr key={r.id} className="hover:bg-muted/40">
                    <td className="px-2 py-2 text-xs font-semibold">{fmtDate(r.business_date)}</td>
                    <td className="px-2 py-2"><StatusBadge status={r.status} />{r.error && <div className="max-w-[260px] text-[11px] text-danger">{r.error}</div>}</td>
                    <td className="px-2 py-2 text-right text-xs">{r.loans_processed}</td>
                    <td className="px-2 py-2 font-mono text-xs">{Object.entries(r.summary?.accrued || {}).map(([c, v]) => fmtMoney(v as string, c)).join(" · ") || "—"}</td>
                    <td className="px-2 py-2 text-right text-xs">{r.summary?.installments_billed ?? "—"}</td>
                    <td className="px-2 py-2 text-right text-xs">{r.summary?.unapplied_applications ?? "—"}</td>
                    <td className="px-2 py-2">{r.summary?.reconciliation ? (r.summary.reconciliation.balanced ? <Badge tone="emerald" dot>Balanced</Badge> : <Badge tone="rose" dot>Differences</Badge>) : "—"}</td>
                    <td className="px-2 py-2 text-xs">{r.run_by}<div className="text-muted-foreground">{fmtDateTime(r.completed_at ?? r.started_at)}</div></td>
                  </tr>
                ))}
                {data.runs.length === 0 && <Empty cols={8} text="End of day has not run yet" />}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Section>
  );
}

function AccountingInner() {
  const params = useSearchParams();
  const [tab, setTab] = useState<TabKey>((params.get("tab") as TabKey) || "journals");
  const [accounts, setAccounts] = useState<any[]>([]);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const loadAccounts = useCallback(() => apiFetch<any[]>("/accounting/accounts").then(setAccounts).catch((e) => setErr(errorText(e))), []);
  useEffect(() => { loadAccounts(); }, [loadAccounts]);
  const say = useCallback((m: string) => { setMsg(m); setErr(""); }, []);
  const fail = useCallback((m: string) => { setErr(m); setMsg(""); }, []);
  return (
    <div className="space-y-5">
      <PageHeader icon={BookOpen} title="Accounting" subtitle="General ledger, posting rules, periods, reconciliation and end of day" />
      <Tabs tabs={[{ key: "journals", label: "Journals" }, { key: "trial", label: "Trial balance" }, { key: "accounts", label: "Chart of accounts" },
        { key: "periods", label: "Periods" }, { key: "recon", label: "Reconciliation" }, { key: "eod", label: "End of day" }]} value={tab} onChange={(t) => { setTab(t); setErr(""); setMsg(""); }} />
      <Alert err={err} msg={msg} />
      {tab === "journals" && <JournalsTab accounts={accounts} setMsg={say} setErr={fail} />}
      {tab === "trial" && <TrialBalanceTab setErr={fail} />}
      {tab === "accounts" && <AccountsTab accounts={accounts} reload={loadAccounts} setMsg={say} setErr={fail} />}
      {tab === "periods" && <PeriodsTab setMsg={say} setErr={fail} />}
      {tab === "recon" && <ReconTab setErr={fail} />}
      {tab === "eod" && <EodTab setMsg={say} setErr={fail} />}
    </div>
  );
}

export default function AccountingPage() {
  return (
    <Suspense fallback={null}>
      <AccountingInner />
    </Suspense>
  );
}

"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
// PG-24 Reports: catalogue by group, parameters, result table with totals and definitions, export (CSV / Excel / PDF).
// Every result shows the management-report label, the parameters used and the generation time (FR-RPT-001..006).
import React, { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { BarChart3, Download, Lock, Play } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch, apiFetchPage, downloadFile } from "@/lib/api";
import { errorText, fmtDate, fmtDateTime, fmtMoney, statusLabel } from "@/lib/lms";
import { Badge, Button, Card, Input, PageHeader, Select } from "@/components/ui";
import { Field, StatusBadge } from "@/components/lms-ui";
import { Alert, todayIso } from "@/components/servicing";

const LOAN_STATUSES = ["ACTIVE", "CLOSED_PAID", "CLOSED_EARLY_SETTLEMENT", "PENDING_DISBURSEMENT", "CANCELLED", "WRITTEN_OFF"];
const PARAM_LABEL: Record<string, string> = { as_of: "As of", date_from: "From", date_to: "To", currency: "Currency", branch_id: "Branch", product_id: "Product",
  officer_id: "Officer", loan_id: "Loan", status: "Status", account_code: "Account code", compare_date: "Compare with", thresholds: "PAR thresholds (days)" };
const GROUP_ORDER = ["Portfolio", "Collections", "Accounting", "Control"];

function firstOfMonth() { return `${todayIso().slice(0, 8)}01`; }

function Cell({ v, type, row, currency }: { v: any; type: string; row: any; currency: string }) {
  const { tr } = useAuth();
  if (v === null || v === undefined || v === "") return <span className="text-muted-foreground">—</span>;
  switch (type) {
    case "money": return <span className="font-mono">{fmtMoney(v, currency)}</span>;
    case "pct": return <span className="font-mono">{Number(v).toFixed(2)} %</span>;
    case "int": return <span className="font-mono">{v}</span>;
    case "date": return <>{fmtDate(String(v))}</>;
    case "datetime": return <>{fmtDateTime(String(v))}</>;
    case "status": return <StatusBadge status={String(v)} />;
    case "flag": return v ? <Badge tone="rose">{tr("Yes")}</Badge> : <span className="text-muted-foreground">—</span>;
    case "link": return row._loan_id ? <Link href={`/loans/${row._loan_id}`} className="font-mono text-primary hover:underline">{v}</Link> : <span className="font-mono">{v}</span>;
    default: return <span className="khmer-safe">{tr(String(v))}</span>;
  }
}

function LoanPicker({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  const { tr } = useAuth();
  const [q, setQ] = useState("");
  const [opts, setOpts] = useState<any[]>([]);
  useEffect(() => {
    const t = setTimeout(() => {
      const sp = new URLSearchParams({ page_size: "10" });
      if (q) sp.set("q", q);
      apiFetchPage<any>(`/loans?${sp}`).then((r) => setOpts(r.data)).catch(() => setOpts([]));
    }, 250);
    return () => clearTimeout(t);
  }, [q]);
  return (
    <div className="flex gap-2">
      <Input className="w-40" placeholder="Search loan..." value={q} onChange={(e) => setQ(e.target.value)} />
      <Select className="w-64" value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{tr("Choose a loan")}</option>
        {opts.map((l) => <option key={l.id} value={l.id}>{l.account_no} · {l.borrower_name_en ?? ""}</option>)}
      </Select>
    </div>
  );
}

function ReportsInner() {
  const { tr, lang, can, user } = useAuth();
  const sp = useSearchParams();
  const router = useRouter();
  const code = sp.get("code") ?? "";
  const [cat, setCat] = useState<any[]>([]);
  const [branches, setBranches] = useState<any[]>([]);
  const [products, setProducts] = useState<any[]>([]);
  const [officers, setOfficers] = useState<any[]>([]);
  const [p, setP] = useState<Record<string, string>>({});
  const [res, setRes] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    apiFetch<any[]>("/reports").then(setCat).catch((e) => setErr(errorText(e)));
    apiFetch<any[]>("/branches").then(setBranches).catch(() => setBranches([]));
    apiFetch<any[]>("/loan-products").then(setProducts).catch(() => setProducts([]));
    if (can("users", "view")) apiFetch<any[]>("/users").then((u) => setOfficers(u.filter((x: any) => ["LOANOFF", "COLLOFF"].includes(x.role_code ?? x.role?.code)))).catch(() => setOfficers([]));
  }, [can]);

  const def = cat.find((d) => d.code === code);
  const groups = useMemo(() => GROUP_ORDER.map((g) => [g, cat.filter((d) => d.group === g)] as [string, any[]]).filter(([, l]) => l.length), [cat]);

  useEffect(() => {
    setRes(null); setErr("");
    setP({ as_of: todayIso(), date_from: firstOfMonth(), date_to: todayIso(), currency: "USD", thresholds: "1,7,30,60,90" });
  }, [code]);

  const query = useCallback(() => {
    const q = new URLSearchParams();
    for (const k of def?.params ?? []) if (p[k]) q.set(k, p[k]);
    if (p.currency) q.set("currency", p.currency);
    return q.toString();
  }, [def, p]);

  const run = async () => {
    if (!def) return;
    setBusy(true); setErr("");
    try { setRes(await apiFetch<any>(`/reports/${def.code}?${query()}`)); } catch (e) { setErr(errorText(e)); setRes(null); } finally { setBusy(false); }
  };
  const exportAs = (fmt: string) => downloadFile(`/reports/${def.code}/export?format=${fmt}&${query()}`, `${def.code}-${todayIso()}.${fmt}`).catch((e) => setErr(errorText(e)));
  const scoped = !!user?.branch_id && !["OWNER", "AUDITOR", "SUPER_ADMIN", "ACCT"].includes(user?.role_code ?? "");
  const set = (k: string, v: string) => setP((x) => ({ ...x, [k]: v }));
  const title = (d: any) => (lang === "km" && d.title_km ? d.title_km : d.title);

  return (
    <div className="space-y-5">
      <PageHeader title={tr("Reports")} subtitle={tr("Management reports from the loan ledger and general ledger")} icon={BarChart3} />
      <Alert err={err} />
      <div className="grid gap-5 lg:grid-cols-[280px_1fr]">
        <Card className="h-fit p-3">
          {groups.map(([g, list]) => (
            <div key={g} className="mb-3">
              <div className="px-2 pb-1 text-[11px] font-semibold uppercase text-muted-foreground khmer-safe">{tr(g)}</div>
              <ul>{list.map((d) => (
                <li key={d.code}><button type="button" onClick={() => router.replace(`/reports?code=${d.code}`)}
                  className={`flex w-full items-start gap-2 rounded-lg px-2 py-1.5 text-left text-sm khmer-safe ${d.code === code ? "bg-accent text-primary" : "hover:bg-muted"}`}>
                  <span className="w-14 shrink-0 font-mono text-[11px] text-muted-foreground">{d.code}</span><span>{title(d)}</span>
                  {d.personal_data && <Lock className="ml-auto mt-0.5 size-3 shrink-0 text-muted-foreground" />}</button></li>
              ))}</ul>
            </div>
          ))}
          {cat.length === 0 && <p className="p-3 text-sm text-muted-foreground">{tr("No reports available for your role")}</p>}
        </Card>

        <div className="min-w-0 space-y-4">
          {!def ? (
            <Card className="p-10 text-center text-sm text-muted-foreground khmer-safe">{tr("Choose a report from the list.")}</Card>
          ) : (
            <>
              <Card className="space-y-3 p-4">
                <div>
                  <h2 className="text-base font-semibold khmer-safe"><span className="font-mono text-sm text-muted-foreground">{def.code}</span> {title(def)}</h2>
                  <p className="text-xs text-muted-foreground khmer-safe">{tr(def.description)}</p>
                </div>
                <div className="flex flex-wrap items-end gap-3">
                  {def.params.includes("as_of") && <Field label="As of"><Input type="date" max={todayIso()} value={p.as_of ?? ""} onChange={(e) => set("as_of", e.target.value)} /></Field>}
                  {def.params.includes("compare_date") && <Field label="Compare with"><Input type="date" max={todayIso()} value={p.compare_date ?? ""} onChange={(e) => set("compare_date", e.target.value)} /></Field>}
                  {def.params.includes("date_from") && <Field label="From"><Input type="date" value={p.date_from ?? ""} onChange={(e) => set("date_from", e.target.value)} /></Field>}
                  {def.params.includes("date_to") && <Field label="To"><Input type="date" max={todayIso()} value={p.date_to ?? ""} onChange={(e) => set("date_to", e.target.value)} /></Field>}
                  {def.params.includes("currency") && <Field label="Currency"><Select className="w-24" value={p.currency} onChange={(e) => set("currency", e.target.value)}><option>USD</option><option>KHR</option></Select></Field>}
                  {def.params.includes("branch_id") && !scoped && <Field label="Branch"><Select className="w-44" value={p.branch_id ?? ""} onChange={(e) => set("branch_id", e.target.value)}>
                    <option value="">{tr("All branches")}</option>{branches.map((b) => <option key={b.id} value={b.id}>{b.code} · {lang === "km" && b.name_km ? b.name_km : b.name_en ?? b.name}</option>)}</Select></Field>}
                  {def.params.includes("product_id") && <Field label="Product"><Select className="w-44" value={p.product_id ?? ""} onChange={(e) => set("product_id", e.target.value)}>
                    <option value="">{tr("All products")}</option>{products.map((x) => <option key={x.id} value={x.id}>{x.code} · {x.name_en ?? x.name}</option>)}</Select></Field>}
                  {def.params.includes("officer_id") && officers.length > 0 && <Field label="Officer"><Select className="w-44" value={p.officer_id ?? ""} onChange={(e) => set("officer_id", e.target.value)}>
                    <option value="">{tr("All officers")}</option>{officers.map((x) => <option key={x.id} value={x.id}>{x.full_name_en ?? x.username}</option>)}</Select></Field>}
                  {def.params.includes("status") && <Field label="Status"><Select className="w-48" value={p.status ?? ""} onChange={(e) => set("status", e.target.value)}>
                    <option value="">{tr("All")}</option>{LOAN_STATUSES.map((x) => <option key={x} value={x}>{tr(statusLabel(x))}</option>)}</Select></Field>}
                  {def.params.includes("account_code") && <Field label="Account code"><Input className="w-32" value={p.account_code ?? ""} onChange={(e) => set("account_code", e.target.value)} /></Field>}
                  {def.params.includes("thresholds") && <Field label="PAR thresholds (days)"><Input className="w-36" value={p.thresholds ?? ""} onChange={(e) => set("thresholds", e.target.value)} /></Field>}
                  {def.params.includes("loan_id") && <Field label="Loan"><LoanPicker value={p.loan_id ?? ""} onChange={(v) => set("loan_id", v)} /></Field>}
                  <Button disabled={busy} onClick={run}><Play className="size-4" /> {tr("Run")}</Button>
                  {res && def.can_export && (
                    <div className="flex gap-1">
                      {["xlsx", "csv", "pdf"].map((f) => <Button key={f} size="sm" variant="outline" onClick={() => exportAs(f)}><Download className="size-3.5" /> {f.toUpperCase()}</Button>)}
                    </div>
                  )}
                </div>
                {def.personal_data && !def.can_export && <p className="text-[11px] text-muted-foreground khmer-safe">{tr("This report contains personal data; your role can view it but not export it.")}</p>}
              </Card>

              {res && (
                <Card className="overflow-hidden">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-2 text-[11px] text-muted-foreground khmer-safe">
                    <span>{tr(res.label)}</span>
                    <span>{tr("Generated")} {fmtDateTime(res.generated_at)} · {Object.entries(res.parameters).map(([k, v]) => {
                      const shown = k === "branch_id" ? branches.find((b) => b.id === v)?.code : k === "product_id" ? products.find((x) => x.id === v)?.code
                        : k === "officer_id" ? officers.find((x) => x.id === v)?.username : k === "loan_id" ? "✓" : ["as_of", "date_from", "date_to", "compare_date"].includes(k) ? fmtDate(String(v)) : String(v);
                      return `${tr(PARAM_LABEL[k] ?? k)}: ${shown ?? v}`;
                    }).join(" · ")}</span>
                  </div>
                  <div className="max-h-[65vh] overflow-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="sticky top-0 bg-card"><tr className="border-b border-border text-muted-foreground khmer-safe">
                        {res.columns.map((c: any) => <th key={c.key} className={`px-3 py-2 font-semibold ${["money", "pct", "int"].includes(c.type) ? "text-right" : ""}`}>{tr(c.label)}</th>)}</tr></thead>
                      <tbody className="divide-y divide-border">
                        {res.rows.map((r: any, i: number) => (
                          <tr key={i} className="hover:bg-muted/40">{res.columns.map((c: any) => (
                            <td key={c.key} className={`px-3 py-1.5 ${["money", "pct", "int"].includes(c.type) ? "text-right" : ""}`}><Cell v={r[c.key]} type={c.type} row={r} currency={r.currency ?? res.parameters.currency ?? "USD"} /></td>))}</tr>
                        ))}
                        {res.rows.length === 0 && <tr><td colSpan={res.columns.length || 1} className="py-8 text-center text-sm text-muted-foreground khmer-safe">{tr("No data for these parameters")}</td></tr>}
                      </tbody>
                      {res.totals && Object.keys(res.totals).length > 0 && (
                        <tfoot><tr className="border-t-2 border-border bg-muted/40 font-semibold">{res.columns.map((c: any, i: number) => (
                          <td key={c.key} className={`px-3 py-2 ${["money", "pct", "int"].includes(c.type) ? "text-right" : ""}`}>
                            {res.totals[c.key] !== undefined ? <Cell v={res.totals[c.key]} type={["link", "status", "date", "datetime"].includes(c.type) ? "text" : c.type} row={{}} currency={res.parameters.currency ?? "USD"} /> : i === 0 ? tr("Total") : ""}</td>))}</tr></tfoot>
                      )}
                    </table>
                  </div>
                  {(res.notes ?? []).length > 0 && <div className="space-y-0.5 border-t border-border px-4 py-2 text-[11px] text-muted-foreground khmer-safe">{res.notes.map((n: string, i: number) => <div key={i}>{tr(n)}</div>)}</div>}
                </Card>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}

export default function ReportsPage() {
  return <Suspense fallback={null}><ReportsInner /></Suspense>;
}

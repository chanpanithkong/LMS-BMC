"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
// PG-01 Dashboard: role-scoped portfolio KPIs (same formulas as the reports), 6-month trend, branch and product
// breakdown, definitions and recent activity (FR-DSH-001..005).
import React, { useEffect, useState } from "react";
import Link from "next/link";
import { Activity, AlertTriangle, Banknote, BarChart3, ClipboardList, Coins, Gavel, Landmark, Percent, TrendingUp, Users } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { fmtDateTime, fmtMoney, statusLabel, entityLabel } from "@/lib/lms";
import { StatusBadge } from "@/components/lms-ui";
import { Card, PageHeader, Section, Select, StatCard } from "@/components/ui";
import { TrendChart } from "@/components/charts";

interface Kpi { key: string; label: string; value: number | string; format?: "number" | "usd" | "money" | "percent"; currency?: string; href?: string }
interface RolePanel { role: string; title: string; kpis: (Kpi & { definition?: string })[]; items_title: string;
  items: { id: string; reference: string; borrower: string; status: string; amount: string; currency: string; href: string }[] }
interface Summary {
  kpis: Kpi[];
  role_panel?: RolePanel | null;
  series: Record<string, string | number>[];
  portfolio: any;
  recent_activity: { action: string; entity_type: string; entity_id: string; created_at: string }[];
}

const ICONS: Record<string, React.ReactNode> = {
  active_loans: <Landmark className="size-4" />, principal_outstanding: <Banknote className="size-4" />, par30: <Percent className="size-4" />,
  overdue_balance: <AlertTriangle className="size-4" />, delinquent_loans: <AlertTriangle className="size-4" />, period_disbursed: <TrendingUp className="size-4" />,
  period_collected: <Coins className="size-4" />, collection_rate: <Percent className="size-4" />, pending_applications: <ClipboardList className="size-4" />,
  awaiting_approval: <Gavel className="size-4" />, upcoming_repayments: <Coins className="size-4" />, cumulative_disbursed: <BarChart3 className="size-4" />,
  my_cases: <AlertTriangle className="size-4" />,
};
const ACCENT: Record<string, "danger" | "warning" | "info" | "emerald"> = { par30: "danger", overdue_balance: "danger", delinquent_loans: "warning", my_cases: "warning", awaiting_approval: "info" };

function fmt(k: Kpi) {
  if (k.format === "usd") return fmtMoney(k.value, "USD");
  if (k.format === "money") return fmtMoney(k.value, k.currency ?? "USD");
  if (k.format === "percent") return `${Number(k.value).toFixed(2)} %`;
  return Number(k.value).toLocaleString("en-US");
}

export default function DashboardPage() {
  const { t, tr } = useAuth();
  const [data, setData] = useState<Summary | null>(null);
  const [currency, setCurrency] = useState("USD");
  const [err, setErr] = useState("");

  useEffect(() => {
    apiFetch<Summary>(`/dashboard/summary?currency=${currency}`).then((d) => { setData(d); setErr(""); }).catch((e) => setErr(e.message));
  }, [currency]);
  const p = data?.portfolio;
  const cur = p?.currency ?? currency;

  return (
    <div className="space-y-5">
      <PageHeader title={t.nav.dashboard} subtitle={tr("Key figures and recent activity")}
        action={p ? <Select className="w-28" value={currency} onChange={(e) => setCurrency(e.target.value)} aria-label={tr("Currency")}><option>USD</option><option>KHR</option></Select> : undefined} />
      {err && <Card className="p-4 text-sm text-rose-600">{err}</Card>}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {(data?.kpis ?? []).map((k) => {
          const card = <StatCard label={tr(k.label)} value={fmt(k)} icon={ICONS[k.key] ?? <Users className="size-4" />} accent={ACCENT[k.key] ?? "emerald"} />;
          return k.href ? <Link key={k.key} href={k.href} className="block">{card}</Link> : <div key={k.key}>{card}</div>;
        })}
      </div>

      {data?.role_panel && (
        <Section title={data.role_panel.title}>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {data.role_panel.kpis.map((k) => {
              const box = (
                <div className="h-full rounded-xl border border-border p-3 hover:bg-muted/40">
                  <div className="text-xs text-muted-foreground khmer-safe">{tr(k.label)}</div>
                  <div className="mt-1 text-xl font-semibold">{fmt(k)}</div>
                  {k.definition && <div className="mt-1 text-[11px] text-muted-foreground khmer-safe">{tr(k.definition)}</div>}
                </div>
              );
              return k.href ? <Link key={k.key} href={k.href} className="block">{box}</Link> : <div key={k.key}>{box}</div>;
            })}
          </div>
          <h3 className="mb-2 mt-4 text-sm font-semibold khmer-safe">{tr(data.role_panel.items_title)}</h3>
          <ul className="divide-y divide-border text-sm">
            {data.role_panel.items.map((it) => (
              <li key={it.id} className="flex items-center justify-between gap-2 py-2">
                <Link href={it.href} className="text-primary"><span className="font-mono text-xs">{it.reference}</span> · {it.borrower}</Link>
                <span className="flex items-center gap-2"><span className="font-mono text-xs">{fmtMoney(it.amount, it.currency)}</span><StatusBadge status={it.status} /></span>
              </li>
            ))}
            {data.role_panel.items.length === 0 && <li className="py-4 text-center text-xs text-muted-foreground">{t.common.empty}</li>}
          </ul>
        </Section>
      )}

      {p && (
        <>
          <Section title="Disbursed and collected, last 6 months" description={cur}>
            <TrendChart data={(data?.series ?? []).map((r) => ({ ...r, month: String(r.label).replace(/^[A-Z][a-z]{2}/, (m: string) => tr(m)) }))}
              series={[{ key: "disbursed", label: tr("Disbursed") }, { key: "collected", label: tr("Collected") }]} />
          </Section>
          <div className="grid gap-5 lg:grid-cols-2">
            {([["branches", "branch", "Portfolio by branch"], ["products", "product", "Portfolio by product"]] as const).map(([k, f, title]) => (
              <Section key={k} title={title} flush>
                <table className="w-full text-left text-sm">
                  <thead><tr className="border-b border-border text-xs text-muted-foreground khmer-safe"><th className="px-4 py-2">{tr(f === "branch" ? "Branch" : "Product")}</th>
                    <th className="px-4 py-2 text-right">{tr("Principal outstanding")}</th><th className="px-4 py-2 text-right">PAR30</th></tr></thead>
                  <tbody className="divide-y divide-border">
                    {p[k].map((r: any) => (
                      <tr key={r[f]}><td className="px-4 py-2 text-xs khmer-safe">{r[f]}</td><td className="px-4 py-2 text-right font-mono text-xs">{fmtMoney(r.principal, cur)}</td>
                        <td className={`px-4 py-2 text-right font-mono text-xs ${Number(r.par30_pct) > 5 ? "text-danger" : ""}`}>{Number(r.par30_pct).toFixed(2)} %</td></tr>
                    ))}
                    {p[k].length === 0 && <tr><td colSpan={3} className="py-6 text-center text-xs text-muted-foreground">{t.common.empty}</td></tr>}
                  </tbody>
                </table>
              </Section>
            ))}
          </div>
          <Card className="space-y-1 p-4 text-[11px] text-muted-foreground khmer-safe">
            <div className="font-semibold">{tr("Definitions")} · {tr("as of")} {fmtDateTime(p.as_of)}</div>
            {Object.entries(p.definitions ?? {}).map(([k, v]) => <div key={k}><b>{tr(k.replaceAll("_", " "))}</b>: {tr(String(v))}</div>)}
          </Card>
        </>
      )}

      <Card className="p-4">
        <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold">
          <Activity className="size-4 text-primary" /> {tr("Recent Activity")}
        </h2>
        <ul className="divide-y divide-border text-sm">
          {(data?.recent_activity ?? []).map((a, i) => (
            <li key={i} className="flex items-center justify-between py-2">
              <span><b className="font-medium">{tr(statusLabel(a.action))}</b> · {tr(entityLabel(a.entity_type))}</span>
              <span className="text-xs text-muted-foreground">{fmtDateTime(a.created_at)}</span>
            </li>
          ))}
          {data && data.recent_activity.length === 0 && <li className="py-6 text-center text-muted-foreground">{t.common.empty}</li>}
        </ul>
      </Card>
    </div>
  );
}

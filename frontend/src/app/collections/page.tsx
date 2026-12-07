"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
// PG-20 Collections: delinquency buckets and PAR, overdue cases with assignment, and the approval queues for
// waivers, refunds and loan modifications (FR-COLL-001..010, FR-PEN-004, FR-PAY-011, FR-RST-001..008).
import React, { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { AlertTriangle, Search, UserCheck } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { errorText, fmtDate, fmtDateTime, fmtMoney, statusLabel } from "@/lib/lms";
import { Button, Card, Input, Modal, PageHeader, Section, Select } from "@/components/ui";
import { Field, StatusBadge, Tabs } from "@/components/lms-ui";
import { Alert, Empty, TableHead } from "@/components/servicing";
import { ModificationTable, RefundTable, WaiverTable } from "@/components/lifecycle";

type TabKey = "overview" | "cases" | "waivers" | "refunds" | "modifications";
const td = "px-2 py-2";

function Overview() {
  const { tr } = useAuth();
  const [s, setS] = useState<any>(null);
  const [asOf, setAsOf] = useState("");
  const [err, setErr] = useState("");
  useEffect(() => { apiFetch<any>(`/collections/summary${asOf ? `?as_of=${asOf}` : ""}`).then((x) => { setS(x); setErr(""); }).catch((e) => setErr(errorText(e))); }, [asOf]);
  if (!s) return <Alert err={err} />;
  const ccys = Object.keys(s.buckets);
  return (
    <div className="space-y-5">
      <Alert err={err} />
      <div className="grid gap-4 sm:grid-cols-3">
        <Card className="p-4"><div className="text-xs text-muted-foreground khmer-safe">{tr("Open cases")}</div><div className="mt-1 text-2xl font-semibold">{s.open_cases}</div></Card>
        <Card className="p-4"><div className="text-xs text-muted-foreground khmer-safe">{tr("Assigned to me")}</div><div className="mt-1 text-2xl font-semibold">{s.my_cases}</div></Card>
        <Card className="p-4"><div className="text-xs text-muted-foreground khmer-safe">{tr("Promises due in 7 days")}</div><div className="mt-1 text-2xl font-semibold">{s.promises_due_7d}</div></Card>
      </div>
      <div className="flex items-center gap-2"><span className="text-xs text-muted-foreground khmer-safe">{tr("As of")}</span>
        <Input type="date" className="w-40" value={asOf || s.as_of} onChange={(e) => setAsOf(e.target.value)} /></div>
      {ccys.length === 0 && <Card className="p-6 text-center text-sm text-muted-foreground khmer-safe">{tr("No active loans")}</Card>}
      {ccys.map((c) => (
        <div key={c} className="grid gap-5 lg:grid-cols-2">
          <Section title={`${tr("Delinquency buckets")} · ${c}`} flush>
            <table className="w-full text-left text-sm">
              <TableHead cols={["Bucket", ["Loans", "r"], ["Principal outstanding", "r"]]} />
              <tbody className="divide-y divide-border">
                {s.buckets[c].map((b: any) => (
                  <tr key={b.bucket}><td className={`${td} text-xs font-medium`}>{tr(b.bucket === "CURRENT" ? "Current" : b.bucket)}</td>
                    <td className={`${td} text-right text-xs`}>{b.loans}</td><td className={`${td} text-right font-mono text-xs`}>{fmtMoney(b.outstanding, c)}</td></tr>
                ))}
              </tbody>
            </table>
          </Section>
          <Section title={`${tr("Portfolio at risk")} · ${c}`} flush>
            <table className="w-full text-left text-sm">
              <TableHead cols={["Measure", ["Principal at risk", "r"], ["Principal outstanding", "r"], ["PAR %", "r"]]} />
              <tbody className="divide-y divide-border">
                {s.par[c].map((p: any) => (
                  <tr key={p.threshold}><td className={`${td} text-xs font-medium`}>PAR{p.threshold}</td>
                    <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(p.at_risk, c)}</td><td className={`${td} text-right font-mono text-xs`}>{fmtMoney(p.outstanding, c)}</td>
                    <td className={`${td} text-right font-mono text-xs font-semibold ${Number(p.par_pct) > 5 ? "text-danger" : ""}`}>{Number(p.par_pct).toFixed(2)} %</td></tr>
                ))}
              </tbody>
            </table>
          </Section>
        </div>
      ))}
      <Card className="space-y-1 p-4 text-[11px] text-muted-foreground khmer-safe">
        <div><b>DPD</b>: {tr(s.definitions.dpd)}</div><div><b>PAR</b>: {tr(s.definitions.par)}</div>
      </Card>
    </div>
  );
}

function Cases() {
  const { tr, lang, can, user } = useAuth();
  const [rows, setRows] = useState<any[]>([]);
  const [status, setStatus] = useState("OPEN");
  const [bucket, setBucket] = useState("");
  const [q, setQ] = useState("");
  const [mine, setMine] = useState(false);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [officers, setOfficers] = useState<any[]>([]);
  const [assign, setAssign] = useState<any>(null);
  const load = useCallback(async () => {
    const sp = new URLSearchParams({ status });
    if (bucket) sp.set("bucket", bucket);
    if (q) sp.set("q", q);
    if (mine) sp.set("mine", "true");
    try { setRows(await apiFetch<any[]>(`/collections/cases?${sp}`)); setErr(""); } catch (e) { setErr(errorText(e)); }
  }, [status, bucket, q, mine]);
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [load]);
  useEffect(() => { if (can("collections", "update")) apiFetch<any[]>("/collections/officers").then(setOfficers).catch(() => setOfficers([])); }, [can]);
  const colloff = user?.role_code === "COLLOFF";
  return (
    <div className="space-y-4">
      <Alert err={err} msg={msg} />
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative"><Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input className="w-72 pl-9" placeholder="Loan, borrower, customer code or phone..." value={q} onChange={(e) => setQ(e.target.value)} /></div>
        <Select className="w-36" value={status} onChange={(e) => setStatus(e.target.value)}><option value="OPEN">{tr("Open")}</option><option value="CLOSED">{tr("Closed")}</option><option value="">{tr("All")}</option></Select>
        <Select className="w-36" value={bucket} onChange={(e) => setBucket(e.target.value)}><option value="">{tr("All buckets")}</option>{["1-30", "31-60", "61-90", ">90"].map((b) => <option key={b} value={b}>{b}</option>)}</Select>
        {!colloff && <label className="flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} />{tr("Assigned to me")}</label>}
      </div>
      <Card className="overflow-hidden"><div className="overflow-x-auto">
        <table className="w-full min-w-[1100px] text-left text-sm">
          <TableHead cols={["Loan", "Borrower", ["DPD", "r"], "Bucket", ["Amount overdue", "r"], ["Principal outstanding", "r"], "Last contact", "Promise", "Assigned to", ""]} />
          <tbody className="divide-y divide-border">
            {rows.map((c) => (
              <tr key={c.id} className="hover:bg-muted/40">
                <td className={`${td} font-mono text-xs`}><Link href={`/loans/${c.loan_id}`} className="font-semibold text-primary hover:underline">{c.account_no}</Link>
                  {c.escalation_level > 0 && <span className="ml-1 inline-flex items-center text-[11px] text-danger" title={tr("Escalation level")}><AlertTriangle className="size-3" />{c.escalation_level}</span>}</td>
                <td className={`${td} text-xs khmer-safe`}>{lang === "km" && c.borrower_name_km ? c.borrower_name_km : c.borrower_name_en}<div className="text-muted-foreground">{c.borrower_code} · {c.phone}</div></td>
                <td className={`${td} text-right text-xs font-semibold text-danger`}>{c.dpd}</td><td className={`${td} text-xs`}>{c.bucket}</td>
                <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(c.amount_overdue, c.currency)}</td>
                <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(c.principal_outstanding, c.currency)}</td>
                <td className={`${td} text-xs`}>{c.last_contact ? <>{fmtDateTime(c.last_contact.at)}<div><StatusBadge status={c.last_contact.outcome} /></div></> : "—"}</td>
                <td className={`${td} text-xs`}>{c.promise ? `${fmtMoney(c.promise.amount, c.currency)} · ${fmtDate(c.promise.date)}` : "—"}</td>
                <td className={`${td} text-xs`}>{c.assigned_name ?? <span className="text-warning">{tr("Unassigned")}</span>}{c.next_follow_up && <div className="text-muted-foreground">{tr("Follow up")} {fmtDate(c.next_follow_up)}</div>}</td>
                <td className={`${td} text-right`}>{c.status === "OPEN" && can("collections", "update") && officers.length > 0 &&
                  <Button size="sm" variant="outline" tooltip={tr("Assign")} onClick={() => setAssign({ c, user_id: c.assigned_to ?? officers[0].id, reason: "" })}><UserCheck className="size-3.5" /></Button>}</td>
              </tr>
            ))}
            {rows.length === 0 && <Empty cols={10} text="No overdue accounts" />}
          </tbody>
        </table>
      </div></Card>
      <Modal open={!!assign} onClose={() => setAssign(null)} title="Assign collector">
        {assign && (
          <div className="space-y-3">
            <p className="text-sm">{assign.c.account_no} · {assign.c.dpd} {tr("days past due")}</p>
            <Field label="Collector"><Select value={assign.user_id} onChange={(e) => setAssign({ ...assign, user_id: e.target.value })}>
              {officers.map((o) => <option key={o.id} value={o.id}>{o.name ?? o.username} · {o.role} · {o.open_cases} {tr("open cases")}</option>)}</Select></Field>
            <Field label="Reason"><Input value={assign.reason} onChange={(e) => setAssign({ ...assign, reason: e.target.value })} /></Field>
            {assign.err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{assign.err}</div>}
            <div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setAssign(null)}>{tr("Cancel")}</Button>
              <Button onClick={async () => {
                try { await apiFetch(`/collections/cases/${assign.c.id}/assign`, { method: "POST", body: JSON.stringify({ user_id: assign.user_id, reason: assign.reason || null }) }); setAssign(null); setMsg(tr("Collector assigned")); load(); }
                catch (e) { setAssign({ ...assign, err: errorText(e) }); }
              }}>{tr("Assign")}</Button></div>
          </div>
        )}
      </Modal>
    </div>
  );
}

function Queue({ kind }: { kind: "waivers" | "refunds" | "modifications" }) {
  const { tr } = useAuth();
  const [rows, setRows] = useState<any[]>([]);
  const [status, setStatus] = useState(kind === "refunds" ? "REQUESTED" : kind === "waivers" ? "PENDING" : "PENDING_APPROVAL");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const load = useCallback(() => apiFetch<any[]>(`/${kind}?status=${status}`).then((r) => { setRows(r); setErr(""); }).catch((e) => setErr(errorText(e))), [kind, status]);
  useEffect(() => { load(); }, [load]);
  const opts = kind === "waivers" ? ["PENDING", "APPROVED", "REJECTED"] : kind === "refunds" ? ["REQUESTED", "APPROVED", "PAID", "REJECTED"] : ["PENDING_APPROVAL", "APPROVED", "ACCEPTED", "EXECUTED", "REJECTED", "CANCELLED"];
  const done = (m: string) => { setMsg(m); setErr(""); load(); };
  return (
    <div className="space-y-4">
      <Alert err={err} msg={msg} />
      <Select className="w-52" value={status} onChange={(e) => setStatus(e.target.value)}>{opts.map((o) => <option key={o} value={o}>{tr(statusLabel(o))}</option>)}<option value="">{tr("All")}</option></Select>
      <Card className="overflow-hidden">
        {kind === "waivers" && <WaiverTable rows={rows} showLoan onChanged={done} onError={setErr} />}
        {kind === "refunds" && <RefundTable rows={rows} showLoan onChanged={done} onError={setErr} />}
        {kind === "modifications" && <ModificationTable rows={rows} showLoan onChanged={done} onError={setErr} />}
      </Card>
    </div>
  );
}

function CollectionsInner() {
  const { tr, can } = useAuth();
  const sp = useSearchParams();
  const router = useRouter();
  const tabs = ([
    { key: "overview", label: "Overview" }, { key: "cases", label: "Overdue accounts" },
    ...(can("charges", "view") ? [{ key: "waivers", label: "Waivers" }] : []),
    ...(can("settlements", "view") ? [{ key: "refunds", label: "Refunds" }] : []),
    ...(can("modifications", "view") ? [{ key: "modifications", label: "Rescheduling" }] : []),
  ] as { key: TabKey; label: string }[]);
  const tab = (sp.get("tab") as TabKey) || "overview";
  return (
    <div className="space-y-5">
      <PageHeader title={tr("Collections")} subtitle={tr("Overdue accounts, portfolio at risk and servicing approvals")} />
      <Tabs tabs={tabs} value={tab} onChange={(k) => router.replace(`/collections?tab=${k}`)} />
      {tab === "overview" && <Overview />}
      {tab === "cases" && <Cases />}
      {(tab === "waivers" || tab === "refunds" || tab === "modifications") && <Queue key={tab} kind={tab} />}
    </div>
  );
}

export default function CollectionsPage() {
  return <Suspense fallback={null}><CollectionsInner /></Suspense>;
}

"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
// Payment gateway (phase 7): payments received from wallet and bank providers, the unmatched queue (match to a loan or
// return to the payer), provider set-up with signed webhooks, a simulator for the TEST provider, settlement reconciliation.
import React, { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { KeyRound, Plus, Search, Send } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch, apiFetchPage, getApiBase } from "@/lib/api";
import { errorText, fmtDate, fmtDateTime, fmtMoney, idem, statusLabel } from "@/lib/lms";
import { Button, Card, Input, Modal, PageHeader, Section, Select } from "@/components/ui";
import { Field, ReasonModal, StatusBadge, Tabs } from "@/components/lms-ui";
import { Alert, Empty, TableHead, todayIso } from "@/components/servicing";

type TabKey = "payments" | "providers" | "settlements";
const td = "px-2 py-2";
const REASONS: Record<string, string> = {
  NO_REFERENCE: "No reference", NO_LOAN: "No loan with this reference", AMBIGUOUS: "Borrower has several active loans",
  LOAN_NOT_ACTIVE: "Loan is not active", CURRENCY_MISMATCH: "Currency differs from the loan", AUTO_POST_OFF: "Automatic posting is off",
  PERIOD_CLOSED: "Accounting period closed", INVALID_AMOUNT: "Invalid amount", DUPLICATE_REFERENCE: "Transaction already used",
};

function MatchModal({ p, onClose, onDone }: { p: any; onClose: () => void; onDone: (m: string) => void }) {
  const { tr } = useAuth();
  const [q, setQ] = useState(p.reference ?? "");
  const [opts, setOpts] = useState<any[]>([]);
  const [loan, setLoan] = useState<any>(null);
  const [note, setNote] = useState("");
  const [key] = useState(() => idem());
  const [err, setErr] = useState("");
  useEffect(() => {
    const t = setTimeout(() => {
      const sp = new URLSearchParams({ status: "ACTIVE", page_size: "8" });
      if (q) sp.set("q", q);
      apiFetchPage<any>(`/loans?${sp}`).then((r) => setOpts(r.data)).catch(() => setOpts([]));
    }, 250);
    return () => clearTimeout(t);
  }, [q]);
  return (
    <Modal open onClose={onClose} title="Match payment to a loan">
      <div className="space-y-3">
        <p className="text-sm">{p.provider_name} · {p.transaction_id} · <b>{fmtMoney(p.amount, p.currency)}</b> · {p.payer_name ?? "—"} · {tr("Reference")}: {p.reference ?? "—"}</p>
        <div className="relative"><Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input className="pl-9" placeholder="Loan account, borrower name or phone..." value={q} onChange={(e) => setQ(e.target.value)} /></div>
        <div className="max-h-60 divide-y divide-border overflow-y-auto rounded-lg border border-border">
          {opts.map((o) => (
            <button key={o.id} type="button" onClick={() => setLoan(o)}
              className={`flex w-full justify-between px-3 py-2 text-left text-sm hover:bg-muted/50 ${loan?.id === o.id ? "bg-accent" : ""}`}>
              <span className="font-mono text-xs">{o.account_no}</span><span className="text-xs khmer-safe">{o.borrower_name_en} · {o.borrower_code} · {o.currency}</span>
            </button>
          ))}
          {opts.length === 0 && <div className="p-3 text-center text-xs text-muted-foreground khmer-safe">{tr("No active loans found")}</div>}
        </div>
        <Field label="Note"><Input value={note} onChange={(e) => setNote(e.target.value)} /></Field>
        {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
        <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>{tr("Cancel")}</Button>
          <Button disabled={!loan} onClick={async () => {
            try {
              const r = await apiFetch<any>(`/gateway/payments/${p.id}/match`, { method: "POST", headers: key, body: JSON.stringify({ loan_id: loan.id, note: note || null }) });
              onDone(`${tr("Payment posted")} · ${tr("Receipt")} ${r.receipt_no}`);
            } catch (e) { setErr(errorText(e)); }
          }}>{tr("Post to this loan")}</Button></div>
      </div>
    </Modal>
  );
}

function Payments() {
  const { tr } = useAuth();
  const sp = useSearchParams();
  const [rows, setRows] = useState<any[]>([]);
  const [sum, setSum] = useState<any[]>([]);
  const [status, setStatus] = useState(sp.get("status") ?? "UNMATCHED");
  const [q, setQ] = useState("");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [match, setMatch] = useState<any>(null);
  const [ret, setRet] = useState<any>(null);
  const load = useCallback(() => {
    const p = new URLSearchParams();
    if (status) p.set("status", status);
    if (q) p.set("q", q);
    apiFetch<any[]>(`/gateway/payments?${p}`).then((r) => { setRows(r); setErr(""); }).catch((e) => setErr(errorText(e)));
    apiFetch<any[]>("/gateway/summary").then(setSum).catch(() => setSum([]));
  }, [status, q]);
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [load]);
  const un = sum.filter((s) => s.status === "UNMATCHED");
  const done = (m: string) => { setMsg(m); setMatch(null); setRet(null); load(); };
  return (
    <div className="space-y-4">
      <Alert err={err} msg={msg} />
      <div className="grid gap-4 sm:grid-cols-3">
        {["POSTED", "UNMATCHED", "PROVIDER_REVERSED"].map((s) => {
          const xs = sum.filter((x) => x.status === s);
          return (
            <Card key={s} className="p-4"><div className="text-xs text-muted-foreground khmer-safe">{tr(statusLabel(s))}</div>
              <div className="mt-1 text-2xl font-semibold">{xs.reduce((a, x) => a + x.count, 0)}</div>
              <div className="text-xs text-muted-foreground">{xs.map((x) => fmtMoney(x.amount, x.currency)).join(" · ") || "—"}</div></Card>
          );
        })}
      </div>
      {un.length > 0 && <div className="rounded-lg border border-warning/40 bg-warning-soft p-2 text-xs text-warning khmer-safe">{tr("Unmatched payments are not yet on any loan. Match each one to a loan, or record that it was returned to the payer.")}</div>}
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative"><Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input className="w-72 pl-9" placeholder="Transaction, reference or payer..." value={q} onChange={(e) => setQ(e.target.value)} /></div>
        <Select className="w-52" value={status} onChange={(e) => setStatus(e.target.value)}>
          {["UNMATCHED", "POSTED", "REFUNDED", "PROVIDER_REVERSED", "REVERSAL"].map((s) => <option key={s} value={s}>{tr(statusLabel(s))}</option>)}<option value="">{tr("All")}</option></Select>
      </div>
      <Card className="overflow-hidden"><div className="overflow-x-auto">
        <table className="w-full min-w-[1100px] text-left text-sm">
          <TableHead cols={["Received", "Provider", "Transaction", "Reference", "Payer", ["Amount", "r"], "Loan", "Status", ""]} />
          <tbody className="divide-y divide-border">
            {rows.map((p) => (
              <tr key={p.id} className="hover:bg-muted/40">
                <td className={`${td} text-xs`}>{fmtDateTime(p.paid_at)}</td>
                <td className={`${td} text-xs`}>{p.provider_name}</td>
                <td className={`${td} font-mono text-xs`}>{p.transaction_id}</td>
                <td className={`${td} font-mono text-xs`}>{p.reference ?? "—"}</td>
                <td className={`${td} text-xs`}>{p.payer_name ?? "—"}{p.payer_account && <div className="text-muted-foreground">{p.payer_account}</div>}</td>
                <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(p.amount, p.currency)}</td>
                <td className={`${td} text-xs`}>{p.loan_id ? <Link href={`/loans/${p.loan_id}`} className="font-mono text-primary hover:underline">{p.account_no}</Link> : "—"}
                  {p.receipt_no && <div className="text-muted-foreground">{p.receipt_no} · {tr(p.match_method === "AUTO" ? "Automatic" : "Manual")}</div>}</td>
                <td className={`${td} text-xs`}><StatusBadge status={p.status} />{p.unmatched_reason && p.status === "UNMATCHED" && <div className="mt-0.5 text-warning khmer-safe">{tr(REASONS[p.unmatched_reason] ?? p.unmatched_reason)}</div>}
                  {p.note && <div className="text-muted-foreground">{p.note}</div>}</td>
                <td className={`${td} space-x-1 text-right whitespace-nowrap`}>
                  {p.actions.includes("match") && <Button size="sm" onClick={() => setMatch(p)}>{tr("Match")}</Button>}
                  {p.actions.includes("return") && <Button size="sm" variant="outline" onClick={() => setRet(p)}>{tr("Refunded")}</Button>}
                </td>
              </tr>
            ))}
            {rows.length === 0 && <Empty cols={9} text="No gateway payments" />}
          </tbody>
        </table>
      </div></Card>
      {match && <MatchModal p={match} onClose={() => setMatch(null)} onDone={done} />}
      <ReasonModal open={!!ret} title="Payment returned to the payer" onClose={() => setRet(null)} onSubmit={async (reason) => {
        await apiFetch(`/gateway/payments/${ret.id}/return`, { method: "POST", body: JSON.stringify({ reason }) }); done(tr("Payment marked as returned"));
      }} />
    </div>
  );
}

function Providers() {
  const { tr, can } = useAuth();
  const [rows, setRows] = useState<any[]>([]);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [secret, setSecret] = useState<any>(null);
  const [add, setAdd] = useState<any>(null);
  const [sim, setSim] = useState<any>(null);
  const load = useCallback(() => apiFetch<any[]>("/gateway/providers").then(setRows).catch((e) => setErr(errorText(e))), []);
  useEffect(() => { load(); }, [load]);
  const manage = can("gateway", "manage");
  const patch = async (p: any, body: any) => { try { await apiFetch(`/gateway/providers/${p.id}`, { method: "PATCH", body: JSON.stringify(body) }); load(); } catch (e) { setErr(errorText(e)); } };
  return (
    <div className="space-y-4">
      <Alert err={err} msg={msg} />
      {manage && <div className="flex justify-end"><Button onClick={() => setAdd({ code: "", name: "", method: "WALLET", auto_post: true })}><Plus className="size-4" /> {tr("Add provider")}</Button></div>}
      <Card className="overflow-hidden"><div className="overflow-x-auto">
        <table className="w-full min-w-[900px] text-left text-sm">
          <TableHead cols={["Code", "Name", "Channel", "Webhook", "Automatic posting", "Enabled", "Last event", ""]} />
          <tbody className="divide-y divide-border">
            {rows.map((p) => (
              <tr key={p.id}>
                <td className={`${td} font-mono text-xs font-semibold`}>{p.code}{p.is_test && <span className="ml-1 rounded bg-warning-soft px-1 text-[10px] text-warning">TEST</span>}</td>
                <td className={`${td} text-xs`}>{p.name}</td><td className={`${td} text-xs`}>{tr(statusLabel(p.method))}</td>
                <td className={`${td} font-mono text-[11px] text-muted-foreground`}>{p.webhook_path}</td>
                <td className={td}><input type="checkbox" disabled={!manage} checked={p.auto_post} onChange={(e) => patch(p, { auto_post: e.target.checked })} /></td>
                <td className={td}><input type="checkbox" disabled={!manage} checked={p.enabled} onChange={(e) => patch(p, { enabled: e.target.checked })} /></td>
                <td className={`${td} text-xs`}>{p.last_event_at ? fmtDateTime(p.last_event_at) : "—"}</td>
                <td className={`${td} space-x-1 text-right whitespace-nowrap`}>
                  {p.is_test && can("gateway", "create") && <Button size="sm" variant="outline" onClick={() => setSim({ p, reference: "", amount: "", currency: "USD", payer_name: "" })}><Send className="size-3.5" /> {tr("Simulate payment")}</Button>}
                  {manage && <Button size="sm" variant="outline" tooltip={tr("New signing secret")} onClick={async () => {
                    if (!window.confirm(tr("Replace the signing secret? The provider must be given the new one."))) return;
                    try { setSecret(await apiFetch<any>(`/gateway/providers/${p.id}/rotate-secret`, { method: "POST", body: "{}" })); } catch (e) { setErr(errorText(e)); }
                  }}><KeyRound className="size-3.5" /></Button>}
                </td>
              </tr>
            ))}
            {rows.length === 0 && <Empty cols={8} text="No providers" />}
          </tbody>
        </table>
      </div></Card>
      <Section title="Webhook contract" description="Give each provider this contract with its signing secret.">
        <pre className="overflow-x-auto rounded-lg bg-muted p-3 text-[11px] leading-relaxed">{`POST ${getApiBase()}/gateway/webhooks/{CODE}
X-LMS-Timestamp: <unix seconds>
X-LMS-Signature: sha256=<hex HMAC-SHA256(secret, "<timestamp>.<raw body>")>

{"event_id": "...", "type": "payment.succeeded" | "payment.reversed", "transaction_id": "...",
 "reference": "<loan account number or customer code>", "amount": "25.00", "currency": "USD",
 "paid_at": "2026-12-06T09:30:00+07:00", "payer_name": "...", "payer_account": "..."}`}</pre>
      </Section>
      <Modal open={!!secret} onClose={() => setSecret(null)} title="Signing secret">
        {secret && <div className="space-y-3"><p className="text-sm khmer-safe">{tr("Copy this secret now; it is not shown again.")}</p>
          <pre className="overflow-x-auto rounded-lg bg-muted p-3 font-mono text-xs">{secret.secret}</pre>
          <div className="flex justify-end"><Button onClick={() => setSecret(null)}>{tr("Done")}</Button></div></div>}
      </Modal>
      <Modal open={!!add} onClose={() => setAdd(null)} title="Add provider">
        {add && <div className="space-y-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Code" required hint="Letters, digits and underscore"><Input value={add.code} onChange={(e) => setAdd({ ...add, code: e.target.value })} /></Field>
            <Field label="Name" required><Input value={add.name} onChange={(e) => setAdd({ ...add, name: e.target.value })} /></Field>
            <Field label="Channel"><Select value={add.method} onChange={(e) => setAdd({ ...add, method: e.target.value })}><option value="WALLET">{tr("Mobile wallet")}</option><option value="BANK_TRANSFER">{tr("Bank transfer")}</option></Select></Field>
            <label className="flex items-center gap-2 pt-5 text-sm khmer-safe"><input type="checkbox" checked={add.auto_post} onChange={(e) => setAdd({ ...add, auto_post: e.target.checked })} />{tr("Automatic posting")}</label>
          </div>
          {add.err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{add.err}</div>}
          <div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setAdd(null)}>{tr("Cancel")}</Button>
            <Button onClick={async () => {
              try { const r = await apiFetch<any>("/gateway/providers", { method: "POST", body: JSON.stringify({ code: add.code, name: add.name, method: add.method, auto_post: add.auto_post }) }); setAdd(null); setSecret(r); load(); }
              catch (e) { setAdd({ ...add, err: errorText(e) }); }
            }}>{tr("Save")}</Button></div>
        </div>}
      </Modal>
      <Modal open={!!sim} onClose={() => setSim(null)} title="Simulate payment">
        {sim && <div className="space-y-3">
          <p className="text-xs text-muted-foreground khmer-safe">{tr("Sends a signed test event through the same intake as the provider webhook. Not available in production.")}</p>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Reference" required hint="Loan account number or customer code"><Input value={sim.reference} onChange={(e) => setSim({ ...sim, reference: e.target.value })} /></Field>
            <Field label="Amount" required><Input type="number" step="0.01" value={sim.amount} onChange={(e) => setSim({ ...sim, amount: e.target.value })} /></Field>
            <Field label="Currency"><Select value={sim.currency} onChange={(e) => setSim({ ...sim, currency: e.target.value })}><option value="USD">USD</option><option value="KHR">KHR</option></Select></Field>
            <Field label="Payer name"><Input value={sim.payer_name} onChange={(e) => setSim({ ...sim, payer_name: e.target.value })} /></Field>
          </div>
          {sim.err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{sim.err}</div>}
          <div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setSim(null)}>{tr("Cancel")}</Button>
            <Button disabled={!sim.reference || !sim.amount} onClick={async () => {
              try {
                const r = await apiFetch<any>(`/gateway/providers/${sim.p.id}/simulate`, { method: "POST", body: JSON.stringify({ reference: sim.reference, amount: sim.amount, currency: sim.currency, payer_name: sim.payer_name || null }) });
                setSim(null); setMsg(`${tr(statusLabel(r.status))}${r.receipt_no ? ` · ${tr("Receipt")} ${r.receipt_no}` : ""}${r.unmatched_reason ? ` · ${tr(REASONS[r.unmatched_reason] ?? r.unmatched_reason)}` : ""}`); load();
              } catch (e) { setSim({ ...sim, err: errorText(e) }); }
            }}>{tr("Send")}</Button></div>
        </div>}
      </Modal>
    </div>
  );
}

function Settlements() {
  const { tr, can } = useAuth();
  const [rows, setRows] = useState<any[]>([]);
  const [provs, setProvs] = useState<any[]>([]);
  const [f, setF] = useState<any>({ provider_id: "", settlement_date: todayIso(), statement_reference: "", currency: "USD", fees: "0", lines: "", note: "" });
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [view, setView] = useState<any>(null);
  const load = useCallback(() => apiFetch<any[]>("/gateway/settlements").then(setRows).catch((e) => setErr(errorText(e))), []);
  useEffect(() => { load(); apiFetch<any[]>("/gateway/providers").then((p) => { setProvs(p); if (p[0]) setF((x: any) => ({ ...x, provider_id: x.provider_id || p[0].id })); }).catch(() => setProvs([])); }, [load]);
  return (
    <div className="space-y-4">
      <Alert err={err} msg={msg} />
      {can("gateway", "process") && (
        <Section title="Reconcile a settlement statement" description="Paste the provider's statement lines as: transaction id, amount (one per line).">
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Provider"><Select value={f.provider_id} onChange={(e) => setF({ ...f, provider_id: e.target.value })}>{provs.map((p) => <option key={p.id} value={p.id}>{p.code} · {p.name}</option>)}</Select></Field>
            <Field label="Settlement date"><Input type="date" value={f.settlement_date} onChange={(e) => setF({ ...f, settlement_date: e.target.value })} /></Field>
            <Field label="Statement reference" required><Input value={f.statement_reference} onChange={(e) => setF({ ...f, statement_reference: e.target.value })} /></Field>
            <Field label="Currency"><Select value={f.currency} onChange={(e) => setF({ ...f, currency: e.target.value })}><option value="USD">USD</option><option value="KHR">KHR</option></Select></Field>
            <Field label="Fees charged"><Input type="number" step="0.01" value={f.fees} onChange={(e) => setF({ ...f, fees: e.target.value })} /></Field>
            <Field label="Note"><Input value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} /></Field>
            <Field label="Statement lines" className="sm:col-span-3"><textarea className="min-h-28 w-full rounded-lg border border-input bg-background p-2 font-mono text-sm" value={f.lines} onChange={(e) => setF({ ...f, lines: e.target.value })} /></Field>
          </div>
          <div className="mt-3 flex justify-end"><Button disabled={!f.provider_id || !f.statement_reference || !f.lines.trim()} onClick={async () => {
            try {
              const lines = f.lines.split(/\r?\n/).map((l: string) => l.trim()).filter(Boolean).map((l: string) => { const [tx, amt] = l.split(/[,;\t ]+/); return { transaction_id: tx, amount: amt }; });
              const r = await apiFetch<any>("/gateway/settlements", { method: "POST", body: JSON.stringify({ ...f, lines, note: f.note || null }) });
              setMsg(r.status === "MATCHED" ? tr("Statement matches the payments received") : tr("Differences found")); setErr(""); setView(r); setF({ ...f, lines: "", statement_reference: "" }); load();
            } catch (e) { setErr(errorText(e)); }
          }}>{tr("Reconcile")}</Button></div>
        </Section>
      )}
      <Card className="overflow-hidden"><div className="overflow-x-auto">
        <table className="w-full min-w-[900px] text-left text-sm">
          <TableHead cols={["Number", "Provider", "Date", "Statement", ["Gross", "r"], ["Fees", "r"], ["Net", "r"], ["Received in system", "r"], "Status"]} />
          <tbody className="divide-y divide-border">
            {rows.map((s) => (
              <tr key={s.id} className="cursor-pointer hover:bg-muted/40" onClick={() => setView(s)}>
                <td className={`${td} font-mono text-xs text-primary`}>{s.number}</td><td className={`${td} text-xs`}>{s.provider}</td><td className={`${td} text-xs`}>{fmtDate(s.settlement_date)}</td>
                <td className={`${td} text-xs`}>{s.statement_reference}</td>
                <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(s.gross, s.currency)}</td><td className={`${td} text-right font-mono text-xs`}>{fmtMoney(s.fees, s.currency)}</td>
                <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(s.net, s.currency)}</td><td className={`${td} text-right font-mono text-xs`}>{fmtMoney(s.system_total, s.currency)}</td>
                <td className={td}><StatusBadge status={s.status} /></td>
              </tr>
            ))}
            {rows.length === 0 && <Empty cols={9} text="No settlements reconciled" />}
          </tbody>
        </table>
      </div></Card>
      <Modal open={!!view} onClose={() => setView(null)} title={view ? `${tr("Settlement")} ${view.number}` : ""}>
        {view && <div className="space-y-3 text-sm">
          <p>{view.provider} · {fmtDate(view.settlement_date)} · {view.statement_reference} · <StatusBadge status={view.status} /> · {tr("Matched")}: {view.matched}</p>
          {[["Received but not in the statement", view.missing_in_statement], ["In the statement but never received", view.missing_in_system]].map(([label, xs]: any) => (
            <div key={label}><div className="text-xs font-semibold khmer-safe">{tr(label)}</div>
              {xs.length === 0 ? <div className="text-xs text-muted-foreground">—</div> : xs.map((x: any) => <div key={x.transaction_id} className="font-mono text-xs">{x.transaction_id} · {fmtMoney(x.amount, view.currency)}{x.status ? ` · ${tr(statusLabel(x.status))}` : ""}</div>)}</div>
          ))}
          <div><div className="text-xs font-semibold khmer-safe">{tr("Amount differences")}</div>
            {view.amount_differences.length === 0 ? <div className="text-xs text-muted-foreground">—</div> : view.amount_differences.map((x: any) => <div key={x.transaction_id} className="font-mono text-xs">{x.transaction_id} · {tr("Statement")} {fmtMoney(x.statement, view.currency)} · {tr("System")} {fmtMoney(x.system, view.currency)}</div>)}</div>
        </div>}
      </Modal>
    </div>
  );
}

function GatewayInner() {
  const { tr } = useAuth();
  const sp = useSearchParams();
  const router = useRouter();
  const tab = (sp.get("tab") as TabKey) || "payments";
  const tabs: { key: TabKey; label: string }[] = [{ key: "payments", label: "Payments received" }, { key: "providers", label: "Providers" }, { key: "settlements", label: "Settlement reconciliation" }];
  return (
    <div className="space-y-5">
      <PageHeader title={tr("Payment gateway")} subtitle={tr("Wallet and bank payments received online, matched to loans and reconciled with provider statements")} />
      <Tabs tabs={tabs} value={tab} onChange={(k) => router.replace(`/gateway?tab=${k}`)} />
      {tab === "payments" && <Payments />}
      {tab === "providers" && <Providers />}
      {tab === "settlements" && <Settlements />}
    </div>
  );
}

export default function GatewayPage() {
  return <Suspense fallback={null}><GatewayInner /></Suspense>;
}

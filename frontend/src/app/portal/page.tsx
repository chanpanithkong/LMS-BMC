"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
// Borrower self-service portal (phase 7): sign in with the registered mobile number and a one-time SMS code, then see
// loans, repayment schedule, payments with receipts, and statements. Read-only; the portal session lives in this tab only.
import React, { useCallback, useEffect, useState } from "react";
import { ArrowLeft, Download, Landmark, LogOut, Phone, ShieldCheck } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { ApiError, getApiBase } from "@/lib/api";
import { errorText, fmtDate, fmtMoney, statusLabel } from "@/lib/lms";
import { Button, Card, Input, Section } from "@/components/ui";
import { Field, KV, StatusBadge } from "@/components/lms-ui";
import { Alert, Empty, TableHead } from "@/components/servicing";

const KEY = "portal.token";
const td = "px-2 py-2";

async function portalFetch<T = any>(path: string, init: RequestInit = {}, raw = false): Promise<T> {
  const token = typeof window !== "undefined" ? sessionStorage.getItem(KEY) : null;
  const headers = new Headers(init.headers || {});
  if (!headers.has("Content-Type") && init.body) headers.set("Content-Type", "application/json");
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let res: Response;
  try { res = await fetch(`${getApiBase()}${path}`, { ...init, headers }); }
  catch { throw new ApiError(0, "ERR_NETWORK", "Cannot reach the server"); }
  if (res.status === 401 && token) { sessionStorage.removeItem(KEY); window.dispatchEvent(new Event("portal-signed-out")); }
  if (raw && res.ok) return (await res.blob()) as unknown as T;
  const json = await res.json().catch(() => ({}));
  if (!res.ok) {
    const e = json?.error ?? {};
    const lang = localStorage.getItem("app.lang");
    throw new ApiError(res.status, e.code ?? "ERR_API", (lang === "km" && e.message_km) || e.message || `Request failed (${res.status})`, e.details);
  }
  return json.data as T;
}

async function openPdf(path: string, name: string) {
  const blob = await portalFetch<Blob>(path, {}, true);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

function SignIn({ onIn }: { onIn: () => void }) {
  const { tr } = useAuth();
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState<any>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <Card className="mx-auto w-full max-w-md p-6">
      <div className="mb-5 flex items-center gap-3">
        <span className="grid size-10 place-items-center rounded-xl bg-accent text-primary"><ShieldCheck className="size-5" /></span>
        <div><h1 className="text-lg font-semibold khmer-safe">{tr("Borrower portal")}</h1>
          <p className="text-xs text-muted-foreground khmer-safe">{tr("Sign in with your registered mobile number")}</p></div>
      </div>
      <div className="space-y-3">
        <Alert err={err} msg={sent ? tr("If this phone is registered for the portal, a sign-in code has been sent by SMS.") : ""} />
        <Field label="Mobile number"><Input inputMode="tel" placeholder="012 345 678" value={phone} disabled={!!sent} onChange={(e) => setPhone(e.target.value)} /></Field>
        {!sent ? (
          <Button className="w-full" disabled={busy || phone.replace(/\D/g, "").length < 8} onClick={async () => {
            setBusy(true); setErr("");
            try { setSent(await portalFetch("/portal/auth/request-otp", { method: "POST", body: JSON.stringify({ phone, lang: localStorage.getItem("app.lang") ?? undefined }) })); }
            catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
          }}><Phone className="size-4" /> {tr("Send code")}</Button>
        ) : (
          <>
            <Field label="Code from SMS" hint={sent.dev_code ? `${tr("Test system")}: ${sent.dev_code}` : undefined}>
              <Input inputMode="numeric" maxLength={6} value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} /></Field>
            <Button className="w-full" disabled={busy || code.length !== 6} onClick={async () => {
              setBusy(true); setErr("");
              try {
                const r = await portalFetch<any>("/portal/auth/verify", { method: "POST", body: JSON.stringify({ phone, code }) });
                sessionStorage.setItem(KEY, r.access_token); onIn();
              } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
            }}>{tr("Sign in")}</Button>
            <button type="button" className="w-full text-center text-xs text-primary hover:underline khmer-safe" onClick={() => { setSent(null); setCode(""); }}>{tr("Use another number or send a new code")}</button>
          </>
        )}
      </div>
    </Card>
  );
}

function LoanView({ id, onBack }: { id: string; onBack: () => void }) {
  const { tr } = useAuth();
  const [l, setL] = useState<any>(null);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [st, setSt] = useState<any>(null);
  const [err, setErr] = useState("");
  useEffect(() => { portalFetch(`/portal/loans/${id}`).then(setL).catch((e) => setErr(errorText(e))); }, [id]);
  if (!l) return <Alert err={err} />;
  const c = l.currency;
  const b = l.balances ?? {};
  const q = () => { const p = new URLSearchParams(); if (from) p.set("date_from", from); if (to) p.set("date_to", to); return p; };
  return (
    <div className="space-y-5">
      <Button variant="outline" size="sm" onClick={onBack}><ArrowLeft className="size-4" /> {tr("My loans")}</Button>
      <Alert err={err} />
      <div className="flex flex-wrap items-center gap-3"><h2 className="font-mono text-xl font-semibold">{l.account_no}</h2><StatusBadge status={l.status} /></div>
      <div className="grid gap-5 lg:grid-cols-2">
        <Section title="Loan">
          <KV single rows={[["Amount borrowed", fmtMoney(l.principal, c)], ["Interest rate", `${l.rate} % ${tr(statusLabel(l.rate_unit))}`], ["Term", `${l.term}`],
            ["Repayment frequency", tr(statusLabel(l.frequency))], ["Disbursed on", fmtDate(l.disbursement_date)], ["Final due date", fmtDate(l.maturity_date)]]} />
        </Section>
        <Section title="Balances today">
          <KV single rows={[["Principal outstanding", fmtMoney(b.principal_outstanding, c)], ["Amount overdue", <span key="o" className={Number(b.amount_overdue) > 0 ? "text-danger" : ""}>{fmtMoney(b.amount_overdue, c)}</span>],
            ["Due today", fmtMoney(b.total_due, c)], ["Days past due", b.dpd ?? 0],
            ["Next installment", b.next_installment ? `${fmtDate(b.next_installment.due_date)} · ${fmtMoney(b.next_installment.amount, c)}` : "—"], ["Credit held", fmtMoney(b.unapplied, c)]]} />
        </Section>
      </div>
      <Section title="Repayment schedule" flush>
        <div className="overflow-x-auto"><table className="w-full min-w-[700px] text-left text-sm">
          <TableHead cols={["No.", "Due date", ["Principal", "r"], ["Interest", "r"], ["Fees and penalties", "r"], ["Installment", "r"], ["Still to pay", "r"], "Status"]} />
          <tbody className="divide-y divide-border">
            {l.installments.map((i: any) => (
              <tr key={i.no}><td className={`${td} text-xs`}>{i.no}</td><td className={`${td} text-xs`}>{fmtDate(i.payment_due_date)}</td>
                <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(i.principal, c)}</td><td className={`${td} text-right font-mono text-xs`}>{fmtMoney(i.interest, c)}</td>
                <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(Number(i.fee) + Number(i.penalty), c)}</td><td className={`${td} text-right font-mono text-xs`}>{fmtMoney(i.total, c)}</td>
                <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(i.total_unpaid, c)}</td><td className={td}><StatusBadge status={i.status} /></td></tr>
            ))}
          </tbody>
        </table></div>
      </Section>
      <Section title="Payments" flush>
        <table className="w-full text-left text-sm">
          <TableHead cols={["Receipt", "Date", "Method", ["Amount", "r"], "Status", ""]} />
          <tbody className="divide-y divide-border">
            {l.repayments.map((r: any) => (
              <tr key={r.id}><td className={`${td} font-mono text-xs`}>{r.receipt_no}</td><td className={`${td} text-xs`}>{fmtDate(r.value_date)}</td>
                <td className={`${td} text-xs`}>{tr(statusLabel(r.method))}</td><td className={`${td} text-right font-mono text-xs`}>{fmtMoney(r.amount, r.currency)}</td>
                <td className={td}><StatusBadge status={r.status} /></td>
                <td className={`${td} text-right`}><Button size="sm" variant="outline" tooltip={tr("Download receipt")} onClick={() => openPdf(`/portal/repayments/${r.id}/receipt`, `${r.receipt_no}.pdf`).catch((e) => setErr(errorText(e)))}><Download className="size-3.5" /></Button></td></tr>
            ))}
            {l.repayments.length === 0 && <Empty cols={6} text="No payments yet" />}
          </tbody>
        </table>
      </Section>
      <Section title="Statement">
        <div className="flex flex-wrap items-end gap-2">
          <Field label="From"><Input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></Field>
          <Field label="To"><Input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></Field>
          <Button variant="outline" onClick={() => portalFetch(`/portal/loans/${id}/statement?${q()}`).then(setSt).catch((e) => setErr(errorText(e)))}>{tr("Show")}</Button>
          <Button variant="outline" onClick={() => { const p = q(); p.set("format", "pdf"); openPdf(`/portal/loans/${id}/statement?${p}`, `statement-${l.account_no}.pdf`).catch((e) => setErr(errorText(e))); }}><Download className="size-4" /> PDF</Button>
        </div>
        {st && (
          <table className="mt-3 w-full text-left text-sm">
            <TableHead cols={["Date", "Transaction", "Reference", ["Amount", "r"], ["Total owed", "r"]]} />
            <tbody className="divide-y divide-border">
              {st.rows.map((r: any, i: number) => (
                <tr key={i}><td className={`${td} text-xs`}>{fmtDate(r.date)}</td><td className={`${td} text-xs khmer-safe`}>{tr(r.type)}</td><td className={`${td} font-mono text-xs`}>{r.reference ?? ""}</td>
                  <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(r.amount, c)}</td><td className={`${td} text-right font-mono text-xs`}>{fmtMoney(r.total_balance, c)}</td></tr>
              ))}
              {st.rows.length === 0 && <Empty cols={5} text="No transactions in this period" />}
            </tbody>
          </table>
        )}
      </Section>
    </div>
  );
}

export default function PortalPage() {
  const { tr, lang, setLang } = useAuth();
  const [me, setMe] = useState<any>(null);
  const [signedIn, setSignedIn] = useState(false);
  const [loan, setLoan] = useState("");
  const [err, setErr] = useState("");
  const load = useCallback(() => portalFetch("/portal/me").then((x) => { setMe(x); setSignedIn(true); }).catch((e) => { setSignedIn(false); if (!(e instanceof ApiError && e.status === 401)) setErr(errorText(e)); }), []);
  useEffect(() => {
    if (sessionStorage.getItem(KEY)) load();
    const out = () => { setSignedIn(false); setMe(null); setLoan(""); };
    window.addEventListener("portal-signed-out", out);
    return () => window.removeEventListener("portal-signed-out", out);
  }, [load]);
  return (
    <div className="min-h-screen bg-muted/30">
      <header className="border-b border-border bg-card">
        <div className="mx-auto flex max-w-5xl items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-center gap-2 font-semibold"><Landmark className="size-5 text-primary" /><span className="khmer-safe">{tr("Borrower portal")}</span></div>
          <div className="flex items-center gap-2">
            <Button size="sm" variant="outline" onClick={() => setLang(lang === "km" ? "en" : "km")}>{lang === "km" ? "English" : "ខ្មែរ"}</Button>
            {signedIn && <Button size="sm" variant="outline" onClick={async () => {
              try { await portalFetch("/portal/auth/logout", { method: "POST", body: "{}" }); } catch { /* ignore */ }
              sessionStorage.removeItem(KEY); setSignedIn(false); setMe(null); setLoan("");
            }}><LogOut className="size-4" /> {tr("Sign out")}</Button>}
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-5xl space-y-5 px-4 py-6">
        <Alert err={err} />
        {!signedIn && <div className="pt-10"><SignIn onIn={() => { setErr(""); load(); }} /></div>}
        {signedIn && me && !loan && (
          <>
            <div><h1 className="text-xl font-semibold khmer-safe">{lang === "km" && me.name_km ? me.name_km : me.name_en}</h1>
              <p className="text-sm text-muted-foreground">{me.customer_code} · {me.phone}{me.branch && <> · <span className="khmer-safe">{lang === "km" && me.branch.name_km ? me.branch.name_km : me.branch.name_en}</span> {me.branch.phone}</>}</p></div>
            <div className="grid gap-4 md:grid-cols-2">
              {me.loans.map((l: any) => (
                <Card key={l.id} interactive className="cursor-pointer p-4">
                  <button type="button" className="w-full text-left" onClick={() => setLoan(l.id)}>
                    <div className="flex items-center justify-between"><span className="font-mono font-semibold">{l.account_no}</span><StatusBadge status={l.status} /></div>
                    <div className="mt-3 grid grid-cols-2 gap-2 text-sm">
                      <div><div className="text-xs text-muted-foreground khmer-safe">{tr("Principal outstanding")}</div><div className="font-semibold">{fmtMoney(l.principal_outstanding, l.currency)}</div></div>
                      <div><div className="text-xs text-muted-foreground khmer-safe">{tr("Next payment")}</div><div className="font-semibold">{l.next_due_date ? `${fmtMoney(l.next_due_amount, l.currency)} · ${fmtDate(l.next_due_date)}` : "—"}</div></div>
                    </div>
                    {Number(l.amount_overdue) > 0 && <div className="mt-2 rounded-lg bg-danger-soft p-2 text-xs text-danger khmer-safe">{tr("Overdue")}: {fmtMoney(l.amount_overdue, l.currency)} · {l.dpd} {tr("days past due")}</div>}
                  </button>
                </Card>
              ))}
              {me.loans.length === 0 && <Card className="p-6 text-center text-sm text-muted-foreground khmer-safe">{tr("You have no loans to show")}</Card>}
            </div>
            <p className="text-xs text-muted-foreground khmer-safe">{tr("This portal is for viewing only. To pay or change anything, contact your branch.")}</p>
          </>
        )}
        {signedIn && loan && <LoanView id={loan} onBack={() => setLoan("")} />}
      </main>
    </div>
  );
}

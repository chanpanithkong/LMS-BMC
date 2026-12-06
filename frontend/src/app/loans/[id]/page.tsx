"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
// PG-09 Loan detail: approved terms, schedule, agreements (generate, execute, accept), security (FR-AGR-001..007).
import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, CheckCircle2, Download, FilePlus2, FileSignature, Lock, XCircle } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch, downloadFile } from "@/lib/api";
import { GENERATED_DOC_TYPES, LABELS, errorText, fmtDate, fmtDateTime, fmtMoney, statusLabel } from "@/lib/lms";
import { Badge, Button, Card, Input, Modal, Section, Select } from "@/components/ui";
import { Field, KV, ReasonModal, ScheduleTable, StatusBadge, Tabs } from "@/components/lms-ui";
import { LoanDisbursementPanel, LoanLedgerPanel, LoanServicingPanel } from "@/components/servicing";
import { LoanWriteOffPanel } from "@/components/writeoff";
import { LoanChargesPanel, LoanCollectionsPanel, LoanModificationsPanel, LoanSettlementPanel, LoanStatementPanel } from "@/components/lifecycle";

type TabKey = "servicing" | "disbursement" | "ledger" | "terms" | "documents" | "security" | "history" | "collections" | "charges" | "settlement" | "modifications" | "statement" | "writeoff";

export default function LoanDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { tr, lang, can } = useAuth();
  const [l, setL] = useState<any>(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [tab, setTab] = useState<TabKey | null>(null);
  const [gen, setGen] = useState({ doc_type: "", language: "BILINGUAL" });
  const [busy, setBusy] = useState(false);
  const [exec, setExec] = useState<any>(null);
  const [cancelOpen, setCancelOpen] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try {
      const x = await apiFetch<any>(`/loans/${id}`);
      setL(x); setErr("");
      setTab((t) => t ?? (x.status === "ACTIVE" || x.status.startsWith("CLOSED") ? "servicing" : ["ACCEPTED", "PENDING_DISBURSEMENT"].includes(x.status) ? "disbursement" : "documents"));
    } catch (e) { setErr(errorText(e)); }
  }, [id]);
  useEffect(() => { load(); }, [load]);

  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true); setErr(""); setMsg("");
    try { await fn(); await load(); setMsg(tr(ok)); } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  };

  if (err && !l) return (
    <Card className="p-8 text-center"><p className="text-sm text-muted-foreground">{err}</p>
      <Link href="/loans" className="mt-3 inline-block text-sm text-primary hover:underline">{tr("Back to loans")}</Link></Card>
  );
  if (!l) return <div className="p-8 text-center text-sm text-muted-foreground">{tr("Loading...")}</div>;

  const has = (x: string) => l.actions.includes(x);
  const serviced = l.status === "ACTIVE" || l.status === "WRITTEN_OFF" || l.status.startsWith("CLOSED");
  const docType = gen.doc_type || (l.status === "PENDING_ACCEPTANCE" ? "LOAN_AGREEMENT" : "REPAYMENT_SCHEDULE");
  const cur = l.currency;
  const sorted = [...l.documents].sort((x: any, y: any) => (x.doc_type + x.language).localeCompare(y.doc_type + y.language) || y.version_no - x.version_no);

  const submitExec = async () => {
    const fd = new FormData();
    fd.append("method", exec.method);
    fd.append("signed_on", exec.signed_on);
    fd.append("signatories", JSON.stringify(exec.signatories.filter((s: any) => s.name.trim())));
    const file = fileRef.current?.files?.[0];
    if (exec.method === "WET" && file) fd.append("file", file);
    try {
      await apiFetch(`/loans/${id}/documents/${exec.doc.id}/execute`, { method: "POST", body: fd });
      setExec(null); await load(); setMsg(tr("Signed copy recorded"));
    } catch (e) { setExec((x: any) => ({ ...x, err: errorText(e) })); }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link href="/loans" className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-primary"><ArrowLeft className="size-3.5" /> {tr("Loans")}</Link>
          <h1 className="mt-1 flex flex-wrap items-center gap-2 text-xl font-semibold"><span className="font-mono">{l.account_no}</span><StatusBadge status={l.status} />
            <Badge tone="slate">{tr("Terms version")} {l.terms_version}</Badge></h1>
          <p className="mt-1 text-sm text-muted-foreground khmer-safe">
            <Link href={`/borrowers/${l.borrower_id}`} className="text-primary hover:underline">{l.borrower_code} · {lang === "km" && l.borrower_name_km ? l.borrower_name_km : l.borrower_name_en}</Link>
            {" · "}<Link href={`/applications/${l.application_id}`} className="font-mono text-primary hover:underline">{l.application_reference}</Link>
            {" · "}{l.product_code} · {fmtMoney(l.principal, cur)} · {l.branch_code}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {has("accept_terms") && <Button disabled={busy} onClick={() => act(() => apiFetch(`/loans/${id}/accept-terms`, { method: "POST" }), "Terms accepted")}><CheckCircle2 className="size-4" /> {tr("Accept terms")}</Button>}
          {has("cancel") && <Button variant="danger" disabled={busy} onClick={() => setCancelOpen(true)}><XCircle className="size-4" /> {tr("Cancel loan")}</Button>}
        </div>
      </div>
      {err && <div className="rounded-lg bg-danger-soft p-2 text-sm text-danger">{err}</div>}
      {msg && <div className="rounded-lg bg-success-soft p-2 text-sm text-success">{msg}</div>}
      {l.status === "PENDING_ACCEPTANCE" && !l.executed_agreement_id && (
        <div className="rounded-lg border border-info/40 bg-info-soft p-2 text-xs khmer-safe">{tr("Generate the loan agreement, have it signed, and record the signed copy before accepting the terms.")}</div>
      )}

      <Tabs tabs={[
        ...(serviced ? [{ key: "servicing" as TabKey, label: "Repayments and balances" }] : []),
        ...(serviced && can("collections", "view") ? [{ key: "collections" as TabKey, label: "Collections" }] : []),
        ...(serviced && can("charges", "view") ? [{ key: "charges" as TabKey, label: "Fees and penalties" }] : []),
        ...(serviced ? [{ key: "settlement" as TabKey, label: "Settlement and closure" }] : []),
        ...(serviced ? [{ key: "modifications" as TabKey, label: "Rescheduling" }] : []),
        ...(serviced ? [{ key: "statement" as TabKey, label: "Statement" }] : []),
        ...((l.status === "ACTIVE" || l.status === "WRITTEN_OFF") && can("writeoffs", "view") ? [{ key: "writeoff" as TabKey, label: "Write-off and recovery" }] : []),
        ...(["ACCEPTED", "PENDING_DISBURSEMENT"].includes(l.status) || serviced ? [{ key: "disbursement" as TabKey, label: "Disbursement" }] : []),
        ...(serviced ? [{ key: "ledger" as TabKey, label: "Ledger" }] : []),
        { key: "documents", label: "Agreements and documents", count: l.documents.length }, { key: "terms", label: "Terms and schedule" },
        { key: "security", label: "Collateral and guarantors", count: l.collateral.length + l.guarantors.length }, { key: "history", label: "History" }]}
        value={tab ?? "documents"} onChange={setTab} />

      {tab === "servicing" && <LoanServicingPanel loan={l} />}
      {tab === "disbursement" && <LoanDisbursementPanel loan={l} onChanged={load} />}
      {tab === "ledger" && <LoanLedgerPanel loanId={l.id} />}
      {tab === "collections" && <LoanCollectionsPanel loan={l} />}
      {tab === "charges" && <LoanChargesPanel loan={l} />}
      {tab === "settlement" && <LoanSettlementPanel loan={l} onChanged={load} />}
      {tab === "modifications" && <LoanModificationsPanel loan={l} onChanged={load} />}
      {tab === "statement" && <LoanStatementPanel loan={l} />}
      {tab === "writeoff" && <LoanWriteOffPanel loan={l} onChanged={load} />}

      {tab === "terms" && (
        <div className="space-y-5">
          <Section title="Approved terms">
            <KV rows={[
              ["Principal", fmtMoney(l.principal, cur)], ["Term", String(l.term)], ["Interest rate", `${Number(l.rate)} % ${tr(l.rate_unit === "MONTHLY" ? "per month" : "per year")}`],
              ["Interest method", tr(LABELS[l.interest_method] ?? l.interest_method)], ["Repayment method", tr(LABELS[l.amortisation] ?? l.amortisation)],
              ["Repayment frequency", tr(LABELS[l.frequency] ?? l.frequency)], ["Day count", l.day_count], ["Disbursement date", fmtDate(l.disbursement_date)],
              ["Installment", fmtMoney(l.regular_installment, cur)], ["Maturity", fmtDate(l.maturity_date)],
              ["Accepted", l.accepted_at ? `${l.accepted_by} · ${fmtDateTime(l.accepted_at)}` : "—"],
            ]} />
            {l.conditions.length > 0 && (
              <div className="mt-4">
                <div className="text-xs font-semibold text-muted-foreground khmer-safe">{tr("Approval conditions")}</div>
                <ul className="mt-1 space-y-1 text-sm">{l.conditions.map((c: any) => <li key={c.id} className="flex items-center gap-2 khmer-safe"><StatusBadge status={c.status} /> {c.text}</li>)}</ul>
              </div>
            )}
          </Section>
          <Section title="Repayment schedule" flush><ScheduleTable schedule={l.schedule} currency={cur} /></Section>
        </div>
      )}

      {tab === "documents" && (
        <div className="space-y-5">
          {has("generate") && (
            <Section title="Generate document" description="Documents are filled from the approved terms with the approved template">
              <div className="flex flex-wrap items-end gap-3">
                <Field label="Document"><Select className="w-64" value={docType} onChange={(e) => setGen({ ...gen, doc_type: e.target.value })}>
                  {GENERATED_DOC_TYPES.filter((d) => d !== "LOAN_AGREEMENT" || l.status === "PENDING_ACCEPTANCE").map((d) => <option key={d} value={d}>{tr(statusLabel(d))}</option>)}</Select></Field>
                <Field label="Language"><Select className="w-40" value={gen.language} onChange={(e) => setGen({ ...gen, language: e.target.value })}>
                  {["BILINGUAL", "KM", "EN"].map((x) => <option key={x} value={x}>{tr(statusLabel(x))}</option>)}</Select></Field>
                <Button disabled={busy} onClick={() => act(() => apiFetch(`/loans/${id}/documents`, { method: "POST", body: JSON.stringify({ ...gen, doc_type: docType }) }), "Document generated")}>
                  <FilePlus2 className="size-4" /> {tr("Generate")}
                </Button>
              </div>
            </Section>
          )}
          <Section title="Documents" flush>
            <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-sm">
              <thead><tr className="border-b border-border text-left text-xs text-muted-foreground khmer-safe">
                <th className="px-4 py-2">{tr("Document")}</th><th className="px-4 py-2">{tr("Version")}</th><th className="px-4 py-2">{tr("Generated")}</th>
                <th className="px-4 py-2">{tr("Signed")}</th><th className="px-4 py-2">{tr("Status")}</th><th className="px-4 py-2 text-right">{tr("Actions")}</th></tr></thead>
              <tbody className="divide-y divide-border">
                {sorted.map((d: any) => (
                  <tr key={d.id}>
                    <td className="px-4 py-2 khmer-safe">{tr(statusLabel(d.doc_type))} <span className="text-xs text-muted-foreground">· {tr(statusLabel(d.language))}</span></td>
                    <td className="px-4 py-2 text-xs">v{d.version_no} · {tr("template")} v{d.template_version} · {tr("terms")} v{d.terms_version}</td>
                    <td className="px-4 py-2 text-xs text-muted-foreground">{d.generated_by} · {fmtDateTime(d.created_at)}<div className="font-mono" title={d.sha256}>{d.sha256.slice(0, 16)}…</div></td>
                    <td className="px-4 py-2 text-xs">{d.executed ? <>
                      <span className="inline-flex items-center gap-1"><Lock className="size-3" />{tr(statusLabel(d.signing_method))} · {fmtDate(d.signed_on)}</span>
                      <div className="text-muted-foreground">{(d.signatories ?? []).map((s: any) => s.name).join(", ")}</div>
                      <div className="font-mono text-muted-foreground" title={d.executed_sha256}>{d.executed_sha256?.slice(0, 16)}…</div></> : "—"}</td>
                    <td className="px-4 py-2"><StatusBadge status={d.status} /></td>
                    <td className="px-4 py-2 text-right">
                      <div className="flex justify-end gap-1">
                        <Button size="sm" variant="outline" tooltip={tr("Download")} onClick={() => downloadFile(`/loans/${id}/documents/${d.id}/file`, `${l.account_no}-${d.doc_type.toLowerCase()}-v${d.version_no}.pdf`).catch((e) => setErr(errorText(e)))}><Download className="size-3.5" /></Button>
                        {d.executed && <Button size="sm" variant="outline" tooltip={tr("Download signed copy")} onClick={() => downloadFile(`/loans/${id}/documents/${d.id}/file?executed=true`, d.executed_file_name ?? `${l.account_no}-signed.pdf`).catch((e) => setErr(errorText(e)))}><FileSignature className="size-3.5" /></Button>}
                        {!d.executed && d.status === "GENERATED" && has("execute") && (
                          <Button size="sm" onClick={() => setExec({ doc: d, method: "WET", signed_on: new Date().toISOString().slice(0, 10), signatories: [{ name: l.borrower_name_en ?? "", role: "BORROWER" }, { name: "", role: "LENDER" }] })}>{tr("Record signing")}</Button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
                {sorted.length === 0 && <tr><td colSpan={6} className="py-6 text-center text-xs text-muted-foreground">{tr("No documents generated yet")}</td></tr>}
              </tbody>
            </table>
            </div>
          </Section>
        </div>
      )}

      {tab === "security" && (
        <div className="grid gap-5 lg:grid-cols-2">
          <Section title="Collateral">
            <ul className="divide-y divide-border text-sm">
              {l.collateral.map((c: any) => (
                <li key={c.link_id} className="flex justify-between py-2">
                  <span className="khmer-safe"><Link href={`/collateral/${c.asset_id}`} className="font-mono text-xs font-semibold text-primary hover:underline">{c.code}</Link> {tr(statusLabel(c.collateral_type))} · {c.identifier} · {fmtMoney(c.pledged_value, c.currency)}</span>
                  <StatusBadge status={c.status} />
                </li>
              ))}
              {l.collateral.length === 0 && <li className="py-4 text-center text-xs text-muted-foreground">{tr("No collateral linked")}</li>}
            </ul>
          </Section>
          <Section title="Guarantors">
            <ul className="divide-y divide-border text-sm">
              {l.guarantors.map((g: any) => (
                <li key={g.link_id} className="flex justify-between py-2"><span className="khmer-safe">{g.name_en} · {g.relationship}{g.amount ? ` · ${fmtMoney(g.amount, cur)}` : ""}</span><StatusBadge status={g.status} /></li>
              ))}
              {l.guarantors.length === 0 && <li className="py-4 text-center text-xs text-muted-foreground">{tr("No guarantors")}</li>}
            </ul>
          </Section>
        </div>
      )}

      {tab === "history" && (
        <Section title="Status history">
          <ol className="space-y-1.5 text-xs">
            {[...l.status_history].reverse().map((h: any, i: number) => (
              <li key={i} className="flex flex-wrap items-center gap-2"><span className="text-muted-foreground">{fmtDateTime(h.at)}</span><StatusBadge status={h.to_status} /><span className="khmer-safe">{h.by}{h.reason ? ` · ${h.reason}` : ""}</span></li>
            ))}
          </ol>
        </Section>
      )}

      <ReasonModal open={cancelOpen} title="Cancel loan" label="Reason (for example, the borrower declined the terms)" danger confirm="Cancel loan" onClose={() => setCancelOpen(false)}
        onSubmit={async (reason) => { await apiFetch(`/loans/${id}/cancel`, { method: "POST", body: JSON.stringify({ reason }) }); await load(); }} />

      <Modal open={!!exec} onClose={() => setExec(null)} title="Record signing" maxWidth="max-w-2xl">
        {exec && (
          <div className="space-y-3">
            <p className="text-sm khmer-safe">{tr(statusLabel(exec.doc.doc_type))} v{exec.doc.version_no} · {tr(statusLabel(exec.doc.language))}</p>
            <div className="grid gap-3 md:grid-cols-2">
              <Field label="Signing method"><Select value={exec.method} onChange={(e) => setExec({ ...exec, method: e.target.value })}>
                <option value="WET">{tr("Wet signature")}</option><option value="ELECTRONIC">{tr("Electronic acknowledgement")}</option></Select></Field>
              <Field label="Signing date" required><Input type="date" value={exec.signed_on} onChange={(e) => setExec({ ...exec, signed_on: e.target.value })} /></Field>
            </div>
            <div className="space-y-2">
              <div className="text-xs font-semibold text-muted-foreground khmer-safe">{tr("Signatories")}</div>
              {exec.signatories.map((s: any, i: number) => (
                <div key={i} className="flex gap-2">
                  <Input value={s.name} placeholder={tr("Name")} onChange={(e) => setExec({ ...exec, signatories: exec.signatories.map((x: any, j: number) => (j === i ? { ...x, name: e.target.value } : x)) })} />
                  <Select className="w-40" value={s.role} onChange={(e) => setExec({ ...exec, signatories: exec.signatories.map((x: any, j: number) => (j === i ? { ...x, role: e.target.value } : x)) })}>
                    {["BORROWER", "CO_BORROWER", "GUARANTOR", "LENDER", "WITNESS"].map((r) => <option key={r} value={r}>{tr(r.charAt(0) + r.slice(1).toLowerCase().replace("_", "-"))}</option>)}
                  </Select>
                </div>
              ))}
              <Button size="sm" variant="ghost" onClick={() => setExec({ ...exec, signatories: [...exec.signatories, { name: "", role: "WITNESS" }] })}>+ {tr("Add signatory")}</Button>
            </div>
            {exec.method === "WET" ? (
              <Field label="Signed copy (PDF, JPG or PNG)" required><input ref={fileRef} type="file" accept=".pdf,.jpg,.jpeg,.png" className="text-sm" /></Field>
            ) : (
              <p className="text-xs text-muted-foreground khmer-safe">{tr("The generated PDF is kept as the executed version.")}</p>
            )}
            <p className="text-[11px] text-muted-foreground khmer-safe">{tr("Once recorded, the signed copy is locked and cannot be replaced.")}</p>
            {exec.err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{exec.err}</div>}
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setExec(null)}>{tr("Cancel")}</Button>
              <Button onClick={submitExec}><Lock className="size-4" /> {tr("Record signing")}</Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}

"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
// PG-06/PG-07 Application detail: workflow, documents, security, credit assessment, decision, versions
// (FR-APP-002..011, FR-CRA-001..012, FR-CLT-004, FR-CLT-009).
import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { AlertTriangle, ArrowLeft, Calculator, CheckCircle2, FileText, Gavel, Link2, Plus, Send, Trash2, Upload, XCircle } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch, apiFetchPage } from "@/lib/api";
import { LABELS, errorText, fmtDate, fmtDateTime, fmtMoney, statusLabel } from "@/lib/lms";
import { Badge, Button, Card, Input, Modal, Section, Select } from "@/components/ui";
import { Field, KV, ReasonModal, ScheduleTable, StatusBadge, Tabs } from "@/components/lms-ui";

type TabKey = "overview" | "documents" | "security" | "assessment" | "decision" | "history";
const GRADES = ["A", "B", "C", "D", "E"];

export default function ApplicationDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { tr, can, lang } = useAuth();
  const [a, setA] = useState<any>(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [tab, setTab] = useState<TabKey>("overview");
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<any>(null);
  const [reasonFor, setReasonFor] = useState<null | "request_documents" | "withdraw">(null);
  const [modal, setModal] = useState<null | "edit" | "waive" | "upload" | "collateral" | "guarantor" | "comment" | "exception" | "justify">(null);
  const [mErr, setMErr] = useState("");
  const [f, setF] = useState<Record<string, any>>({});
  const fileRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try { setA(await apiFetch(`/loan-applications/${id}`)); setErr(""); } catch (e) { setErr(errorText(e)); }
  }, [id]);
  useEffect(() => { load(); }, [load]);

  const act = async (fn: () => Promise<unknown>, ok?: string) => {
    setBusy(true); setErr(""); setMsg("");
    try {
      const r: any = await fn();
      if (r && r.id === id) setA(r); else await load();
      if (ok) setMsg(tr(ok));
      return true;
    } catch (e) { setErr(errorText(e)); return false; } finally { setBusy(false); }
  };
  const post = (path: string, body?: unknown) => apiFetch(`/loan-applications/${id}${path}`, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });
  const runModal = async (fn: () => Promise<unknown>) => {
    setMErr("");
    try { await fn(); setModal(null); setF({}); await load(); } catch (e) { setMErr(errorText(e)); }
  };
  const ff = (k: string) => (f[k] ?? "") as string;
  const setFf = (k: string, v: any) => setF((x) => ({ ...x, [k]: v }));

  if (err && !a) return (
    <Card className="p-8 text-center">
      <p className="text-sm text-muted-foreground">{err}</p>
      <Link href="/applications" className="mt-3 inline-block text-sm text-primary hover:underline">{tr("Back to applications")}</Link>
    </Card>
  );
  if (!a) return <div className="p-8 text-center text-sm text-muted-foreground">{tr("Loading...")}</div>;

  const has = (x: string) => a.actions.includes(x);
  const cur = a.currency;
  const bname = lang === "km" && a.borrower?.name_km ? a.borrower.name_km : a.borrower?.name_en;
  const pname = lang === "km" && a.product_name_km ? a.product_name_km : a.product_name_en;
  const latest = a.assessments.length ? a.assessments[a.assessments.length - 1] : null;
  const draftAssessment = a.assessments.find((x: any) => x.status === "DRAFT");
  const pendingExc = a.exceptions.filter((e: any) => e.status !== "APPROVED").length;
  const prelim = a.preliminary && Object.keys(a.preliminary).length ? a.preliminary : null;
  const afford = preview?.affordability ?? prelim ?? (a.versions.length ? a.versions[a.versions.length - 1].snapshot.affordability : null);

  const tabs: { key: TabKey; label: string; count?: number }[] = [
    { key: "overview", label: "Overview" },
    { key: "documents", label: "Documents", count: a.missing_documents.length },
    { key: "security", label: "Collateral and guarantors", count: a.collateral.length + a.guarantors.length },
  ];
  if (can("assessments", "view") || can("approvals", "view")) tabs.push({ key: "assessment", label: "Credit assessment" });
  tabs.push({ key: "decision", label: "Approval", count: pendingExc });
  tabs.push({ key: "history", label: "Versions and history", count: a.versions.length });

  const openEdit = () => {
    setF({ amount: a.amount, term: String(a.term), rate: a.rate, frequency: a.frequency, amortisation: a.amortisation, purpose: a.purpose,
      expected_disbursement_date: a.expected_disbursement_date, first_due_date: a.first_due_date ?? "", monthly_income: a.monthly_income,
      monthly_expenses: a.monthly_expenses, existing_installments: a.existing_installments });
    setMErr(""); setModal("edit");
  };
  const openAssessment = () => {
    const s = draftAssessment ?? latest;
    setF({
      monthly_income: s?.monthly_income ?? a.monthly_income, monthly_expenses: s?.monthly_expenses ?? a.monthly_expenses,
      existing_installments: s?.existing_installments ?? a.existing_installments, evidence: s?.evidence ?? "", risk_grade: s?.risk_grade ?? "",
      recommendation: s?.recommendation ?? "", recommended_amount: s?.recommended_amount ?? "", rationale: s?.rationale ?? "",
      checklist: s?.checklist?.length ? s.checklist : [{ item: "Business or workplace visited", done: false }, { item: "Income evidence checked", done: false }, { item: "References contacted", done: false }],
      proposed_conditions: s?.proposed_conditions ?? [],
      decision: "APPROVE", conditions: [],
    });
  };

  const saveAssessment = async (submit: boolean) => {
    const blank = (x: string) => (String(x ?? "").trim() ? x : undefined);
    const body = {
      monthly_income: ff("monthly_income") || "0", monthly_expenses: ff("monthly_expenses") || "0", existing_installments: ff("existing_installments") || "0",
      evidence: blank(ff("evidence")), risk_grade: blank(ff("risk_grade")), recommendation: blank(ff("recommendation")),
      recommended_amount: blank(ff("recommended_amount")), rationale: blank(ff("rationale")),
      checklist: (f.checklist ?? []).filter((c: any) => c.item.trim()), proposed_conditions: (f.proposed_conditions ?? []).filter((c: any) => c.text.trim()),
    };
    const ok = await act(() => apiFetch(`/loan-applications/${id}/assessment`, { method: "PUT", body: JSON.stringify(body) }), submit ? undefined : "Assessment saved");
    if (ok && submit) await act(() => post("/assessment/submit"), "Assessment submitted for approval");
  };

  const decide = async () => {
    const blank = (x: string) => (String(x ?? "").trim() ? x : undefined);
    const changed = (k: string, orig: string) => (blank(ff(k)) && String(ff(k)) !== String(orig) ? ff(k) : undefined);
    await act(() => post("/decision", {
      decision: ff("decision"), reason: blank(ff("reason")), amount: changed("d_amount", a.approved_amount ?? a.amount),
      term: changed("d_term", String(a.approved_term ?? a.term)) ? Number(ff("d_term")) : undefined, rate: changed("d_rate", a.approved_rate ?? a.rate),
      conditions: (f.conditions ?? []).filter((c: any) => c.text.trim()),
    }), "Decision recorded");
    setF((x) => ({ ...x, reason: "", conditions: [] }));
  };

  const uploadDoc = async () => {
    const file = fileRef.current?.files?.[0];
    if (!file) { setMErr(tr("Choose a file")); return; }
    const fd = new FormData();
    fd.append("file", file);
    fd.append("entity_type", "APPLICATION");
    fd.append("entity_id", id);
    fd.append("category_code", ff("category_code") || a.missing_documents[0] || "INCOME");
    if (ff("title")) fd.append("title", ff("title"));
    await runModal(() => apiFetch(`/documents`, { method: "POST", body: fd }));
  };

  const searchAssets = async (q: string) => {
    setFf("aq", q);
    const sp = new URLSearchParams({ page_size: "10" });
    if (q) sp.set("q", q);
    try { setFf("assets", (await apiFetchPage<any>(`/collateral?${sp}`)).data); } catch { setFf("assets", []); }
  };
  const searchGuarantors = async (q: string) => {
    setFf("gq", q);
    try { setFf("glist", await apiFetch<any[]>(`/guarantors${q ? `?q=${encodeURIComponent(q)}` : ""}`)); } catch { setFf("glist", []); }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link href="/applications" className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-primary"><ArrowLeft className="size-3.5" /> {tr("Applications")}</Link>
          <h1 className="mt-1 flex flex-wrap items-center gap-2 text-xl font-semibold khmer-safe">
            <span className="font-mono">{a.reference ?? tr("Draft application")}</span>
            {a.current_version > 0 && <Badge tone="slate">v{a.current_version}</Badge>}
            <StatusBadge status={a.status} />
          </h1>
          <p className="mt-1 text-sm text-muted-foreground khmer-safe">
            <Link href={`/borrowers/${a.borrower_id}`} className="text-primary hover:underline">{a.borrower_code} · {bname}</Link>
            {" · "}{a.product_code} {pname} · {fmtMoney(a.amount, cur)} · {a.term} {tr(LABELS[a.frequency] ?? a.frequency)} · {a.branch_code}
          </p>
          {a.status_reason && <p className="mt-1 text-xs text-warning khmer-safe">{tr("Reason")}: {a.status_reason}</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          {has("edit") && <Button variant="outline" onClick={openEdit}>{tr("Edit draft")}</Button>}
          {has("submit") && <Button disabled={busy} onClick={() => act(() => post("/submit"), "Application submitted")}><Send className="size-4" /> {tr("Submit")}</Button>}
          {has("start_review") && <Button disabled={busy} onClick={() => act(() => post("/start-review"), "Review started")}>{tr("Start review")}</Button>}
          {has("documents_provided") && <Button disabled={busy} onClick={() => act(() => post("/documents-provided", {}), "Returned to review")}>{tr("Documents provided")}</Button>}
          {has("complete_review") && <Button disabled={busy} onClick={() => act(() => post("/complete-review"), "Sent to credit assessment")}><CheckCircle2 className="size-4" /> {tr("Complete review")}</Button>}
          {has("request_documents") && <Button variant="outline" disabled={busy} onClick={() => setReasonFor("request_documents")}>{tr("Request documents")}</Button>}
          {has("resubmit") && <Button variant="outline" disabled={busy} onClick={() => act(() => post("/resubmit"), "Application reopened as a draft")}>{tr("Reopen for resubmission")}</Button>}
          {has("withdraw") && <Button variant="danger" disabled={busy} onClick={() => setReasonFor("withdraw")}><XCircle className="size-4" /> {tr("Withdraw")}</Button>}
          {a.loan_id && <Link href={`/loans/${a.loan_id}`}><Button variant="outline"><FileText className="size-4" /> {tr("Open loan")}</Button></Link>}
        </div>
      </div>

      {err && <div className="rounded-lg bg-danger-soft p-2 text-sm text-danger">{err}</div>}
      {msg && <div className="rounded-lg bg-success-soft p-2 text-sm text-success">{msg}</div>}
      {a.missing_documents.length > 0 && !["DRAFT", "APPROVED", "REJECTED", "WITHDRAWN", "EXPIRED"].includes(a.status) && (
        <div className="flex items-center gap-2 rounded-lg border border-warning/40 bg-warning-soft p-2 text-xs text-warning khmer-safe">
          <AlertTriangle className="size-4" /> {tr("Missing required documents")}: {a.missing_documents.join(", ")}
        </div>
      )}

      <Tabs tabs={tabs} value={tab} onChange={(k) => { setTab(k); if (k === "assessment" || k === "decision") openAssessment(); }} />

      {tab === "overview" && (
        <div className="grid gap-5 lg:grid-cols-3">
          <Section title="Requested terms" className="lg:col-span-2">
            <KV rows={[
              ["Amount", fmtMoney(a.amount, cur)], ["Currency", cur], ["Term", `${a.term}`], ["Repayment frequency", tr(LABELS[a.frequency] ?? a.frequency)],
              ["Interest rate", `${Number(a.rate)} % ${tr(a.rate_unit === "MONTHLY" ? "per month" : "per year")}`], ["Interest method", tr(LABELS[a.interest_method] ?? a.interest_method)],
              ["Repayment method", tr(LABELS[a.amortisation] ?? a.amortisation)], ["Day count", a.day_count],
              ["Expected disbursement date", fmtDate(a.expected_disbursement_date)], ["First due date", fmtDate(a.first_due_date)],
              ["Product version", `v${a.product_version.version_no}`], ["Approval level", a.required_role ?? "—"],
              ["Purpose", a.purpose], ...(a.refinances ? [["Refinances", `${a.refinances.account_no} · ${tr(statusLabel(a.refinances.status))}`] as [string, string]] : []), ["Created by", a.created_by],
            ]} />
            {(a.approved_amount && a.status === "APPROVED") && (
              <div className="mt-4 rounded-lg border border-success/40 bg-success-soft p-3 text-sm khmer-safe">
                {tr("Approved terms")}: <b>{fmtMoney(a.approved_amount, cur)}</b> · {a.approved_term} · {Number(a.approved_rate)} %
              </div>
            )}
          </Section>
          <Section title="Affordability" actions={
            <Button size="sm" variant="outline" disabled={busy} onClick={async () => { try { setPreview(await apiFetch(`/loan-applications/${id}/preview`, { method: "POST" })); } catch (e) { setErr(errorText(e)); } }}>
              <Calculator className="size-3.5" /> {tr("Calculate")}
            </Button>}>
            <KV single rows={[
              ["Monthly income", fmtMoney(a.monthly_income, cur)], ["Monthly expenses", fmtMoney(a.monthly_expenses, cur)],
              ["Existing installments", fmtMoney(a.existing_installments, cur)],
              ["Proposed installment", fmtMoney(afford?.proposed_installment, cur)],
              ["Net disposable income", fmtMoney(afford?.net_disposable_income, cur)],
              ["Debt service ratio", afford?.dsr_pct ? `${afford.dsr_pct} %` : "—"],
            ]} />
            <p className="mt-2 text-[11px] text-muted-foreground khmer-safe">{tr("Preliminary figures for information only; the credit analyst confirms them.")}</p>
            {preview?.terms_errors?.length > 0 && (
              <ul className="mt-2 space-y-1 text-xs text-danger">{preview.terms_errors.map((e: any, i: number) => <li key={i}>{lang === "km" ? e.message_km : e.message}</li>)}</ul>
            )}
          </Section>
          {preview && (
            <Section title="Repayment schedule" className="lg:col-span-3" flush>
              <ScheduleTable schedule={preview.schedule} currency={cur} />
            </Section>
          )}
          {a.conditions.length > 0 && (
            <Section title="Approval conditions" className="lg:col-span-3">
              <Conditions items={a.conditions} appId={id} onDone={load} />
            </Section>
          )}
        </div>
      )}

      {tab === "documents" && (
        <Section title="Required documents" actions={can("documents", "create") && (
          <Button size="sm" onClick={() => { setF({ category_code: a.missing_documents[0] ?? "" }); setMErr(""); setModal("upload"); }}><Upload className="size-3.5" /> {tr("Upload")}</Button>
        )}>
          <table className="w-full text-sm">
            <tbody className="divide-y divide-border">
              {a.documents.map((d: any) => (
                <tr key={d.code}>
                  <td className="py-2 font-mono text-xs">{d.code}</td>
                  <td className="py-2 khmer-safe">{lang === "km" && d.name_km ? d.name_km : d.name_en}</td>
                  <td className="py-2 text-xs text-muted-foreground khmer-safe">
                    {d.documents.map((x: any) => `${x.title} (${tr(x.entity_type === "BORROWER" ? "borrower file" : "application")})`).join(", ")}
                    {d.waiver && <span> · {tr("Waived")}: {d.waiver.reason} ({d.waiver.waived_by})</span>}
                  </td>
                  <td className="py-2 text-right">
                    {d.provided ? <Badge tone="emerald" dot>{tr("Provided")}</Badge> : d.waived ? <Badge tone="slate" dot>{tr("Waived")}</Badge> : <Badge tone="rose" dot>{tr("Missing")}</Badge>}
                    {!d.provided && !d.waived && has("waive_document") && (
                      <Button size="sm" variant="ghost" className="ml-2" onClick={() => { setF({ code: d.code }); setMErr(""); setModal("waive"); }}>{tr("Waive")}</Button>
                    )}
                  </td>
                </tr>
              ))}
              {a.documents.length === 0 && <tr><td className="py-6 text-center text-xs text-muted-foreground">{tr("This product requires no documents.")}</td></tr>}
            </tbody>
          </table>
          <p className="mt-3 text-[11px] text-muted-foreground khmer-safe">{tr("Documents on the borrower file count towards the checklist. Uploads here are attached to this application.")}</p>
        </Section>
      )}

      {tab === "security" && (
        <div className="grid gap-5 lg:grid-cols-2">
          <Section title="Collateral" description={a.product_version.collateral?.required ? `${tr("Required")} · ${tr("minimum coverage")} ${a.product_version.collateral.min_coverage_pct} %` : "Optional for this product"}
            actions={has("link_security") && <Button size="sm" onClick={() => { setF({ pledged_value: "" }); setMErr(""); searchAssets(""); setModal("collateral"); }}><Link2 className="size-3.5" /> {tr("Link collateral")}</Button>}>
            <ul className="divide-y divide-border text-sm">
              {a.collateral.map((c: any) => (
                <li key={c.link_id} className="flex items-center justify-between gap-2 py-2">
                  <div>
                    <Link href={`/collateral/${c.asset_id}`} className="font-mono text-xs font-semibold text-primary hover:underline">{c.code}</Link>
                    <span className="ml-2 khmer-safe">{tr(statusLabel(c.collateral_type))} · {c.identifier}</span>
                    <div className="text-xs text-muted-foreground khmer-safe">{tr("Pledged")}: {fmtMoney(c.pledged_value, c.currency)} · {tr("Value")}: {fmtMoney(c.current_value, c.value_currency ?? c.currency)}{c.cross_collateral ? ` · ${tr("Cross-collateral")}` : ""}</div>
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusBadge status={c.status} />
                    {has("link_security") && c.status === "PROPOSED" && (
                      <Button size="sm" variant="ghost" tooltip={tr("Remove")} onClick={() => act(() => apiFetch(`/loan-applications/${id}/collateral/${c.link_id}`, { method: "DELETE" }))}><Trash2 className="size-3.5" /></Button>
                    )}
                  </div>
                </li>
              ))}
              {a.collateral.length === 0 && <li className="py-4 text-center text-xs text-muted-foreground">{tr("No collateral linked")}</li>}
            </ul>
            {a.coverage_pct && <p className="mt-2 text-sm khmer-safe">{tr("Coverage")}: <b>{a.coverage_pct} %</b></p>}
          </Section>
          <Section title="Guarantors" description={a.product_version.guarantor?.required ? "Required for this product" : "Optional for this product"}
            actions={has("link_security") && <Button size="sm" onClick={() => { setF({ relationship: "", scope: "FULL", mode: "new" }); setMErr(""); searchGuarantors(""); setModal("guarantor"); }}><Plus className="size-3.5" /> {tr("Add guarantor")}</Button>}>
            <ul className="divide-y divide-border text-sm">
              {a.guarantors.map((g: any) => (
                <li key={g.link_id} className="flex items-center justify-between gap-2 py-2">
                  <div>
                    <div className="font-medium khmer-safe">{lang === "km" && g.name_km ? g.name_km : g.name_en}</div>
                    <div className="text-xs text-muted-foreground khmer-safe">{g.relationship} · {g.phone} · {g.scope === "FULL" ? tr("Full guarantee") : `${tr("Limited to")} ${fmtMoney(g.amount, g.currency)}`}</div>
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusBadge status={g.status} />
                    {has("link_security") && g.status === "PROPOSED" && (
                      <Button size="sm" variant="ghost" tooltip={tr("Remove")} onClick={() => act(() => apiFetch(`/loan-applications/${id}/guarantors/${g.link_id}`, { method: "DELETE" }))}><Trash2 className="size-3.5" /></Button>
                    )}
                  </div>
                </li>
              ))}
              {a.guarantors.length === 0 && <li className="py-4 text-center text-xs text-muted-foreground">{tr("No guarantors")}</li>}
            </ul>
          </Section>
        </div>
      )}

      {tab === "assessment" && (
        <div className="grid gap-5 lg:grid-cols-3">
          <div className="space-y-5 lg:col-span-2">
            {has("assess") ? (
              <Section title="Credit assessment" description="Verify income and debts, record the checklist, grade and recommendation">
                <div className="grid gap-3 md:grid-cols-3">
                  <Field label="Monthly income" required><Input type="number" step="any" value={ff("monthly_income")} onChange={(e) => setFf("monthly_income", e.target.value)} /></Field>
                  <Field label="Monthly expenses" required><Input type="number" step="any" value={ff("monthly_expenses")} onChange={(e) => setFf("monthly_expenses", e.target.value)} /></Field>
                  <Field label="Existing installments" required><Input type="number" step="any" value={ff("existing_installments")} onChange={(e) => setFf("existing_installments", e.target.value)} /></Field>
                  <Field label="Evidence reviewed" className="md:col-span-3"><Input value={ff("evidence")} onChange={(e) => setFf("evidence", e.target.value)} /></Field>
                </div>
                <div className="mt-4 space-y-2">
                  <div className="text-xs font-semibold text-muted-foreground khmer-safe">{tr("Assessment checklist")}</div>
                  {(f.checklist ?? []).map((c: any, i: number) => (
                    <div key={i} className="flex items-center gap-2">
                      <input type="checkbox" checked={c.done} onChange={(e) => setFf("checklist", f.checklist.map((x: any, j: number) => (j === i ? { ...x, done: e.target.checked } : x)))} />
                      <Input value={c.item} onChange={(e) => setFf("checklist", f.checklist.map((x: any, j: number) => (j === i ? { ...x, item: e.target.value } : x)))} />
                    </div>
                  ))}
                  <Button size="sm" variant="ghost" onClick={() => setFf("checklist", [...(f.checklist ?? []), { item: "", done: false }])}><Plus className="size-3.5" /> {tr("Add item")}</Button>
                </div>
                <div className="mt-4 grid gap-3 md:grid-cols-3">
                  <Field label="Risk grade" required hint={latest?.suggested_grade ? `${tr("Suggested")}: ${latest.suggested_grade}` : undefined}>
                    <Select value={ff("risk_grade")} onChange={(e) => setFf("risk_grade", e.target.value)}>
                      <option value="">—</option>{GRADES.map((g) => <option key={g} value={g}>{g}</option>)}
                    </Select>
                  </Field>
                  <Field label="Recommendation" required>
                    <Select value={ff("recommendation")} onChange={(e) => setFf("recommendation", e.target.value)}>
                      <option value="">—</option>
                      {["APPROVE", "APPROVE_WITH_CONDITIONS", "REJECT"].map((r) => <option key={r} value={r}>{tr(statusLabel(r))}</option>)}
                    </Select>
                  </Field>
                  <Field label="Recommended amount"><Input type="number" step="any" value={ff("recommended_amount")} onChange={(e) => setFf("recommended_amount", e.target.value)} /></Field>
                  <Field label="Rationale" required className="md:col-span-3">
                    <textarea className="min-h-[80px] w-full rounded-lg border border-input bg-background p-2 text-sm" value={ff("rationale")} onChange={(e) => setFf("rationale", e.target.value)} />
                  </Field>
                </div>
                <ConditionList label="Proposed conditions" items={f.proposed_conditions ?? []} onChange={(v) => setFf("proposed_conditions", v)} />
                <div className="mt-4 flex justify-end gap-2">
                  <Button variant="outline" disabled={busy} onClick={() => saveAssessment(false)}>{tr("Save and calculate")}</Button>
                  <Button disabled={busy} onClick={() => saveAssessment(true)}><Send className="size-4" /> {tr("Submit for approval")}</Button>
                </div>
              </Section>
            ) : !latest && (
              <Card className="p-6 text-center text-sm text-muted-foreground khmer-safe">{tr("No credit assessment yet.")}</Card>
            )}
            {latest && <AssessmentView x={latest} currency={cur} />}
          </div>
          <Section title="Credit history">
            <div className="space-y-3 text-sm">
              <div>
                <div className="text-xs font-semibold text-muted-foreground khmer-safe">{tr("Other applications")}</div>
                {a.credit_history.applications.map((o: any) => (
                  <div key={o.id} className="flex justify-between py-1 text-xs">
                    <Link href={`/applications/${o.id}`} className="font-mono text-primary hover:underline">{o.reference ?? tr("Draft")}</Link>
                    <span>{fmtMoney(o.amount, o.currency)} <StatusBadge status={o.status} /></span>
                  </div>
                ))}
                {a.credit_history.applications.length === 0 && <div className="text-xs text-muted-foreground">—</div>}
              </div>
              <div>
                <div className="text-xs font-semibold text-muted-foreground khmer-safe">{tr("Loans")}</div>
                {a.credit_history.loans.map((o: any) => (
                  <div key={o.id} className="flex justify-between py-1 text-xs">
                    <Link href={`/loans/${o.id}`} className="font-mono text-primary hover:underline">{o.account_no}</Link>
                    <span>{fmtMoney(o.principal, o.currency)} <StatusBadge status={o.status} /></span>
                  </div>
                ))}
                {a.credit_history.loans.length === 0 && <div className="text-xs text-muted-foreground">—</div>}
              </div>
              <p className="text-[11px] text-muted-foreground khmer-safe">{tr("External credit bureau checks are not connected yet.")}</p>
            </div>
          </Section>
        </div>
      )}

      {tab === "decision" && (
        <div className="grid gap-5 lg:grid-cols-3">
          <div className="space-y-5 lg:col-span-2">
            <Section title="Policy exceptions" description="Deviations from product policy need approval before the final decision">
              <ul className="divide-y divide-border text-sm">
                {a.exceptions.map((e: any) => (
                  <li key={e.id} className="flex flex-wrap items-start justify-between gap-2 py-2">
                    <div className="min-w-0 flex-1">
                      <div className="font-mono text-xs font-semibold">{e.code}</div>
                      <div className="khmer-safe">{lang === "km" && e.message_km ? e.message_km : e.message}</div>
                      {e.justification && <div className="text-xs text-muted-foreground khmer-safe">{tr("Justification")}: {e.justification}</div>}
                      {e.decided_by && <div className="text-xs text-muted-foreground khmer-safe">{e.decided_by} · {fmtDateTime(e.decided_at)} · {e.decision_reason}</div>}
                    </div>
                    <div className="flex items-center gap-2">
                      <StatusBadge status={e.status} />
                      {e.status === "PENDING" && (
                        <Button size="sm" variant="ghost" onClick={() => { setF({ exc: e, justification: e.justification ?? "" }); setMErr(""); setModal("justify"); }}>{tr("Justify")}</Button>
                      )}
                      {e.status === "PENDING" && (can("exceptions", "approve") || can("exceptions", "reject")) && (
                        <Button size="sm" variant="outline" onClick={() => { setF({ exc: e, approve: "true", reason: "" }); setMErr(""); setModal("exception"); }}>{tr("Decide")}</Button>
                      )}
                    </div>
                  </li>
                ))}
                {a.exceptions.length === 0 && <li className="py-4 text-center text-xs text-muted-foreground">{tr("No policy exceptions")}</li>}
              </ul>
            </Section>
            {has("decide") && (
              <Section title="Record decision" description={`${tr("Your approval limit")}: ${fmtMoney(a.my_limit?.[cur], cur)} · ${tr("level")} ${a.approval_level + 1}`}>
                <div className="grid gap-3 md:grid-cols-3">
                  <Field label="Decision" required>
                    <Select value={ff("decision") || "APPROVE"} onChange={(e) => setFf("decision", e.target.value)}>
                      {["APPROVE", "CONDITIONAL_APPROVE", "REJECT", "ESCALATE"].filter((d) => d === "REJECT" ? can("approvals", "reject") : can("approvals", "approve"))
                        .map((d) => <option key={d} value={d}>{tr(statusLabel(d))}</option>)}
                    </Select>
                  </Field>
                  {ff("decision") !== "REJECT" && (
                    <>
                      <Field label="Amount"><Input type="number" step="any" placeholder={a.approved_amount ?? a.amount} value={ff("d_amount")} onChange={(e) => setFf("d_amount", e.target.value)} /></Field>
                      <Field label="Term"><Input type="number" placeholder={String(a.approved_term ?? a.term)} value={ff("d_term")} onChange={(e) => setFf("d_term", e.target.value)} /></Field>
                      <Field label="Interest rate (%)"><Input type="number" step="any" placeholder={a.approved_rate ?? a.rate} value={ff("d_rate")} onChange={(e) => setFf("d_rate", e.target.value)} /></Field>
                    </>
                  )}
                  <Field label="Reason" required={ff("decision") === "REJECT"} className="md:col-span-3"><Input value={ff("reason")} onChange={(e) => setFf("reason", e.target.value)} /></Field>
                </div>
                {ff("decision") === "CONDITIONAL_APPROVE" && <ConditionList label="Conditions" items={f.conditions ?? []} onChange={(v) => setFf("conditions", v)} />}
                <p className="mt-2 text-[11px] text-muted-foreground khmer-safe">{tr("An approval above your limit is recorded at your level and escalated to the next approver.")}</p>
                <div className="mt-3 flex justify-end">
                  <Button disabled={busy} variant={ff("decision") === "REJECT" ? "danger" : "primary"} onClick={decide}><Gavel className="size-4" /> {tr("Record decision")}</Button>
                </div>
              </Section>
            )}
          </div>
          <Section title="Decisions">
            <ol className="space-y-3 text-sm">
              {a.decisions.map((d: any) => (
                <li key={d.id} className="rounded-lg border border-border p-2">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold khmer-safe">{tr("Level")} {d.level_no} · {tr(statusLabel(d.decision))}</span>
                    <StatusBadge status={d.outcome} />
                  </div>
                  <div className="mt-1 text-xs text-muted-foreground khmer-safe">{d.decided_by} ({d.role_code}) · {fmtDateTime(d.decided_at)}</div>
                  <div className="text-xs khmer-safe">{fmtMoney(d.amount, d.currency)} · {d.term} · {Number(d.rate)} % {d.approver_limit && `· ${tr("limit")} ${fmtMoney(d.approver_limit, d.currency)}`}</div>
                  {d.reason && <div className="text-xs italic khmer-safe">{d.reason}</div>}
                </li>
              ))}
              {a.decisions.length === 0 && <li className="text-center text-xs text-muted-foreground">{tr("No decisions yet")}</li>}
            </ol>
          </Section>
        </div>
      )}

      {tab === "history" && (
        <div className="grid gap-5 lg:grid-cols-2">
          <Section title="Submitted versions" description="Each submission is kept unchanged">
            <ul className="space-y-2 text-sm">
              {[...a.versions].reverse().map((v: any) => (
                <li key={v.version_no} className="rounded-lg border border-border p-2">
                  <div className="flex justify-between text-xs"><b>v{v.version_no}</b><span className="text-muted-foreground">{v.submitted_by} · {fmtDateTime(v.submitted_at)}</span></div>
                  <div className="mt-1 text-xs khmer-safe">
                    {fmtMoney(v.snapshot.amount, v.snapshot.currency)} · {v.snapshot.term} · {Number(v.snapshot.rate)} % · {tr(LABELS[v.snapshot.frequency] ?? v.snapshot.frequency)}
                    {" · "}{tr("Installment")} {fmtMoney(v.snapshot.regular_installment, v.snapshot.currency)} · DSR {v.snapshot.affordability?.dsr_pct ?? "—"} %
                  </div>
                  <details className="mt-1 text-[11px]"><summary className="cursor-pointer text-muted-foreground">{tr("Full snapshot")}</summary>
                    <pre className="mt-1 max-h-60 overflow-auto rounded bg-muted p-2">{JSON.stringify(v.snapshot, null, 2)}</pre>
                  </details>
                </li>
              ))}
              {a.versions.length === 0 && <li className="text-center text-xs text-muted-foreground">{tr("Not submitted yet")}</li>}
            </ul>
          </Section>
          <div className="space-y-5">
            <Section title="Status history">
              <ol className="space-y-1.5 text-xs">
                {[...a.history].reverse().map((h: any, i: number) => (
                  <li key={i} className="flex flex-wrap items-center gap-2">
                    <span className="text-muted-foreground">{fmtDateTime(h.at)}</span>
                    <StatusBadge status={h.to_status} />
                    <span className="khmer-safe">{h.by}{h.reason ? ` · ${h.reason}` : ""}</span>
                  </li>
                ))}
              </ol>
            </Section>
            <Section title="Comments" actions={<Button size="sm" variant="outline" onClick={() => { setF({ body: "", visibility: "ALL" }); setMErr(""); setModal("comment"); }}><Plus className="size-3.5" /> {tr("Add comment")}</Button>}>
              <ul className="space-y-2 text-sm">
                {a.comments.map((c: any) => (
                  <li key={c.id} className="rounded-lg bg-muted/50 p-2">
                    <div className="text-xs text-muted-foreground khmer-safe">{c.by} · {fmtDateTime(c.at)} · {tr(statusLabel(c.stage))}{c.visibility === "CREDIT" ? ` · ${tr("credit team only")}` : ""}</div>
                    <div className="khmer-safe">{c.body}</div>
                  </li>
                ))}
                {a.comments.length === 0 && <li className="text-center text-xs text-muted-foreground">{tr("No comments")}</li>}
              </ul>
            </Section>
          </div>
        </div>
      )}

      <ReasonModal open={reasonFor === "request_documents"} title="Request documents" label="What is needed" onClose={() => setReasonFor(null)}
        onSubmit={async (reason) => { await post("/request-documents", { reason }); await load(); }} />
      <ReasonModal open={reasonFor === "withdraw"} title="Withdraw application" danger confirm="Withdraw" onClose={() => setReasonFor(null)}
        onSubmit={async (reason) => { await post("/withdraw", { reason }); await load(); }} />

      <Modal open={modal === "edit"} onClose={() => setModal(null)} title="Edit draft" maxWidth="max-w-3xl">
        <div className="grid gap-3 md:grid-cols-3">
          <Field label="Amount" required><Input type="number" step="any" value={ff("amount")} onChange={(e) => setFf("amount", e.target.value)} /></Field>
          <Field label="Term" required><Input type="number" value={ff("term")} onChange={(e) => setFf("term", e.target.value)} /></Field>
          <Field label="Interest rate (%)"><Input type="number" step="any" value={ff("rate")} onChange={(e) => setFf("rate", e.target.value)} /></Field>
          <Field label="Repayment frequency">
            <Select value={ff("frequency")} onChange={(e) => setFf("frequency", e.target.value)}>
              {a.product_version.frequencies.map((x: string) => <option key={x} value={x}>{tr(LABELS[x] ?? x)}</option>)}
            </Select>
          </Field>
          <Field label="Repayment method">
            <Select value={ff("amortisation")} onChange={(e) => setFf("amortisation", e.target.value)}>
              {a.product_version.amortisations.map((x: string) => <option key={x} value={x}>{tr(LABELS[x] ?? x)}</option>)}
            </Select>
          </Field>
          <Field label="Expected disbursement date"><Input type="date" value={ff("expected_disbursement_date")} onChange={(e) => setFf("expected_disbursement_date", e.target.value)} /></Field>
          <Field label="Purpose" className="md:col-span-3"><Input value={ff("purpose")} onChange={(e) => setFf("purpose", e.target.value)} /></Field>
          <Field label="Monthly income"><Input type="number" step="any" value={ff("monthly_income")} onChange={(e) => setFf("monthly_income", e.target.value)} /></Field>
          <Field label="Monthly expenses"><Input type="number" step="any" value={ff("monthly_expenses")} onChange={(e) => setFf("monthly_expenses", e.target.value)} /></Field>
          <Field label="Existing installments"><Input type="number" step="any" value={ff("existing_installments")} onChange={(e) => setFf("existing_installments", e.target.value)} /></Field>
        </div>
        {mErr && <div className="mt-3 rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="outline" onClick={() => setModal(null)}>{tr("Cancel")}</Button>
          <Button onClick={() => runModal(() => apiFetch(`/loan-applications/${id}`, { method: "PATCH", body: JSON.stringify({
            row_version: a.row_version, amount: ff("amount"), term: Number(ff("term")), rate: ff("rate") || undefined, frequency: ff("frequency"),
            amortisation: ff("amortisation"), purpose: ff("purpose"), expected_disbursement_date: ff("expected_disbursement_date") || undefined,
            monthly_income: ff("monthly_income"), monthly_expenses: ff("monthly_expenses"), existing_installments: ff("existing_installments"),
          }) }))}>{tr("Save")}</Button>
        </div>
      </Modal>

      <Modal open={modal === "waive"} onClose={() => setModal(null)} title="Waive required document">
        <div className="space-y-3">
          <p className="text-sm"><b className="font-mono">{ff("code")}</b></p>
          <Field label="Reason" required><Input value={ff("reason")} onChange={(e) => setFf("reason", e.target.value)} /></Field>
          {mErr && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setModal(null)}>{tr("Cancel")}</Button>
            <Button disabled={ff("reason").trim().length < 3} onClick={() => runModal(() => post("/waive-document", { code: ff("code"), reason: ff("reason") }))}>{tr("Waive")}</Button>
          </div>
        </div>
      </Modal>

      <Modal open={modal === "upload"} onClose={() => setModal(null)} title="Upload document">
        <div className="space-y-3">
          <Field label="Category" required>
            <Select value={ff("category_code")} onChange={(e) => setFf("category_code", e.target.value)}>
              {["ID", "PHOTO", "INCOME", "BUSINESS", "COLLATERAL", "GUARANTOR"].map((c) => <option key={c} value={c}>{c}</option>)}
            </Select>
          </Field>
          <Field label="Title"><Input value={ff("title")} onChange={(e) => setFf("title", e.target.value)} /></Field>
          <Field label="File (PDF, JPG or PNG, up to 10 MB)" required><input ref={fileRef} type="file" accept=".pdf,.jpg,.jpeg,.png" className="text-sm" /></Field>
          {mErr && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setModal(null)}>{tr("Cancel")}</Button>
            <Button onClick={uploadDoc}><Upload className="size-4" /> {tr("Upload")}</Button>
          </div>
        </div>
      </Modal>

      <Modal open={modal === "collateral"} onClose={() => setModal(null)} title="Link collateral" maxWidth="max-w-2xl">
        <div className="space-y-3">
          <Input placeholder="Search collateral by code, identifier, owner..." value={ff("aq")} onChange={(e) => searchAssets(e.target.value)} />
          <ul className="max-h-56 divide-y divide-border overflow-y-auto rounded-lg border border-border text-sm">
            {(f.assets ?? []).map((s: any) => (
              <li key={s.id}>
                <button type="button" onClick={() => setF((x) => ({ ...x, asset: s, pledged_value: x.pledged_value || s.current_value || "" }))}
                  className={`flex w-full items-center justify-between px-3 py-2 text-left hover:bg-muted/50 ${f.asset?.id === s.id ? "bg-accent" : ""}`}>
                  <span className="khmer-safe"><b className="font-mono text-xs">{s.code}</b> {tr(statusLabel(s.collateral_type))} · {s.identifier} · {s.owner_name}</span>
                  <span className="flex items-center gap-2 text-xs">{fmtMoney(s.current_value, s.currency ?? cur)} <StatusBadge status={s.status} /></span>
                </button>
              </li>
            ))}
            {(f.assets ?? []).length === 0 && <li className="p-3 text-center text-xs text-muted-foreground">{tr("No records found")} · <Link href="/collateral?create=1" className="text-primary hover:underline">{tr("Register collateral")}</Link></li>}
          </ul>
          <Field label="Pledged value" required><Input type="number" step="any" value={ff("pledged_value")} onChange={(e) => setFf("pledged_value", e.target.value)} /></Field>
          {mErr && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setModal(null)}>{tr("Cancel")}</Button>
            <Button disabled={!f.asset || !(Number(ff("pledged_value")) > 0)} onClick={() => runModal(() => post("/collateral", { asset_id: f.asset.id, pledged_value: ff("pledged_value") }))}>{tr("Link")}</Button>
          </div>
        </div>
      </Modal>

      <Modal open={modal === "guarantor"} onClose={() => setModal(null)} title="Add guarantor" maxWidth="max-w-2xl">
        <div className="space-y-3">
          <div className="flex gap-2">
            {(["new", "existing"] as const).map((m) => (
              <Button key={m} size="sm" variant={ff("mode") === m ? "primary" : "outline"} onClick={() => setFf("mode", m)}>{tr(m === "new" ? "New guarantor" : "Existing guarantor")}</Button>
            ))}
          </div>
          {ff("mode") === "existing" ? (
            <>
              <Input placeholder="Search guarantors by name or phone..." value={ff("gq")} onChange={(e) => searchGuarantors(e.target.value)} />
              <ul className="max-h-48 divide-y divide-border overflow-y-auto rounded-lg border border-border text-sm">
                {(f.glist ?? []).map((g: any) => (
                  <li key={g.id}>
                    <button type="button" onClick={() => setFf("g", g)} className={`flex w-full justify-between px-3 py-2 text-left hover:bg-muted/50 ${f.g?.id === g.id ? "bg-accent" : ""}`}>
                      <span className="khmer-safe">{g.name_en}{g.name_km ? ` · ${g.name_km}` : ""}</span><span className="font-mono text-xs">{g.phone} {g.id_masked ?? ""}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <div className="grid gap-3 md:grid-cols-2">
              <Field label="Name (English)" required><Input value={ff("name_en")} onChange={(e) => setFf("name_en", e.target.value)} /></Field>
              <Field label="Name (Khmer)"><Input value={ff("name_km")} onChange={(e) => setFf("name_km", e.target.value)} /></Field>
              <Field label="Phone" required><Input value={ff("phone")} onChange={(e) => setFf("phone", e.target.value)} placeholder="012345678" /></Field>
              <Field label="ID number"><Input value={ff("id_number")} onChange={(e) => setFf("id_number", e.target.value)} autoComplete="off" /></Field>
              <Field label="Occupation"><Input value={ff("occupation")} onChange={(e) => setFf("occupation", e.target.value)} /></Field>
              <Field label="Monthly income"><Input type="number" step="any" value={ff("monthly_income")} onChange={(e) => setFf("monthly_income", e.target.value)} /></Field>
              <Field label="Address" className="md:col-span-2"><Input value={ff("address")} onChange={(e) => setFf("address", e.target.value)} /></Field>
            </div>
          )}
          <div className="grid gap-3 md:grid-cols-3">
            <Field label="Relationship to borrower" required><Input value={ff("relationship")} onChange={(e) => setFf("relationship", e.target.value)} /></Field>
            <Field label="Guarantee scope">
              <Select value={ff("scope")} onChange={(e) => setFf("scope", e.target.value)}>
                <option value="FULL">{tr("Full")}</option><option value="LIMITED">{tr("Limited")}</option>
              </Select>
            </Field>
            {ff("scope") === "LIMITED" && <Field label="Guaranteed amount" required><Input type="number" step="any" value={ff("g_amount")} onChange={(e) => setFf("g_amount", e.target.value)} /></Field>}
          </div>
          {mErr && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setModal(null)}>{tr("Cancel")}</Button>
            <Button onClick={() => runModal(() => post("/guarantors", {
              relationship: ff("relationship"), scope: ff("scope"), amount: ff("scope") === "LIMITED" ? ff("g_amount") : undefined,
              guarantor_id: ff("mode") === "existing" ? f.g?.id : undefined,
              guarantor: ff("mode") === "new" ? { name_en: ff("name_en"), name_km: ff("name_km") || undefined, phone: ff("phone").replace(/\D/g, ""),
                id_type: ff("id_number") ? "NATIONAL_ID" : undefined, id_number: ff("id_number") || undefined, occupation: ff("occupation") || undefined,
                monthly_income: ff("monthly_income") || undefined, address: ff("address") || undefined } : undefined,
            }))}>{tr("Add")}</Button>
          </div>
        </div>
      </Modal>

      <Modal open={modal === "comment"} onClose={() => setModal(null)} title="Add comment">
        <div className="space-y-3">
          <textarea className="min-h-[90px] w-full rounded-lg border border-input bg-background p-2 text-sm" value={ff("body")} onChange={(e) => setFf("body", e.target.value)} />
          <Field label="Visible to">
            <Select value={ff("visibility")} onChange={(e) => setFf("visibility", e.target.value)}>
              <option value="ALL">{tr("Everyone with access")}</option><option value="CREDIT">{tr("Credit team only")}</option>
            </Select>
          </Field>
          {mErr && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setModal(null)}>{tr("Cancel")}</Button>
            <Button disabled={!ff("body").trim()} onClick={() => runModal(() => post("/comments", { body: ff("body"), visibility: ff("visibility") }))}>{tr("Save")}</Button>
          </div>
        </div>
      </Modal>

      <Modal open={modal === "justify"} onClose={() => setModal(null)} title="Justify exception">
        <div className="space-y-3">
          <p className="font-mono text-xs">{f.exc?.code}</p>
          <Field label="Justification" required><Input value={ff("justification")} onChange={(e) => setFf("justification", e.target.value)} /></Field>
          {mErr && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setModal(null)}>{tr("Cancel")}</Button>
            <Button onClick={() => runModal(() => post(`/exceptions/${f.exc.id}/justify`, { justification: ff("justification") }))}>{tr("Save")}</Button>
          </div>
        </div>
      </Modal>

      <Modal open={modal === "exception"} onClose={() => setModal(null)} title="Decide policy exception">
        <div className="space-y-3">
          <p className="text-sm khmer-safe"><b className="font-mono text-xs">{f.exc?.code}</b> {lang === "km" ? f.exc?.message_km : f.exc?.message}</p>
          <Field label="Decision">
            <Select value={ff("approve")} onChange={(e) => setFf("approve", e.target.value)}>
              {can("exceptions", "approve") && <option value="true">{tr("Approve")}</option>}
              {can("exceptions", "reject") && <option value="false">{tr("Reject")}</option>}
            </Select>
          </Field>
          <Field label="Reason" required><Input value={ff("reason")} onChange={(e) => setFf("reason", e.target.value)} /></Field>
          {mErr && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setModal(null)}>{tr("Cancel")}</Button>
            <Button disabled={ff("reason").trim().length < 3} onClick={() => runModal(() => post(`/exceptions/${f.exc.id}/decide`, { approve: ff("approve") !== "false", reason: ff("reason") }))}>{tr("Confirm")}</Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

function ConditionList({ label, items, onChange }: { label: string; items: { text: string; stage: string }[]; onChange: (v: { text: string; stage: string }[]) => void }) {
  const { tr } = useAuth();
  return (
    <div className="mt-4 space-y-2">
      <div className="text-xs font-semibold text-muted-foreground khmer-safe">{tr(label)}</div>
      {items.map((c, i) => (
        <div key={i} className="flex items-center gap-2">
          <Input value={c.text} onChange={(e) => onChange(items.map((x, j) => (j === i ? { ...x, text: e.target.value } : x)))} />
          <Select className="w-48" value={c.stage} onChange={(e) => onChange(items.map((x, j) => (j === i ? { ...x, stage: e.target.value } : x)))}>
            <option value="PRE_DISBURSEMENT">{tr("Before disbursement")}</option>
            <option value="POST_DISBURSEMENT">{tr("After disbursement")}</option>
          </Select>
          <Button size="sm" variant="ghost" onClick={() => onChange(items.filter((_, j) => j !== i))}><Trash2 className="size-3.5" /></Button>
        </div>
      ))}
      <Button size="sm" variant="ghost" onClick={() => onChange([...items, { text: "", stage: "PRE_DISBURSEMENT" }])}><Plus className="size-3.5" /> {tr("Add condition")}</Button>
    </div>
  );
}

function AssessmentView({ x, currency }: { x: any; currency: string }) {
  const { tr } = useAuth();
  return (
    <Section title="Assessment result" description={`v${x.version_no} · ${x.analyst ?? ""} · ${x.rule_version ?? ""}`} actions={<StatusBadge status={x.status === "DRAFT" ? "DRAFT" : "SUBMITTED"} />}>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {[["Proposed installment", fmtMoney(x.proposed_installment, currency)], ["Net disposable income", fmtMoney(x.net_disposable_income, currency)],
          ["Debt service ratio", x.dsr_pct ? `${x.dsr_pct} %` : "—"], ["Repayment capacity", x.capacity_pct ? `${x.capacity_pct} %` : "—"]].map(([k, v]) => (
          <div key={k} className="rounded-lg border border-border p-3">
            <div className="text-[11px] text-muted-foreground khmer-safe">{tr(k)}</div>
            <div className="text-lg font-semibold">{v}</div>
          </div>
        ))}
      </div>
      <table className="mt-4 w-full text-sm">
        <thead><tr className="border-b border-border text-xs text-muted-foreground"><th className="py-1 text-left">{tr("Rule")}</th><th className="py-1 text-right">{tr("Value")}</th><th className="py-1 text-right">{tr("Limit")}</th><th className="py-1 text-right">{tr("Result")}</th></tr></thead>
        <tbody className="divide-y divide-border">
          {(x.rule_results ?? []).map((r: any, i: number) => (
            <tr key={i}><td className="py-1.5 font-mono text-xs">{r.rule}{r.message ? <div className="font-sans text-muted-foreground">{r.message}</div> : null}</td>
              <td className="py-1.5 text-right text-xs">{r.value ?? "—"}</td><td className="py-1.5 text-right text-xs">{r.threshold ?? "—"}</td>
              <td className="py-1.5 text-right"><StatusBadge status={r.result} /></td></tr>
          ))}
        </tbody>
      </table>
      <div className="mt-4">
        <KV rows={[["Suggested grade", x.suggested_grade], ["Risk grade", x.risk_grade], ["Recommendation", x.recommendation ? tr(statusLabel(x.recommendation)) : "—"],
          ["Recommended amount", fmtMoney(x.recommended_amount, currency)], ["Submitted", x.submitted_at ? `${x.submitted_by} · ${fmtDateTime(x.submitted_at)}` : "—"]]} />
        {x.rationale && <p className="mt-3 text-sm khmer-safe"><span className="text-muted-foreground">{tr("Rationale")}:</span> {x.rationale}</p>}
        {x.checklist?.length > 0 && (
          <ul className="mt-2 text-xs">{x.checklist.map((c: any, i: number) => <li key={i}>{c.done ? "☑" : "☐"} {c.item}</li>)}</ul>
        )}
      </div>
    </Section>
  );
}

function Conditions({ items, appId, onDone }: { items: any[]; appId: string; onDone: () => void }) {
  const { tr, can } = useAuth();
  const [err, setErr] = useState("");
  const fulfil = async (c: any, waive: boolean) => {
    const note = window.prompt(tr(waive ? "Reason for waiving" : "Evidence or note"));
    if (note === null) return;
    try {
      await apiFetch(`/loan-applications/${appId}/conditions/${c.id}/fulfil`, { method: "POST", body: JSON.stringify({ note, waive }) });
      onDone();
    } catch (e) { setErr(errorText(e)); }
  };
  return (
    <>
      {err && <div className="mb-2 rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
      <ul className="divide-y divide-border text-sm">
        {items.map((c) => (
          <li key={c.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
            <div className="khmer-safe">{c.text} <span className="text-xs text-muted-foreground">· {tr(statusLabel(c.stage))}</span>
              {c.note && <div className="text-xs text-muted-foreground">{c.note} {c.fulfilled_by ? `· ${c.fulfilled_by} ${fmtDateTime(c.fulfilled_at)}` : ""}</div>}</div>
            <div className="flex items-center gap-2">
              <StatusBadge status={c.status} />
              {c.status === "OPEN" && can("loans", "update") && <Button size="sm" variant="outline" onClick={() => fulfil(c, false)}>{tr("Mark fulfilled")}</Button>}
              {c.status === "OPEN" && can("approvals", "approve") && <Button size="sm" variant="ghost" onClick={() => fulfil(c, true)}>{tr("Waive")}</Button>}
            </div>
          </li>
        ))}
      </ul>
    </>
  );
}

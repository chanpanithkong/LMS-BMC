"use client";
// PG-06 Loan applications: list and new application (FR-APP-001..003, FR-APP-006).
import React, { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { ClipboardList, Eye, FilePlus2, Hourglass, Plus, Search, ShieldCheck, XCircle } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch, apiFetchPage, PageMeta } from "@/lib/api";
import { APPLICATION_STATUSES, LABELS, errorText, fmtDate, fmtMoney, statusLabel } from "@/lib/lms";
import { Button, Card, Input, Modal, PageHeader, PaginationBar, Select, StatCard } from "@/components/ui";
import { Field, StatusBadge } from "@/components/lms-ui";

interface Row {
  id: string; reference?: string; status: string; borrower_id: string; borrower_code?: string; borrower_name_en?: string; borrower_name_km?: string;
  product_code?: string; product_name_en?: string; product_name_km?: string; branch_code?: string; amount: string; currency: string; term: number;
  frequency: string; current_version: number; required_role?: string; created_by?: string; updated_at: string;
}
interface BorrowerOpt { id: string; customer_code: string; name_en: string; name_km?: string; status: string; phone: string }
interface ProductOpt {
  id: string; code: string; name_en: string; name_km?: string; status: string;
  current_version: { id: string; version_no: number; limits: Record<string, { min: string; max: string }>; min_term: number; max_term: number; frequencies: string[]; amortisations: string[]; default_rate: string; min_rate: string; max_rate: string; rate_unit: string; required_documents?: string[] } | null;
}

const EMPTY = {
  borrower_id: "", product_id: "", amount: "", currency: "USD", term: "", frequency: "", amortisation: "", rate: "", purpose: "",
  expected_disbursement_date: "", monthly_income: "", monthly_expenses: "", existing_installments: "", refinances_loan_id: "",
};

function ApplicationsInner() {
  const { tr, can, lang } = useAuth();
  const params = useSearchParams();
  const router = useRouter();
  const [rows, setRows] = useState<Row[]>([]);
  const [meta, setMeta] = useState<PageMeta>({ page: 1, page_size: 25, total: 0 });
  const [stats, setStats] = useState<Record<string, number>>({});
  const [q, setQ] = useState(params.get("q") || "");
  const [status, setStatus] = useState(params.get("status") || "");
  const [mine, setMine] = useState(false);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [err, setErr] = useState("");
  const [open, setOpen] = useState(params.get("create") === "1");
  const [step, setStep] = useState(1);
  const [form, setForm] = useState({ ...EMPTY, borrower_id: params.get("borrower") || "" });
  const [formErr, setFormErr] = useState("");
  const [saving, setSaving] = useState(false);
  const [bq, setBq] = useState("");
  const [borrowers, setBorrowers] = useState<BorrowerOpt[]>([]);
  const [picked, setPicked] = useState<BorrowerOpt | null>(null);
  const [products, setProducts] = useState<ProductOpt[]>([]);
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const [activeLoans, setActiveLoans] = useState<any[]>([]);

  const load = useCallback(async () => {
    const sp = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
    if (q) sp.set("q", q);
    if (status) sp.set("status", status);
    if (mine) sp.set("mine", "true");
    const res = await apiFetchPage<Row>(`/loan-applications?${sp}`);
    setRows(res.data);
    setMeta(res.meta);
  }, [q, status, mine, page, pageSize]);

  useEffect(() => {
    const t = setTimeout(() => load().then(() => setErr("")).catch((e) => setErr(errorText(e))), 250);
    return () => clearTimeout(t);
  }, [load]);
  useEffect(() => {
    if (!picked?.id) { setActiveLoans([]); return; }
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    apiFetchPage<any>(`/loans?borrower_id=${picked.id}&status=ACTIVE&page_size=50`).then((r) => setActiveLoans(r.data)).catch(() => setActiveLoans([]));
  }, [picked?.id]);
  useEffect(() => { apiFetch<Record<string, number>>("/loan-applications/stats").then(setStats).catch(() => setStats({})); }, []);

  useEffect(() => {
    if (!open) return;
    apiFetch<ProductOpt[]>("/loan-products").then((p) => setProducts(p.filter((x) => x.status === "ACTIVE" && x.current_version))).catch(() => setProducts([]));
  }, [open]);
  useEffect(() => {
    if (!open || step !== 1) return;
    const t = setTimeout(() => {
      const sp = new URLSearchParams({ page_size: "10" });
      if (bq) sp.set("q", bq);
      apiFetchPage<BorrowerOpt>(`/borrowers?${sp}`).then((r) => setBorrowers(r.data)).catch(() => setBorrowers([]));
    }, 250);
    return () => clearTimeout(t);
  }, [bq, open, step]);
  useEffect(() => {
    const pre = params.get("borrower");
    if (pre && open && !picked) apiFetch<BorrowerOpt>(`/borrowers/${pre}`).then(setPicked).catch(() => undefined);
  }, [params, open, picked]);

  const set = (k: keyof typeof EMPTY, v: string) => setForm((f) => ({ ...f, [k]: v }));
  const product = products.find((p) => p.id === form.product_id);
  const v = product?.current_version;
  const limit = v?.limits?.[form.currency];

  const chooseProduct = (id: string) => {
    const p = products.find((x) => x.id === id);
    const cv = p?.current_version;
    setForm((f) => ({
      ...f, product_id: id, currency: cv && !cv.limits[f.currency] ? Object.keys(cv.limits)[0] : f.currency,
      frequency: cv?.frequencies[0] ?? "", amortisation: cv?.amortisations[0] ?? "", rate: cv ? cv.default_rate.replace(/\.?0+$/, "") : "",
      term: f.term || String(cv?.min_term ?? ""),
    }));
  };

  const close = () => { setOpen(false); setStep(1); setForm({ ...EMPTY }); setPicked(null); setFormErr(""); };

  const save = async () => {
    setSaving(true); setFormErr("");
    const blank = (x: string) => (x.trim() ? x.trim() : undefined);
    try {
      const a = await apiFetch<{ id: string }>("/loan-applications", {
        method: "POST",
        body: JSON.stringify({
          borrower_id: picked?.id, product_id: form.product_id, amount: form.amount, currency: form.currency, term: Number(form.term),
          frequency: blank(form.frequency), amortisation: blank(form.amortisation), rate: blank(form.rate), purpose: form.purpose,
          expected_disbursement_date: blank(form.expected_disbursement_date), monthly_income: blank(form.monthly_income),
          monthly_expenses: blank(form.monthly_expenses), existing_installments: blank(form.existing_installments),
          refinances_loan_id: blank(form.refinances_loan_id),
        }),
      });
      close();
      router.push(`/applications/${a.id}`);
    } catch (e) {
      setFormErr(errorText(e));
    } finally {
      setSaving(false);
    }
  };

  const termsOk = useMemo(() => !!(form.product_id && Number(form.amount) > 0 && Number(form.term) > 0 && form.purpose.trim().length >= 3), [form]);
  const inReview = (stats.SUBMITTED ?? 0) + (stats.UNDER_REVIEW ?? 0) + (stats.PENDING_DOCUMENTS ?? 0) + (stats.PENDING_CREDIT_ASSESSMENT ?? 0);

  return (
    <div className="space-y-5">
      <PageHeader icon={ClipboardList} title="Loan Applications" subtitle="Capture, review and track loan applications through credit decision"
        action={can("applications", "create") && (
          <Button onClick={() => setOpen(true)}><Plus className="size-4" /> {tr("New application")}</Button>
        )} />

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <button type="button" className="text-left" onClick={() => { setStatus("DRAFT"); setPage(1); }}>
          <StatCard label="Drafts" value={stats.DRAFT ?? 0} icon={<FilePlus2 className="size-4" />} accent="info" />
        </button>
        <button type="button" className="text-left" onClick={() => { setStatus("SUBMITTED,UNDER_REVIEW,PENDING_DOCUMENTS,PENDING_CREDIT_ASSESSMENT"); setPage(1); }}>
          <StatCard label="In review" value={inReview} icon={<Hourglass className="size-4" />} accent="indigo" />
        </button>
        <button type="button" className="text-left" onClick={() => { setStatus("PENDING_APPROVAL"); setPage(1); }}>
          <StatCard label="Pending approval" value={stats.PENDING_APPROVAL ?? 0} icon={<ShieldCheck className="size-4" />} accent="warning" />
        </button>
        <button type="button" className="text-left" onClick={() => { setStatus("REJECTED"); setPage(1); }}>
          <StatCard label="Rejected" value={stats.REJECTED ?? 0} icon={<XCircle className="size-4" />} accent="danger" />
        </button>
      </div>

      <Card className="p-4">
        <div className="mb-4 flex flex-wrap items-center gap-3">
          <div className="relative min-w-[260px] flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input className="pl-9" placeholder="Reference, customer code or borrower name..." value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
          </div>
          <Select className="w-60" value={APPLICATION_STATUSES.includes(status as never) ? status : status ? "_multi" : ""} onChange={(e) => { setStatus(e.target.value === "_multi" ? status : e.target.value); setPage(1); }}>
            <option value="">{tr("All statuses")}</option>
            {status.includes(",") && <option value="_multi">{tr("In review")}</option>}
            {APPLICATION_STATUSES.map((s) => <option key={s} value={s}>{tr(statusLabel(s))}</option>)}
          </Select>
          <label className="inline-flex items-center gap-2 text-sm khmer-safe">
            <input type="checkbox" checked={mine} onChange={(e) => { setMine(e.target.checked); setPage(1); }} /> {tr("Created by me")}
          </label>
        </div>
        {err && <div className="mb-3 rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-border text-xs font-semibold uppercase text-muted-foreground khmer-safe">
                <th className="px-2 py-2">{tr("Reference")}</th>
                <th className="px-2 py-2">{tr("Borrower")}</th>
                <th className="px-2 py-2">{tr("Product")}</th>
                <th className="px-2 py-2 text-right">{tr("Amount")}</th>
                <th className="px-2 py-2">{tr("Term")}</th>
                <th className="px-2 py-2">{tr("Branch")}</th>
                <th className="px-2 py-2">{tr("Status")}</th>
                <th className="px-2 py-2">{tr("Updated")}</th>
                <th className="px-2 py-2 text-right">{tr("Actions")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rows.map((a) => (
                <tr key={a.id} className="hover:bg-muted/40">
                  <td className="px-2 py-3 font-mono text-xs font-semibold">
                    <Link href={`/applications/${a.id}`} className="text-primary hover:underline">{a.reference ?? tr("Draft")}</Link>
                    {a.current_version > 1 && <span className="ml-1 text-muted-foreground">v{a.current_version}</span>}
                  </td>
                  <td className="px-2 py-3">
                    <div className="font-medium khmer-safe">{lang === "km" && a.borrower_name_km ? a.borrower_name_km : a.borrower_name_en}</div>
                    <div className="font-mono text-xs text-muted-foreground">{a.borrower_code}</div>
                  </td>
                  <td className="px-2 py-3 text-xs khmer-safe">{a.product_code} · {lang === "km" && a.product_name_km ? a.product_name_km : a.product_name_en}</td>
                  <td className="px-2 py-3 text-right font-mono text-xs">{fmtMoney(a.amount, a.currency)}</td>
                  <td className="px-2 py-3 text-xs khmer-safe">{a.term} · {tr(LABELS[a.frequency] ?? a.frequency)}</td>
                  <td className="px-2 py-3 text-xs">{a.branch_code}</td>
                  <td className="px-2 py-3"><StatusBadge status={a.status} /></td>
                  <td className="px-2 py-3 text-xs text-muted-foreground">{fmtDate(a.updated_at)}</td>
                  <td className="px-2 py-3 text-right">
                    <Link href={`/applications/${a.id}`}><Button size="sm" variant="outline" tooltip={tr("Open application")}><Eye className="size-3.5" /></Button></Link>
                  </td>
                </tr>
              ))}
              {rows.length === 0 && <tr><td colSpan={9} className="py-8 text-center text-sm text-muted-foreground">{tr("No records found")}</td></tr>}
            </tbody>
          </table>
        </div>
        <PaginationBar page={meta.page} totalPages={Math.max(1, Math.ceil(meta.total / meta.page_size))} totalItems={meta.total}
          pageSize={meta.page_size} onPageChange={setPage} onPageSizeChange={(s) => { setPageSize(s); setPage(1); }} />
      </Card>

      <Modal open={open} onClose={close} title="New application" maxWidth="max-w-3xl">
        <div className="mb-4 flex gap-2 text-xs">
          {["Borrower", "Product and terms", "Income and debts"].map((s, i) => (
            <span key={s} className={`rounded-full px-3 py-1 khmer-safe ${step === i + 1 ? "bg-primary text-primary-foreground" : step > i + 1 ? "bg-accent text-primary" : "bg-muted text-muted-foreground"}`}>
              {i + 1}. {tr(s)}
            </span>
          ))}
        </div>

        {step === 1 && (
          <div className="space-y-3">
            {picked ? (
              <div className="flex items-center justify-between rounded-lg border border-primary/40 bg-accent/40 p-3 text-sm">
                <div>
                  <div className="font-semibold khmer-safe">{lang === "km" && picked.name_km ? picked.name_km : picked.name_en}</div>
                  <div className="font-mono text-xs text-muted-foreground">{picked.customer_code} · {picked.phone}</div>
                </div>
                <Button size="sm" variant="outline" onClick={() => setPicked(null)}>{tr("Change")}</Button>
              </div>
            ) : (
              <>
                <Input placeholder="Search borrower by code, name or phone..." value={bq} onChange={(e) => setBq(e.target.value)} autoFocus />
                <ul className="max-h-72 divide-y divide-border overflow-y-auto rounded-lg border border-border">
                  {borrowers.map((b) => (
                    <li key={b.id}>
                      <button type="button" disabled={["BLACKLISTED", "DECEASED"].includes(b.status)} onClick={() => setPicked(b)}
                        className="flex w-full items-center justify-between px-3 py-2 text-left text-sm hover:bg-muted/50 disabled:opacity-50">
                        <span className="khmer-safe">{b.name_en}{b.name_km ? ` · ${b.name_km}` : ""}</span>
                        <span className="flex items-center gap-2 font-mono text-xs text-muted-foreground">{b.customer_code} <StatusBadge status={b.status} /></span>
                      </button>
                    </li>
                  ))}
                  {borrowers.length === 0 && <li className="p-3 text-center text-xs text-muted-foreground">{tr("No records found")}</li>}
                </ul>
              </>
            )}
          </div>
        )}

        {step === 2 && (
          <div className="grid gap-3 md:grid-cols-2">
            <Field label="Product" required className="md:col-span-2">
              <Select value={form.product_id} onChange={(e) => chooseProduct(e.target.value)}>
                <option value="">{tr("Choose a product")}</option>
                {products.map((p) => <option key={p.id} value={p.id}>{p.code} · {lang === "km" && p.name_km ? p.name_km : p.name_en}</option>)}
              </Select>
            </Field>
            {v && (
              <>
                <Field label="Currency" required>
                  <Select value={form.currency} onChange={(e) => set("currency", e.target.value)}>
                    {Object.keys(v.limits).map((c) => <option key={c} value={c}>{c}</option>)}
                  </Select>
                </Field>
                <Field label="Amount" required hint={limit ? `${tr("Allowed")}: ${fmtMoney(limit.min, form.currency)} – ${fmtMoney(limit.max, form.currency)}` : undefined}>
                  <Input type="number" min="0" step="any" value={form.amount} onChange={(e) => set("amount", e.target.value)} />
                </Field>
                <Field label="Term (installments)" required hint={`${v.min_term} – ${v.max_term}`}>
                  <Input type="number" min="1" value={form.term} onChange={(e) => set("term", e.target.value)} />
                </Field>
                <Field label="Interest rate (%)" hint={`${tr("Product range")}: ${Number(v.min_rate)} – ${Number(v.max_rate)} % · ${tr(v.rate_unit === "MONTHLY" ? "per month" : "per year")}`}>
                  <Input type="number" min="0" step="any" value={form.rate} onChange={(e) => set("rate", e.target.value)} />
                </Field>
                <Field label="Repayment frequency">
                  <Select value={form.frequency} onChange={(e) => set("frequency", e.target.value)}>
                    {v.frequencies.map((f) => <option key={f} value={f}>{tr(LABELS[f] ?? f)}</option>)}
                  </Select>
                </Field>
                <Field label="Repayment method">
                  <Select value={form.amortisation} onChange={(e) => set("amortisation", e.target.value)}>
                    {v.amortisations.map((f) => <option key={f} value={f}>{tr(LABELS[f] ?? f)}</option>)}
                  </Select>
                </Field>
                <Field label="Expected disbursement date"><Input type="date" value={form.expected_disbursement_date} onChange={(e) => set("expected_disbursement_date", e.target.value)} /></Field>
                <Field label="Purpose" required className="md:col-span-2"><Input value={form.purpose} onChange={(e) => set("purpose", e.target.value)} /></Field>
                {activeLoans.length > 0 && (
                  <Field label="Refinances loan" className="md:col-span-2" hint="Optional. The new loan pays this loan off at disbursement (needs refinancing switched on).">
                    <Select value={form.refinances_loan_id} onChange={(e) => set("refinances_loan_id", e.target.value)}>
                      <option value="">{tr("None")}</option>
                      {activeLoans.filter((l) => l.currency === form.currency).map((l) => <option key={l.id} value={l.id}>{l.account_no} · {l.currency} {l.principal}</option>)}
                    </Select>
                  </Field>
                )}
                {v.required_documents && v.required_documents.length > 0 && (
                  <p className="md:col-span-2 text-xs text-muted-foreground khmer-safe">{tr("Required documents")}: {v.required_documents.join(", ")}</p>
                )}
              </>
            )}
          </div>
        )}

        {step === 3 && (
          <div className="space-y-3">
            <p className="text-xs text-muted-foreground khmer-safe">{tr("Leave blank to use the income and debts recorded on the borrower profile.")}</p>
            <div className="grid gap-3 md:grid-cols-3">
              <Field label="Monthly income"><Input type="number" min="0" step="any" value={form.monthly_income} onChange={(e) => set("monthly_income", e.target.value)} /></Field>
              <Field label="Monthly expenses"><Input type="number" min="0" step="any" value={form.monthly_expenses} onChange={(e) => set("monthly_expenses", e.target.value)} /></Field>
              <Field label="Existing installments per month"><Input type="number" min="0" step="any" value={form.existing_installments} onChange={(e) => set("existing_installments", e.target.value)} /></Field>
            </div>
            <p className="text-xs text-muted-foreground khmer-safe">{tr("The application is saved as a draft. Check the preliminary installment and documents before submitting.")}</p>
          </div>
        )}

        {formErr && <div className="mt-3 rounded-lg bg-danger-soft p-2 text-xs text-danger">{formErr}</div>}
        <div className="mt-5 flex justify-between gap-2">
          <Button variant="outline" onClick={() => (step === 1 ? close() : setStep(step - 1))}>{tr(step === 1 ? "Cancel" : "Back")}</Button>
          {step < 3 ? (
            <Button disabled={(step === 1 && !picked) || (step === 2 && !termsOk)} onClick={() => setStep(step + 1)}>{tr("Next")}</Button>
          ) : (
            <Button disabled={saving} onClick={save}>{tr("Save draft")}</Button>
          )}
        </div>
      </Modal>
    </div>
  );
}

export default function ApplicationsPage() {
  return (
    <Suspense fallback={null}>
      <ApplicationsInner />
    </Suspense>
  );
}

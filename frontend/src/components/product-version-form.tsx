"use client";
// Editor for a loan product version (FR-PRD-002..008). Validation is repeated on the server.
import React from "react";
import { useAuth } from "@/components/auth-provider";
import { AMORTISATIONS, DAY_COUNTS, FREQUENCIES, GRACE_TYPES, INTEREST_METHODS, LABELS } from "@/lib/lms";
import { Input, Select } from "@/components/ui";

export interface VersionDraft {
  effective_from: string; change_summary: string;
  usd_on: boolean; usd_min: string; usd_max: string; khr_on: boolean; khr_min: string; khr_max: string;
  min_term: string; max_term: string; interest_method: string; rate_type: string; rate_unit: string;
  default_rate: string; min_rate: string; max_rate: string; rate_index: string; rate_margin: string; day_count: string;
  frequencies: string[]; amortisations: string[]; grace_types: string[]; max_grace_periods: string; business_day_rule: string;
  khr_rounding_increment: string; processing_fee_pct: string; penalty_daily_pct: string; penalty_grace_days: string;
  collateral_required: boolean; collateral_coverage: string; guarantor_required: boolean; min_age: string; max_age: string;
  min_income: string; borrower_types: string[]; required_documents: string[]; early_allowed: boolean; early_notice: string;
  early_fee_pct: string; resched_allowed: boolean; write_off_days: string;
  advance_rule: string; prepay_option: string; tranches_allowed: boolean; max_tranches: string;
}

const VALID: Record<string, readonly string[]> = {
  REDUCING: AMORTISATIONS, FLAT: ["EQUAL_INSTALLMENT", "BULLET"], SIMPLE: ["INTEREST_ONLY", "BULLET"],
};
const DOC_CODES = ["ID", "PHOTO", "INCOME", "BUSINESS", "AGREEMENT", "COLLATERAL", "GUARANTOR"];

const s = (v: unknown, d = "") => (v === null || v === undefined ? d : String(v));
const trimZero = (v: string) => (v.includes(".") ? v.replace(/\.?0+$/, "") : v);

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function draftFromVersion(v: any | null): VersionDraft {
  const today = new Date(Date.now() + 7 * 3600_000).toISOString().slice(0, 10);
  const lim = v?.limits ?? { USD: { min: "100", max: "5000" } };
  const fee = (v?.fees ?? []).find((x: { code: string }) => x.code === "PROCESSING");
  return {
    effective_from: v ? (v.effective_from < today ? today : v.effective_from) : today, change_summary: s(v?.change_summary),
    usd_on: !!lim.USD, usd_min: s(lim.USD?.min, "100"), usd_max: s(lim.USD?.max, "5000"),
    khr_on: !!lim.KHR, khr_min: s(lim.KHR?.min, "400000"), khr_max: s(lim.KHR?.max, "20000000"),
    min_term: s(v?.min_term, "3"), max_term: s(v?.max_term, "36"), interest_method: s(v?.interest_method, "REDUCING"),
    rate_type: s(v?.rate_type, "FIXED"), rate_unit: s(v?.rate_unit, "ANNUAL"),
    default_rate: trimZero(s(v?.default_rate, "18")), min_rate: trimZero(s(v?.min_rate, "12")), max_rate: trimZero(s(v?.max_rate, "24")),
    rate_index: s(v?.rate_index), rate_margin: s(v?.rate_margin), day_count: s(v?.day_count, "30/360"),
    frequencies: v?.frequencies ?? ["MONTHLY"], amortisations: v?.amortisations ?? ["EQUAL_INSTALLMENT"],
    grace_types: v?.grace_types ?? ["NONE"], max_grace_periods: s(v?.max_grace_periods, "0"),
    business_day_rule: s(v?.business_day_rule, "FOLLOWING"), khr_rounding_increment: s(v?.khr_rounding_increment ? trimZero(String(v.khr_rounding_increment)) : ""),
    processing_fee_pct: s(fee?.value, "0"), penalty_daily_pct: s(v?.penalty?.daily_rate_pct, "0.1"), penalty_grace_days: s(v?.penalty?.grace_days, "3"),
    collateral_required: !!v?.collateral?.required, collateral_coverage: s(v?.collateral?.min_coverage_pct, "0"),
    guarantor_required: !!v?.guarantor?.required, min_age: s(v?.eligibility?.min_age, "18"), max_age: s(v?.eligibility?.max_age, "65"),
    min_income: s(v?.eligibility?.min_monthly_income_usd, "0"), borrower_types: v?.eligibility?.borrower_types ?? ["INDIVIDUAL"],
    required_documents: v?.required_documents ?? ["ID"], early_allowed: v?.early_repayment?.allowed ?? true,
    early_notice: s(v?.early_repayment?.notice_days, "7"), early_fee_pct: s(v?.early_repayment?.fee_pct, "0"),
    resched_allowed: v?.rescheduling?.allowed ?? true, write_off_days: s(v?.delinquency?.write_off_days, "360"),
    advance_rule: s(v?.delinquency?.waterfall?.advance, "HOLD_UNAPPLIED"), prepay_option: s(v?.delinquency?.waterfall?.prepay_option, "REDUCE_TERM"),
    tranches_allowed: !!v?.disbursement?.tranches_allowed, max_tranches: s(v?.disbursement?.max_tranches, "2"),
  };
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function versionPayload(d: VersionDraft, base: any | null): Record<string, unknown> {
  const limits: Record<string, { min: string; max: string }> = {};
  if (d.usd_on) limits.USD = { min: d.usd_min, max: d.usd_max };
  if (d.khr_on) limits.KHR = { min: d.khr_min, max: d.khr_max };
  return {
    effective_from: d.effective_from, change_summary: d.change_summary || null, limits,
    min_term: Number(d.min_term), max_term: Number(d.max_term), interest_method: d.interest_method, rate_type: d.rate_type,
    rate_unit: d.rate_unit, default_rate: d.default_rate, min_rate: d.min_rate, max_rate: d.max_rate,
    rate_index: d.rate_type === "VARIABLE" ? d.rate_index || null : null, rate_margin: d.rate_type === "VARIABLE" && d.rate_margin ? d.rate_margin : null,
    day_count: d.day_count, frequencies: d.frequencies, amortisations: d.amortisations, grace_types: d.grace_types.length ? d.grace_types : ["NONE"],
    max_grace_periods: Number(d.max_grace_periods || 0), business_day_rule: d.business_day_rule,
    khr_rounding_increment: d.khr_rounding_increment || null,
    fees: Number(d.processing_fee_pct) > 0 ? [{ code: "PROCESSING", basis: "PERCENT", value: d.processing_fee_pct, timing: "DEDUCTED" }] : [],
    penalty: { ...(base?.penalty ?? {}), daily_rate_pct: d.penalty_daily_pct, grace_days: Number(d.penalty_grace_days || 0), base: base?.penalty?.base ?? "OVERDUE_INSTALLMENT" },
    collateral: { ...(base?.collateral ?? {}), required: d.collateral_required, min_coverage_pct: d.collateral_coverage },
    guarantor: { ...(base?.guarantor ?? {}), required: d.guarantor_required, min_count: d.guarantor_required ? Math.max(1, base?.guarantor?.min_count ?? 1) : 0 },
    eligibility: { ...(base?.eligibility ?? {}), min_age: Number(d.min_age), max_age: Number(d.max_age), min_monthly_income_usd: d.min_income, borrower_types: d.borrower_types },
    approval_matrix: base?.approval_matrix ?? [{ max_amount_usd: "1000", level: "BRMGR" }, { max_amount_usd: "10000", level: "CREDAPPR" }, { max_amount_usd: "1000000", level: "OWNER" }],
    required_documents: d.required_documents,
    early_repayment: { ...(base?.early_repayment ?? {}), allowed: d.early_allowed, notice_days: Number(d.early_notice || 0), fee_pct: d.early_fee_pct },
    rescheduling: { ...(base?.rescheduling ?? {}), allowed: d.resched_allowed },
    delinquency: { ...(base?.delinquency ?? { par_buckets: [1, 30, 60, 90, 180] }), write_off_days: Number(d.write_off_days || 0),
      waterfall: { components: ["PENALTY", "FEE", "INTEREST", "PRINCIPAL"], installments: "OLDEST_FIRST", ...(base?.delinquency?.waterfall ?? {}),
        advance: d.advance_rule, prepay_option: d.prepay_option } },
    disbursement: d.tranches_allowed ? { tranches_allowed: true, max_tranches: Number(d.max_tranches || 2) } : { tranches_allowed: false, max_tranches: 1 },
  };
}

function F({ label, children, className }: { label: string; children: React.ReactNode; className?: string }) {
  const { tr } = useAuth();
  return <label className={`block text-xs font-medium text-muted-foreground khmer-safe ${className ?? ""}`}>{tr(label)}<div className="mt-1">{children}</div></label>;
}

function Chips({ options, value, onChange, disabled }: { options: readonly string[]; value: string[]; onChange: (v: string[]) => void; disabled?: (o: string) => boolean }) {
  const { tr } = useAuth();
  return (
    <div className="flex flex-wrap gap-1.5">
      {options.map((o) => {
        const on = value.includes(o);
        const off = disabled?.(o) ?? false;
        return (
          <button key={o} type="button" disabled={off && !on}
            onClick={() => onChange(on ? value.filter((x) => x !== o) : [...value, o])}
            className={`rounded-full border px-2.5 py-1 text-xs khmer-safe transition-colors ${on ? (off ? "border-danger bg-danger-soft text-danger" : "border-primary bg-accent text-primary") : "border-border text-muted-foreground hover:border-primary/40"} disabled:opacity-40`}>
            {tr(LABELS[o] ?? o)}
          </button>
        );
      })}
    </div>
  );
}

function Fieldset({ title, children }: { title: string; children: React.ReactNode }) {
  const { tr } = useAuth();
  return (
    <fieldset className="grid gap-3 rounded-lg border border-border p-3 md:grid-cols-4">
      <legend className="px-1 text-xs font-semibold text-foreground khmer-safe">{tr(title)}</legend>
      {children}
    </fieldset>
  );
}

export function VersionForm({ d, onChange }: { d: VersionDraft; onChange: (d: VersionDraft) => void }) {
  const { tr } = useAuth();
  const set = <K extends keyof VersionDraft>(k: K, v: VersionDraft[K]) => onChange({ ...d, [k]: v });
  const valid = VALID[d.interest_method] ?? [];
  return (
    <div className="space-y-4">
      <Fieldset title="Version">
        <F label="Effective from"><Input type="date" value={d.effective_from} onChange={(e) => set("effective_from", e.target.value)} required /></F>
        <F label="Change summary" className="md:col-span-3"><Input value={d.change_summary} onChange={(e) => set("change_summary", e.target.value)} /></F>
      </Fieldset>

      <Fieldset title="Limits and currencies">
        <label className="flex items-center gap-2 text-xs khmer-safe md:col-span-4"><input type="checkbox" checked={d.usd_on} onChange={(e) => set("usd_on", e.target.checked)} /> USD</label>
        {d.usd_on && (<><F label="USD minimum"><Input type="number" min="1" value={d.usd_min} onChange={(e) => set("usd_min", e.target.value)} /></F><F label="USD maximum"><Input type="number" min="1" value={d.usd_max} onChange={(e) => set("usd_max", e.target.value)} /></F></>)}
        <label className="flex items-center gap-2 text-xs khmer-safe md:col-span-4"><input type="checkbox" checked={d.khr_on} onChange={(e) => set("khr_on", e.target.checked)} /> KHR</label>
        {d.khr_on && (<><F label="KHR minimum"><Input type="number" min="1" value={d.khr_min} onChange={(e) => set("khr_min", e.target.value)} /></F><F label="KHR maximum"><Input type="number" min="1" value={d.khr_max} onChange={(e) => set("khr_max", e.target.value)} /></F>
          <F label="Round KHR installments up to"><Input type="number" min="1" placeholder="100" value={d.khr_rounding_increment} onChange={(e) => set("khr_rounding_increment", e.target.value)} /></F></>)}
        <F label="Minimum term"><Input type="number" min="1" value={d.min_term} onChange={(e) => set("min_term", e.target.value)} /></F>
        <F label="Maximum term"><Input type="number" min="1" value={d.max_term} onChange={(e) => set("max_term", e.target.value)} /></F>
      </Fieldset>

      <Fieldset title="Interest">
        <F label="Interest method">
          <Select value={d.interest_method} onChange={(e) => onChange({ ...d, interest_method: e.target.value })}>
            {INTEREST_METHODS.map((x) => <option key={x} value={x}>{tr(LABELS[x])}</option>)}
          </Select>
        </F>
        <F label="Day count"><Select value={d.day_count} onChange={(e) => set("day_count", e.target.value)}>{DAY_COUNTS.map((x) => <option key={x} value={x}>{tr(LABELS[x])}</option>)}</Select></F>
        <F label="Rate type"><Select value={d.rate_type} onChange={(e) => set("rate_type", e.target.value)}><option value="FIXED">{tr("Fixed")}</option><option value="VARIABLE">{tr("Variable")}</option></Select></F>
        <F label="Rate unit"><Select value={d.rate_unit} onChange={(e) => set("rate_unit", e.target.value)}><option value="ANNUAL">{tr("per year")}</option><option value="MONTHLY">{tr("per month")}</option></Select></F>
        <F label="Default rate %"><Input type="number" step="0.0001" min="0" value={d.default_rate} onChange={(e) => set("default_rate", e.target.value)} /></F>
        <F label="Minimum rate %"><Input type="number" step="0.0001" min="0" value={d.min_rate} onChange={(e) => set("min_rate", e.target.value)} /></F>
        <F label="Maximum rate %"><Input type="number" step="0.0001" min="0" value={d.max_rate} onChange={(e) => set("max_rate", e.target.value)} /></F>
        {d.rate_type === "VARIABLE" && (<><F label="Index"><Input value={d.rate_index} onChange={(e) => set("rate_index", e.target.value)} /></F><F label="Margin %"><Input type="number" step="0.0001" value={d.rate_margin} onChange={(e) => set("rate_margin", e.target.value)} /></F></>)}
      </Fieldset>

      <Fieldset title="Repayment">
        <F label="Frequencies" className="md:col-span-4"><Chips options={FREQUENCIES} value={d.frequencies} onChange={(v) => set("frequencies", v)} /></F>
        <F label="Amortisation methods" className="md:col-span-4">
          <Chips options={AMORTISATIONS} value={d.amortisations} onChange={(v) => set("amortisations", v)} disabled={(o) => !valid.includes(o)} />
          {d.amortisations.some((a) => !valid.includes(a)) && (
            <p className="mt-1 text-[11px] text-danger khmer-safe">UNSUPPORTED_METHOD_COMBINATION — {tr("remove the highlighted methods")}</p>
          )}
        </F>
        <F label="Grace types" className="md:col-span-3"><Chips options={GRACE_TYPES} value={d.grace_types} onChange={(v) => set("grace_types", v)} /></F>
        <F label="Maximum grace periods"><Input type="number" min="0" max="24" value={d.max_grace_periods} onChange={(e) => set("max_grace_periods", e.target.value)} /></F>
        <F label="Non-business-day payments">
          <Select value={d.business_day_rule} onChange={(e) => set("business_day_rule", e.target.value)}>
            <option value="FOLLOWING">{tr("Next business day")}</option>
            <option value="PRECEDING">{tr("Previous business day")}</option>
            <option value="MODIFIED_FOLLOWING">{tr("Modified following")}</option>
            <option value="NONE">{tr("No adjustment")}</option>
          </Select>
        </F>
      </Fieldset>

      <Fieldset title="Fees, penalties and early repayment">
        <F label="Processing fee %"><Input type="number" step="0.01" min="0" value={d.processing_fee_pct} onChange={(e) => set("processing_fee_pct", e.target.value)} /></F>
        <F label="Penalty % per day"><Input type="number" step="0.001" min="0" value={d.penalty_daily_pct} onChange={(e) => set("penalty_daily_pct", e.target.value)} /></F>
        <F label="Penalty grace days"><Input type="number" min="0" value={d.penalty_grace_days} onChange={(e) => set("penalty_grace_days", e.target.value)} /></F>
        <F label="Write-off after days overdue"><Input type="number" min="0" value={d.write_off_days} onChange={(e) => set("write_off_days", e.target.value)} /></F>
        <F label="Payment in advance"><Select value={d.advance_rule} onChange={(e) => set("advance_rule", e.target.value)}>
          <option value="HOLD_UNAPPLIED">{tr("Hold until due")}</option><option value="PREPAY_PRINCIPAL">{tr("Prepay principal")}</option></Select></F>
        {d.advance_rule === "PREPAY_PRINCIPAL" && <F label="After a prepayment"><Select value={d.prepay_option} onChange={(e) => set("prepay_option", e.target.value)}>
          <option value="REDUCE_TERM">{tr("Reduce the term")}</option><option value="REDUCE_INSTALLMENT">{tr("Reduce the installment")}</option></Select></F>}
        <label className="flex items-center gap-2 text-xs khmer-safe"><input type="checkbox" checked={d.early_allowed} onChange={(e) => set("early_allowed", e.target.checked)} /> {tr("Early repayment allowed")}</label>
        <F label="Notice days"><Input type="number" min="0" value={d.early_notice} onChange={(e) => set("early_notice", e.target.value)} /></F>
        <F label="Early repayment fee %"><Input type="number" step="0.01" min="0" value={d.early_fee_pct} onChange={(e) => set("early_fee_pct", e.target.value)} /></F>
        <label className="flex items-center gap-2 text-xs khmer-safe"><input type="checkbox" checked={d.resched_allowed} onChange={(e) => set("resched_allowed", e.target.checked)} /> {tr("Rescheduling allowed")}</label>
        <label className="flex items-center gap-2 text-xs khmer-safe"><input type="checkbox" checked={d.tranches_allowed} onChange={(e) => set("tranches_allowed", e.target.checked)} /> {tr("Disburse in tranches")}</label>
        {d.tranches_allowed && <F label="Maximum tranches"><Input type="number" min="2" max="12" value={d.max_tranches} onChange={(e) => set("max_tranches", e.target.value)} /></F>}
      </Fieldset>

      <Fieldset title="Eligibility, security and documents">
        <F label="Minimum age"><Input type="number" min="0" value={d.min_age} onChange={(e) => set("min_age", e.target.value)} /></F>
        <F label="Maximum age"><Input type="number" min="0" value={d.max_age} onChange={(e) => set("max_age", e.target.value)} /></F>
        <F label="Minimum monthly income (USD)"><Input type="number" min="0" value={d.min_income} onChange={(e) => set("min_income", e.target.value)} /></F>
        <F label="Borrower types"><Chips options={["INDIVIDUAL", "BUSINESS"]} value={d.borrower_types} onChange={(v) => set("borrower_types", v)} /></F>
        <label className="flex items-center gap-2 text-xs khmer-safe"><input type="checkbox" checked={d.collateral_required} onChange={(e) => set("collateral_required", e.target.checked)} /> {tr("Collateral required")}</label>
        <F label="Minimum coverage %"><Input type="number" min="0" value={d.collateral_coverage} onChange={(e) => set("collateral_coverage", e.target.value)} /></F>
        <label className="flex items-center gap-2 text-xs khmer-safe md:col-span-2"><input type="checkbox" checked={d.guarantor_required} onChange={(e) => set("guarantor_required", e.target.checked)} /> {tr("Guarantor required")}</label>
        <F label="Required documents" className="md:col-span-4"><Chips options={DOC_CODES} value={d.required_documents} onChange={(v) => set("required_documents", v)} /></F>
      </Fieldset>
    </div>
  );
}

"use client";
// Loan calculator: stateless schedule preview from the server engine (FR-CALC-001..008, FR-PRD-011).
import React, { Suspense, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Calculator } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { AMORTISATIONS, DAY_COUNTS, FREQUENCIES, GRACE_TYPES, INTEREST_METHODS, LABELS, errorText } from "@/lib/lms";
import { Button, Card, Input, PageHeader, Select } from "@/components/ui";
import { ScheduleResult, ScheduleView } from "@/components/schedule-table";

interface ProductVersion { id: string; version_no: number; interest_method: string; amortisations: string[]; frequencies: string[]; day_count: string; default_rate: string; rate_unit: string; limits: Record<string, { min: string; max: string }>; min_term: number; max_term: number; grace_types: string[] }
interface Product { id: string; code: string; name_en: string; name_km?: string; status: string; current_version: ProductVersion | null }

// Defined at module level so inputs keep focus between renders.
function L({ label, children }: { label: string; children: React.ReactNode }) {
  const { tr } = useAuth();
  return <label className="block text-xs font-medium text-muted-foreground khmer-safe">{tr(label)}<div className="mt-1">{children}</div></label>;
}

const today = () => new Date(Date.now() + 7 * 3600_000).toISOString().slice(0, 10);

function CalculatorInner() {
  const { tr, lang } = useAuth();
  const params = useSearchParams();
  const [products, setProducts] = useState<Product[]>([]);
  const [productId, setProductId] = useState(params.get("product") || "");
  const [f, setF] = useState({
    principal: "1200", currency: "USD", term: "12", annual_rate: "18", rate_unit: "ANNUAL", interest_method: "REDUCING",
    amortisation: "EQUAL_INSTALLMENT", day_count: "30/360", frequency: "MONTHLY", disbursement_date: today(), first_due_date: "",
    grace_type: "NONE", grace_periods: "0", rounding_increment: "",
  });
  const [result, setResult] = useState<ScheduleResult | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f, v: string) => setF((s) => ({ ...s, [k]: v }));

  useEffect(() => { apiFetch<Product[]>("/loan-products?include_retired=false").then(setProducts).catch(() => setProducts([])); }, []);
  const version = useMemo(() => products.find((p) => p.id === productId)?.current_version ?? null, [products, productId]);

  useEffect(() => {
    if (!version) return;
    setF((s) => ({
      ...s, interest_method: version.interest_method, amortisation: version.amortisations[0], frequency: version.frequencies[0],
      day_count: version.day_count, annual_rate: version.default_rate.replace(/\.?0+$/, ""), rate_unit: version.rate_unit,
      currency: Object.keys(version.limits)[0] ?? "USD", grace_type: "NONE", grace_periods: "0",
    }));
  }, [version]);

  const allowedAmort = version ? version.amortisations : AMORTISATIONS.filter((a) => ({ REDUCING: AMORTISATIONS, FLAT: ["EQUAL_INSTALLMENT", "BULLET"], SIMPLE: ["INTEREST_ONLY", "BULLET"] } as Record<string, readonly string[]>)[f.interest_method].includes(a));

  const calculate = async (e?: React.FormEvent) => {
    e?.preventDefault();
    setBusy(true);
    setErr("");
    try {
      const body = {
        principal: f.principal, currency: f.currency, term: Number(f.term), annual_rate: f.annual_rate, rate_unit: f.rate_unit,
        interest_method: f.interest_method, amortisation: f.amortisation, day_count: f.day_count, frequency: f.frequency,
        disbursement_date: f.disbursement_date, first_due_date: f.first_due_date || null, grace_type: f.grace_type,
        grace_periods: Number(f.grace_periods || 0), rounding_increment: f.rounding_increment || null,
        product_version_id: version?.id ?? null,
      };
      setResult(await apiFetch<ScheduleResult>("/calculations/schedule-preview", { method: "POST", body: JSON.stringify(body) }));
    } catch (ex) {
      setErr(errorText(ex));
      setResult(null);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-5">
      <PageHeader icon={Calculator} title="Loan Calculator" subtitle="Repayment schedules calculated by the server engine with decimal arithmetic" />
      <Card className="p-4">
        <form onSubmit={calculate} className="grid gap-3 md:grid-cols-4">
          <L label="Product">
            <Select value={productId} onChange={(e) => setProductId(e.target.value)}>
              <option value="">{tr("No product (free terms)")}</option>
              {products.filter((p) => p.current_version).map((p) => <option key={p.id} value={p.id}>{p.code} · {lang === "km" && p.name_km ? p.name_km : p.name_en}</option>)}
            </Select>
          </L>
          <L label="Principal"><Input type="number" min="1" step="0.01" value={f.principal} onChange={(e) => set("principal", e.target.value)} required /></L>
          <L label="Currency">
            <Select value={f.currency} onChange={(e) => set("currency", e.target.value)}>
              {(version ? Object.keys(version.limits) : ["USD", "KHR"]).map((c) => <option key={c} value={c}>{c}</option>)}
            </Select>
          </L>
          <L label="Term (installments)"><Input type="number" min="1" max="600" value={f.term} onChange={(e) => set("term", e.target.value)} required /></L>
          <L label="Interest rate %">
            <div className="flex gap-2">
              <Input type="number" min="0" step="0.0001" value={f.annual_rate} onChange={(e) => set("annual_rate", e.target.value)} required />
              <Select className="w-32" value={f.rate_unit} onChange={(e) => set("rate_unit", e.target.value)}>
                <option value="ANNUAL">{tr("per year")}</option>
                <option value="MONTHLY">{tr("per month")}</option>
              </Select>
            </div>
          </L>
          <L label="Interest method">
            <Select value={f.interest_method} disabled={!!version} onChange={(e) => { set("interest_method", e.target.value); set("amortisation", e.target.value === "SIMPLE" ? "BULLET" : "EQUAL_INSTALLMENT"); }}>
              {INTEREST_METHODS.map((x) => <option key={x} value={x}>{tr(LABELS[x])}</option>)}
            </Select>
          </L>
          <L label="Amortisation">
            <Select value={f.amortisation} onChange={(e) => set("amortisation", e.target.value)}>
              {allowedAmort.map((x) => <option key={x} value={x}>{tr(LABELS[x])}</option>)}
            </Select>
          </L>
          <L label="Frequency">
            <Select value={f.frequency} onChange={(e) => set("frequency", e.target.value)}>
              {(version ? version.frequencies : FREQUENCIES).map((x) => <option key={x} value={x}>{tr(LABELS[x])}</option>)}
            </Select>
          </L>
          <L label="Day count">
            <Select value={f.day_count} disabled={!!version} onChange={(e) => set("day_count", e.target.value)}>
              {DAY_COUNTS.map((x) => <option key={x} value={x}>{tr(LABELS[x])}</option>)}
            </Select>
          </L>
          <L label="Disbursement date"><Input type="date" value={f.disbursement_date} onChange={(e) => set("disbursement_date", e.target.value)} required /></L>
          <L label="First due date (optional)"><Input type="date" value={f.first_due_date} onChange={(e) => set("first_due_date", e.target.value)} /></L>
          <L label="Grace">
            <div className="flex gap-2">
              <Select value={f.grace_type} onChange={(e) => set("grace_type", e.target.value)}>
                {(version ? version.grace_types : GRACE_TYPES).map((x) => <option key={x} value={x}>{tr(LABELS[x])}</option>)}
              </Select>
              <Input className="w-20" type="number" min="0" max="24" value={f.grace_periods} disabled={f.grace_type === "NONE"} onChange={(e) => set("grace_periods", e.target.value)} />
            </div>
          </L>
          {f.currency === "KHR" && (
            <L label="Round installments up to (riel)"><Input type="number" min="1" placeholder="e.g. 100" value={f.rounding_increment} onChange={(e) => set("rounding_increment", e.target.value)} /></L>
          )}
          <div className="flex items-end md:col-span-4 md:justify-end">
            <Button type="submit" disabled={busy}><Calculator className="size-4" /> {tr("Calculate schedule")}</Button>
          </div>
        </form>
        {version && (
          <p className="mt-3 text-xs text-muted-foreground khmer-safe">
            {tr("Product limits")}: {Object.entries(version.limits).map(([c, l]) => `${c} ${l.min}–${l.max}`).join(" · ")} · {tr("term")} {version.min_term}–{version.max_term}
          </p>
        )}
        {err && <div className="mt-3 rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
      </Card>
      {result && <ScheduleView s={result} currency={f.currency} />}
    </div>
  );
}

export default function CalculatorPage() {
  return (
    <Suspense fallback={null}>
      <CalculatorInner />
    </Suspense>
  );
}

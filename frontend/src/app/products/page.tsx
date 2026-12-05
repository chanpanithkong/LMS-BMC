"use client";
// PG-20 Loan products (FR-PRD-001..011).
import React, { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Package, Plus } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { LABELS, PRODUCT_TYPES, errorText, fmtDate, lmsTone } from "@/lib/lms";
import { Badge, Button, Card, Input, Modal, PageHeader, Select } from "@/components/ui";
import { VersionForm, draftFromVersion, versionPayload } from "@/components/product-version-form";

interface Version { id: string; version_no: number; status: string; effective_from: string; interest_method: string; default_rate: string; rate_unit: string; limits: Record<string, { min: string; max: string }>; min_term: number; max_term: number; frequencies: string[]; amortisations: string[] }
interface Product { id: string; code: string; name_en: string; name_km?: string; product_type: string; status: string; current_version: Version | null; open_version: { id: string; version_no: number; status: string } | null; version_count: number }

const trimZero = (v: string) => (v.includes(".") ? v.replace(/\.?0+$/, "") : v);

function ProductsInner() {
  const { tr, can, lang } = useAuth();
  const params = useSearchParams();
  const router = useRouter();
  const [rows, setRows] = useState<Product[]>([]);
  const [err, setErr] = useState("");
  const [open, setOpen] = useState(params.get("create") === "1");
  const [head, setHead] = useState({ code: "", name_en: "", name_km: "", description: "", product_type: "PERSONAL" });
  const [draft, setDraft] = useState(draftFromVersion(null));
  const [mErr, setMErr] = useState("");

  const load = () => apiFetch<Product[]>("/loan-products").then((r) => { setRows(r); setErr(""); }).catch((e) => setErr(errorText(e)));
  useEffect(() => { load(); }, []);

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    setMErr("");
    try {
      const p = await apiFetch<{ id: string }>("/loan-products", { method: "POST", body: JSON.stringify({ ...head, version: versionPayload(draft, null) }) });
      router.push(`/products/${p.id}`);
    } catch (ex) {
      setMErr(errorText(ex));
    }
  };

  const pending = rows.filter((p) => p.open_version?.status === "PENDING_APPROVAL");

  return (
    <div className="space-y-5">
      <PageHeader icon={Package} title="Loan Products" subtitle="Versioned lending policies; every version is approved by a second user before use"
        action={can("products", "create") && <Button onClick={() => { setDraft(draftFromVersion(null)); setOpen(true); }}><Plus className="size-4" /> {tr("New product")}</Button>} />
      {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
      {pending.length > 0 && can("products", "approve") && (
        <Card className="border-warning/40 bg-warning-soft p-3 text-sm khmer-safe">
          {tr("Versions waiting for your approval")}:{" "}
          {pending.map((p) => <Link key={p.id} href={`/products/${p.id}`} className="mr-2 font-semibold text-primary hover:underline">{p.code} v{p.open_version?.version_no}</Link>)}
        </Card>
      )}
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {rows.map((p) => {
          const v = p.current_version;
          return (
            <Link key={p.id} href={`/products/${p.id}`}>
              <Card interactive className="h-full p-4">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="font-mono text-xs font-semibold text-muted-foreground">{p.code}</div>
                    <div className="text-base font-semibold khmer-safe">{lang === "km" && p.name_km ? p.name_km : p.name_en}</div>
                    <div className="text-xs text-muted-foreground">{tr(p.product_type.charAt(0) + p.product_type.slice(1).toLowerCase().replace("_", "-"))}</div>
                  </div>
                  <div className="flex flex-col items-end gap-1">
                    <Badge tone={lmsTone(p.status)} dot>{tr(p.status === "ACTIVE" ? "Active" : "Retired")}</Badge>
                    {p.open_version && <Badge tone={lmsTone(p.open_version.status)}>{`v${p.open_version.version_no} ${p.open_version.status === "DRAFT" ? tr("draft") : tr("pending")}`}</Badge>}
                  </div>
                </div>
                {v ? (
                  <dl className="mt-3 grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
                    <dt className="text-muted-foreground khmer-safe">{tr("Version in force")}</dt><dd>v{v.version_no} · {fmtDate(v.effective_from)}</dd>
                    <dt className="text-muted-foreground khmer-safe">{tr("Rate")}</dt><dd>{trimZero(v.default_rate)} % {tr(v.rate_unit === "MONTHLY" ? "per month" : "per year")} · {tr(LABELS[v.interest_method])}</dd>
                    <dt className="text-muted-foreground khmer-safe">{tr("Amount")}</dt><dd>{Object.entries(v.limits).map(([c, l]) => `${c} ${Number(l.min).toLocaleString()}–${Number(l.max).toLocaleString()}`).join(" · ")}</dd>
                    <dt className="text-muted-foreground khmer-safe">{tr("Term")}</dt><dd>{v.min_term}–{v.max_term} · {v.frequencies.map((f) => tr(LABELS[f])).join(", ")}</dd>
                  </dl>
                ) : (
                  <p className="mt-3 text-xs text-muted-foreground khmer-safe">{tr("No approved version yet")}</p>
                )}
              </Card>
            </Link>
          );
        })}
      </div>

      <Modal open={open} onClose={() => setOpen(false)} title="New product" maxWidth="max-w-5xl">
        <form onSubmit={create} className="space-y-4">
          <div className="grid gap-3 md:grid-cols-4">
            <label className="text-xs font-medium text-muted-foreground khmer-safe">{tr("Code")}<Input className="mt-1 font-mono uppercase" value={head.code} onChange={(e) => setHead({ ...head, code: e.target.value.toUpperCase() })} required pattern="[A-Z0-9-]{2,20}" /></label>
            <label className="text-xs font-medium text-muted-foreground khmer-safe">{tr("Name (English)")}<Input className="mt-1" value={head.name_en} onChange={(e) => setHead({ ...head, name_en: e.target.value })} required /></label>
            <label className="text-xs font-medium text-muted-foreground khmer-safe">{tr("Name (Khmer)")}<Input className="mt-1" value={head.name_km} onChange={(e) => setHead({ ...head, name_km: e.target.value })} /></label>
            <label className="text-xs font-medium text-muted-foreground khmer-safe">{tr("Type")}
              <Select className="mt-1" value={head.product_type} onChange={(e) => setHead({ ...head, product_type: e.target.value })}>
                {PRODUCT_TYPES.map((t) => <option key={t} value={t}>{tr(t.charAt(0) + t.slice(1).toLowerCase().replace("_", "-"))}</option>)}
              </Select>
            </label>
            <label className="text-xs font-medium text-muted-foreground khmer-safe md:col-span-4">{tr("Description")}<Input className="mt-1" value={head.description} onChange={(e) => setHead({ ...head, description: e.target.value })} /></label>
          </div>
          <VersionForm d={draft} onChange={setDraft} />
          {mErr && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setOpen(false)}>{tr("Cancel")}</Button>
            <Button type="submit">{tr("Save draft")}</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}

export default function ProductsPage() {
  return (
    <Suspense fallback={null}>
      <ProductsInner />
    </Suspense>
  );
}

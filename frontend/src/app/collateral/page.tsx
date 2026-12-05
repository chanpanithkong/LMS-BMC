"use client";
// PG-17 Collateral register and guarantors (FR-CLT-001..003, FR-CLT-009).
import React, { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Eye, Plus, Search, ShieldCheck } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch, apiFetchPage, PageMeta } from "@/lib/api";
import { COLLATERAL_TYPES, errorText, fmtDate, fmtMoney, statusLabel } from "@/lib/lms";
import { Badge, Button, Card, Input, Modal, PageHeader, PaginationBar, Select } from "@/components/ui";
import { Field, StatusBadge, Tabs } from "@/components/lms-ui";

interface Row {
  id: string; code: string; collateral_type: string; identifier: string; description: string; owner_name: string; branch_code?: string;
  location?: string; status: string; current_value?: string; currency?: string; valued_on?: string; needs_revaluation: boolean;
}
interface Guarantor { id: string; name_en: string; name_km?: string; phone: string; occupation?: string; monthly_income?: string; id_masked?: string }
const STATUSES = ["REGISTERED", "UNDER_VERIFICATION", "ACCEPTED", "PLEDGED", "IN_CUSTODY", "RELEASE_AUTHORISED", "RELEASED", "SUBSTITUTED"];
const EMPTY = { collateral_type: "MOTORCYCLE", identifier: "", description: "", owner_name: "", location: "" };

function CollateralInner() {
  const { tr, can, lang } = useAuth();
  const params = useSearchParams();
  const router = useRouter();
  const [tab, setTab] = useState<"assets" | "guarantors">("assets");
  const [rows, setRows] = useState<Row[]>([]);
  const [meta, setMeta] = useState<PageMeta>({ page: 1, page_size: 25, total: 0 });
  const [q, setQ] = useState(params.get("q") || "");
  const [status, setStatus] = useState("");
  const [ctype, setCtype] = useState("");
  const [reval, setReval] = useState(false);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [err, setErr] = useState("");
  const [open, setOpen] = useState(params.get("create") === "1");
  const [form, setForm] = useState({ ...EMPTY });
  const [fErr, setFErr] = useState("");
  const [guarantors, setGuarantors] = useState<Guarantor[]>([]);
  const [gq, setGq] = useState("");

  const load = useCallback(async () => {
    const sp = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
    if (q) sp.set("q", q);
    if (status) sp.set("status", status);
    if (ctype) sp.set("collateral_type", ctype);
    if (reval) sp.set("needs_revaluation", "true");
    const r = await apiFetchPage<Row>(`/collateral?${sp}`);
    setRows(r.data); setMeta(r.meta);
  }, [q, status, ctype, reval, page, pageSize]);
  useEffect(() => {
    const t = setTimeout(() => load().then(() => setErr("")).catch((e) => setErr(errorText(e))), 250);
    return () => clearTimeout(t);
  }, [load]);
  useEffect(() => {
    if (tab !== "guarantors") return;
    const t = setTimeout(() => apiFetch<Guarantor[]>(`/guarantors${gq ? `?q=${encodeURIComponent(gq)}` : ""}`).then(setGuarantors).catch((e) => setErr(errorText(e))), 250);
    return () => clearTimeout(t);
  }, [tab, gq]);

  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setFErr("");
    try {
      const a = await apiFetch<{ id: string }>("/collateral", { method: "POST", body: JSON.stringify({ ...form, location: form.location || undefined }) });
      setOpen(false); setForm({ ...EMPTY });
      router.push(`/collateral/${a.id}`);
    } catch (ex) { setFErr(errorText(ex)); }
  };

  return (
    <div className="space-y-5">
      <PageHeader icon={ShieldCheck} title="Collateral" subtitle="Register, value, hold and release collateral; guarantors"
        action={can("collateral", "create") && <Button onClick={() => setOpen(true)}><Plus className="size-4" /> {tr("Register collateral")}</Button>} />
      <Tabs tabs={[{ key: "assets", label: "Collateral register", count: meta.total }, { key: "guarantors", label: "Guarantors" }]} value={tab} onChange={setTab} />
      {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}

      {tab === "assets" && (
        <Card className="p-4">
          <div className="mb-4 flex flex-wrap items-center gap-3">
            <div className="relative min-w-[240px] flex-1">
              <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input className="pl-9" placeholder="Code, plate or title number, owner..." value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
            </div>
            <Select className="w-44" value={ctype} onChange={(e) => { setCtype(e.target.value); setPage(1); }}>
              <option value="">{tr("All types")}</option>
              {COLLATERAL_TYPES.map((t) => <option key={t} value={t}>{tr(statusLabel(t))}</option>)}
            </Select>
            <Select className="w-48" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
              <option value="">{tr("All statuses")}</option>
              {STATUSES.map((s) => <option key={s} value={s}>{tr(statusLabel(s))}</option>)}
            </Select>
            <label className="inline-flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={reval} onChange={(e) => { setReval(e.target.checked); setPage(1); }} /> {tr("Revaluation due")}</label>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead><tr className="border-b border-border text-xs font-semibold uppercase text-muted-foreground khmer-safe">
                <th className="px-2 py-2">{tr("Code")}</th><th className="px-2 py-2">{tr("Type")}</th><th className="px-2 py-2">{tr("Identifier")}</th>
                <th className="px-2 py-2">{tr("Owner")}</th><th className="px-2 py-2 text-right">{tr("Value")}</th><th className="px-2 py-2">{tr("Valued on")}</th>
                <th className="px-2 py-2">{tr("Location")}</th><th className="px-2 py-2">{tr("Status")}</th><th className="px-2 py-2 text-right">{tr("Actions")}</th></tr></thead>
              <tbody className="divide-y divide-border">
                {rows.map((a) => (
                  <tr key={a.id} className="hover:bg-muted/40">
                    <td className="px-2 py-3 font-mono text-xs font-semibold"><Link href={`/collateral/${a.id}`} className="text-primary hover:underline">{a.code}</Link></td>
                    <td className="px-2 py-3 text-xs khmer-safe">{tr(statusLabel(a.collateral_type))}</td>
                    <td className="px-2 py-3 font-mono text-xs">{a.identifier}</td>
                    <td className="px-2 py-3 khmer-safe">{a.owner_name}<div className="text-xs text-muted-foreground line-clamp-1">{a.description}</div></td>
                    <td className="px-2 py-3 text-right font-mono text-xs">{fmtMoney(a.current_value, a.currency ?? "USD")}</td>
                    <td className="px-2 py-3 text-xs">{fmtDate(a.valued_on)}{a.needs_revaluation && <Badge tone="amber" className="ml-1">{tr("Revalue")}</Badge>}</td>
                    <td className="px-2 py-3 text-xs khmer-safe">{a.location ?? "—"} · {a.branch_code}</td>
                    <td className="px-2 py-3"><StatusBadge status={a.status} /></td>
                    <td className="px-2 py-3 text-right"><Link href={`/collateral/${a.id}`}><Button size="sm" variant="outline" tooltip={tr("Open")}><Eye className="size-3.5" /></Button></Link></td>
                  </tr>
                ))}
                {rows.length === 0 && <tr><td colSpan={9} className="py-8 text-center text-sm text-muted-foreground">{tr("No records found")}</td></tr>}
              </tbody>
            </table>
          </div>
          <PaginationBar page={meta.page} totalPages={Math.max(1, Math.ceil(meta.total / meta.page_size))} totalItems={meta.total}
            pageSize={meta.page_size} onPageChange={setPage} onPageSizeChange={(s) => { setPageSize(s); setPage(1); }} />
        </Card>
      )}

      {tab === "guarantors" && (
        <Card className="p-4">
          <Input className="mb-3" placeholder="Search guarantors by name or phone..." value={gq} onChange={(e) => setGq(e.target.value)} />
          <table className="w-full text-left text-sm">
            <thead><tr className="border-b border-border text-xs font-semibold uppercase text-muted-foreground khmer-safe">
              <th className="px-2 py-2">{tr("Name")}</th><th className="px-2 py-2">{tr("Phone")}</th><th className="px-2 py-2">{tr("Identification")}</th>
              <th className="px-2 py-2">{tr("Occupation")}</th><th className="px-2 py-2 text-right">{tr("Monthly income")}</th></tr></thead>
            <tbody className="divide-y divide-border">
              {guarantors.map((g) => (
                <tr key={g.id}><td className="px-2 py-2 khmer-safe">{lang === "km" && g.name_km ? g.name_km : g.name_en}</td><td className="px-2 py-2 font-mono text-xs">{g.phone}</td>
                  <td className="px-2 py-2 font-mono text-xs">{g.id_masked ?? "—"}</td><td className="px-2 py-2 text-xs">{g.occupation ?? "—"}</td>
                  <td className="px-2 py-2 text-right font-mono text-xs">{fmtMoney(g.monthly_income)}</td></tr>
              ))}
              {guarantors.length === 0 && <tr><td colSpan={5} className="py-8 text-center text-sm text-muted-foreground">{tr("No records found")}</td></tr>}
            </tbody>
          </table>
          <p className="mt-2 text-[11px] text-muted-foreground khmer-safe">{tr("Guarantors are added from the application they guarantee.")}</p>
        </Card>
      )}

      <Modal open={open} onClose={() => setOpen(false)} title="Register collateral">
        <form className="grid gap-3 md:grid-cols-2" onSubmit={save}>
          <Field label="Type" required><Select value={form.collateral_type} onChange={(e) => setForm({ ...form, collateral_type: e.target.value })}>
            {COLLATERAL_TYPES.map((t) => <option key={t} value={t}>{tr(statusLabel(t))}</option>)}</Select></Field>
          <Field label="Identifier (plate, title or serial number)" required><Input value={form.identifier} onChange={(e) => setForm({ ...form, identifier: e.target.value })} required /></Field>
          <Field label="Description" required className="md:col-span-2"><Input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} required /></Field>
          <Field label="Legal owner" required><Input value={form.owner_name} onChange={(e) => setForm({ ...form, owner_name: e.target.value })} required /></Field>
          <Field label="Location"><Input value={form.location} onChange={(e) => setForm({ ...form, location: e.target.value })} /></Field>
          {fErr && <div className="md:col-span-2 rounded-lg bg-danger-soft p-2 text-xs text-danger">{fErr}</div>}
          <div className="md:col-span-2 flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setOpen(false)}>{tr("Cancel")}</Button>
            <Button type="submit">{tr("Save")}</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}

export default function CollateralPage() {
  return (
    <Suspense fallback={null}>
      <CollateralInner />
    </Suspense>
  );
}

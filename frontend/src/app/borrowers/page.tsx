"use client";
// PG-04 Borrower search and register (FR-BOR-001..003, FR-BOR-008, FR-BOR-009).
import React, { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { AlertTriangle, Building2, Eye, Plus, Search, User, Users } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { ApiError, apiFetch, apiFetchPage, PageMeta } from "@/lib/api";
import { ADDRESS_PARTS, BORROWER_STATUSES, ID_TYPES, ID_TYPE_LABEL, LABELS, errorText, lmsTone } from "@/lib/lms";
import { Badge, Button, Card, Input, Modal, PageHeader, PaginationBar, Select, StatCard } from "@/components/ui";

const MODULE = "borrowers";

interface Row {
  id: string; customer_code: string; borrower_type: string; name_en: string; name_km?: string; trading_name?: string;
  phone: string; status: string; branch_code?: string; id_type?: string; id_masked?: string; duplicate_review: string; created_at: string;
}
interface Match { id: string; customer_code: string; name_en: string; name_km?: string; status: string; rules: string[] }
interface BranchOpt { id: string; code: string; name_en: string }

const EMPTY = {
  borrower_type: "INDIVIDUAL", name_en: "", name_km: "", trading_name: "", date_of_birth: "", gender: "", preferred_lang: "km",
  phone: "", phone_alt: "", email: "", occupation: "", employer: "", business_activity: "", registration_no: "", tax_id: "",
  id_type: "NATIONAL_ID", id_number: "", id_issue_date: "", id_expiry_date: "", branch_id: "",
  address: { house: "", street: "", village: "", commune: "", district: "", province: "" } as Record<string, string>,
  rep_name: "", rep_relationship: "Director", rep_phone: "", rep_position: "", rep_id: "",
  em_name: "", em_relationship: "", em_phone: "",
};

function Field({ label, required, children, className }: { label: string; required?: boolean; children: React.ReactNode; className?: string }) {
  const { tr } = useAuth();
  return (
    <label className={`block text-xs font-medium text-muted-foreground khmer-safe ${className ?? ""}`}>
      {tr(label)}{required && <span className="text-danger"> *</span>}
      <div className="mt-1">{children}</div>
    </label>
  );
}

function BorrowersInner() {
  const { tr, can, lang, user } = useAuth();
  const params = useSearchParams();
  const router = useRouter();
  const [rows, setRows] = useState<Row[]>([]);
  const [meta, setMeta] = useState<PageMeta>({ page: 1, page_size: 25, total: 0 });
  const [stats, setStats] = useState<{ by_status: Record<string, number>; total: number; pending_duplicates: number } | null>(null);
  const [q, setQ] = useState(params.get("q") || "");
  const [idSearch, setIdSearch] = useState("");
  const [status, setStatus] = useState("");
  const [btype, setBtype] = useState("");
  const [dupOnly, setDupOnly] = useState(params.get("duplicates") === "1");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [err, setErr] = useState("");
  const [open, setOpen] = useState(params.get("create") === "1");
  const [form, setForm] = useState({ ...EMPTY });
  const [formErr, setFormErr] = useState("");
  const [matches, setMatches] = useState<Match[] | null>(null);
  const [dupReason, setDupReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [branches, setBranches] = useState<BranchOpt[]>([]);
  const canFullId = can(MODULE, "update");
  const canConfirm = can(MODULE, "approve");

  const load = useCallback(async () => {
    const sp = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
    if (q) sp.set("q", q);
    if (status) sp.set("status", status);
    if (btype) sp.set("borrower_type", btype);
    if (dupOnly) sp.set("duplicate_review", "PENDING");
    if (idSearch.trim()) sp.set("id_number", idSearch.trim());
    const res = await apiFetchPage<Row>(`/borrowers?${sp}`);
    setRows(res.data);
    setMeta(res.meta);
  }, [q, status, btype, dupOnly, idSearch, page, pageSize]);

  useEffect(() => {
    const t = setTimeout(() => load().then(() => setErr("")).catch((e) => setErr(errorText(e))), 250);
    return () => clearTimeout(t);
  }, [load]);

  useEffect(() => {
    apiFetch<typeof stats>("/borrowers/stats").then(setStats).catch(() => setStats(null));
    apiFetch<BranchOpt[]>("/branches").then(setBranches).catch(() => setBranches([]));
  }, []);

  const set = (k: string, v: string) => setForm((f) => ({ ...f, [k]: v }));
  const setAddr = (k: string, v: string) => setForm((f) => ({ ...f, address: { ...f.address, [k]: v } }));

  const payload = (dupAction?: "REQUEST_REVIEW" | "CONFIRM_DISTINCT") => {
    const f = form;
    const blank = (v: string) => (v.trim() ? v.trim() : undefined);
    const contacts = [];
    if (f.borrower_type === "BUSINESS" && f.rep_name.trim())
      contacts.push({ kind: "REPRESENTATIVE", name: f.rep_name, relationship: f.rep_relationship || "Representative", phone: f.rep_phone, position: blank(f.rep_position), id_number: blank(f.rep_id) });
    if (f.em_name.trim()) contacts.push({ kind: "EMERGENCY", name: f.em_name, relationship: f.em_relationship || "Family", phone: f.em_phone });
    return {
      borrower_type: f.borrower_type, name_en: blank(f.name_en), name_km: blank(f.name_km), trading_name: blank(f.trading_name),
      date_of_birth: blank(f.date_of_birth), gender: blank(f.gender), preferred_lang: f.preferred_lang, phone: blank(f.phone),
      phone_alt: blank(f.phone_alt), email: blank(f.email), occupation: blank(f.occupation), employer: blank(f.employer),
      business_activity: blank(f.business_activity), registration_no: blank(f.registration_no), tax_id: blank(f.tax_id),
      id_type: f.borrower_type === "INDIVIDUAL" ? f.id_type : undefined, id_number: f.borrower_type === "INDIVIDUAL" ? blank(f.id_number) : undefined,
      id_issue_date: blank(f.id_issue_date), id_expiry_date: blank(f.id_expiry_date), branch_id: blank(f.branch_id),
      address: Object.fromEntries(Object.entries(f.address).filter(([, v]) => v.trim())),
      contacts, duplicate_action: dupAction, duplicate_reason: dupAction === "CONFIRM_DISTINCT" ? dupReason : undefined,
    };
  };

  const save = async (dupAction?: "REQUEST_REVIEW" | "CONFIRM_DISTINCT") => {
    setFormErr("");
    setSaving(true);
    try {
      const created = await apiFetch<{ id: string }>("/borrowers", { method: "POST", body: JSON.stringify(payload(dupAction)) });
      setOpen(false);
      setForm({ ...EMPTY });
      setMatches(null);
      setDupReason("");
      router.push(`/borrowers/${created.id}`);
    } catch (e) {
      if (e instanceof ApiError && e.code === "POSSIBLE_DUPLICATE") {
        setMatches((e.details as { matches: Match[] })?.matches ?? []);
      } else {
        setFormErr(errorText(e));
      }
    } finally {
      setSaving(false);
    }
  };

  const isBiz = form.borrower_type === "BUSINESS";
  const headOffice = branches.length > 0 && can("users", "view");

  return (
    <div className="space-y-5">
      <PageHeader
        icon={Users}
        title="Borrowers"
        subtitle="Search, register and maintain individual and business borrowers"
        action={can(MODULE, "create") && (
          <Button onClick={() => { setForm({ ...EMPTY, branch_id: user?.branch_id ?? "" }); setMatches(null); setOpen(true); }}>
            <Plus className="size-4" /> {tr("Register Borrower")}
          </Button>
        )}
      />

      {stats && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <StatCard label="Total borrowers" value={stats.total} icon={<Users className="size-4" />} />
          <StatCard label="Prospects" value={stats.by_status.PROSPECT ?? 0} icon={<User className="size-4" />} accent="info" />
          <StatCard label="Active" value={stats.by_status.ACTIVE ?? 0} icon={<User className="size-4" />} accent="success" />
          <button type="button" className="text-left" onClick={() => { setDupOnly(true); setPage(1); }}>
            <StatCard label="Duplicates awaiting review" value={stats.pending_duplicates} icon={<AlertTriangle className="size-4" />} accent="warning" />
          </button>
        </div>
      )}

      <Card className="p-4">
        <div className="mb-4 flex flex-wrap items-center gap-3">
          <div className="relative min-w-[260px] flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input className="pl-9" placeholder="Customer code, name (English or Khmer) or phone..." value={q}
              onChange={(e) => { setQ(e.target.value); setPage(1); }} />
          </div>
          {canFullId && (
            <Input className="w-56" placeholder="Exact ID number" value={idSearch} onChange={(e) => { setIdSearch(e.target.value); setPage(1); }} />
          )}
          <Select className="w-44" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
            <option value="">{tr("All statuses")}</option>
            {BORROWER_STATUSES.map((s) => <option key={s} value={s}>{tr(s.charAt(0) + s.slice(1).toLowerCase())}</option>)}
          </Select>
          <Select className="w-40" value={btype} onChange={(e) => { setBtype(e.target.value); setPage(1); }}>
            <option value="">{tr("All types")}</option>
            <option value="INDIVIDUAL">{tr("Individual")}</option>
            <option value="BUSINESS">{tr("Business")}</option>
          </Select>
          {dupOnly && (
            <Button variant="outline" size="sm" onClick={() => setDupOnly(false)}>{tr("Duplicates awaiting review")} ✕</Button>
          )}
        </div>
        {err && <div className="mb-3 rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-border text-xs font-semibold uppercase text-muted-foreground khmer-safe">
                <th className="px-2 py-2">{tr("Code")}</th>
                <th className="px-2 py-2">{tr("Name")}</th>
                <th className="px-2 py-2">{tr("Type")}</th>
                <th className="px-2 py-2">{tr("Phone")}</th>
                <th className="px-2 py-2">{tr("Identification")}</th>
                <th className="px-2 py-2">{tr("Branch")}</th>
                <th className="px-2 py-2">{tr("Status")}</th>
                <th className="px-2 py-2 text-right">{tr("Actions")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rows.map((b) => (
                <tr key={b.id} className="hover:bg-muted/40">
                  <td className="px-2 py-3 font-mono text-xs font-semibold">
                    <Link href={`/borrowers/${b.id}`} className="text-primary hover:underline">{b.customer_code}</Link>
                  </td>
                  <td className="px-2 py-3">
                    <div className="font-medium khmer-safe">{lang === "km" && b.name_km ? b.name_km : b.name_en}</div>
                    <div className="text-xs text-muted-foreground khmer-safe">{lang === "km" ? b.name_en : b.name_km}{b.trading_name ? ` · ${b.trading_name}` : ""}</div>
                  </td>
                  <td className="px-2 py-3 text-xs">
                    <span className="inline-flex items-center gap-1">
                      {b.borrower_type === "BUSINESS" ? <Building2 className="size-3.5" /> : <User className="size-3.5" />}
                      {tr(LABELS[b.borrower_type])}
                    </span>
                  </td>
                  <td className="px-2 py-3 font-mono text-xs">{b.phone}</td>
                  <td className="px-2 py-3 font-mono text-xs">{b.id_masked ?? "—"}</td>
                  <td className="px-2 py-3 text-xs">{b.branch_code}</td>
                  <td className="px-2 py-3">
                    <div className="flex flex-wrap gap-1">
                      <Badge tone={lmsTone(b.status)} dot>{tr(b.status.charAt(0) + b.status.slice(1).toLowerCase())}</Badge>
                      {b.duplicate_review === "PENDING" && <Badge tone="amber">Duplicate review</Badge>}
                    </div>
                  </td>
                  <td className="px-2 py-3 text-right">
                    <Link href={`/borrowers/${b.id}`}>
                      <Button size="sm" variant="outline" tooltip={tr("Open profile")}><Eye className="size-3.5" /></Button>
                    </Link>
                  </td>
                </tr>
              ))}
              {rows.length === 0 && (
                <tr><td colSpan={8} className="py-8 text-center text-sm text-muted-foreground">{tr("No records found")}</td></tr>
              )}
            </tbody>
          </table>
        </div>
        <PaginationBar page={meta.page} totalPages={Math.max(1, Math.ceil(meta.total / meta.page_size))} totalItems={meta.total}
          pageSize={meta.page_size} onPageChange={setPage} onPageSizeChange={(s) => { setPageSize(s); setPage(1); }} />
      </Card>

      <Modal open={open} onClose={() => setOpen(false)} title="Register Borrower" maxWidth="max-w-4xl">
        <form onSubmit={(e) => { e.preventDefault(); save(); }} className="space-y-5">
          <div className="flex flex-wrap items-center gap-2">
            {(["INDIVIDUAL", "BUSINESS"] as const).map((t) => (
              <Button key={t} type="button" size="sm" variant={form.borrower_type === t ? "primary" : "outline"} onClick={() => set("borrower_type", t)}>
                {t === "BUSINESS" ? <Building2 className="size-3.5" /> : <User className="size-3.5" />} {tr(LABELS[t])}
              </Button>
            ))}
            {headOffice && (
              <div className="ml-auto w-56">
                <Select value={form.branch_id} onChange={(e) => set("branch_id", e.target.value)} aria-label={tr("Branch")}>
                  <option value="">{tr("My branch")}</option>
                  {branches.map((b) => <option key={b.id} value={b.id}>{b.code} · {b.name_en}</option>)}
                </Select>
              </div>
            )}
          </div>

          <fieldset className="grid gap-3 md:grid-cols-2">
            <Field label={isBiz ? "Legal name (English)" : "Name (English)"} required><Input value={form.name_en} onChange={(e) => set("name_en", e.target.value)} required /></Field>
            <Field label={isBiz ? "Legal name (Khmer)" : "Name (Khmer)"}><Input value={form.name_km} onChange={(e) => set("name_km", e.target.value)} /></Field>
            {isBiz ? (
              <>
                <Field label="Trading name"><Input value={form.trading_name} onChange={(e) => set("trading_name", e.target.value)} /></Field>
                <Field label="Registration number" required><Input value={form.registration_no} onChange={(e) => set("registration_no", e.target.value)} required /></Field>
                <Field label="Tax ID (TIN)"><Input value={form.tax_id} onChange={(e) => set("tax_id", e.target.value)} /></Field>
                <Field label="Business activity" required><Input value={form.business_activity} onChange={(e) => set("business_activity", e.target.value)} required /></Field>
              </>
            ) : (
              <>
                <Field label="Date of birth"><Input type="date" value={form.date_of_birth} onChange={(e) => set("date_of_birth", e.target.value)} /></Field>
                <Field label="Gender (only where required)">
                  <Select value={form.gender} onChange={(e) => set("gender", e.target.value)}>
                    <option value="">{tr("Not recorded")}</option>
                    <option value="FEMALE">{tr("Female")}</option>
                    <option value="MALE">{tr("Male")}</option>
                    <option value="OTHER">{tr("Other")}</option>
                  </Select>
                </Field>
                <Field label="Occupation"><Input value={form.occupation} onChange={(e) => set("occupation", e.target.value)} /></Field>
                <Field label="Employer"><Input value={form.employer} onChange={(e) => set("employer", e.target.value)} /></Field>
              </>
            )}
          </fieldset>

          {!isBiz && (
            <fieldset className="grid gap-3 rounded-lg border border-border p-3 md:grid-cols-4">
              <legend className="px-1 text-xs font-semibold text-foreground khmer-safe">{tr("Identification")}</legend>
              <Field label="Document type" required>
                <Select value={form.id_type} onChange={(e) => set("id_type", e.target.value)}>
                  {ID_TYPES.map((t) => <option key={t} value={t}>{tr(ID_TYPE_LABEL[t])}</option>)}
                </Select>
              </Field>
              <Field label="Number" required><Input value={form.id_number} onChange={(e) => set("id_number", e.target.value)} required autoComplete="off" /></Field>
              <Field label="Issue date"><Input type="date" value={form.id_issue_date} onChange={(e) => set("id_issue_date", e.target.value)} /></Field>
              <Field label="Expiry date"><Input type="date" value={form.id_expiry_date} onChange={(e) => set("id_expiry_date", e.target.value)} /></Field>
              <p className="col-span-full text-[11px] text-muted-foreground khmer-safe">{tr("Stored encrypted. Staff without permission see only the last four characters.")}</p>
            </fieldset>
          )}

          <fieldset className="grid gap-3 md:grid-cols-3">
            <Field label="Phone" required><Input value={form.phone} onChange={(e) => set("phone", e.target.value)} placeholder="012 345 678" required /></Field>
            <Field label="Second phone"><Input value={form.phone_alt} onChange={(e) => set("phone_alt", e.target.value)} placeholder="+855 ..." /></Field>
            <Field label="Email"><Input type="email" value={form.email} onChange={(e) => set("email", e.target.value)} /></Field>
          </fieldset>

          <fieldset className="grid gap-3 rounded-lg border border-border p-3 md:grid-cols-3">
            <legend className="px-1 text-xs font-semibold text-foreground khmer-safe">{tr(isBiz ? "Registered business address" : "Residential address")}</legend>
            {ADDRESS_PARTS.map(([k, label]) => (
              <Field key={k} label={label} required={["village", "commune", "district", "province"].includes(k)}>
                <Input value={form.address[k]} onChange={(e) => setAddr(k, e.target.value)} />
              </Field>
            ))}
          </fieldset>

          {isBiz ? (
            <fieldset className="grid gap-3 rounded-lg border border-border p-3 md:grid-cols-3">
              <legend className="px-1 text-xs font-semibold text-foreground khmer-safe">{tr("Authorised representative")}</legend>
              <Field label="Name" required><Input value={form.rep_name} onChange={(e) => set("rep_name", e.target.value)} required /></Field>
              <Field label="Position"><Input value={form.rep_position} onChange={(e) => set("rep_position", e.target.value)} /></Field>
              <Field label="Relationship" required><Input value={form.rep_relationship} onChange={(e) => set("rep_relationship", e.target.value)} required /></Field>
              <Field label="Phone" required><Input value={form.rep_phone} onChange={(e) => set("rep_phone", e.target.value)} required /></Field>
              <Field label="ID number" required><Input value={form.rep_id} onChange={(e) => set("rep_id", e.target.value)} required autoComplete="off" /></Field>
            </fieldset>
          ) : (
            <fieldset className="grid gap-3 rounded-lg border border-border p-3 md:grid-cols-3">
              <legend className="px-1 text-xs font-semibold text-foreground khmer-safe">{tr("Emergency contact (recommended)")}</legend>
              <Field label="Name"><Input value={form.em_name} onChange={(e) => set("em_name", e.target.value)} /></Field>
              <Field label="Relationship"><Input value={form.em_relationship} onChange={(e) => set("em_relationship", e.target.value)} /></Field>
              <Field label="Phone"><Input value={form.em_phone} onChange={(e) => set("em_phone", e.target.value)} /></Field>
            </fieldset>
          )}

          {matches && (
            <div className="space-y-3 rounded-lg border border-warning/40 bg-warning-soft p-3 text-sm">
              <div className="flex items-center gap-2 font-semibold text-warning khmer-safe">
                <AlertTriangle className="size-4" /> {tr("Possible duplicate borrower")}
              </div>
              <p className="text-xs text-foreground khmer-safe">{tr("Records are never merged. A Branch Manager must confirm this is a different person before it can be used.")}</p>
              <ul className="space-y-1 text-xs">
                {matches.map((m) => (
                  <li key={m.id} className="flex flex-wrap items-center gap-2">
                    <Link href={`/borrowers/${m.id}`} target="_blank" className="font-mono font-semibold text-primary hover:underline">{m.customer_code}</Link>
                    <span className="khmer-safe">{m.name_en}{m.name_km ? ` (${m.name_km})` : ""}</span>
                    {m.rules.map((r) => <Badge key={r} tone="amber">{r.replaceAll("_", " ")}</Badge>)}
                  </li>
                ))}
              </ul>
              <div className="flex flex-wrap items-end gap-2">
                <Button type="button" variant="outline" size="sm" disabled={saving} onClick={() => save("REQUEST_REVIEW")}>{tr("Register and send for review")}</Button>
                {canConfirm && (
                  <>
                    <Input className="min-w-[220px] flex-1" placeholder="Reason this is a different borrower" value={dupReason} onChange={(e) => setDupReason(e.target.value)} />
                    <Button type="button" size="sm" disabled={saving || dupReason.trim().length < 3} onClick={() => save("CONFIRM_DISTINCT")}>{tr("Confirm different borrower")}</Button>
                  </>
                )}
              </div>
            </div>
          )}

          {formErr && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{formErr}</div>}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setOpen(false)}>{tr("Cancel")}</Button>
            <Button type="submit" disabled={saving}>{tr("Save")}</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}

export default function BorrowersPage() {
  return (
    <Suspense fallback={null}>
      <BorrowersInner />
    </Suspense>
  );
}


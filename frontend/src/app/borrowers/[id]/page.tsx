"use client";
// PG-05 Borrower profile (FR-BOR-004..013, FR-FIL-002..005, AT-BOR-02).
import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  AlertTriangle, ArrowLeft, Building2, CheckCircle2, Eye, EyeOff, FileText, History, Link2, Mail, MessageSquareWarning,
  Plus, ShieldAlert, Trash2, Upload, User, Wallet,
} from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch, getApiBase } from "@/lib/api";
import { ADDRESS_PARTS, ID_TYPE_LABEL, LABELS, addressLine, errorText, fmtDate, fmtDateTime, fmtMoney, lmsTone } from "@/lib/lms";
import { Badge, Button, Card, Input, Modal, Section, Select } from "@/components/ui";
import { StatusBadge } from "@/components/lms-ui";
import { BorrowerConsentPanel } from "@/components/lifecycle";

interface Contact { id: string; kind: string; name: string; relationship: string; phone: string; position?: string; id_masked?: string }
interface Income { id: string; source: string; amount: string; currency: string; frequency: string; evidence?: string }
interface Liability { id: string; lender: string; outstanding: string; installment: string; currency: string; frequency: string }
interface Note { id: string; kind: string; body: string; status: string; resolution?: string; created_by?: string; created_at: string; resolved_by?: string; resolved_at?: string }
interface Doc { id: string; title: string; category_code: string; category_name_en: string; classification: string; current_version: number; created_at: string }
interface Borrower {
  id: string; customer_code: string; borrower_type: string; name_en: string; name_km?: string; trading_name?: string; phone: string;
  phone_alt?: string; email?: string; status: string; status_reason?: string; branch_code?: string; branch_name_en?: string;
  id_type?: string; id_masked?: string; id_issue_date?: string; id_expiry_date?: string; id_expired: boolean; date_of_birth?: string;
  gender?: string; preferred_lang: string; address: Record<string, string>; occupation?: string; employer?: string;
  business_activity?: string; registration_no?: string; tax_id?: string; duplicate_review: string;
  duplicate_matches: { id: string; customer_code: string; name_en: string; rules: string[] }[]; duplicate_review_reason?: string;
  duplicate_reviewed_by?: string; row_version: number; created_by?: string; created_at: string;
  incomes: Income[]; liabilities: Liability[]; monthly_income_usd: string; monthly_installments_usd: string;
  contacts: Contact[]; can_view_full_id: boolean; notes?: Note[]; documents?: Doc[];
}
interface Category { code: string; name_en: string; name_km?: string; classification: string }
interface Timeline { action: string; by?: string; role_code?: string; reason?: string; at: string }
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type HistoryRows = { loans: any[]; repayments: any[]; assessments: any[] };

const TABS = [
  { key: "profile", label: "Profile", icon: User },
  { key: "financial", label: "Income & liabilities", icon: Wallet },
  { key: "contacts", label: "Contacts", icon: Building2 },
  { key: "documents", label: "Documents", icon: FileText },
  { key: "notes", label: "Notes & complaints", icon: MessageSquareWarning },
  { key: "consent", label: "Consent & messages", icon: Mail },
  { key: "history", label: "History", icon: History },
] as const;

const NEXT_STATUSES: Record<string, string[]> = {
  PROSPECT: ["INACTIVE", "BLACKLISTED", "DECEASED"],
  ACTIVE: ["INACTIVE", "BLACKLISTED", "DECEASED"],
  INACTIVE: ["PROSPECT", "BLACKLISTED", "DECEASED"],
  BLACKLISTED: ["INACTIVE"],
  DECEASED: [],
};
const cap = (s: string) => s.charAt(0) + s.slice(1).toLowerCase().replaceAll("_", " ");

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  const { tr } = useAuth();
  return (
    <div className="grid grid-cols-[160px_1fr] gap-2 py-1.5 text-sm">
      <dt className="text-muted-foreground khmer-safe">{tr(label)}</dt>
      <dd className="min-w-0 break-words khmer-safe">{children ?? "—"}</dd>
    </div>
  );
}

export default function BorrowerProfilePage() {
  const { id } = useParams<{ id: string }>();
  const { tr, can, lang } = useAuth();
  const [b, setB] = useState<Borrower | null>(null);
  const [err, setErr] = useState("");
  const [tab, setTab] = useState<(typeof TABS)[number]["key"]>("profile");
  const [fullId, setFullId] = useState<string | null>(null);
  const [timeline, setTimeline] = useState<Timeline[]>([]);
  const [hist, setHist] = useState<HistoryRows>({ loans: [], repayments: [], assessments: [] });
  const [categories, setCategories] = useState<Category[]>([]);
  const [modal, setModal] = useState<null | "edit" | "status" | "dup" | "income" | "liability" | "contact" | "note" | "upload">(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [mErr, setMErr] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const canUpdate = can("borrowers", "update");
  const canApprove = can("borrowers", "approve");

  const load = useCallback(async () => {
    try {
      setB(await apiFetch<Borrower>(`/borrowers/${id}`));
      setErr("");
    } catch (e) {
      setErr(errorText(e));
    }
  }, [id]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (tab === "history") apiFetch<{ timeline: Timeline[] } & HistoryRows>(`/borrowers/${id}/history`).then((h) => { setTimeline(h.timeline); setHist(h); }).catch(() => setTimeline([]));
    if (tab === "documents" && can("documents", "view") && categories.length === 0)
      apiFetch<Category[]>("/document-categories").then(setCategories).catch(() => setCategories([]));
  }, [tab, id, can, categories.length]);

  const openModal = (m: NonNullable<typeof modal>, init: Record<string, string> = {}) => { setForm(init); setMErr(""); setModal(m); };
  const f = (k: string) => form[k] ?? "";
  const setF = (k: string, v: string) => setForm((s) => ({ ...s, [k]: v }));

  const run = async (fn: () => Promise<Borrower | unknown>) => {
    setBusy(true);
    setMErr("");
    try {
      const res = await fn();
      if (res && typeof res === "object" && "customer_code" in res) setB(res as Borrower);
      else await load();
      setModal(null);
    } catch (e) {
      setMErr(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  const post = (path: string, body: unknown, method = "POST") =>
    apiFetch<Borrower>(`/borrowers/${id}${path}`, { method, body: body === undefined ? undefined : JSON.stringify(body) });

  const revealId = async () => {
    if (fullId) { setFullId(null); return; }
    try {
      const r = await apiFetch<{ id_number: string }>(`/borrowers/${id}/identification`);
      setFullId(r.id_number);
      setTimeout(() => setFullId(null), 30000);
    } catch (e) {
      setErr(errorText(e));
    }
  };

  const openDoc = async (docId: string) => {
    try {
      const r = await apiFetch<{ url: string }>(`/documents/${docId}/link`, { method: "POST" });
      const base = getApiBase().replace(/\/api\/v1\/?$/, "");
      window.open(`${base}${r.url}`, "_blank", "noopener");
    } catch (e) {
      setErr(errorText(e));
    }
  };

  const upload = async () => {
    const file = fileRef.current?.files?.[0];
    if (!file) { setMErr(tr("Choose a file")); return; }
    const fd = new FormData();
    fd.append("file", file);
    fd.append("entity_type", "BORROWER");
    fd.append("entity_id", id);
    fd.append("category_code", f("category_code") || "INCOME");
    if (f("title")) fd.append("title", f("title"));
    await run(() => apiFetch(`/documents`, { method: "POST", body: fd }));
  };

  if (err && !b) {
    return (
      <Card className="p-8 text-center">
        <p className="text-sm text-muted-foreground">{err}</p>
        <Link href="/borrowers" className="mt-3 inline-block text-sm text-primary hover:underline">{tr("Back to borrowers")}</Link>
      </Card>
    );
  }
  if (!b) return <div className="p-8 text-center text-sm text-muted-foreground">{tr("Loading...")}</div>;

  const name = lang === "km" && b.name_km ? b.name_km : b.name_en;
  const other = lang === "km" ? b.name_en : b.name_km;
  const isBiz = b.borrower_type === "BUSINESS";
  const nextStatuses = NEXT_STATUSES[b.status] ?? [];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex items-start gap-3">
          <Link href="/borrowers" className="mt-1 grid size-9 place-items-center rounded-lg border border-border bg-card hover:bg-accent" aria-label={tr("Back to borrowers")}>
            <ArrowLeft className="size-4" />
          </Link>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-2xl font-semibold tracking-tight khmer-safe">{name}</h1>
              <Badge tone={lmsTone(b.status)} dot>{tr(cap(b.status))}</Badge>
              {b.duplicate_review === "PENDING" && <Badge tone="amber">Duplicate review</Badge>}
              {b.id_expired && <Badge tone="rose">ID expired</Badge>}
            </div>
            <p className="mt-1 text-sm text-muted-foreground khmer-safe">
              <span className="font-mono font-semibold text-foreground">{b.customer_code}</span> · {tr(LABELS[b.borrower_type])} · {b.branch_code} {b.branch_name_en}
              {other ? ` · ${other}` : ""}
            </p>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          {canUpdate && b.status !== "DECEASED" && (
            <Button variant="outline" onClick={() => openModal("edit", {
              phone: b.phone, phone_alt: b.phone_alt ?? "", email: b.email ?? "", occupation: b.occupation ?? "", employer: b.employer ?? "",
              business_activity: b.business_activity ?? "", name_en: b.name_en, name_km: b.name_km ?? "", trading_name: b.trading_name ?? "",
              id_expiry_date: b.id_expiry_date ?? "", ...Object.fromEntries(ADDRESS_PARTS.map(([k]) => [`addr_${k}`, b.address?.[k] ?? ""])),
            })}>{tr("Edit")}</Button>
          )}
          {canApprove && nextStatuses.length > 0 && (
            <Button variant="outline" onClick={() => openModal("status", { status: nextStatuses[0] })}>{tr("Change status")}</Button>
          )}
        </div>
      </div>

      {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}

      {b.duplicate_review === "PENDING" && (
        <Card className="border-warning/40 bg-warning-soft p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="text-sm">
              <div className="flex items-center gap-2 font-semibold text-warning khmer-safe"><AlertTriangle className="size-4" />{tr("Possible duplicate — awaiting Branch Manager review")}</div>
              <div className="mt-1 flex flex-wrap gap-2 text-xs">
                {b.duplicate_matches.map((m) => (
                  <Link key={m.id} href={`/borrowers/${m.id}`} className="font-mono text-primary hover:underline">{m.customer_code} {m.name_en} ({m.rules.join(", ")})</Link>
                ))}
              </div>
            </div>
            {canApprove && <Button size="sm" onClick={() => openModal("dup", { decision: "CONFIRM_DISTINCT" })}>{tr("Review duplicate")}</Button>}
          </div>
        </Card>
      )}

      <div className="flex flex-wrap gap-1 border-b border-border">
        {TABS.filter((t) => (t.key !== "documents" || b.documents) && (t.key !== "notes" || b.notes)).map((t) => (
          <button key={t.key} type="button" onClick={() => setTab(t.key)}
            className={`-mb-px inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-sm font-medium khmer-safe ${tab === t.key ? "border-primary text-primary" : "border-transparent text-muted-foreground hover:text-foreground"}`}>
            <t.icon className="size-4" /> {tr(t.label)}
          </button>
        ))}
      </div>

      {tab === "profile" && (
        <div className="grid gap-5 lg:grid-cols-2">
          <Section title={isBiz ? "Business details" : "Personal details"}>
            <dl className="divide-y divide-border">
              <Row label="Name (English)">{b.name_en}</Row>
              <Row label="Name (Khmer)">{b.name_km}</Row>
              {isBiz ? (
                <>
                  <Row label="Trading name">{b.trading_name}</Row>
                  <Row label="Registration number">{b.registration_no}</Row>
                  <Row label="Tax ID (TIN)">{b.tax_id}</Row>
                  <Row label="Business activity">{b.business_activity}</Row>
                </>
              ) : (
                <>
                  <Row label="Date of birth">{fmtDate(b.date_of_birth)}</Row>
                  <Row label="Gender">{b.gender ? tr(cap(b.gender)) : "—"}</Row>
                  <Row label="Occupation">{b.occupation}</Row>
                  <Row label="Employer">{b.employer}</Row>
                </>
              )}
              <Row label="Preferred language">{b.preferred_lang === "km" ? "ភាសាខ្មែរ" : "English"}</Row>
              <Row label="Registered">{fmtDateTime(b.created_at)} {b.created_by ? `· ${b.created_by}` : ""}</Row>
              {b.status_reason && <Row label="Status reason">{b.status_reason}</Row>}
            </dl>
          </Section>
          <div className="space-y-5">
            {!isBiz && (
              <Section title="Identification" actions={<ShieldAlert className="size-4 text-muted-foreground" />}>
                <dl className="divide-y divide-border">
                  <Row label="Document type">{b.id_type ? tr(ID_TYPE_LABEL[b.id_type] ?? b.id_type) : "—"}</Row>
                  <Row label="Number">
                    <span className="inline-flex items-center gap-2 font-mono">
                      {fullId ?? b.id_masked ?? "—"}
                      {b.can_view_full_id && b.id_masked && (
                        <Button size="sm" variant="ghost" tooltip={tr(fullId ? "Hide" : "Show full number (logged)")} onClick={revealId}>
                          {fullId ? <EyeOff className="size-3.5" /> : <Eye className="size-3.5" />}
                        </Button>
                      )}
                    </span>
                  </Row>
                  <Row label="Issue date">{fmtDate(b.id_issue_date)}</Row>
                  <Row label="Expiry date"><span className={b.id_expired ? "text-danger" : ""}>{fmtDate(b.id_expiry_date)}</span></Row>
                </dl>
              </Section>
            )}
            <Section title="Contact & address">
              <dl className="divide-y divide-border">
                <Row label="Phone"><span className="font-mono">{b.phone}</span></Row>
                <Row label="Second phone"><span className="font-mono">{b.phone_alt}</span></Row>
                <Row label="Email">{b.email}</Row>
                <Row label="Address">{addressLine(b.address, lang)}</Row>
              </dl>
            </Section>
            {b.duplicate_review === "CONFIRMED" && (
              <Section title="Duplicate review">
                <p className="text-sm khmer-safe">
                  <CheckCircle2 className="mr-1 inline size-4 text-success" />
                  {tr("Confirmed as a different borrower by")} {b.duplicate_reviewed_by}: {b.duplicate_review_reason}
                </p>
              </Section>
            )}
          </div>
        </div>
      )}

      {tab === "financial" && (
        <div className="grid gap-5 lg:grid-cols-2">
          <Section title="Income" description={`${tr("Monthly equivalent")}: ${fmtMoney(b.monthly_income_usd)}`}
            actions={canUpdate && <Button size="sm" variant="outline" onClick={() => openModal("income", { currency: "USD", frequency: "MONTHLY" })}><Plus className="size-3.5" /> {tr("Add")}</Button>}>
            <table className="w-full text-sm">
              <tbody className="divide-y divide-border">
                {b.incomes.map((i) => (
                  <tr key={i.id}>
                    <td className="py-2"><div className="font-medium khmer-safe">{i.source}</div><div className="text-xs text-muted-foreground">{tr(LABELS[i.frequency] ?? cap(i.frequency))}{i.evidence ? ` · ${i.evidence}` : ""}</div></td>
                    <td className="py-2 text-right tabular-nums">{fmtMoney(i.amount, i.currency)}</td>
                    <td className="w-10 py-2 text-right">{canUpdate && <Button size="sm" variant="ghost" tooltip={tr("Remove")} onClick={() => run(() => post(`/incomes/${i.id}`, undefined, "DELETE"))}><Trash2 className="size-3.5" /></Button>}</td>
                  </tr>
                ))}
                {b.incomes.length === 0 && <tr><td className="py-4 text-center text-xs text-muted-foreground">{tr("No income recorded")}</td></tr>}
              </tbody>
            </table>
          </Section>
          <Section title="Existing liabilities" description={`${tr("Monthly installments")}: ${fmtMoney(b.monthly_installments_usd)}`}
            actions={canUpdate && <Button size="sm" variant="outline" onClick={() => openModal("liability", { currency: "USD", frequency: "MONTHLY" })}><Plus className="size-3.5" /> {tr("Add")}</Button>}>
            <table className="w-full text-sm">
              <tbody className="divide-y divide-border">
                {b.liabilities.map((l) => (
                  <tr key={l.id}>
                    <td className="py-2"><div className="font-medium">{l.lender}</div><div className="text-xs text-muted-foreground">{tr("Outstanding")} {fmtMoney(l.outstanding, l.currency)}</div></td>
                    <td className="py-2 text-right tabular-nums">{fmtMoney(l.installment, l.currency)}<div className="text-xs text-muted-foreground">{tr(LABELS[l.frequency] ?? l.frequency)}</div></td>
                    <td className="w-10 py-2 text-right">{canUpdate && <Button size="sm" variant="ghost" tooltip={tr("Remove")} onClick={() => run(() => post(`/liabilities/${l.id}`, undefined, "DELETE"))}><Trash2 className="size-3.5" /></Button>}</td>
                  </tr>
                ))}
                {b.liabilities.length === 0 && <tr><td className="py-4 text-center text-xs text-muted-foreground">{tr("No liabilities recorded")}</td></tr>}
              </tbody>
            </table>
          </Section>
        </div>
      )}

      {tab === "contacts" && (
        <Section title={isBiz ? "Representatives and emergency contacts" : "Emergency contacts"}
          actions={canUpdate && <Button size="sm" variant="outline" onClick={() => openModal("contact", { kind: isBiz ? "REPRESENTATIVE" : "EMERGENCY" })}><Plus className="size-3.5" /> {tr("Add")}</Button>}>
          <table className="w-full text-sm">
            <tbody className="divide-y divide-border">
              {b.contacts.map((c) => (
                <tr key={c.id}>
                  <td className="py-2"><Badge tone={c.kind === "REPRESENTATIVE" ? "indigo" : "slate"}>{c.kind === "REPRESENTATIVE" ? "Representative" : "Emergency"}</Badge></td>
                  <td className="py-2"><div className="font-medium khmer-safe">{c.name}</div><div className="text-xs text-muted-foreground">{c.relationship}{c.position ? ` · ${c.position}` : ""}</div></td>
                  <td className="py-2 font-mono text-xs">{c.phone}</td>
                  <td className="py-2 font-mono text-xs">{c.id_masked ?? ""}</td>
                  <td className="w-10 py-2 text-right">{canUpdate && <Button size="sm" variant="ghost" tooltip={tr("Remove")} onClick={() => run(() => post(`/contacts/${c.id}`, undefined, "DELETE"))}><Trash2 className="size-3.5" /></Button>}</td>
                </tr>
              ))}
              {b.contacts.length === 0 && <tr><td className="py-4 text-center text-xs text-muted-foreground">{tr("No contacts recorded")}</td></tr>}
            </tbody>
          </table>
        </Section>
      )}

      {tab === "documents" && b.documents && (
        <Section title="Documents" description="PDF, JPG or PNG up to 10 MB. Links expire after 5 minutes and every opening is logged."
          actions={can("documents", "create") && <Button size="sm" variant="outline" onClick={() => openModal("upload", { category_code: "INCOME" })}><Upload className="size-3.5" /> {tr("Upload")}</Button>}>
          <table className="w-full text-sm">
            <tbody className="divide-y divide-border">
              {b.documents.map((d) => (
                <tr key={d.id}>
                  <td className="py-2"><div className="font-medium khmer-safe">{d.title}</div><div className="text-xs text-muted-foreground">{d.category_name_en} · v{d.current_version} · {fmtDate(d.created_at)}</div></td>
                  <td className="py-2"><Badge tone={d.classification === "RESTRICTED" ? "rose" : d.classification === "CONFIDENTIAL" ? "amber" : "slate"}>{cap(d.classification)}</Badge></td>
                  <td className="w-28 py-2 text-right">
                    <Button size="sm" variant="outline" tooltip={tr("Open (signed 5-minute link)")} onClick={() => openDoc(d.id)}><Link2 className="size-3.5" /></Button>{" "}
                    <Link href={`/documents?doc=${d.id}`}><Button size="sm" variant="ghost" tooltip={tr("Versions and access log")}><History className="size-3.5" /></Button></Link>
                  </td>
                </tr>
              ))}
              {b.documents.length === 0 && <tr><td className="py-4 text-center text-xs text-muted-foreground">{tr("No documents uploaded")}</td></tr>}
            </tbody>
          </table>
        </Section>
      )}

      {tab === "notes" && b.notes && (
        <Section title="Notes & complaints" description="Internal; visible only to staff who maintain borrowers."
          actions={canUpdate && <Button size="sm" variant="outline" onClick={() => openModal("note", { kind: "NOTE" })}><Plus className="size-3.5" /> {tr("Add")}</Button>}>
          <ul className="space-y-3">
            {b.notes.map((n) => (
              <li key={n.id} className="rounded-lg border border-border p-3 text-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Badge tone={n.kind === "NOTE" ? "slate" : "amber"}>{cap(n.kind)}</Badge>
                    {n.kind !== "NOTE" && <Badge tone={lmsTone(n.status)}>{cap(n.status)}</Badge>}
                    <span className="text-xs text-muted-foreground">{n.created_by} · {fmtDateTime(n.created_at)}</span>
                  </div>
                  {n.kind !== "NOTE" && n.status === "OPEN" && canApprove && (
                    <Button size="sm" variant="outline" onClick={() => openModal("note", { resolve: n.id })}>{tr("Resolve")}</Button>
                  )}
                </div>
                <p className="mt-2 whitespace-pre-wrap khmer-safe">{n.body}</p>
                {n.resolution && <p className="mt-2 rounded bg-success-soft p-2 text-xs khmer-safe">{tr("Resolution")}: {n.resolution} — {n.resolved_by} {fmtDateTime(n.resolved_at)}</p>}
              </li>
            ))}
            {b.notes.length === 0 && <li className="py-4 text-center text-xs text-muted-foreground">{tr("No notes yet")}</li>}
          </ul>
        </Section>
      )}

      {tab === "consent" && <BorrowerConsentPanel borrowerId={id} />}

      {tab === "history" && (
        <div className="grid gap-5 lg:grid-cols-3">
          <Section title="Change history" className="lg:col-span-2">
            <ol className="space-y-2 text-sm">
              {timeline.map((t, k) => (
                <li key={k} className="flex flex-wrap items-baseline gap-2 border-b border-border pb-2 last:border-0">
                  <span className="w-36 shrink-0 text-xs tabular-nums text-muted-foreground">{fmtDateTime(t.at)}</span>
                  <Badge tone="indigo">{t.action.replaceAll("_", " ")}</Badge>
                  <span className="text-xs">{t.by} ({t.role_code})</span>
                  {t.reason && <span className="text-xs text-muted-foreground khmer-safe">— {t.reason}</span>}
                </li>
              ))}
              {timeline.length === 0 && <li className="text-xs text-muted-foreground">{tr("No history")}</li>}
            </ol>
          </Section>
          <div className="space-y-5">
            <Section title="Loans">
              <ul className="divide-y divide-border text-sm">
                {hist.loans.map((l) => (
                  <li key={l.id} className="flex items-center justify-between gap-2 py-2">
                    <Link href={`/loans/${l.id}`} className="font-mono text-xs text-primary">{l.account_no}</Link>
                    <span className="flex items-center gap-2 text-xs"><span className="font-mono">{fmtMoney(l.principal, l.currency)}</span><StatusBadge status={l.status} /></span>
                  </li>
                ))}
                {hist.loans.length === 0 && <li className="py-2 text-xs text-muted-foreground">{tr("No loans")}</li>}
              </ul>
            </Section>
            <Section title="Repayments">
              <ul className="divide-y divide-border text-sm">
                {hist.repayments.slice(0, 20).map((r) => (
                  <li key={r.id} className="flex items-center justify-between gap-2 py-2 text-xs">
                    <span><span className="font-mono">{r.receipt_no}</span> · {fmtDate(r.value_date)} · {r.account_no}</span>
                    <span className="flex items-center gap-2"><span className="font-mono">{fmtMoney(r.amount, r.currency)}</span><StatusBadge status={r.status} /></span>
                  </li>
                ))}
                {hist.repayments.length === 0 && <li className="py-2 text-xs text-muted-foreground">{tr("No repayments")}</li>}
              </ul>
            </Section>
            <Section title="Credit assessments">
              <ul className="divide-y divide-border text-sm">
                {hist.assessments.map((c) => (
                  <li key={c.id} className="flex items-center justify-between gap-2 py-2 text-xs">
                    <Link href={`/applications/${c.application_id}`} className="font-mono text-primary">{c.application ?? "—"} · v{c.version_no}</Link>
                    <span>{c.risk_grade ? `${tr("Grade")} ${c.risk_grade}` : ""}{c.dsr_pct ? ` · DSR ${c.dsr_pct} %` : ""} · {fmtDate(c.created_at)}</span>
                  </li>
                ))}
                {hist.assessments.length === 0 && <li className="py-2 text-xs text-muted-foreground">{tr("No credit assessments")}</li>}
              </ul>
            </Section>
          </div>
        </div>
      )}

      {/* ---------------- modals ---------------- */}
      <Modal open={modal === "edit"} onClose={() => setModal(null)} title="Edit borrower" maxWidth="max-w-3xl">
        <form className="space-y-4" onSubmit={(e) => {
          e.preventDefault();
          const address = Object.fromEntries(ADDRESS_PARTS.map(([k]) => [k, f(`addr_${k}`)]).filter(([, v]) => v));
          const body: Record<string, unknown> = { row_version: b.row_version, phone: f("phone"), phone_alt: f("phone_alt") || null, email: f("email") || null, address };
          if (isBiz) { body.business_activity = f("business_activity"); body.trading_name = f("trading_name") || null; }
          else { body.occupation = f("occupation") || null; body.employer = f("employer") || null; body.id_expiry_date = f("id_expiry_date") || null; }
          if (f("name_en") !== b.name_en) body.name_en = f("name_en");
          if ((f("name_km") || "") !== (b.name_km ?? "")) body.name_km = f("name_km") || null;
          run(() => post("", body, "PATCH"));
        }}>
          <div className="grid gap-3 md:grid-cols-2">
            <label className="text-xs text-muted-foreground khmer-safe">{tr("Name (English)")}<Input className="mt-1" value={f("name_en")} onChange={(e) => setF("name_en", e.target.value)} /></label>
            <label className="text-xs text-muted-foreground khmer-safe">{tr("Name (Khmer)")}<Input className="mt-1" value={f("name_km")} onChange={(e) => setF("name_km", e.target.value)} /></label>
            {!canApprove && <p className="col-span-full -mt-1 text-[11px] text-muted-foreground khmer-safe">{tr("Name and identification changes need a Branch Manager.")}</p>}
            <label className="text-xs text-muted-foreground khmer-safe">{tr("Phone")}<Input className="mt-1" value={f("phone")} onChange={(e) => setF("phone", e.target.value)} /></label>
            <label className="text-xs text-muted-foreground khmer-safe">{tr("Second phone")}<Input className="mt-1" value={f("phone_alt")} onChange={(e) => setF("phone_alt", e.target.value)} /></label>
            <label className="text-xs text-muted-foreground khmer-safe">{tr("Email")}<Input className="mt-1" value={f("email")} onChange={(e) => setF("email", e.target.value)} /></label>
            {isBiz ? (
              <>
                <label className="text-xs text-muted-foreground khmer-safe">{tr("Trading name")}<Input className="mt-1" value={f("trading_name")} onChange={(e) => setF("trading_name", e.target.value)} /></label>
                <label className="text-xs text-muted-foreground khmer-safe">{tr("Business activity")}<Input className="mt-1" value={f("business_activity")} onChange={(e) => setF("business_activity", e.target.value)} /></label>
              </>
            ) : (
              <>
                <label className="text-xs text-muted-foreground khmer-safe">{tr("Occupation")}<Input className="mt-1" value={f("occupation")} onChange={(e) => setF("occupation", e.target.value)} /></label>
                <label className="text-xs text-muted-foreground khmer-safe">{tr("Employer")}<Input className="mt-1" value={f("employer")} onChange={(e) => setF("employer", e.target.value)} /></label>
                <label className="text-xs text-muted-foreground khmer-safe">{tr("ID expiry date")}<Input type="date" className="mt-1" value={f("id_expiry_date")} onChange={(e) => setF("id_expiry_date", e.target.value)} /></label>
              </>
            )}
          </div>
          <div className="grid gap-3 md:grid-cols-3">
            {ADDRESS_PARTS.map(([k, label]) => (
              <label key={k} className="text-xs text-muted-foreground khmer-safe">{tr(label)}<Input className="mt-1" value={f(`addr_${k}`)} onChange={(e) => setF(`addr_${k}`, e.target.value)} /></label>
            ))}
          </div>
          {mErr && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={() => setModal(null)}>{tr("Cancel")}</Button><Button type="submit" disabled={busy}>{tr("Save")}</Button></div>
        </form>
      </Modal>

      <Modal open={modal === "status"} onClose={() => setModal(null)} title="Change status" maxWidth="max-w-md">
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); run(() => post("/status", { status: f("status"), reason: f("reason") })); }}>
          <Select value={f("status")} onChange={(e) => setF("status", e.target.value)}>
            {nextStatuses.map((s) => <option key={s} value={s}>{tr(cap(s))}</option>)}
          </Select>
          <Input placeholder="Reason (required)" value={f("reason")} onChange={(e) => setF("reason", e.target.value)} required minLength={3} />
          {mErr && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={() => setModal(null)}>{tr("Cancel")}</Button><Button type="submit" variant={f("status") === "BLACKLISTED" ? "danger" : "primary"} disabled={busy}>{tr("Confirm")}</Button></div>
        </form>
      </Modal>

      <Modal open={modal === "dup"} onClose={() => setModal(null)} title="Review duplicate" maxWidth="max-w-md">
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); run(() => post("/duplicate-review", { decision: f("decision"), reason: f("reason") })); }}>
          <p className="text-xs text-muted-foreground khmer-safe">{tr("Records are never merged. Rejecting marks this new record inactive as a duplicate.")}</p>
          <Select value={f("decision")} onChange={(e) => setF("decision", e.target.value)}>
            <option value="CONFIRM_DISTINCT">{tr("Different borrower — keep")}</option>
            <option value="REJECT">{tr("Same borrower — reject new record")}</option>
          </Select>
          <Input placeholder="Reason (required)" value={f("reason")} onChange={(e) => setF("reason", e.target.value)} required minLength={3} />
          {mErr && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={() => setModal(null)}>{tr("Cancel")}</Button><Button type="submit" disabled={busy}>{tr("Confirm")}</Button></div>
        </form>
      </Modal>

      <Modal open={modal === "income"} onClose={() => setModal(null)} title="Add income" maxWidth="max-w-lg">
        <form className="grid gap-3 md:grid-cols-2" onSubmit={(e) => { e.preventDefault(); run(() => post("/incomes", { source: f("source"), amount: f("amount"), currency: f("currency"), frequency: f("frequency"), evidence: f("evidence") || null })); }}>
          <Input className="md:col-span-2" placeholder="Source" value={f("source")} onChange={(e) => setF("source", e.target.value)} required />
          <Input type="number" step="0.01" min="0.01" placeholder="Amount" value={f("amount")} onChange={(e) => setF("amount", e.target.value)} required />
          <Select value={f("currency")} onChange={(e) => setF("currency", e.target.value)}><option value="USD">USD</option><option value="KHR">KHR</option></Select>
          <Select value={f("frequency")} onChange={(e) => setF("frequency", e.target.value)}>
            {["MONTHLY", "WEEKLY", "ANNUAL", "SEASONAL"].map((x) => <option key={x} value={x}>{tr(LABELS[x] ?? cap(x))}</option>)}
          </Select>
          <Input placeholder="Evidence" value={f("evidence")} onChange={(e) => setF("evidence", e.target.value)} />
          {mErr && <div className="md:col-span-2 rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2 md:col-span-2"><Button type="button" variant="outline" onClick={() => setModal(null)}>{tr("Cancel")}</Button><Button type="submit" disabled={busy}>{tr("Save")}</Button></div>
        </form>
      </Modal>

      <Modal open={modal === "liability"} onClose={() => setModal(null)} title="Add liability" maxWidth="max-w-lg">
        <form className="grid gap-3 md:grid-cols-2" onSubmit={(e) => { e.preventDefault(); run(() => post("/liabilities", { lender: f("lender"), outstanding: f("outstanding"), installment: f("installment"), currency: f("currency"), frequency: f("frequency") })); }}>
          <Input className="md:col-span-2" placeholder="Lender" value={f("lender")} onChange={(e) => setF("lender", e.target.value)} required />
          <Input type="number" step="0.01" min="0" placeholder="Outstanding" value={f("outstanding")} onChange={(e) => setF("outstanding", e.target.value)} required />
          <Input type="number" step="0.01" min="0" placeholder="Installment" value={f("installment")} onChange={(e) => setF("installment", e.target.value)} required />
          <Select value={f("currency")} onChange={(e) => setF("currency", e.target.value)}><option value="USD">USD</option><option value="KHR">KHR</option></Select>
          <Select value={f("frequency")} onChange={(e) => setF("frequency", e.target.value)}><option value="MONTHLY">{tr("Monthly")}</option><option value="WEEKLY">{tr("Weekly")}</option></Select>
          {mErr && <div className="md:col-span-2 rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2 md:col-span-2"><Button type="button" variant="outline" onClick={() => setModal(null)}>{tr("Cancel")}</Button><Button type="submit" disabled={busy}>{tr("Save")}</Button></div>
        </form>
      </Modal>

      <Modal open={modal === "contact"} onClose={() => setModal(null)} title="Add contact" maxWidth="max-w-lg">
        <form className="grid gap-3 md:grid-cols-2" onSubmit={(e) => { e.preventDefault(); run(() => post("/contacts", { kind: f("kind"), name: f("name"), relationship: f("relationship"), phone: f("phone"), position: f("position") || null, id_number: f("id_number") || null })); }}>
          <Select value={f("kind")} onChange={(e) => setF("kind", e.target.value)}>
            <option value="EMERGENCY">{tr("Emergency")}</option>
            <option value="REPRESENTATIVE">{tr("Representative")}</option>
          </Select>
          <Input placeholder="Name" value={f("name")} onChange={(e) => setF("name", e.target.value)} required />
          <Input placeholder="Relationship" value={f("relationship")} onChange={(e) => setF("relationship", e.target.value)} required />
          <Input placeholder="Phone" value={f("phone")} onChange={(e) => setF("phone", e.target.value)} required />
          {f("kind") === "REPRESENTATIVE" && (
            <>
              <Input placeholder="Position" value={f("position")} onChange={(e) => setF("position", e.target.value)} />
              <Input placeholder="ID number" value={f("id_number")} onChange={(e) => setF("id_number", e.target.value)} autoComplete="off" />
            </>
          )}
          {mErr && <div className="md:col-span-2 rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2 md:col-span-2"><Button type="button" variant="outline" onClick={() => setModal(null)}>{tr("Cancel")}</Button><Button type="submit" disabled={busy}>{tr("Save")}</Button></div>
        </form>
      </Modal>

      <Modal open={modal === "note"} onClose={() => setModal(null)} title={f("resolve") ? "Resolve complaint" : "Add note or complaint"} maxWidth="max-w-lg">
        <form className="space-y-3" onSubmit={(e) => {
          e.preventDefault();
          if (f("resolve")) run(() => post(`/notes/${f("resolve")}/resolve`, { resolution: f("body") }));
          else run(() => post("/notes", { kind: f("kind"), body: f("body") }));
        }}>
          {!f("resolve") && (
            <Select value={f("kind")} onChange={(e) => setF("kind", e.target.value)}>
              <option value="NOTE">{tr("Internal note")}</option>
              <option value="COMPLAINT">{tr("Complaint")}</option>
              <option value="DISPUTE">{tr("Dispute")}</option>
            </Select>
          )}
          <textarea className="min-h-[120px] w-full rounded-lg border border-input bg-background p-2 text-sm" value={f("body")} onChange={(e) => setF("body", e.target.value)} required
            placeholder={tr(f("resolve") ? "Resolution" : "Write the note")} />
          {mErr && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={() => setModal(null)}>{tr("Cancel")}</Button><Button type="submit" disabled={busy}>{tr("Save")}</Button></div>
        </form>
      </Modal>

      <Modal open={modal === "upload"} onClose={() => setModal(null)} title="Upload document" maxWidth="max-w-lg">
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); upload(); }}>
          <Select value={f("category_code")} onChange={(e) => setF("category_code", e.target.value)}>
            {categories.map((c) => <option key={c.code} value={c.code}>{lang === "km" && c.name_km ? c.name_km : c.name_en}</option>)}
          </Select>
          <Input placeholder="Title (optional)" value={f("title")} onChange={(e) => setF("title", e.target.value)} />
          <input ref={fileRef} type="file" accept="application/pdf,image/jpeg,image/png" className="block w-full text-sm" />
          {mErr && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={() => setModal(null)}>{tr("Cancel")}</Button><Button type="submit" disabled={busy}><Upload className="size-4" /> {tr("Upload")}</Button></div>
        </form>
      </Modal>
    </div>
  );
}

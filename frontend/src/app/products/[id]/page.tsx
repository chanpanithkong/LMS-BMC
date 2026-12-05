"use client";
// PG-20 Product detail: versions, maker-checker approval, test schedule (FR-PRD-009, FR-PRD-011).
import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, Calculator, Check, CopyPlus, Pencil, Send, Undo2, X } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { LABELS, errorText, fmtDate, fmtDateTime, lmsTone } from "@/lib/lms";
import { Badge, Button, Card, Input, Modal, Section, Select } from "@/components/ui";
import { VersionForm, draftFromVersion, versionPayload } from "@/components/product-version-form";
import { ScheduleResult, ScheduleView } from "@/components/schedule-table";

/* eslint-disable @typescript-eslint/no-explicit-any */
type Version = any;
interface Product { id: string; code: string; name_en: string; name_km?: string; description?: string; product_type: string; status: string; retired_reason?: string; current_version: Version | null; versions: Version[] }

const trimZero = (v: string | null) => (v && v.includes(".") ? v.replace(/\.?0+$/, "") : v ?? "—");
const cap = (s: string) => s.charAt(0) + s.slice(1).toLowerCase().replaceAll("_", " ");

function Facts({ v }: { v: Version }) {
  const { tr } = useAuth();
  const rows: [string, React.ReactNode][] = [
    ["Effective from", fmtDate(v.effective_from)],
    ["Amount", Object.entries(v.limits as Record<string, { min: string; max: string }>).map(([c, l]) => `${c} ${Number(l.min).toLocaleString()}–${Number(l.max).toLocaleString()}`).join(" · ")],
    ["Term", `${v.min_term}–${v.max_term}`],
    ["Interest", `${tr(LABELS[v.interest_method])} · ${trimZero(v.default_rate)} % (${trimZero(v.min_rate)}–${trimZero(v.max_rate)}) ${tr(v.rate_unit === "MONTHLY" ? "per month" : "per year")} · ${tr(LABELS[v.day_count])}`],
    ["Frequencies", v.frequencies.map((f: string) => tr(LABELS[f])).join(", ")],
    ["Amortisation", v.amortisations.map((f: string) => tr(LABELS[f])).join(", ")],
    ["Grace", `${v.grace_types.map((f: string) => tr(LABELS[f])).join(", ")}${v.max_grace_periods ? ` · ${tr("max")} ${v.max_grace_periods}` : ""}`],
    ["Fees", v.fees.length ? v.fees.map((f: any) => `${cap(f.code)} ${f.value}${f.basis === "PERCENT" ? " %" : ""}`).join(", ") : "—"],
    ["Penalty", v.penalty?.daily_rate_pct ? `${v.penalty.daily_rate_pct} % ${tr("per day")} · ${v.penalty.grace_days ?? 0} ${tr("grace days")}` : "—"],
    ["Collateral", v.collateral?.required ? `${tr("Required")} · ${v.collateral.min_coverage_pct} %` : tr("Not required")],
    ["Eligibility", `${v.eligibility?.min_age ?? "—"}–${v.eligibility?.max_age ?? "—"} ${tr("years")} · ${(v.eligibility?.borrower_types ?? []).map((t: string) => tr(LABELS[t] ?? t)).join(", ")}`],
    ["Documents", (v.required_documents ?? []).join(", ")],
    ["Approval matrix", (v.approval_matrix ?? []).map((a: any) => `≤ $${Number(a.max_amount_usd).toLocaleString()} ${a.level}`).join(" · ")],
  ];
  return (
    <dl className="divide-y divide-border text-sm">
      {rows.map(([k, val]) => (
        <div key={k} className="grid grid-cols-[150px_1fr] gap-2 py-1.5"><dt className="text-muted-foreground khmer-safe">{tr(k)}</dt><dd className="khmer-safe">{val}</dd></div>
      ))}
    </dl>
  );
}

export default function ProductDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { tr, can, lang, user } = useAuth();
  const [p, setP] = useState<Product | null>(null);
  const [err, setErr] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const [edit, setEdit] = useState<Version | null>(null);
  const [draft, setDraft] = useState(draftFromVersion(null));
  const [decision, setDecision] = useState<null | { verb: "approve" | "reject"; v: Version }>(null);
  const [reason, setReason] = useState("");
  const [retire, setRetire] = useState(false);
  const [mErr, setMErr] = useState("");
  const [preview, setPreview] = useState({ principal: "1000", currency: "USD", term: "12", frequency: "", amortisation: "", disbursement_date: new Date(Date.now() + 7 * 3600_000).toISOString().slice(0, 10) });
  const [sched, setSched] = useState<ScheduleResult | null>(null);

  const load = useCallback(async () => {
    try {
      const r = await apiFetch<Product>(`/loan-products/${id}`);
      setP(r);
      setErr("");
      setSelected((s) => s ?? (r.versions.find((v: Version) => ["DRAFT", "PENDING_APPROVAL"].includes(v.status)) ?? r.current_version ?? r.versions[0])?.id ?? null);
    } catch (e) {
      setErr(errorText(e));
    }
  }, [id]);
  useEffect(() => { load(); }, [load]);

  const act = async (path: string, body?: unknown, method = "POST") => {
    setMErr("");
    try {
      await apiFetch(`/loan-products/${id}${path}`, { method, body: body === undefined ? undefined : JSON.stringify(body) });
      await load();
      return true;
    } catch (e) {
      setMErr(errorText(e));
      setErr(errorText(e));
      return false;
    }
  };

  if (!p) return <div className="p-8 text-center text-sm text-muted-foreground">{err || tr("Loading...")}</div>;
  const v: Version | undefined = p.versions.find((x) => x.id === selected) ?? p.versions[0];
  const mine = v && (v.created_by_id === user?.id || v.submitted_by_id === user?.id);

  const runPreview = async () => {
    if (!v) return;
    setMErr("");
    try {
      setSched(await apiFetch<ScheduleResult>(`/loan-products/${id}/versions/${v.id}/preview`, {
        method: "POST",
        body: JSON.stringify({ principal: preview.principal, currency: preview.currency, term: Number(preview.term), disbursement_date: preview.disbursement_date,
          frequency: preview.frequency || v.frequencies[0], amortisation: preview.amortisation || v.amortisations[0] }),
      }));
    } catch (e) {
      setMErr(errorText(e));
      setSched(null);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex items-start gap-3">
          <Link href="/products" className="mt-1 grid size-9 place-items-center rounded-lg border border-border bg-card hover:bg-accent" aria-label={tr("Back")}><ArrowLeft className="size-4" /></Link>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-2xl font-semibold tracking-tight khmer-safe">{lang === "km" && p.name_km ? p.name_km : p.name_en}</h1>
              <Badge tone={lmsTone(p.status)} dot>{tr(p.status === "ACTIVE" ? "Active" : "Retired")}</Badge>
            </div>
            <p className="mt-1 text-sm text-muted-foreground khmer-safe"><span className="font-mono font-semibold text-foreground">{p.code}</span> · {p.description}</p>
            {p.retired_reason && <p className="text-xs text-danger khmer-safe">{tr("Retired")}: {p.retired_reason}</p>}
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          {can("products", "create") && p.status === "ACTIVE" && !p.versions.some((x) => ["DRAFT", "PENDING_APPROVAL"].includes(x.status)) && (
            <Button variant="outline" onClick={async () => { if (await act("/versions")) setSelected(null); }}><CopyPlus className="size-4" /> {tr("New version")}</Button>
          )}
          {can("products", "cancel") && p.status === "ACTIVE" && <Button variant="danger" onClick={() => { setReason(""); setRetire(true); }}>{tr("Retire")}</Button>}
        </div>
      </div>
      {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}

      <div className="grid gap-5 lg:grid-cols-[260px_1fr]">
        <Section title="Versions" flush>
          <ul className="divide-y divide-border">
            {p.versions.map((x) => (
              <li key={x.id}>
                <button type="button" onClick={() => { setSelected(x.id); setSched(null); }}
                  className={`flex w-full items-center justify-between gap-2 px-4 py-3 text-left text-sm hover:bg-muted/40 ${x.id === v?.id ? "bg-accent/60" : ""}`}>
                  <span><b>v{x.version_no}</b> <span className="text-xs text-muted-foreground">{fmtDate(x.effective_from)}</span></span>
                  <Badge tone={lmsTone(x.status)}>{tr(cap(x.status))}</Badge>
                </button>
              </li>
            ))}
          </ul>
        </Section>

        {v && (
          <div className="space-y-5">
            <Section title={`${tr("Version")} ${v.version_no}`} description={v.change_summary ?? undefined}
              actions={
                <div className="flex flex-wrap gap-2">
                  {v.status === "DRAFT" && can("products", "update") && (
                    <>
                      <Button size="sm" variant="outline" onClick={() => { setDraft(draftFromVersion(v)); setMErr(""); setEdit(v); }}><Pencil className="size-3.5" /> {tr("Edit")}</Button>
                      <Button size="sm" onClick={() => act(`/versions/${v.id}/submit`)}><Send className="size-3.5" /> {tr("Submit for approval")}</Button>
                    </>
                  )}
                  {v.status === "PENDING_APPROVAL" && can("products", "update") && (
                    <Button size="sm" variant="outline" onClick={() => act(`/versions/${v.id}/withdraw`)}><Undo2 className="size-3.5" /> {tr("Withdraw")}</Button>
                  )}
                  {v.status === "PENDING_APPROVAL" && can("products", "approve") && (
                    <Button size="sm" disabled={mine} tooltip={mine ? tr("A second user must approve") : undefined} onClick={() => { setReason(""); setDecision({ verb: "approve", v }); }}><Check className="size-3.5" /> {tr("Approve")}</Button>
                  )}
                  {v.status === "PENDING_APPROVAL" && can("products", "reject") && (
                    <Button size="sm" variant="danger" disabled={mine} onClick={() => { setReason(""); setDecision({ verb: "reject", v }); }}><X className="size-3.5" /> {tr("Reject")}</Button>
                  )}
                  {v.status === "REJECTED" && can("products", "update") && (
                    <Button size="sm" variant="outline" onClick={() => act(`/versions/${v.id}/revise`)}><Pencil className="size-3.5" /> {tr("Revise")}</Button>
                  )}
                </div>
              }>
              {v.validation?.length > 0 && v.status === "DRAFT" && (
                <ul className="mb-3 list-disc rounded-lg bg-danger-soft p-3 pl-6 text-xs text-danger khmer-safe">
                  {v.validation.map((e: any, k: number) => <li key={k}>{lang === "km" ? e.message_km : e.message}</li>)}
                </ul>
              )}
              <Facts v={v} />
              <p className="mt-3 text-xs text-muted-foreground khmer-safe">
                {tr("Drafted by")} {v.created_by ?? "—"}{v.submitted_by ? ` · ${tr("submitted by")} ${v.submitted_by} ${fmtDateTime(v.submitted_at)}` : ""}
                {v.decided_by ? ` · ${tr(v.status === "REJECTED" ? "rejected by" : "approved by")} ${v.decided_by} ${fmtDateTime(v.decided_at)}` : ""}
                {v.decision_reason ? ` — ${v.decision_reason}` : ""}
              </p>
              {mErr && <div className="mt-3 rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
            </Section>

            <Section title="Test schedule" description="Sample schedule from this version, including drafts (FR-PRD-011)">
              <div className="mb-4 grid gap-3 md:grid-cols-6">
                <Input type="number" min="1" value={preview.principal} onChange={(e) => setPreview({ ...preview, principal: e.target.value })} aria-label={tr("Principal")} />
                <Select value={preview.currency} onChange={(e) => setPreview({ ...preview, currency: e.target.value })}>
                  {Object.keys(v.limits).map((c: string) => <option key={c} value={c}>{c}</option>)}
                </Select>
                <Input type="number" min="1" value={preview.term} onChange={(e) => setPreview({ ...preview, term: e.target.value })} aria-label={tr("Term")} />
                <Select value={preview.frequency || v.frequencies[0]} onChange={(e) => setPreview({ ...preview, frequency: e.target.value })}>
                  {v.frequencies.map((f: string) => <option key={f} value={f}>{tr(LABELS[f])}</option>)}
                </Select>
                <Select value={preview.amortisation || v.amortisations[0]} onChange={(e) => setPreview({ ...preview, amortisation: e.target.value })}>
                  {v.amortisations.map((f: string) => <option key={f} value={f}>{tr(LABELS[f])}</option>)}
                </Select>
                <Button variant="outline" onClick={runPreview}><Calculator className="size-4" /> {tr("Preview")}</Button>
              </div>
              {sched && <ScheduleView s={sched} currency={preview.currency} />}
            </Section>
          </div>
        )}
      </div>

      <Modal open={!!edit} onClose={() => setEdit(null)} title={`${tr("Edit version")} ${edit?.version_no ?? ""}`} maxWidth="max-w-5xl">
        <form className="space-y-4" onSubmit={async (e) => {
          e.preventDefault();
          if (await act(`/versions/${edit.id}`, { ...versionPayload(draft, edit), row_version: edit.row_version }, "PUT")) setEdit(null);
        }}>
          <VersionForm d={draft} onChange={setDraft} />
          {mErr && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={() => setEdit(null)}>{tr("Cancel")}</Button><Button type="submit">{tr("Save draft")}</Button></div>
        </form>
      </Modal>

      <Modal open={!!decision} onClose={() => setDecision(null)} title={decision?.verb === "approve" ? "Approve version" : "Reject version"} maxWidth="max-w-md">
        <form className="space-y-3" onSubmit={async (e) => {
          e.preventDefault();
          if (decision && await act(`/versions/${decision.v.id}/${decision.verb}`, { reason: reason || null })) setDecision(null);
        }}>
          {decision?.verb === "approve" && <p className="text-xs text-muted-foreground khmer-safe">{tr("Approving makes this version active from its effective date; the previous version is superseded. Existing loans keep their terms.")}</p>}
          <Input placeholder={decision?.verb === "reject" ? "Reason (required)" : "Comment (optional)"} value={reason} onChange={(e) => setReason(e.target.value)} required={decision?.verb === "reject"} />
          {mErr && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={() => setDecision(null)}>{tr("Cancel")}</Button><Button type="submit" variant={decision?.verb === "reject" ? "danger" : "primary"}>{tr("Confirm")}</Button></div>
        </form>
      </Modal>

      <Modal open={retire} onClose={() => setRetire(false)} title="Retire product" maxWidth="max-w-md">
        <form className="space-y-3" onSubmit={async (e) => { e.preventDefault(); if (await act("/retire", { reason })) setRetire(false); }}>
          <p className="text-xs text-muted-foreground khmer-safe">{tr("A retired product takes no new applications. Existing loans keep their terms.")}</p>
          <Input placeholder="Reason (required)" value={reason} onChange={(e) => setReason(e.target.value)} required minLength={3} />
          {mErr && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={() => setRetire(false)}>{tr("Cancel")}</Button><Button type="submit" variant="danger">{tr("Retire")}</Button></div>
        </form>
      </Modal>
    </div>
  );
}

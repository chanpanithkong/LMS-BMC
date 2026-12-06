"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
// Provisioning and recognition (phase 8, PG-23): classification and provision runs (FR-ACC-008, RPT-38), the provisioning
// policy with maker-checker versions, and the accountant's recognition settings (FR-ACC-006, FR-PEN-009).
import React, { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Play, Plus, Trash2 } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { errorText, fmtDate, fmtDateTime, fmtMoney, idem, statusLabel } from "@/lib/lms";
import { Button, Card, Input, Modal, PageHeader, Section, Select } from "@/components/ui";
import { Field, ReasonModal, StatusBadge, Tabs } from "@/components/lms-ui";
import { Alert, Empty, TableHead, todayIso } from "@/components/servicing";

type TabKey = "runs" | "policy" | "recognition";
const td = "px-2 py-2";

function Runs() {
  const { tr, can, lang } = useAuth();
  const [pv, setPv] = useState<any>(null);
  const [runs, setRuns] = useState<any[]>([]);
  const [asOf, setAsOf] = useState(todayIso());
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [view, setView] = useState<any>(null);
  const [rev, setRev] = useState<any>(null);
  const load = useCallback(() => {
    apiFetch<any>(`/accounting/provision-preview?as_of=${asOf}`).then((r) => { setPv(r); setErr(""); }).catch((e) => { setPv(null); setErr(errorText(e)); });
    apiFetch<any[]>("/accounting/provision-runs").then(setRuns).catch(() => setRuns([]));
  }, [asOf]);
  useEffect(() => { load(); }, [load]);
  const run = async () => {
    setBusy(true);
    try {
      const r = await apiFetch<any>("/accounting/provision-runs", { method: "POST", headers: idem(), body: JSON.stringify({ as_of: asOf }) });
      setMsg(`${tr("Provision run posted")} · ${r.number}`); load();
    } catch (e) { setErr(errorText(e)); }
    setBusy(false);
  };
  return (
    <div className="space-y-4">
      <Alert err={err} msg={msg} />
      <div className="flex flex-wrap items-end gap-2">
        <Field label="As of"><Input type="date" max={todayIso()} value={asOf} onChange={(e) => setAsOf(e.target.value)} /></Field>
        {can("accounting", "process") && <Button disabled={busy || !pv} onClick={run}><Play className="size-4" /> {tr("Post provision run")}</Button>}
        <Link href={`/reports?code=RPT-38`} className="text-sm text-primary hover:underline khmer-safe">{tr("Open RPT-38 (per loan)")}</Link>
      </div>
      {pv && (
        <Section title="Classification" description={`${tr("Policy version")} ${pv.policy_version} · ${tr(pv.base === "PRINCIPAL" ? "Base: principal" : "Base: principal and interest")}`} flush>
          <table className="w-full text-left text-sm">
            <TableHead cols={["Currency", "Class", ["Rate %", "r"], ["Loans", "r"], ["Provision base", "r"], ["Required provision", "r"]]} />
            <tbody className="divide-y divide-border">
              {pv.summary.map((g: any) => (
                <tr key={`${g.currency}-${g.class_code}`}>
                  <td className={`${td} text-xs`}>{g.currency}</td>
                  <td className={`${td} text-xs khmer-safe`}>{lang === "km" && g.label_km ? g.label_km : g.label_en}</td>
                  <td className={`${td} text-right font-mono text-xs`}>{g.rate_pct}</td>
                  <td className={`${td} text-right font-mono text-xs`}>{g.loans}</td>
                  <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(g.base, g.currency)}</td>
                  <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(g.required, g.currency)}</td>
                </tr>
              ))}
              {pv.summary.length === 0 && <Empty cols={6} text="No loans to classify" />}
            </tbody>
          </table>
          <div className="border-t border-border px-3 py-2 text-xs text-muted-foreground khmer-safe">
            {tr("Allowance held now")}: {Object.entries(pv.allowance_held).map(([c, v]) => fmtMoney(v as string, c)).join(" · ")}
          </div>
        </Section>
      )}
      <Card className="overflow-hidden"><div className="overflow-x-auto">
        <table className="w-full min-w-[900px] text-left text-sm">
          <TableHead cols={["Run", "As of", "Policy", ["Loans", "r"], "Required / previous / posted", "Status", "Posted by", ""]} />
          <tbody className="divide-y divide-border">
            {runs.map((r) => (
              <tr key={r.id} className="hover:bg-muted/40">
                <td className={`${td} font-mono text-xs`}><button type="button" className="text-primary hover:underline" onClick={() => apiFetch<any>(`/accounting/provision-runs/${r.id}`).then(setView).catch((e) => setErr(errorText(e)))}>{r.number}</button></td>
                <td className={`${td} text-xs`}>{fmtDate(r.as_of)}</td>
                <td className={`${td} text-xs`}>v{r.policy_version}</td>
                <td className={`${td} text-right font-mono text-xs`}>{r.loans}</td>
                <td className={`${td} text-xs`}>{r.totals.map((t: any, i: number) => (
                  <div key={i} className="font-mono">{t.branch} · {fmtMoney(t.required, t.currency)} / {fmtMoney(t.previous, t.currency)} / <b>{fmtMoney(t.adjustment, t.currency)}</b>{t.journal ? ` · ${t.journal}` : ""}</div>))}</td>
                <td className={td}><StatusBadge status={r.status} />{r.reverse_reason && <div className="text-xs text-muted-foreground">{r.reverse_reason}</div>}</td>
                <td className={`${td} text-xs`}>{r.created_by}<div className="text-muted-foreground">{fmtDateTime(r.created_at)}</div></td>
                <td className={`${td} text-right`}>{r.can_reverse && <Button size="sm" variant="outline" onClick={() => setRev(r)}>{tr("Reverse")}</Button>}</td>
              </tr>
            ))}
            {runs.length === 0 && <Empty cols={8} text="No provision runs yet" />}
          </tbody>
        </table>
      </div></Card>
      <Modal open={!!view} onClose={() => setView(null)} title={view ? `${tr("Provision run")} ${view.number}` : ""} maxWidth="max-w-4xl">
        {view && <div className="max-h-[60vh] overflow-y-auto">
          <table className="w-full text-left text-sm">
            <TableHead cols={["Loan", "Branch", ["DPD", "r"], "Class", ["Provision base", "r"], ["Rate %", "r"], ["Required provision", "r"]]} />
            <tbody className="divide-y divide-border">
              {view.lines.map((l: any) => (
                <tr key={l.loan_id}>
                  <td className={`${td} font-mono text-xs`}><Link className="text-primary hover:underline" href={`/loans/${l.loan_id}`}>{l.account_no}</Link>{l.restructured && <span className="ml-1 text-warning">R</span>}</td>
                  <td className={`${td} text-xs`}>{l.branch}</td><td className={`${td} text-right font-mono text-xs`}>{l.dpd}</td>
                  <td className={`${td} text-xs`}>{tr(statusLabel(l.class_code))}</td>
                  <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(l.base, l.currency)}</td>
                  <td className={`${td} text-right font-mono text-xs`}>{l.rate_pct}</td>
                  <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(l.required, l.currency)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>}
      </Modal>
      <ReasonModal open={!!rev} title="Reverse provision run" danger onClose={() => setRev(null)} onSubmit={async (reason) => {
        try { await apiFetch(`/accounting/provision-runs/${rev.id}/reverse`, { method: "POST", body: JSON.stringify({ reason }) }); setMsg(tr("Provision run reversed")); load(); }
        catch (e) { setErr(errorText(e)); }
        setRev(null);
      }} />
    </div>
  );
}

function PolicyEditor({ base, template, onClose, onSaved }: { base: any | null; template: any[]; onClose: () => void; onSaved: (m: string) => void }) {
  const { tr } = useAuth();
  const [eff, setEff] = useState(base?.status === "DRAFT" ? base.effective_from : todayIso());
  const [basis, setBasis] = useState(base?.base ?? "PRINCIPAL");
  const [rmin, setRmin] = useState(base?.restructured_min_class ?? "");
  const [note, setNote] = useState(base?.note ?? "");
  const [rows, setRows] = useState<any[]>(() => (base?.classes ?? template).map((c: any) => ({ ...c, max_dpd: c.max_dpd ?? "" })));
  const [err, setErr] = useState("");
  const set = (i: number, k: string, v: string) => setRows((xs) => xs.map((x, j) => (j === i ? { ...x, [k]: v } : x)));
  const editing = base?.status === "DRAFT";
  const save = async () => {
    const body = { effective_from: eff, base: basis, restructured_min_class: rmin || null, note: note || null,
      classes: rows.map((r) => ({ ...r, min_dpd: Number(r.min_dpd), max_dpd: r.max_dpd === "" ? null : Number(r.max_dpd) })) };
    try {
      await apiFetch(editing ? `/accounting/provision-policies/${base.id}` : "/accounting/provision-policies", { method: editing ? "PATCH" : "POST", body: JSON.stringify(body) });
      onSaved(tr(editing ? "Draft saved" : "Draft policy created"));
    } catch (e) { setErr(errorText(e)); }
  };
  return (
    <Modal open onClose={onClose} title={editing ? "Edit draft policy" : "New policy version"} maxWidth="max-w-4xl">
      <div className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Effective from" required><Input type="date" value={eff} onChange={(e) => setEff(e.target.value)} /></Field>
          <Field label="Provision base"><Select value={basis} onChange={(e) => setBasis(e.target.value)}>
            <option value="PRINCIPAL">{tr("Principal outstanding")}</option><option value="PRINCIPAL_AND_INTEREST">{tr("Principal and interest receivable")}</option></Select></Field>
          <Field label="Minimum class for restructured loans"><Select value={rmin} onChange={(e) => setRmin(e.target.value)}>
            <option value="">{tr("None")}</option>{rows.map((r) => <option key={r.code} value={r.code}>{r.label_en || r.code}</option>)}</Select></Field>
        </div>
        <table className="w-full text-left text-sm">
          <TableHead cols={["Code", "Name (English)", "Name (Khmer)", "From DPD", "To DPD", "Rate %", ""]} />
          <tbody className="divide-y divide-border">
            {rows.map((r, i) => (
              <tr key={i}>
                <td className="p-1"><Input value={r.code} onChange={(e) => set(i, "code", e.target.value.toUpperCase())} /></td>
                <td className="p-1"><Input value={r.label_en} onChange={(e) => set(i, "label_en", e.target.value)} /></td>
                <td className="p-1"><Input className="khmer-safe" value={r.label_km} onChange={(e) => set(i, "label_km", e.target.value)} /></td>
                <td className="p-1"><Input type="number" min="0" value={r.min_dpd} onChange={(e) => set(i, "min_dpd", e.target.value)} /></td>
                <td className="p-1"><Input type="number" min="0" placeholder="Open-ended" value={r.max_dpd} onChange={(e) => set(i, "max_dpd", e.target.value)} /></td>
                <td className="p-1"><Input type="number" min="0" max="100" step="0.01" value={r.rate_pct} onChange={(e) => set(i, "rate_pct", e.target.value)} /></td>
                <td className="p-1 text-right"><Button size="sm" variant="ghost" aria-label={tr("Remove")} onClick={() => setRows((xs) => xs.filter((_, j) => j !== i))}><Trash2 className="size-4" /></Button></td>
              </tr>
            ))}
          </tbody>
        </table>
        <Button size="sm" variant="outline" onClick={() => setRows((xs) => [...xs, { code: "", label_en: "", label_km: "", min_dpd: "", max_dpd: "", rate_pct: "0" }])}><Plus className="size-4" /> {tr("Add class")}</Button>
        <p className="text-xs text-muted-foreground khmer-safe">{tr("Ranges start at 0 days, follow on without gaps, and the last class has no upper limit. Rates are the institution's approved methodology (V-09).")}</p>
        <Field label="Note"><Input value={note} onChange={(e) => setNote(e.target.value)} /></Field>
        {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
        <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>{tr("Cancel")}</Button><Button onClick={save}>{tr("Save draft")}</Button></div>
      </div>
    </Modal>
  );
}

function Policy() {
  const { tr, can, lang } = useAuth();
  const [data, setData] = useState<any>(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [edit, setEdit] = useState<any>(undefined);
  const [reject, setReject] = useState<any>(null);
  const load = useCallback(() => { apiFetch<any>("/accounting/provision-policies").then((r) => { setData(r); setErr(""); }).catch((e) => setErr(errorText(e))); }, []);
  useEffect(() => { load(); }, [load]);
  const act = async (p: any, a: string, comment?: string) => {
    try { await apiFetch(`/accounting/provision-policies/${p.id}/${a}`, { method: "POST", body: JSON.stringify({ comment: comment ?? null }) }); setMsg(tr(statusLabel(a.toUpperCase()))); load(); }
    catch (e) { setErr(errorText(e)); }
  };
  const LABEL: Record<string, string> = { submit: "Submit for approval", withdraw: "Withdraw", cancel: "Cancel", approve: "Approve", reject: "Reject", edit: "Edit" };
  return (
    <div className="space-y-4">
      <Alert err={err} msg={msg} />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="max-w-3xl text-xs text-muted-foreground khmer-safe">{tr(data?.note ?? "")} {tr("A new version applies from its effective date, after approval by another user; past runs are never recalculated.")}</p>
        {can("accounting", "create") && <Button onClick={() => setEdit(null)}><Plus className="size-4" /> {tr("New policy version")}</Button>}
      </div>
      {(data?.policies ?? []).map((p: any) => (
        <Card key={p.id} className="space-y-3 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-sm"><b>{tr("Version")} {p.version}</b> · {tr("from")} {fmtDate(p.effective_from)} · <StatusBadge status={p.status} />
              {p.in_force && <span className="ml-2 rounded bg-success-soft px-1.5 text-xs text-success khmer-safe">{tr("In force today")}</span>}</div>
            <div className="space-x-1">
              {p.actions.map((a: string) => (
                <Button key={a} size="sm" variant={a === "approve" ? "primary" : "outline"}
                  onClick={() => (a === "edit" ? setEdit(p) : a === "reject" ? setReject(p) : act(p, a))}>{tr(LABEL[a] ?? a)}</Button>
              ))}
            </div>
          </div>
          <table className="w-full text-left text-sm">
            <TableHead cols={["Class", "Days past due", ["Rate %", "r"]]} />
            <tbody className="divide-y divide-border">
              {p.classes.map((c: any) => (
                <tr key={c.code}><td className={`${td} text-xs khmer-safe`}>{lang === "km" && c.label_km ? c.label_km : c.label_en} <span className="font-mono text-muted-foreground">{c.code}</span></td>
                  <td className={`${td} font-mono text-xs`}>{c.min_dpd}{c.max_dpd === null ? "+" : `–${c.max_dpd}`}</td>
                  <td className={`${td} text-right font-mono text-xs`}>{c.rate_pct}</td></tr>
              ))}
            </tbody>
          </table>
          <div className="text-xs text-muted-foreground khmer-safe">
            {tr(p.base === "PRINCIPAL" ? "Base: principal" : "Base: principal and interest")}
            {p.restructured_min_class && ` · ${tr("Restructured loans at least")} ${p.restructured_min_class}`}
            {` · ${tr("Prepared by")} ${p.created_by ?? "—"}`}{p.decided_by && ` · ${tr("Decided by")} ${p.decided_by} ${fmtDateTime(p.decided_at)}`}
            {p.decision_reason && ` · ${p.decision_reason}`}{p.note && ` · ${p.note}`}
          </div>
        </Card>
      ))}
      {data && data.policies.length === 0 && <Card className="p-6 text-center text-sm text-muted-foreground khmer-safe">{tr("No provisioning policy yet. Create a version from the illustrative template and have it approved.")}</Card>}
      {edit !== undefined && data && <PolicyEditor base={edit} template={data.template} onClose={() => setEdit(undefined)} onSaved={(m) => { setEdit(undefined); setMsg(m); load(); }} />}
      <ReasonModal open={!!reject} title="Reject policy version" danger onClose={() => setReject(null)} onSubmit={async (reason) => { await act(reject, "reject", reason); setReject(null); }} />
    </div>
  );
}

function Recognition() {
  const { tr, can } = useAuth();
  const [d, setD] = useState<any>(null);
  const [dpd, setDpd] = useState("");
  const [rev, setRev] = useState(true);
  const [fees, setFees] = useState<Record<string, string>>({});
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const load = useCallback(() => {
    apiFetch<any>("/accounting/recognition-policy").then((r) => {
      setD(r); setDpd(r.accrual_suspension_dpd === null ? "" : String(r.accrual_suspension_dpd)); setRev(r.reverse_accrued_on_suspension); setFees(r.fee_recognition ?? {});
    }).catch((e) => setErr(errorText(e)));
  }, []);
  useEffect(() => { load(); }, [load]);
  const edit = can("accounting", "update");
  const save = async () => {
    try {
      await apiFetch("/accounting/recognition-policy", { method: "PUT", body: JSON.stringify({ accrual_suspension_dpd: dpd === "" ? null : Number(dpd), reverse_accrued_on_suspension: rev,
        fee_recognition: Object.fromEntries(Object.entries(fees).filter(([, v]) => v && v !== "ON_CHARGE")) }) });
      setMsg(tr("Recognition settings saved")); setErr(""); load();
    } catch (e) { setErr(errorText(e)); }
  };
  if (!d) return <Alert err={err} />;
  return (
    <div className="space-y-4">
      <Alert err={err} msg={msg} />
      <p className="text-xs text-muted-foreground khmer-safe">{tr(d.note)}</p>
      <Section title="Interest accrual suspension">
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Suspend after days past due" hint="Empty: never suspend"><Input type="number" min="1" disabled={!edit} value={dpd} onChange={(e) => setDpd(e.target.value)} /></Field>
          <label className="flex items-center gap-2 pt-5 text-xs khmer-safe"><input type="checkbox" disabled={!edit} checked={rev} onChange={(e) => setRev(e.target.checked)} /> {tr("Move interest already recognised to suspense")}</label>
          <div className="pt-5 text-sm khmer-safe">{tr("Loans in suspension now")}: <b>{d.loans_suspended}</b></div>
        </div>
        <p className="mt-2 text-xs text-muted-foreground khmer-safe">{tr("Above the threshold, interest and penalties keep accruing on the loan but are credited to suspense accounts, not income. They become income when the borrower pays them. A loan leaves suspension when nothing is overdue.")}</p>
      </Section>
      <Section title="Fee recognition" flush>
        <table className="w-full text-left text-sm">
          <TableHead cols={["Fee", "Code", "Charged", "Recognition"]} />
          <tbody className="divide-y divide-border">
            {d.fee_codes.map((f: any) => (
              <tr key={f.code}>
                <td className={`${td} text-xs khmer-safe`}>{tr(f.name)}</td><td className={`${td} font-mono text-xs`}>{f.code}</td>
                <td className={`${td} text-xs khmer-safe`}>{tr(f.upfront ? "Deducted at disbursement" : "Added to an installment")}</td>
                <td className={td}><Select className="w-64" disabled={!edit} value={fees[f.code] ?? "ON_CHARGE"} onChange={(e) => setFees((x) => ({ ...x, [f.code]: e.target.value }))}>
                  <option value="ON_CHARGE">{tr("When charged")}</option><option value="ON_COLLECTION">{tr("When collected")}</option>
                  {f.upfront && <option value="DEFERRED">{tr("Deferred over the loan term")}</option>}</Select></td>
              </tr>
            ))}
          </tbody>
        </table>
      </Section>
      {edit && <div className="flex justify-end"><Button onClick={save}>{tr("Save settings")}</Button></div>}
    </div>
  );
}

function ProvisioningInner() {
  const { tr } = useAuth();
  const sp = useSearchParams();
  const router = useRouter();
  const tab = (sp.get("tab") as TabKey) || "runs";
  const tabs: { key: TabKey; label: string }[] = [{ key: "runs", label: "Classification and runs" }, { key: "policy", label: "Provisioning policy" }, { key: "recognition", label: "Recognition settings" }];
  return (
    <div className="space-y-5">
      <PageHeader title={tr("Provisioning and recognition")} subtitle={tr("Loan classification, allowance for loan losses and income recognition, under policies confirmed by the accountant")} />
      <Tabs tabs={tabs} value={tab} onChange={(k) => router.replace(`/provisioning?tab=${k}`)} />
      {tab === "runs" && <Runs />}
      {tab === "policy" && <Policy />}
      {tab === "recognition" && <Recognition />}
    </div>
  );
}

export default function ProvisioningPage() {
  return <Suspense fallback={null}><ProvisioningInner /></Suspense>;
}

"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
// Phase 6 go-live (§20.7, §21.7): readiness checks, legacy data migration with reconciliation and sign-off, backups.
import React, { Suspense, useCallback, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { CheckCircle2, Download, Rocket, Upload, XCircle, AlertTriangle, RefreshCw } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch, downloadFile } from "@/lib/api";
import { errorText, fmtDateTime, fmtMoney, statusLabel } from "@/lib/lms";
import { Badge, Button, Card, Input, Modal, PageHeader } from "@/components/ui";
import { Field, StatusBadge, Tabs } from "@/components/lms-ui";
import { Alert, Empty, TableHead } from "@/components/servicing";

type TabKey = "readiness" | "migration" | "backups";

function Stat({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <Card className="p-4">
      <div className="text-xs text-muted-foreground khmer-safe">{label}</div>
      <div className="mt-1 text-xl font-semibold tabular-nums">{value}</div>
    </Card>
  );
}

const TONE: Record<string, "emerald" | "amber" | "rose"> = { PASS: "emerald", WARN: "amber", FAIL: "rose" };

function CheckIcon({ s }: { s: string }) {
  if (s === "PASS") return <CheckCircle2 className="size-5 text-emerald-600" />;
  if (s === "FAIL") return <XCircle className="size-5 text-rose-600" />;
  return <AlertTriangle className="size-5 text-amber-500" />;
}

function Readiness() {
  const { tr } = useAuth();
  const [data, setData] = useState<any>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => {
    setBusy(true);
    apiFetch<any>("/go-live/readiness").then((d) => { setData(d); setErr(""); }).catch((e) => setErr(errorText(e))).finally(() => setBusy(false));
  }, []);
  useEffect(() => { load(); }, [load]);
  return (
    <div className="space-y-4">
      <Alert err={err} />
      {data && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <Stat label={tr("Ready for go-live")} value={data.ready ? tr("Yes") : tr("No")} />
          <Stat label={tr("Passed")} value={String(data.summary.PASS)} />
          <Stat label={tr("Warnings")} value={String(data.summary.WARN)} />
          <Stat label={tr("Failed")} value={String(data.summary.FAIL)} />
        </div>
      )}
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs text-muted-foreground khmer-safe">
          {data && <>{tr("Environment")}: <b>{data.environment}</b> · {tr("Checked")} {fmtDateTime(data.generated_at)}</>}
        </p>
        <Button variant="outline" size="sm" onClick={load} disabled={busy}><RefreshCw className="size-4" /> {tr("Run checks again")}</Button>
      </div>
      <Card className="divide-y divide-border">
        {(data?.checks || []).map((c: any) => (
          <div key={c.code} className="flex gap-3 p-4">
            <CheckIcon s={c.status} />
            <div className="min-w-0 flex-1 space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-semibold khmer-safe">{tr(c.title)}</span>
                <Badge tone={TONE[c.status]}>{tr(statusLabel(c.status))}</Badge>
                {c.ac && <span className="text-[11px] text-muted-foreground">{c.ac}</span>}
              </div>
              <p className="text-xs text-muted-foreground khmer-safe">{c.detail}</p>
              {c.items?.length > 0 && (
                <ul className="list-disc pl-5 text-xs text-muted-foreground">
                  {c.items.slice(0, 12).map((i: string) => <li key={i}>{i}</li>)}
                  {c.items.length > 12 && <li>… {c.items.length - 12} {tr("more")}</li>}
                </ul>
              )}
            </div>
          </div>
        ))}
      </Card>
      <p className="text-[11px] text-muted-foreground khmer-safe">
        {tr("These are the checks the system can make itself. UAT sign-off, staff training and the pilot parallel run are tracked in the go-live checklist (docs/go-live).")}
      </p>
    </div>
  );
}

function Reconciliation({ batch, onChanged }: { batch: any; onChanged: () => void }) {
  const { tr, can } = useAuth();
  const [rec, setRec] = useState<any>(null);
  const [err, setErr] = useState("");
  const [note, setNote] = useState("");
  useEffect(() => {
    apiFetch<any>(`/migration/batches/${batch.id}/reconciliation`).then(setRec).catch((e) => setErr(errorText(e)));
  }, [batch.id, batch.status]);
  if (!rec) return <Alert err={err} />;
  const groups = (rows: any[], key: string) => (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[720px] text-left text-sm">
        <TableHead cols={[key === "branch" ? "Branch" : "Product", "Currency", "Loans", "Component", ["Legacy", "r"], ["System", "r"], ["Difference", "r"]]} />
        <tbody className="divide-y divide-border">
          {rows.flatMap((g: any) => g.components.map((c: any, i: number) => (
            <tr key={`${g[key]}-${g.currency}-${c.component}`}>
              <td className="px-2 py-1.5 text-xs">{i === 0 ? g[key] : ""}</td>
              <td className="px-2 py-1.5 text-xs">{i === 0 ? g.currency : ""}</td>
              <td className="px-2 py-1.5 text-xs">{i === 0 ? g.loans : ""}</td>
              <td className="px-2 py-1.5 text-xs">{tr(statusLabel(c.component))}</td>
              <td className="px-2 py-1.5 text-right text-xs tabular-nums">{fmtMoney(c.legacy, g.currency)}</td>
              <td className="px-2 py-1.5 text-right text-xs tabular-nums">{fmtMoney(c.system, g.currency)}</td>
              <td className={`px-2 py-1.5 text-right text-xs tabular-nums ${Number(c.difference) ? "font-semibold text-rose-600" : ""}`}>{fmtMoney(c.difference, g.currency)}</td>
            </tr>
          )))}
          {rows.length === 0 && <Empty cols={7} />}
        </tbody>
      </table>
    </div>
  );
  return (
    <div className="space-y-3">
      <Alert err={err} />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label={tr("Loans loaded")} value={String(rec.loans)} />
        <Stat label={tr("Loan differences")} value={String(rec.loan_differences)} />
        <Stat label={tr("DPD mismatches")} value={String(rec.dpd_mismatches)} />
        <Stat label={tr("Migration suspense")} value={Object.entries(rec.suspense || {}).map(([c, v]) => fmtMoney(v as string, c)).join(" · ") || "0"} />
      </div>
      <div className="flex flex-wrap gap-2 text-xs">
        <Badge tone={rec.ledger_chain_balanced ? "emerald" : "rose"}>{tr(rec.ledger_chain_balanced ? "Ledger reconciles" : "Ledger does not reconcile")}</Badge>
        <Badge tone={rec.suspense_zero ? "emerald" : "amber"}>{tr(rec.suspense_zero ? "Suspense nets to zero" : "Suspense not yet cleared")}</Badge>
        <Badge tone={rec.ready_for_sign_off ? "emerald" : "amber"}>{tr(rec.ready_for_sign_off ? "Ready for finance sign-off" : "Not ready for sign-off")}</Badge>
      </div>
      {!rec.suspense_zero && (
        <p className="text-xs text-muted-foreground khmer-safe">{tr("Clear the migration suspense with the legacy general-ledger opening journal on the Accounting page (debit or credit the suspense account against the legacy balances).")}</p>
      )}
      <h3 className="pt-2 text-sm font-semibold">{tr("By branch")}</h3>
      <Card className="overflow-hidden">{groups(rec.by_branch, "branch")}</Card>
      <h3 className="pt-2 text-sm font-semibold">{tr("By product")}</h3>
      <Card className="overflow-hidden">{groups(rec.by_product, "product")}</Card>
      <h3 className="pt-2 text-sm font-semibold">{tr("By loan")}</h3>
      <Card className="overflow-hidden"><div className="max-h-96 overflow-auto">
        <table className="w-full min-w-[720px] text-left text-sm">
          <TableHead cols={["Legacy loan", "Account", "Branch", "Currency", ["Principal", "r"], ["DPD", "r"], ["Legacy DPD", "r"], "Result"]} />
          <tbody className="divide-y divide-border">
            {rec.by_loan.map((l: any) => (
              <tr key={l.legacy_loan_no}>
                <td className="px-2 py-1.5 text-xs">{l.legacy_loan_no}</td>
                <td className="px-2 py-1.5 text-xs font-medium">{l.account_no}</td>
                <td className="px-2 py-1.5 text-xs">{l.branch}</td>
                <td className="px-2 py-1.5 text-xs">{l.currency}</td>
                <td className="px-2 py-1.5 text-right text-xs tabular-nums">{fmtMoney(l.components[0].system, l.currency)}</td>
                <td className="px-2 py-1.5 text-right text-xs">{l.dpd_at_cutover ?? "—"}</td>
                <td className="px-2 py-1.5 text-right text-xs">{l.legacy_dpd ?? "—"}</td>
                <td className="px-2 py-1.5"><Badge tone={l.balanced ? "emerald" : "rose"}>{tr(l.balanced ? "Matches" : "Differs")}</Badge></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div></Card>
      <div className="flex flex-wrap items-end justify-between gap-2">
        {can("migration", "export") && (
          <Button variant="outline" onClick={() => downloadFile(`/migration/batches/${batch.id}/reconciliation/export`, `${batch.number}-reconciliation.xlsx`).catch((e) => setErr(errorText(e)))}>
            <Download className="size-4" /> {tr("Export reconciliation")}
          </Button>
        )}
        {batch.status === "POSTED" && can("migration", "approve") && (
          <div className="flex flex-wrap items-end gap-2">
            <Field label="Sign-off note" required><Input className="w-72" value={note} onChange={(e) => setNote(e.target.value)} /></Field>
            <Button disabled={!rec.ready_for_sign_off || note.trim().length < 3} onClick={async () => {
              try { await apiFetch(`/migration/batches/${batch.id}/sign-off`, { method: "POST", body: JSON.stringify({ note }) }); onChanged(); }
              catch (e) { setErr(errorText(e)); }
            }}>{tr("Finance sign-off")}</Button>
          </div>
        )}
      </div>
    </div>
  );
}

function BatchDetail({ id, onClose }: { id: string; onClose: () => void }) {
  const { tr, can } = useAuth();
  const [b, setB] = useState<any>(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [filter, setFilter] = useState("");
  const load = useCallback(() => apiFetch<any>(`/migration/batches/${id}`).then(setB).catch((e) => setErr(errorText(e))), [id]);
  useEffect(() => { load(); }, [load]);
  if (!b) return <Alert err={err} />;
  const rows = (b.rows || []).filter((r: any) => !filter || r.status === filter);
  return (
    <div className="space-y-4">
      <Alert err={err} msg={msg} />
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-lg font-semibold">{b.number}</span><StatusBadge status={b.status} />
        <span className="text-xs text-muted-foreground">{b.file_name} · {tr("Cut-over")} {b.cutover_date}</span>
        <div className="ml-auto flex gap-2">
          {b.status === "VALIDATED" && can("migration", "process") && (
            <Button disabled={!b.summary.OK} onClick={async () => {
              if (!window.confirm(tr("Post the valid rows as opening balances? This cannot be undone."))) return;
              try { const r = await apiFetch<any>(`/migration/batches/${id}/post`, { method: "POST", body: "{}" }); setMsg(`${tr("Loans loaded")}: ${r.result.loans}`); load(); }
              catch (e) { setErr(errorText(e)); }
            }}><Upload className="size-4" /> {tr("Post opening balances")}</Button>
          )}
          {b.status === "VALIDATED" && can("migration", "cancel") && (
            <Button variant="outline" onClick={async () => {
              try { await apiFetch(`/migration/batches/${id}/cancel`, { method: "POST", body: JSON.stringify({ note: "Cancelled before posting" }) }); load(); }
              catch (e) { setErr(errorText(e)); }
            }}>{tr("Cancel batch")}</Button>
          )}
          <Button variant="outline" onClick={onClose}>{tr("Back")}</Button>
        </div>
      </div>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {(["rows", "OK", "REVIEW", "ERROR"] as const).map((k) => (
          <button key={k} type="button" className="text-left" onClick={() => setFilter(k === "rows" ? "" : k)}>
            <Stat label={tr(k === "rows" ? "Rows" : statusLabel(k === "OK" ? "VALID" : k === "REVIEW" ? "MANUAL_REVIEW" : "ERROR"))} value={String(b.summary[k] ?? 0)} />
          </button>
        ))}
      </div>
      <Card className="overflow-hidden"><div className="max-h-[28rem] overflow-auto">
        <table className="w-full min-w-[820px] text-left text-sm">
          <TableHead cols={["Row", "Legacy loan", "Borrower", "Branch", "Product", ["Principal", "r"], "Result", "Messages"]} />
          <tbody className="divide-y divide-border">
            {rows.map((r: any) => (
              <tr key={r.row}>
                <td className="px-2 py-1.5 text-xs">{r.row}</td>
                <td className="px-2 py-1.5 text-xs">{r.legacy_loan_no}{r.account_no && <div className="font-medium">{r.account_no}</div>}</td>
                <td className="px-2 py-1.5 text-xs khmer-safe">{r.borrower}</td>
                <td className="px-2 py-1.5 text-xs">{r.branch_code}</td>
                <td className="px-2 py-1.5 text-xs">{r.product_code}</td>
                <td className="px-2 py-1.5 text-right text-xs tabular-nums">{r.principal_outstanding && fmtMoney(r.principal_outstanding, r.currency || "USD")}</td>
                <td className="px-2 py-1.5"><Badge tone={r.status === "OK" ? "emerald" : r.status === "REVIEW" ? "amber" : "rose"}>{tr(statusLabel(r.status === "OK" ? "VALID" : r.status === "REVIEW" ? "MANUAL_REVIEW" : "ERROR"))}</Badge></td>
                <td className="px-2 py-1.5 text-xs text-muted-foreground">{(r.messages || []).join("; ")}</td>
              </tr>
            ))}
            {rows.length === 0 && <Empty cols={8} />}
          </tbody>
        </table>
      </div></Card>
      {(b.status === "POSTED" || b.status === "SIGNED_OFF") && <Reconciliation batch={b} onChanged={() => { setMsg(tr("Batch signed off")); load(); }} />}
      {b.note && <p className="whitespace-pre-wrap text-xs text-muted-foreground">{b.note}</p>}
    </div>
  );
}

function Migration() {
  const { tr, can } = useAuth();
  const [rows, setRows] = useState<any[]>([]);
  const [open, setOpen] = useState<string>("");
  const [upload, setUpload] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [cutover, setCutover] = useState("");
  const [map, setMap] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => apiFetch<any[]>("/migration/batches").then(setRows).catch((e) => setErr(errorText(e))), []);
  useEffect(() => { load(); }, [load]);
  if (open) return <BatchDetail id={open} onClose={() => { setOpen(""); load(); }} />;
  const parseMap = (): Record<string, string> => {
    const out: Record<string, string> = {};
    map.split(/[\n,]/).map((l) => l.trim()).filter(Boolean).forEach((l) => {
      const [k, v] = l.split(/=|:|→/).map((x) => x.trim());
      if (k && v) out[k] = v;
    });
    return out;
  };
  return (
    <div className="space-y-4">
      <Alert err={err} />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="max-w-3xl text-xs text-muted-foreground khmer-safe">{tr("Upload legacy borrowers and active loans. The file is checked first (nothing is posted); valid rows are then posted as opening balances against the migration suspense account, reconciled by loan, branch and product, and signed off by finance.")}</p>
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => downloadFile("/migration/template", "lms-migration-template.xlsx").catch((e) => setErr(errorText(e)))}><Download className="size-4" /> {tr("Template")}</Button>
          {can("migration", "create") && <Button onClick={() => setUpload(true)}><Upload className="size-4" /> {tr("Upload file")}</Button>}
        </div>
      </div>
      <Card className="overflow-hidden"><div className="overflow-x-auto">
        <table className="w-full min-w-[820px] text-left text-sm">
          <TableHead cols={["Batch", "Cut-over", "File", ["Rows", "r"], ["Valid", "r"], ["Review", "r"], ["Errors", "r"], "Status", "Posted by", "Signed off by"]} />
          <tbody className="divide-y divide-border">
            {rows.map((b) => (
              <tr key={b.id} className="cursor-pointer hover:bg-muted/40" onClick={() => setOpen(b.id)}>
                <td className="px-2 py-2 text-xs font-medium text-primary">{b.number}</td>
                <td className="px-2 py-2 text-xs">{b.cutover_date}</td>
                <td className="px-2 py-2 text-xs">{b.file_name}</td>
                <td className="px-2 py-2 text-right text-xs">{b.summary.rows}</td>
                <td className="px-2 py-2 text-right text-xs">{b.summary.OK}</td>
                <td className="px-2 py-2 text-right text-xs">{b.summary.REVIEW}</td>
                <td className="px-2 py-2 text-right text-xs">{b.summary.ERROR}</td>
                <td className="px-2 py-2"><StatusBadge status={b.status} /></td>
                <td className="px-2 py-2 text-xs">{b.posted_by_name || "—"}</td>
                <td className="px-2 py-2 text-xs">{b.signed_off_by_name || "—"}</td>
              </tr>
            ))}
            {rows.length === 0 && <Empty cols={10} />}
          </tbody>
        </table>
      </div></Card>
      <Modal open={upload} onClose={() => setUpload(false)} title="Upload migration file">
        <div className="space-y-3">
          <Field label="File (.xlsx or .csv)" required><input type="file" accept=".xlsx,.csv" onChange={(e) => setFile(e.target.files?.[0] || null)} className="text-sm" /></Field>
          <Field label="Cut-over date" required><Input type="date" value={cutover} onChange={(e) => setCutover(e.target.value)} /></Field>
          <Field label="Product mapping" hint="One per line: legacy code = product code (leave empty when the codes are the same)">
            <textarea className="min-h-20 w-full rounded-lg border border-input bg-background p-2 font-mono text-xs" value={map} onChange={(e) => setMap(e.target.value)} placeholder="OLD-PERSONAL = PL" />
          </Field>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setUpload(false)}>{tr("Cancel")}</Button>
            <Button disabled={!file || !cutover || busy} onClick={async () => {
              setBusy(true);
              try {
                const fd = new FormData();
                fd.append("file", file as File);
                fd.append("cutover_date", cutover);
                fd.append("product_map", JSON.stringify(parseMap()));
                const b = await apiFetch<any>("/migration/batches", { method: "POST", body: fd });
                setUpload(false); setFile(null); setOpen(b.id);
              } catch (e) { setErr(errorText(e)); setUpload(false); }
              finally { setBusy(false); }
            }}>{tr("Check file")}</Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

function Backups() {
  const { tr } = useAuth();
  const [data, setData] = useState<any>(null);
  const [err, setErr] = useState("");
  useEffect(() => { apiFetch<any>("/go-live/backups").then(setData).catch((e) => setErr(errorText(e))); }, []);
  return (
    <div className="space-y-4">
      <Alert err={err} />
      <p className="text-xs text-muted-foreground khmer-safe">
        {tr("Backups are taken by the server script scripts/backup.py and checked with scripts/restore_verify.py, which restores the copy and compares row counts, ledger totals, reconciliation and the audit chain.")}
        {data && <> {tr("Folder")}: <code>{data.backup_dir}</code></>}
      </p>
      <Card className="overflow-hidden"><div className="overflow-x-auto">
        <table className="w-full min-w-[720px] text-left text-sm">
          <TableHead cols={["Backup", "Taken", "Database", ["Size", "r"], "Restore test", ["Restore time (s)", "r"]]} />
          <tbody className="divide-y divide-border">
            {(data?.backups || []).map((b: any) => (
              <tr key={b.name}>
                <td className="px-2 py-2 text-xs font-medium">{b.name}</td>
                <td className="px-2 py-2 text-xs">{fmtDateTime(b.created_at)}</td>
                <td className="px-2 py-2 text-xs">{b.engine}</td>
                <td className="px-2 py-2 text-right text-xs">{(b.size_bytes / 1048576).toFixed(1)} MB</td>
                <td className="px-2 py-2 text-xs">
                  {b.restore_verified_at ? <Badge tone={b.restore_ok ? "emerald" : "rose"}>{tr(b.restore_ok ? "Passed" : "Failed")}</Badge> : <Badge tone="amber">{tr("Not tested")}</Badge>}
                  {b.restore_verified_at && <span className="ml-1 text-muted-foreground">{fmtDateTime(b.restore_verified_at)}</span>}
                </td>
                <td className="px-2 py-2 text-right text-xs">{b.restore_seconds ?? "—"}</td>
              </tr>
            ))}
            {(data?.backups || []).length === 0 && <Empty cols={6} text="No backups found" />}
          </tbody>
        </table>
      </div></Card>
    </div>
  );
}

function GoLiveInner() {
  const { tr, can } = useAuth();
  const sp = useSearchParams();
  const router = useRouter();
  const tabs = [
    ...(can("golive", "view") ? [{ key: "readiness", label: "Readiness checks" }] : []),
    ...(can("migration", "view") ? [{ key: "migration", label: "Data migration" }] : []),
    ...(can("golive", "view") ? [{ key: "backups", label: "Backups" }] : []),
  ] as { key: TabKey; label: string }[];
  const tab = (sp.get("tab") as TabKey) || tabs[0]?.key || "readiness";
  return (
    <div className="space-y-5">
      <PageHeader title={tr("Go-live")} subtitle={tr("Readiness checks, legacy data migration and backup evidence")} icon={Rocket} />
      <Tabs tabs={tabs} value={tab} onChange={(k) => router.replace(`/go-live?tab=${k}`)} />
      {tab === "readiness" && <Readiness />}
      {tab === "migration" && <Migration />}
      {tab === "backups" && <Backups />}
    </div>
  );
}

export default function GoLivePage() {
  return <Suspense fallback={null}><GoLiveInner /></Suspense>;
}

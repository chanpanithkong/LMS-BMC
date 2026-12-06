"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
// Bank reconciliation (phase 8, FR-ACC-010): import a bank statement (CSV), match its lines to ledger entries on the bank
// account (automatically or by hand), book bank-only items through an approved adjustment journal, and close the statement
// when every line is cleared and the difference is zero.
import React, { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowLeft, Upload, Wand2 } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { errorText, fmtDate, fmtDateTime, fmtMoney, idem } from "@/lib/lms";
import { Button, Card, Input, Modal, PageHeader, Section, Select } from "@/components/ui";
import { Field, KV, ReasonModal, StatusBadge } from "@/components/lms-ui";
import { Alert, Empty, TableHead, todayIso } from "@/components/servicing";

const td = "px-2 py-2";

function ImportModal({ onClose, onDone }: { onClose: () => void; onDone: (id: string, m: string) => void }) {
  const { tr } = useAuth();
  const [accts, setAccts] = useState<any[]>([]);
  const [f, setF] = useState({ account_code: "", currency: "USD", statement_ref: "", period_from: "", period_to: todayIso(), opening_balance: "", closing_balance: "" });
  const [csv, setCsv] = useState("");
  const [file, setFile] = useState("");
  const [key] = useState(() => idem());
  const [err, setErr] = useState("");
  useEffect(() => { apiFetch<any[]>("/accounting/bank-accounts").then((r) => { setAccts(r); if (r[0]) setF((x) => ({ ...x, account_code: (r.find((a) => a.mapped_bank) ?? r[0]).code })); }).catch(() => setAccts([])); }, []);
  const set = (k: string, v: string) => setF((x) => ({ ...x, [k]: v }));
  return (
    <Modal open onClose={onClose} title="Import bank statement" maxWidth="max-w-3xl">
      <div className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Bank account" required><Select value={f.account_code} onChange={(e) => set("account_code", e.target.value)}>
            {accts.map((a) => <option key={a.code} value={a.code}>{a.code} · {a.name_en}</option>)}</Select></Field>
          <Field label="Currency"><Select value={f.currency} onChange={(e) => set("currency", e.target.value)}><option>USD</option><option>KHR</option></Select></Field>
          <Field label="Statement reference"><Input value={f.statement_ref} onChange={(e) => set("statement_ref", e.target.value)} /></Field>
          <Field label="Period from" required><Input type="date" value={f.period_from} onChange={(e) => set("period_from", e.target.value)} /></Field>
          <Field label="Period to" required><Input type="date" max={todayIso()} value={f.period_to} onChange={(e) => set("period_to", e.target.value)} /></Field>
          <div />
          <Field label="Opening balance" required><Input type="number" step="0.01" value={f.opening_balance} onChange={(e) => set("opening_balance", e.target.value)} /></Field>
          <Field label="Closing balance" required><Input type="number" step="0.01" value={f.closing_balance} onChange={(e) => set("closing_balance", e.target.value)} /></Field>
        </div>
        <Field label="Statement file (CSV)" hint="Columns: date, description, reference (optional) and amount (+ money in, - money out), or money in / money out">
          <Input type="file" accept=".csv,text/csv" onChange={async (e) => { const x = e.target.files?.[0]; if (x) { setFile(x.name); setCsv(await x.text()); } }} />
        </Field>
        {csv && <pre className="max-h-32 overflow-auto rounded-lg bg-muted p-2 text-[11px]">{csv.split(/\r?\n/).slice(0, 6).join("\n")}</pre>}
        {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger khmer-safe">{err}</div>}
        <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>{tr("Cancel")}</Button>
          <Button disabled={!csv || !f.period_from || f.opening_balance === "" || f.closing_balance === ""} onClick={async () => {
            try {
              const r = await apiFetch<any>("/accounting/bank-statements", { method: "POST", headers: key,
                body: JSON.stringify({ ...f, statement_ref: f.statement_ref || null, file_name: file || null, csv }) });
              onDone(r.id, `${tr("Statement imported")} · ${r.number} · ${tr("matched automatically")}: ${r.auto_matched}`);
            } catch (e) { setErr(errorText(e)); }
          }}><Upload className="size-4" /> {tr("Import")}</Button></div>
      </div>
    </Modal>
  );
}

function MatchModal({ st, line, onClose, onDone }: { st: any; line: any; onClose: () => void; onDone: (m: string) => void }) {
  const { tr } = useAuth();
  const [rows, setRows] = useState<any[]>([]);
  const [pick, setPick] = useState<string[]>([]);
  const [q, setQ] = useState("");
  const [err, setErr] = useState("");
  useEffect(() => { apiFetch<any[]>(`/accounting/bank-statements/${st.id}/candidates`).then(setRows).catch((e) => setErr(errorText(e))); }, [st.id]);
  const shown = useMemo(() => rows.filter((r) => !q || `${r.journal} ${r.description} ${r.amount}`.toLowerCase().includes(q.toLowerCase()))
    .sort((a, b) => Math.abs(Number(a.amount) - Number(line.amount)) - Math.abs(Number(b.amount) - Number(line.amount))), [rows, q, line.amount]);
  const total = rows.filter((r) => pick.includes(r.journal_line_id)).reduce((s, r) => s + Number(r.amount), 0);
  const ok = Math.abs(total - Number(line.amount)) < 0.005;
  return (
    <Modal open onClose={onClose} title="Match statement line" maxWidth="max-w-4xl">
      <div className="space-y-3">
        <p className="text-sm">{fmtDate(line.txn_date)} · {line.description} · {line.reference ?? "—"} · <b>{fmtMoney(line.amount, st.currency)}</b></p>
        <Input placeholder="Search journal, description or amount..." value={q} onChange={(e) => setQ(e.target.value)} />
        <div className="max-h-80 overflow-y-auto rounded-lg border border-border">
          <table className="w-full text-left text-sm">
            <TableHead cols={["", "Date", "Journal", "Description", ["Amount", "r"]]} />
            <tbody className="divide-y divide-border">
              {shown.map((r) => (
                <tr key={r.journal_line_id} className="hover:bg-muted/40">
                  <td className={td}><input type="checkbox" checked={pick.includes(r.journal_line_id)}
                    onChange={(e) => setPick((xs) => (e.target.checked ? [...xs, r.journal_line_id] : xs.filter((x) => x !== r.journal_line_id)))} /></td>
                  <td className={`${td} text-xs`}>{fmtDate(r.date)}</td><td className={`${td} font-mono text-xs`}>{r.journal}</td>
                  <td className={`${td} text-xs`}>{r.description}</td><td className={`${td} text-right font-mono text-xs`}>{fmtMoney(r.amount, st.currency)}</td>
                </tr>
              ))}
              {shown.length === 0 && <Empty cols={5} text="No open ledger entries on this account" />}
            </tbody>
          </table>
        </div>
        <div className={`text-sm ${ok ? "text-success" : "text-muted-foreground"} khmer-safe`}>{tr("Selected")}: {fmtMoney(total, st.currency)} / {fmtMoney(line.amount, st.currency)}</div>
        {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger khmer-safe">{err}</div>}
        <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>{tr("Cancel")}</Button>
          <Button disabled={!ok} onClick={async () => {
            try { await apiFetch(`/accounting/bank-statement-lines/${line.id}/match`, { method: "POST", body: JSON.stringify({ journal_line_ids: pick }) }); onDone(tr("Line matched")); }
            catch (e) { setErr(errorText(e)); }
          }}>{tr("Match")}</Button></div>
      </div>
    </Modal>
  );
}

function AdjustModal({ st, line, onClose, onDone }: { st: any; line: any; onClose: () => void; onDone: (m: string) => void }) {
  const { tr } = useAuth();
  const [accts, setAccts] = useState<any[]>([]);
  const [code, setCode] = useState("");
  const [desc, setDesc] = useState(line.description);
  const [err, setErr] = useState("");
  useEffect(() => { apiFetch<any[]>("/accounting/accounts").then((r) => setAccts(r.filter((a) => a.postable && a.is_active && a.code !== st.account_code))).catch(() => setAccts([])); }, [st.account_code]);
  return (
    <Modal open onClose={onClose} title="Book a bank-only item">
      <div className="space-y-3">
        <p className="text-sm">{fmtDate(line.txn_date)} · {line.description} · <b>{fmtMoney(line.amount, st.currency)}</b></p>
        <p className="text-xs text-muted-foreground khmer-safe">{tr("A manual journal against the bank account is prepared for approval by another user. The line is cleared once it is posted.")}</p>
        <Field label="Other account" required><Select value={code} onChange={(e) => setCode(e.target.value)}><option value="">—</option>
          {accts.map((a) => <option key={a.code} value={a.code}>{a.code} · {a.name_en}</option>)}</Select></Field>
        <Field label="Description" required><Input value={desc} onChange={(e) => setDesc(e.target.value)} /></Field>
        {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger khmer-safe">{err}</div>}
        <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>{tr("Cancel")}</Button>
          <Button disabled={!code || desc.length < 3} onClick={async () => {
            try { const r = await apiFetch<any>(`/accounting/bank-statement-lines/${line.id}/adjustment`, { method: "POST", body: JSON.stringify({ account_code: code, description: desc }) });
              onDone(`${tr("Adjustment journal prepared")} · ${r.journal}`); }
            catch (e) { setErr(errorText(e)); }
          }}>{tr("Prepare journal")}</Button></div>
      </div>
    </Modal>
  );
}

function Detail({ id, onBack }: { id: string; onBack: () => void }) {
  const { tr } = useAuth();
  const [st, setSt] = useState<any>(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [match, setMatch] = useState<any>(null);
  const [adj, setAdj] = useState<any>(null);
  const [discard, setDiscard] = useState(false);
  const load = useCallback(() => { apiFetch<any>(`/accounting/bank-statements/${id}`).then((r) => { setSt(r); setErr(""); }).catch((e) => setErr(errorText(e))); }, [id]);
  useEffect(() => { load(); }, [load]);
  const post = async (path: string, ok: string) => {
    try { const r = await apiFetch<any>(path, { method: "POST", body: "{}" }); setMsg(r?.matched !== undefined ? `${tr(ok)}: ${r.matched}` : tr(ok)); load(); } catch (e) { setErr(errorText(e)); }
  };
  if (!st) return <Alert err={err} />;
  const s = st.summary ?? {};
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Button variant="ghost" onClick={onBack}><ArrowLeft className="size-4" /> {tr("All statements")}</Button>
        {st.can_edit && <div className="flex gap-2">
          <Button variant="outline" onClick={() => post(`/accounting/bank-statements/${id}/auto-match`, "Matched automatically")}><Wand2 className="size-4" /> {tr("Match automatically")}</Button>
          <Button variant="outline" onClick={() => setDiscard(true)}>{tr("Discard import")}</Button>
          <Button disabled={!s.can_complete} onClick={() => post(`/accounting/bank-statements/${id}/complete`, "Statement reconciled")}>{tr("Mark reconciled")}</Button>
        </div>}
      </div>
      <Alert err={err} msg={msg} />
      <div className="grid gap-4 lg:grid-cols-2">
        <Section title={`${st.number} · ${st.account_code} ${st.account_name}`}>
          <KV rows={[["Period", `${fmtDate(st.period_from)} – ${fmtDate(st.period_to)}`], ["Statement reference", st.statement_ref ?? "—"],
            ["Opening balance", fmtMoney(st.opening_balance, st.currency)], ["Closing balance", fmtMoney(st.closing_balance, st.currency)],
            ["Status", <StatusBadge key="s" status={st.status} />], ["Imported by", `${st.imported_by ?? "—"} · ${fmtDateTime(st.created_at)}`]]} single />
        </Section>
        <Section title="Reconciliation">
          <KV rows={[["Statement closing balance", fmtMoney(st.closing_balance, st.currency)],
            ["Less: statement lines not yet booked", `${fmtMoney(s.open_statement_total, st.currency)} (${s.open_statement_lines ?? 0})`],
            ["Adjusted bank balance", fmtMoney(s.adjusted_bank, st.currency)],
            ["Ledger balance at period end", fmtMoney(s.gl_balance, st.currency)],
            ["Less: ledger entries not yet cleared", `${fmtMoney(s.uncleared_gl_total, st.currency)} (${s.uncleared_gl_items ?? 0})`],
            ["Adjusted ledger balance", fmtMoney(s.adjusted_book, st.currency)],
            ["Difference", <b key="d" className={Number(s.difference) === 0 ? "text-success" : "text-danger"}>{fmtMoney(s.difference, st.currency)}</b>]]} single />
        </Section>
      </div>
      <Card className="overflow-hidden"><div className="overflow-x-auto">
        <table className="w-full min-w-[1000px] text-left text-sm">
          <TableHead cols={["#", "Date", "Description", "Reference", ["Amount", "r"], "Status", "Cleared by", ""]} />
          <tbody className="divide-y divide-border">
            {st.lines.map((l: any) => (
              <tr key={l.id} className="align-top hover:bg-muted/40">
                <td className={`${td} text-xs`}>{l.line_no}</td><td className={`${td} text-xs`}>{fmtDate(l.txn_date)}</td>
                <td className={`${td} text-xs`}>{l.description}{l.note && <div className="text-muted-foreground">{l.note}</div>}</td>
                <td className={`${td} font-mono text-xs`}>{l.reference ?? "—"}</td>
                <td className={`${td} text-right font-mono text-xs ${Number(l.amount) < 0 ? "text-danger" : ""}`}>{fmtMoney(l.amount, st.currency)}</td>
                <td className={td}><StatusBadge status={l.status} />{l.match_method && <div className="text-[11px] text-muted-foreground">{tr(l.match_method === "AUTO" ? "Automatic" : "By hand")}</div>}</td>
                <td className={`${td} text-xs`}>{l.matches.map((m: any) => <div key={m.journal_line_id} className="font-mono">{m.journal} · {fmtMoney(m.amount, st.currency)}</div>)}
                  {l.adjustment && <div className="font-mono">{l.adjustment.number} · <StatusBadge status={l.adjustment.status} /></div>}</td>
                <td className={`${td} space-x-1 whitespace-nowrap text-right`}>
                  {st.can_edit && l.status === "UNMATCHED" && <>
                    <Button size="sm" variant="outline" onClick={() => setMatch(l)}>{tr("Match")}</Button>
                    <Button size="sm" variant="outline" onClick={() => setAdj(l)}>{tr("Book item")}</Button></>}
                  {st.can_edit && l.status === "MATCHED" && <Button size="sm" variant="ghost" onClick={() => post(`/accounting/bank-statement-lines/${l.id}/unmatch`, "Line unmatched")}>{tr("Unmatch")}</Button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div></Card>
      {match && <MatchModal st={st} line={match} onClose={() => setMatch(null)} onDone={(m) => { setMatch(null); setMsg(m); load(); }} />}
      {adj && <AdjustModal st={st} line={adj} onClose={() => setAdj(null)} onDone={(m) => { setAdj(null); setMsg(m); load(); }} />}
      <ReasonModal open={discard} title="Discard imported statement" danger onClose={() => setDiscard(false)} onSubmit={async (reason) => {
        try { await apiFetch(`/accounting/bank-statements/${id}/discard`, { method: "POST", body: JSON.stringify({ reason }) }); onBack(); }
        catch (e) { setErr(errorText(e)); }
        setDiscard(false);
      }} />
    </div>
  );
}

function BankRecInner() {
  const { tr, can } = useAuth();
  const sp = useSearchParams();
  const router = useRouter();
  const id = sp.get("id");
  const [rows, setRows] = useState<any[]>([]);
  const [status, setStatus] = useState("");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [imp, setImp] = useState(false);
  const load = useCallback(() => {
    apiFetch<any[]>(`/accounting/bank-statements${status ? `?status=${status}` : ""}`).then((r) => { setRows(r); setErr(""); }).catch((e) => setErr(errorText(e)));
  }, [status]);
  useEffect(() => { if (!id) load(); }, [load, id]);
  return (
    <div className="space-y-5">
      <PageHeader title={tr("Bank reconciliation")} subtitle={tr("Bank statements matched to the ledger, line by line")}
        action={!id && can("accounting", "create") ? <Button onClick={() => setImp(true)}><Upload className="size-4" /> {tr("Import statement")}</Button> : undefined} />
      {id ? <Detail id={id} onBack={() => router.replace("/bank-reconciliation")} /> : (
        <>
          <Alert err={err} msg={msg} />
          <Select className="w-44" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">{tr("All")}</option>
            <option value="OPEN">{tr("Open")}</option><option value="RECONCILED">{tr("Reconciled")}</option></Select>
          <Card className="overflow-hidden"><div className="overflow-x-auto">
            <table className="w-full min-w-[900px] text-left text-sm">
              <TableHead cols={["Statement", "Account", "Period", ["Opening", "r"], ["Closing", "r"], "Lines cleared", "Status", "Imported by"]} />
              <tbody className="divide-y divide-border">
                {rows.map((s) => (
                  <tr key={s.id} className="cursor-pointer hover:bg-muted/40" onClick={() => router.push(`/bank-reconciliation?id=${s.id}`)}>
                    <td className={`${td} font-mono text-xs text-primary`}>{s.number}{s.statement_ref && <div className="text-muted-foreground">{s.statement_ref}</div>}</td>
                    <td className={`${td} text-xs`}>{s.account_code} · {s.account_name} · {s.currency}</td>
                    <td className={`${td} text-xs`}>{fmtDate(s.period_from)} – {fmtDate(s.period_to)}</td>
                    <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(s.opening_balance, s.currency)}</td>
                    <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(s.closing_balance, s.currency)}</td>
                    <td className={`${td} text-xs`}>{s.summary?.matched ?? 0} / {s.summary?.lines ?? 0}</td>
                    <td className={td}><StatusBadge status={s.status} /></td>
                    <td className={`${td} text-xs`}>{s.imported_by}<div className="text-muted-foreground">{fmtDateTime(s.created_at)}</div></td>
                  </tr>
                ))}
                {rows.length === 0 && <Empty cols={8} text="No bank statements imported" />}
              </tbody>
            </table>
          </div></Card>
        </>
      )}
      {imp && <ImportModal onClose={() => setImp(false)} onDone={(sid, m) => { setImp(false); setMsg(m); router.push(`/bank-reconciliation?id=${sid}`); }} />}
    </div>
  );
}

export default function BankReconciliationPage() {
  return <Suspense fallback={null}><BankRecInner /></Suspense>;
}

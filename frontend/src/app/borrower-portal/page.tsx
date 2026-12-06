"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
// Borrower portal accounts (phase 7): enrol borrowers for the self-service portal, revoke, re-activate and unlock.
import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ExternalLink, Plus, Search } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch, apiFetchPage } from "@/lib/api";
import { errorText, fmtDateTime, statusLabel } from "@/lib/lms";
import { Button, Card, Input, Modal, PageHeader, Select } from "@/components/ui";
import { ReasonModal, StatusBadge } from "@/components/lms-ui";
import { Alert, Empty, TableHead } from "@/components/servicing";

const td = "px-2 py-2";

export default function BorrowerPortalPage() {
  const { tr, can, lang } = useAuth();
  const [rows, setRows] = useState<any[]>([]);
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [enrol, setEnrol] = useState(false);
  const [bq, setBq] = useState("");
  const [opts, setOpts] = useState<any[]>([]);
  const [revoke, setRevoke] = useState<any>(null);
  const load = useCallback(() => {
    const p = new URLSearchParams();
    if (q) p.set("q", q);
    if (status) p.set("status", status);
    apiFetch<any[]>(`/portal/accounts?${p}`).then((r) => { setRows(r); setErr(""); }).catch((e) => setErr(errorText(e)));
  }, [q, status]);
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t); }, [load]);
  useEffect(() => {
    if (!enrol) return;
    const t = setTimeout(() => {
      const p = new URLSearchParams({ page_size: "8" });
      if (bq) p.set("q", bq);
      apiFetchPage<any>(`/borrowers?${p}`).then((r) => setOpts(r.data)).catch(() => setOpts([]));
    }, 250);
    return () => clearTimeout(t);
  }, [bq, enrol]);
  const act = async (path: string, ok: string) => {
    try { await apiFetch(path, { method: "POST", body: "{}" }); setMsg(tr(ok)); load(); } catch (e) { setErr(errorText(e)); }
  };
  return (
    <div className="space-y-5">
      <PageHeader title={tr("Borrower portal")} subtitle={tr("Borrowers enrolled for self-service: they sign in with their mobile number and an SMS code")}
        action={<>
          <Link href="/portal" target="_blank" className="inline-flex h-9 items-center gap-2 rounded-lg border border-input bg-background px-3.5 text-sm font-medium shadow-sm hover:bg-accent"><ExternalLink className="size-4" /> {tr("Open portal")}</Link>
          {can("portal", "create") && <Button onClick={() => setEnrol(true)}><Plus className="size-4" /> {tr("Enrol borrower")}</Button>}
        </>} />
      <Alert err={err} msg={msg} />
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative"><Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input className="w-72 pl-9" placeholder="Name, customer code or phone..." value={q} onChange={(e) => setQ(e.target.value)} /></div>
        <Select className="w-40" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">{tr("All")}</option>
          {["ACTIVE", "REVOKED"].map((s) => <option key={s} value={s}>{tr(statusLabel(s))}</option>)}</Select>
      </div>
      <Card className="overflow-hidden"><div className="overflow-x-auto">
        <table className="w-full min-w-[900px] text-left text-sm">
          <TableHead cols={["Borrower", "Mobile number", "Enrolled", "Last sign-in", "Status", ""]} />
          <tbody className="divide-y divide-border">
            {rows.map((a) => (
              <tr key={a.id}>
                <td className={`${td} text-xs khmer-safe`}><Link href={`/borrowers/${a.borrower_id}`} className="font-medium text-primary hover:underline">{lang === "km" && a.name_km ? a.name_km : a.name_en}</Link>
                  <div className="font-mono text-muted-foreground">{a.customer_code}</div></td>
                <td className={`${td} font-mono text-xs`}>{a.phone}</td>
                <td className={`${td} text-xs`}>{fmtDateTime(a.enrolled_at)}<div className="text-muted-foreground">{a.enrolled_by}</div></td>
                <td className={`${td} text-xs`}>{a.last_login_at ? fmtDateTime(a.last_login_at) : "—"}</td>
                <td className={`${td} text-xs`}><StatusBadge status={a.status} />{a.locked && <span className="ml-1 text-danger khmer-safe">{tr("Locked")}</span>}
                  {a.revoked_reason && <div className="text-muted-foreground">{a.revoked_reason}</div>}</td>
                <td className={`${td} space-x-1 text-right whitespace-nowrap`}>
                  {a.actions.includes("unlock") && <Button size="sm" variant="outline" onClick={() => act(`/portal/accounts/${a.id}/unlock`, "Account unlocked")}>{tr("Unlock")}</Button>}
                  {a.actions.includes("revoke") && <Button size="sm" variant="outline" onClick={() => setRevoke(a)}>{tr("Revoke")}</Button>}
                  {a.actions.includes("reactivate") && <Button size="sm" variant="outline" onClick={() => act(`/portal/accounts/${a.id}/reactivate`, "Portal access restored")}>{tr("Re-activate")}</Button>}
                </td>
              </tr>
            ))}
            {rows.length === 0 && <Empty cols={6} text="No borrowers are enrolled" />}
          </tbody>
        </table>
      </div></Card>
      <Modal open={enrol} onClose={() => setEnrol(false)} title="Enrol borrower">
        <div className="space-y-3">
          <p className="text-xs text-muted-foreground khmer-safe">{tr("The borrower signs in with the mobile number on their record. Check it with them first.")}</p>
          <div className="relative"><Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input className="pl-9" placeholder="Search borrower by name, code or phone..." value={bq} onChange={(e) => setBq(e.target.value)} /></div>
          <div className="divide-y divide-border rounded-lg border border-border">
            {opts.map((o) => (
              <div key={o.id} className="flex items-center justify-between px-3 py-2 text-sm">
                <span className="khmer-safe">{lang === "km" && o.name_km ? o.name_km : o.name_en}<span className="ml-2 font-mono text-xs text-muted-foreground">{o.customer_code} · {o.phone}</span></span>
                <Button size="sm" onClick={async () => {
                  try { await apiFetch("/portal/accounts", { method: "POST", body: JSON.stringify({ borrower_id: o.id }) }); setEnrol(false); setMsg(tr("Borrower enrolled")); load(); }
                  catch (e) { setErr(errorText(e)); setEnrol(false); }
                }}>{tr("Enrol")}</Button>
              </div>
            ))}
            {opts.length === 0 && <div className="p-3 text-center text-xs text-muted-foreground khmer-safe">{tr("No borrowers found")}</div>}
          </div>
        </div>
      </Modal>
      <ReasonModal open={!!revoke} title="Revoke portal access" danger onClose={() => setRevoke(null)} onSubmit={async (reason) => {
        try { await apiFetch(`/portal/accounts/${revoke.id}/revoke`, { method: "POST", body: JSON.stringify({ reason }) }); setMsg(tr("Portal access revoked")); load(); }
        catch (e) { setErr(errorText(e)); }
        setRevoke(null);
      }} />
    </div>
  );
}

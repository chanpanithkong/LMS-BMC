"use client";
// PG-21 Audit log and login history (FR-AUD-001..005, FR-AUTH-010).
import React, { Fragment, useCallback, useEffect, useState } from "react";
import { FileDown, ScrollText, ShieldAlert, ShieldCheck } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch, apiFetchPage, downloadFile, PageMeta } from "@/lib/api";
import { errorText, fmtDateTime, statusLabel, entityLabel } from "@/lib/lms";
import { Badge, Button, Card, Input, PageHeader, PaginationBar, Select } from "@/components/ui";

interface Log {
  id: string; seq: number; username?: string; role_code?: string; client_ip?: string; endpoint?: string; action: string;
  entity_type: string; entity_id?: string; old_values?: Record<string, unknown>; new_values?: Record<string, unknown>;
  reason?: string; entry_hash: string; created_at: string;
}
interface Login { id: string; username_attempted: string; ip_address: string; user_agent?: string; success: boolean; failure_reason?: string; created_at: string }
interface Alert { ip_address: string; failures: number; accounts: number }

export default function AuditLogsPage() {
  const { tr, can } = useAuth();
  const [tab, setTab] = useState<"audit" | "logins">("audit");
  const [rows, setRows] = useState<Log[]>([]);
  const [meta, setMeta] = useState<PageMeta>({ page: 1, page_size: 25, total: 0 });
  const [facets, setFacets] = useState<{ entity_types: string[]; actions: string[] }>({ entity_types: [], actions: [] });
  const [filters, setFilters] = useState({ q: "", entity_type: "", action: "", date_from: "", date_to: "" });
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [open, setOpen] = useState<string | null>(null);
  const [chain, setChain] = useState<{ valid: boolean; checked: number; broken_at_seq?: number } | null>(null);
  const [logins, setLogins] = useState<Login[]>([]);
  const [lMeta, setLMeta] = useState<PageMeta>({ page: 1, page_size: 25, total: 0 });
  const [lPage, setLPage] = useState(1);
  const [failedOnly, setFailedOnly] = useState(false);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [err, setErr] = useState("");

  const query = useCallback(() => {
    const sp = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => v && sp.set(k, v));
    return sp;
  }, [filters]);

  const load = useCallback(async () => {
    const sp = query();
    sp.set("page", String(page));
    sp.set("page_size", String(pageSize));
    const r = await apiFetchPage<Log>(`/audit-logs?${sp}`);
    setRows(r.data);
    setMeta(r.meta);
  }, [query, page, pageSize]);

  useEffect(() => {
    if (tab !== "audit") return;
    const t = setTimeout(() => load().then(() => setErr("")).catch((e) => setErr(errorText(e))), 250);
    return () => clearTimeout(t);
  }, [load, tab]);

  useEffect(() => {
    apiFetch<{ entity_types: string[]; actions: string[] }>("/audit-logs/facets").then(setFacets).catch(() => undefined);
    apiFetch<Alert[]>("/login-history/alerts").then(setAlerts).catch(() => setAlerts([]));
  }, []);

  useEffect(() => {
    if (tab !== "logins") return;
    const sp = new URLSearchParams({ page: String(lPage), page_size: "25" });
    if (failedOnly) sp.set("success", "false");
    apiFetchPage<Login>(`/login-history?${sp}`).then((r) => { setLogins(r.data); setLMeta(r.meta); }).catch((e) => setErr(errorText(e)));
  }, [tab, lPage, failedOnly]);

  const setFilter = (k: keyof typeof filters, v: string) => { setFilters((f) => ({ ...f, [k]: v })); setPage(1); };
  const verify = async () => {
    try { setChain(await apiFetch("/audit-logs/verify")); } catch (e) { setErr(errorText(e)); }
  };

  return (
    <div className="space-y-5">
      <PageHeader icon={ScrollText} title="Audit Log" subtitle="Append-only, hash-chained record of every change, approval, sensitive view and export"
        action={
          <div className="flex gap-2">
            <Button variant="outline" onClick={verify}><ShieldCheck className="size-4" /> {tr("Verify chain")}</Button>
            {can("audit", "export") && <Button variant="outline" onClick={() => downloadFile(`/audit-logs/export?${query()}`, "audit-log.xlsx").catch((e) => setErr(errorText(e)))}><FileDown className="size-4" /> {tr("Export Excel (.xlsx)")}</Button>}
          </div>
        } />
      {chain && (
        <div className={`rounded-lg p-3 text-sm khmer-safe ${chain.valid ? "bg-success-soft text-success" : "bg-danger-soft text-danger"}`}>
          {chain.valid ? `${tr("Hash chain intact")} — ${chain.checked} ${tr("entries checked")}` : `${tr("Hash chain broken at entry")} #${chain.broken_at_seq}`}
        </div>
      )}
      {alerts.length > 0 && (
        <div className="flex items-start gap-2 rounded-lg border border-danger/30 bg-danger-soft p-3 text-sm text-danger khmer-safe">
          <ShieldAlert className="mt-0.5 size-4" />
          <div>{tr("Repeated failed sign-ins across accounts in the last hour")}: {alerts.map((a) => `${a.ip_address} (${a.failures} / ${a.accounts} ${tr("accounts")})`).join(", ")}</div>
        </div>
      )}
      {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}

      <div className="flex gap-1 border-b border-border">
        {(["audit", "logins"] as const).map((t) => (
          <button key={t} type="button" onClick={() => setTab(t)} className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium khmer-safe ${tab === t ? "border-primary text-primary" : "border-transparent text-muted-foreground"}`}>
            {tr(t === "audit" ? "Audit trail" : "Sign-in history")}
          </button>
        ))}
      </div>

      {tab === "audit" && (
        <Card className="p-4">
          <div className="mb-4 grid gap-3 md:grid-cols-5">
            <Input placeholder="Search entity, action, ID..." value={filters.q} onChange={(e) => setFilter("q", e.target.value)} />
            <Select value={filters.entity_type} onChange={(e) => setFilter("entity_type", e.target.value)}>
              <option value="">{tr("All entities")}</option>
              {facets.entity_types.map((x) => <option key={x} value={x}>{tr(entityLabel(x))}</option>)}
            </Select>
            <Select value={filters.action} onChange={(e) => setFilter("action", e.target.value)}>
              <option value="">{tr("All actions")}</option>
              {facets.actions.map((x) => <option key={x} value={x}>{x}</option>)}
            </Select>
            <Input type="date" value={filters.date_from} onChange={(e) => setFilter("date_from", e.target.value)} aria-label={tr("From")} />
            <Input type="date" value={filters.date_to} onChange={(e) => setFilter("date_to", e.target.value)} aria-label={tr("To")} />
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-border text-xs font-semibold uppercase text-muted-foreground khmer-safe">
                  <th className="px-2 py-2">#</th><th className="px-2 py-2">{tr("Time")}</th><th className="px-2 py-2">{tr("User")}</th>
                  <th className="px-2 py-2">{tr("Action")}</th><th className="px-2 py-2">{tr("Entity")}</th><th className="px-2 py-2">{tr("Reason")}</th><th className="px-2 py-2">{tr("IP")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {rows.map((l) => (
                  <Fragment key={l.id}>
                    <tr className="cursor-pointer hover:bg-muted/40" onClick={() => setOpen(open === l.id ? null : l.id)}>
                      <td className="px-2 py-2 font-mono text-xs text-muted-foreground">{l.seq}</td>
                      <td className="px-2 py-2 text-xs tabular-nums">{fmtDateTime(l.created_at)}</td>
                      <td className="px-2 py-2 text-xs">{l.username ?? "—"} <span className="text-muted-foreground">{l.role_code}</span></td>
                      <td className="px-2 py-2"><Badge tone={l.action.includes("REJECT") || l.action.includes("DELETE") ? "rose" : l.action.includes("APPROVE") ? "emerald" : l.action.includes("SENSITIVE") || l.action === "EXPORT" ? "amber" : "indigo"}>{tr(statusLabel(l.action))}</Badge></td>
                      <td className="px-2 py-2 text-xs">{tr(entityLabel(l.entity_type))} <span className="font-mono text-muted-foreground">{l.entity_id?.slice(0, 8)}</span></td>
                      <td className="max-w-xs truncate px-2 py-2 text-xs khmer-safe">{l.reason}</td>
                      <td className="px-2 py-2 font-mono text-xs">{l.client_ip}</td>
                    </tr>
                    {open === l.id && (
                      <tr className="bg-muted/30">
                        <td colSpan={7} className="px-4 py-3">
                          <div className="grid gap-3 text-xs md:grid-cols-2">
                            <div><div className="mb-1 font-semibold khmer-safe">{tr("Before")}</div><pre className="max-h-48 overflow-auto rounded bg-card p-2">{JSON.stringify(l.old_values ?? {}, null, 2)}</pre></div>
                            <div><div className="mb-1 font-semibold khmer-safe">{tr("After")}</div><pre className="max-h-48 overflow-auto rounded bg-card p-2">{JSON.stringify(l.new_values ?? {}, null, 2)}</pre></div>
                          </div>
                          <div className="mt-2 font-mono text-[11px] text-muted-foreground">{l.endpoint} · {tr("hash")} {l.entry_hash?.slice(0, 16)}…</div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
                {rows.length === 0 && <tr><td colSpan={7} className="py-8 text-center text-sm text-muted-foreground khmer-safe">{tr("No records found")}</td></tr>}
              </tbody>
            </table>
          </div>
          <PaginationBar page={meta.page} totalPages={Math.max(1, Math.ceil(meta.total / meta.page_size))} totalItems={meta.total}
            pageSize={meta.page_size} onPageChange={setPage} onPageSizeChange={(s) => { setPageSize(s); setPage(1); }} />
        </Card>
      )}

      {tab === "logins" && (
        <Card className="p-4">
          <label className="mb-3 flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={failedOnly} onChange={(e) => { setFailedOnly(e.target.checked); setLPage(1); }} /> {tr("Failed attempts only")}</label>
          <table className="w-full text-left text-sm">
            <thead><tr className="border-b border-border text-xs font-semibold uppercase text-muted-foreground khmer-safe">
              <th className="px-2 py-2">{tr("Time")}</th><th className="px-2 py-2">{tr("Username")}</th><th className="px-2 py-2">{tr("Result")}</th><th className="px-2 py-2">{tr("IP")}</th><th className="px-2 py-2">{tr("Device")}</th>
            </tr></thead>
            <tbody className="divide-y divide-border">
              {logins.map((l) => (
                <tr key={l.id}>
                  <td className="px-2 py-2 text-xs tabular-nums">{fmtDateTime(l.created_at)}</td>
                  <td className="px-2 py-2 text-xs">{l.username_attempted}</td>
                  <td className="px-2 py-2">{l.success ? <Badge tone="emerald">Success</Badge> : <Badge tone="rose">{l.failure_reason ?? "Failed"}</Badge>}</td>
                  <td className="px-2 py-2 font-mono text-xs">{l.ip_address}</td>
                  <td className="max-w-xs truncate px-2 py-2 text-xs text-muted-foreground">{l.user_agent}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <PaginationBar page={lMeta.page} totalPages={Math.max(1, Math.ceil(lMeta.total / lMeta.page_size))} totalItems={lMeta.total} pageSize={lMeta.page_size} onPageChange={setLPage} />
        </Card>
      )}
    </div>
  );
}

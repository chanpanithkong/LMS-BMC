"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
// Approval limits and delegation (phase 8, FR-AUTH-006): limits per user and per action (loan approval, exception, waiver,
// write-off, reversal, restructure), and time-bound delegation of one user's limits to another, created and revoked by the Owner.
import React, { useCallback, useEffect, useState } from "react";
import { Plus } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { errorText, fmtDate, fmtMoney } from "@/lib/lms";
import { Button, Card, Input, Modal, PageHeader, Select } from "@/components/ui";
import { Field, ReasonModal, StatusBadge, Tabs } from "@/components/lms-ui";
import { Alert, Empty, TableHead, todayIso } from "@/components/servicing";

const td = "px-2 py-2";
const ACTION_LABEL: Record<string, string> = {
  LOAN_APPROVAL: "Loan approval", EXCEPTION: "Policy exception", WAIVER: "Fee and penalty waiver",
  WRITE_OFF: "Write-off", REVERSAL: "Payment reversal", RESTRUCTURE: "Restructure",
};
const CUSTOM = ["EXCEPTION", "WAIVER", "WRITE_OFF", "REVERSAL", "RESTRUCTURE"];

function LimitModal({ u, onClose, onDone }: { u: any; onClose: () => void; onDone: (m: string) => void }) {
  const { tr } = useAuth();
  const [usd, setUsd] = useState(u.approval_limit_usd);
  const [khr, setKhr] = useState(u.approval_limit_khr);
  const [acts, setActs] = useState<Record<string, string>>(() => Object.fromEntries(CUSTOM.map((a) => [a, u.action_limits?.[a] ?? ""])));
  const [err, setErr] = useState("");
  return (
    <Modal open onClose={onClose} title="Approval limits" maxWidth="max-w-2xl">
      <div className="space-y-3">
        <p className="text-sm font-medium">{u.full_name_en} · {u.username} · {u.role}</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Loan approval limit (USD)" required><Input type="number" min="0" step="0.01" value={usd} onChange={(e) => setUsd(e.target.value)} /></Field>
          <Field label="Loan approval limit (KHR)" required><Input type="number" min="0" step="1" value={khr} onChange={(e) => setKhr(e.target.value)} /></Field>
        </div>
        <p className="text-xs text-muted-foreground khmer-safe">{tr("Other actions, in USD equivalent. Leave empty to use the role default.")}</p>
        <div className="grid gap-3 sm:grid-cols-2">
          {CUSTOM.map((a) => (
            <Field key={a} label={ACTION_LABEL[a]}><Input type="number" min="0" step="0.01" placeholder={tr("Role default")} value={acts[a]}
              onChange={(e) => setActs((x) => ({ ...x, [a]: e.target.value }))} /></Field>
          ))}
        </div>
        {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger khmer-safe">{err}</div>}
        <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>{tr("Cancel")}</Button>
          <Button onClick={async () => {
            try {
              await apiFetch(`/approval-limits/${u.user_id}`, { method: "PUT", body: JSON.stringify({
                approval_limit_usd: usd || "0", approval_limit_khr: khr || "0",
                action_limits: Object.fromEntries(CUSTOM.map((a) => [a, acts[a] === "" ? null : acts[a]])) }) });
              onDone(tr("Approval limits saved"));
            } catch (e) { setErr(errorText(e)); }
          }}>{tr("Save")}</Button></div>
      </div>
    </Modal>
  );
}

function DelegateModal({ users, onClose, onDone }: { users: any[]; onClose: () => void; onDone: (m: string) => void }) {
  const { tr } = useAuth();
  const active = users.filter((u) => u.is_active);
  const [f, setF] = useState({ from_user_id: "", to_user_id: "", starts_on: todayIso(), ends_on: "", reason: "" });
  const [acts, setActs] = useState<string[]>(["LOAN_APPROVAL"]);
  const [err, setErr] = useState("");
  const set = (k: string, v: string) => setF((x) => ({ ...x, [k]: v }));
  return (
    <Modal open onClose={onClose} title="Delegate approval limits" maxWidth="max-w-2xl">
      <div className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="From (absent approver)" required><Select value={f.from_user_id} onChange={(e) => set("from_user_id", e.target.value)}><option value="">—</option>
            {active.map((u) => <option key={u.user_id} value={u.user_id}>{u.username} · {u.full_name_en}</option>)}</Select></Field>
          <Field label="To (acting approver)" required><Select value={f.to_user_id} onChange={(e) => set("to_user_id", e.target.value)}><option value="">—</option>
            {active.filter((u) => u.user_id !== f.from_user_id).map((u) => <option key={u.user_id} value={u.user_id}>{u.username} · {u.full_name_en}</option>)}</Select></Field>
          <Field label="Starts on" required><Input type="date" value={f.starts_on} onChange={(e) => set("starts_on", e.target.value)} /></Field>
          <Field label="Ends on" required hint="At most 90 days"><Input type="date" min={f.starts_on} value={f.ends_on} onChange={(e) => set("ends_on", e.target.value)} /></Field>
        </div>
        <Field label="Actions delegated" required>
          <div className="flex flex-wrap gap-3">
            {Object.keys(ACTION_LABEL).map((a) => (
              <label key={a} className="flex items-center gap-1.5 text-sm">
                <input type="checkbox" checked={acts.includes(a)} onChange={(e) => setActs((xs) => (e.target.checked ? [...xs, a] : xs.filter((x) => x !== a)))} />
                {tr(ACTION_LABEL[a])}
              </label>
            ))}
          </div>
        </Field>
        <Field label="Reason" required><Input value={f.reason} onChange={(e) => set("reason", e.target.value)} /></Field>
        <p className="text-xs text-muted-foreground khmer-safe">{tr("While the delegation is active, the acting approver may decide up to the higher of their own limit and the absent approver's limit. Segregation of duties still applies.")}</p>
        {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger khmer-safe">{err}</div>}
        <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>{tr("Cancel")}</Button>
          <Button disabled={!f.from_user_id || !f.to_user_id || !f.ends_on || acts.length === 0 || f.reason.length < 3} onClick={async () => {
            try { await apiFetch("/approval-delegations", { method: "POST", body: JSON.stringify({ ...f, actions: acts }) }); onDone(tr("Delegation created")); }
            catch (e) { setErr(errorText(e)); }
          }}>{tr("Delegate")}</Button></div>
      </div>
    </Modal>
  );
}

export default function ApprovalLimitsPage() {
  const { tr } = useAuth();
  const [tab, setTab] = useState<"limits" | "delegations">("limits");
  const [data, setData] = useState<any>(null);
  const [dels, setDels] = useState<any[]>([]);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [edit, setEdit] = useState<any>(null);
  const [del, setDel] = useState(false);
  const [revoke, setRevoke] = useState<any>(null);
  const load = useCallback(() => {
    apiFetch<any>("/approval-limits").then(setData).catch((e) => setErr(errorText(e)));
    apiFetch<any[]>("/approval-delegations").then(setDels).catch(() => setDels([]));
  }, []);
  useEffect(() => { load(); }, [load]);
  const users: any[] = data?.users ?? [];
  const canEdit = !!data?.can_edit;
  return (
    <div className="space-y-5">
      <PageHeader title={tr("Approval limits")} subtitle={tr("Limits per user and action, and time-bound delegation")}
        action={tab === "delegations" && canEdit ? <Button onClick={() => setDel(true)}><Plus className="size-4" /> {tr("New delegation")}</Button> : undefined} />
      <Tabs tabs={[{ key: "limits", label: tr("Limits") }, { key: "delegations", label: tr("Delegations"), count: dels.filter((d) => d.status === "ACTIVE").length }]}
        value={tab} onChange={setTab} />
      <Alert err={err} msg={msg} />
      {tab === "limits" ? (
        <Card className="overflow-hidden"><div className="overflow-x-auto">
          <table className="w-full min-w-[1000px] text-left text-sm">
            <TableHead cols={["User", "Role", ["Loan approval (USD)", "r"], ["Loan approval (KHR)", "r"], ...CUSTOM.map((a) => [ACTION_LABEL[a], "r"] as [string, "r"]), ""]} />
            <tbody className="divide-y divide-border">
              {users.map((u) => (
                <tr key={u.user_id} className={`hover:bg-muted/40 ${u.is_active ? "" : "opacity-50"}`}>
                  <td className={`${td} text-xs`}><div className="font-medium">{u.username}</div><div className="text-muted-foreground">{u.full_name_en}</div></td>
                  <td className={`${td} text-xs`}>{u.role ?? "—"}</td>
                  <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(u.approval_limit_usd, "USD")}</td>
                  <td className={`${td} text-right font-mono text-xs`}>{fmtMoney(u.approval_limit_khr, "KHR")}</td>
                  {CUSTOM.map((a) => <td key={a} className={`${td} text-right font-mono text-xs`}>{u.action_limits?.[a] ? fmtMoney(u.action_limits[a], "USD") : <span className="text-muted-foreground">{tr("Role default")}</span>}</td>)}
                  <td className={`${td} text-right`}>{canEdit && <Button size="sm" variant="outline" onClick={() => setEdit(u)}>{tr("Edit")}</Button>}</td>
                </tr>
              ))}
              {users.length === 0 && <Empty cols={10} text="No users" />}
            </tbody>
          </table>
        </div></Card>
      ) : (
        <Card className="overflow-hidden"><div className="overflow-x-auto">
          <table className="w-full min-w-[900px] text-left text-sm">
            <TableHead cols={["From", "To", "Actions", "Period", "Reason", "Status", "Created by", ""]} />
            <tbody className="divide-y divide-border">
              {dels.map((d) => (
                <tr key={d.id} className="align-top hover:bg-muted/40">
                  <td className={`${td} text-xs font-medium`}>{d.from_user}</td><td className={`${td} text-xs font-medium`}>{d.to_user}</td>
                  <td className={`${td} text-xs`}>{d.actions.map((a: string) => tr(ACTION_LABEL[a] ?? a)).join(", ")}</td>
                  <td className={`${td} text-xs`}>{fmtDate(d.starts_on)} – {fmtDate(d.ends_on)}</td>
                  <td className={`${td} text-xs`}>{d.reason}</td>
                  <td className={td}><StatusBadge status={d.status} />{d.revoked_by && <div className="text-[11px] text-muted-foreground">{d.revoked_by}</div>}</td>
                  <td className={`${td} text-xs`}>{d.created_by}</td>
                  <td className={`${td} text-right`}>{d.can_revoke && <Button size="sm" variant="ghost" onClick={() => setRevoke(d)}>{tr("Revoke")}</Button>}</td>
                </tr>
              ))}
              {dels.length === 0 && <Empty cols={8} text="No delegations" />}
            </tbody>
          </table>
        </div></Card>
      )}
      {edit && <LimitModal u={edit} onClose={() => setEdit(null)} onDone={(m) => { setEdit(null); setMsg(m); load(); }} />}
      {del && <DelegateModal users={users} onClose={() => setDel(false)} onDone={(m) => { setDel(false); setMsg(m); load(); }} />}
      <ReasonModal open={!!revoke} title="Revoke delegation" danger onClose={() => setRevoke(null)} onSubmit={async (reason) => {
        try { await apiFetch(`/approval-delegations/${revoke.id}/revoke`, { method: "POST", body: JSON.stringify({ reason }) }); setMsg(tr("Delegation revoked")); load(); }
        catch (e) { setErr(errorText(e)); }
        setRevoke(null);
      }} />
    </div>
  );
}

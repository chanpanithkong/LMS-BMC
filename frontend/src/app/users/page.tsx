"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Plus, Pencil, ShieldCheck, Search, Unlock, Check, X } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { errorText } from "@/lib/lms";
import { Badge, Button, Card, Input, Modal, PageHeader, PaginationBar, Select, Th, usePagination } from "@/components/ui";

interface UserRow {
  id: string;
  username: string;
  email: string;
  full_name_en: string;
  full_name_km?: string;
  phone: string;
  role_id: string;
  role_code: string;
  role_name_en: string;
  is_active: boolean;
  is_locked: boolean;
  last_login_at?: string | null;
  branch_id?: string | null;
  branch_code?: string | null;
  pending_role_id?: string | null;
  pending_role_name_en?: string | null;
  approval_limit_usd: string;
  approval_limit_khr: string;
}
interface BranchRow { id: string; code: string; name_en: string }

interface Perm {
  module: string;
  can_view: boolean;
  can_create: boolean;
  can_update: boolean;
  can_delete: boolean;
  can_approve: boolean;
  can_reject: boolean;
  can_process: boolean;
  can_reverse: boolean;
  can_cancel: boolean;
  can_export: boolean;
  can_manage: boolean;
}

interface RoleRow {
  id: string;
  code: string;
  name_en: string;
  name_km?: string;
  permissions: Perm[];
}

const FLAGS: { key: keyof Perm; label: string }[] = [
  { key: "can_view", label: "V" },
  { key: "can_create", label: "C" },
  { key: "can_update", label: "U" },
  { key: "can_delete", label: "D" },
  { key: "can_approve", label: "A" },
  { key: "can_reject", label: "J" },
  { key: "can_process", label: "P" },
  { key: "can_reverse", label: "R" },
  { key: "can_cancel", label: "X" },
  { key: "can_export", label: "E" },
  { key: "can_manage", label: "M" },
];

const EMPTY = { username: "", email: "", password: "", full_name_en: "", full_name_km: "", phone: "", role_id: "", branch_id: "", approval_limit_usd: "0", approval_limit_khr: "0" };

function UsersPageInner() {
  const { tr, can } = useAuth();
  const params = useSearchParams();
  const [tab, setTab] = useState<"users" | "roles">("users");
  const [rows, setRows] = useState<UserRow[]>([]);
  const [roles, setRoles] = useState<RoleRow[]>([]);
  const [q, setQ] = useState(params.get("q") || "");
  const [open, setOpen] = useState(params.get("create") === "1");
  const [editing, setEditing] = useState<UserRow | null>(null);
  const [form, setForm] = useState(EMPTY);
  const [err, setErr] = useState("");
  const [roleEdit, setRoleEdit] = useState<RoleRow | null>(null);
  const [branches, setBranches] = useState<BranchRow[]>([]);
  const [notice, setNotice] = useState("");
  const canLimits = can("users", "approve");

  const filtered = rows.filter((r) =>
    [r.username, r.full_name_en, r.full_name_km, r.email, r.role_code].join(" ").toLowerCase().includes(q.toLowerCase())
  );
  const pager = usePagination(filtered);

  const load = useCallback(async () => {
    const [u, r, b] = await Promise.all([apiFetch<UserRow[]>("/users"), apiFetch<RoleRow[]>("/roles"), apiFetch<BranchRow[]>("/branches")]);
    setRows(u);
    setRoles(r);
    setBranches(b);
  }, []);

  useEffect(() => {
    load().catch((e) => setErr(errorText(e)));
  }, [load]);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr("");
    try {
      if (editing) {
        const { full_name_en, full_name_km, phone, role_id, branch_id, approval_limit_usd, approval_limit_khr } = form;
        const body: Record<string, unknown> = { full_name_en, full_name_km, phone, branch_id: branch_id || null, ...(form.password ? { reset_password: form.password } : {}) };
        if (role_id !== editing.role_id) body.role_id = role_id;
        if (canLimits) Object.assign(body, { approval_limit_usd, approval_limit_khr });
        const r = await apiFetch<{ role_status?: string }>(`/users/${editing.id}`, { method: "PATCH", body: JSON.stringify(body) });
        if (r?.role_status === "PENDING_OWNER_APPROVAL") setNotice(tr("The financial role is waiting for Business Owner approval."));
      } else {
        const body: Record<string, unknown> = { ...form, branch_id: form.branch_id || null };
        if (!canLimits) { delete body.approval_limit_usd; delete body.approval_limit_khr; }
        await apiFetch("/users", { method: "POST", body: JSON.stringify(body) });
      }
      setOpen(false);
      setEditing(null);
      setForm(EMPTY);
      await load();
    } catch (ex: unknown) {
      setErr(errorText(ex));
    }
  };

  const act = async (path: string, body: unknown = {}) => {
    try {
      await apiFetch(path, { method: "POST", body: JSON.stringify(body) });
      await load();
    } catch (ex) {
      setNotice(errorText(ex));
    }
  };

  const toggleActive = async (u: UserRow) => {
    try {
      await apiFetch(`/users/${u.id}`, { method: "PATCH", body: JSON.stringify({ is_active: !u.is_active }) });
      await load();
    } catch (ex) {
      setNotice(errorText(ex));
    }
  };

  const saveRole = async () => {
    if (!roleEdit) return;
    try {
      await apiFetch(`/roles/${roleEdit.id}/permissions`, { method: "PATCH", body: JSON.stringify({ permissions: roleEdit.permissions }) });
      setRoleEdit(null);
      await load();
    } catch (ex) {
      setNotice(errorText(ex));
    }
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title={tr("Users & Roles")}
        subtitle={tr("User accounts, role assignment and the role-by-module permission matrix")}
        action={
          can("users", "create") && (
            <Button variant="secondary" onClick={() => { setEditing(null); setForm({ ...EMPTY, role_id: roles[0]?.id || "" }); setOpen(true); }}>
              <Plus className="h-4 w-4" /> {tr("New User")}
            </Button>
          )
        }
      />

      {notice && <div className="flex items-center justify-between rounded-lg bg-warning-soft p-2 text-xs text-warning khmer-safe">{notice}<button type="button" onClick={() => setNotice("")}><X className="size-3.5" /></button></div>}
      {rows.some((u) => u.pending_role_id) && can("users", "approve") && (
        <Card className="border-warning/40 p-3 text-sm">
          <div className="mb-2 font-semibold khmer-safe">{tr("Role grants waiting for your approval")}</div>
          {rows.filter((u) => u.pending_role_id).map((u) => (
            <div key={u.id} className="flex items-center justify-between border-t border-border py-2 text-xs">
              <span className="khmer-safe"><b>{u.username}</b> · {u.role_name_en} → <b>{u.pending_role_name_en}</b></span>
              <span className="flex gap-1">
                <Button size="sm" onClick={() => act(`/users/${u.id}/approve-role`)}><Check className="size-3.5" /> {tr("Approve")}</Button>
                <Button size="sm" variant="outline" onClick={() => { const reason = window.prompt(tr("Reason for rejection")); if (reason) act(`/users/${u.id}/reject-role`, { reason }); }}>{tr("Reject")}</Button>
              </span>
            </div>
          ))}
        </Card>
      )}

      <div className="flex gap-2">
        <Button variant={tab === "users" ? "primary" : "outline"} size="sm" onClick={() => setTab("users")}>{tr("Users")}</Button>
        <Button variant={tab === "roles" ? "primary" : "outline"} size="sm" onClick={() => setTab("roles")}>{tr("Roles & Permissions")}</Button>
      </div>

      {tab === "users" ? (
        <Card className="p-4">
          <div className="relative mb-4 max-w-md">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
            <Input className="pl-9" placeholder="Search name, username, e-mail or role..." value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-border text-xs font-semibold uppercase text-muted-foreground khmer-safe">
                  <Th sortKey="username" pager={pager}>{tr("Username")}</Th>
                  <Th sortKey="full_name_en" pager={pager}>{tr("Name (EN / KM)")}</Th>
                  <Th sortKey="role_code" pager={pager}>{tr("Role")}</Th>
                  <Th sortKey="branch_code" pager={pager}>{tr("Branch")}</Th>
                  <Th sortKey="email" pager={pager}>{tr("E-mail")}</Th>
                  <Th sortKey="is_active" pager={pager}>{tr("Status")}</Th>
                  <Th align="right">{tr("Actions")}</Th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {pager.pagedItems.map((u) => (
                  <tr key={u.id} className="hover:bg-muted/40">
                    <td className="px-2 py-3 font-mono text-xs font-semibold">{u.username}</td>
                    <td className="px-2 py-3">
                      <div className="font-medium">{u.full_name_en}</div>
                      {u.full_name_km && <div className="text-xs text-muted-foreground khmer-safe">{u.full_name_km}</div>}
                    </td>
                    <td className="px-2 py-3">
                      <Badge tone="indigo">{u.role_name_en}</Badge>
                      {u.pending_role_name_en && <div className="mt-1"><Badge tone="amber">{`${tr("pending")}: ${u.pending_role_name_en}`}</Badge></div>}
                      {Number(u.approval_limit_usd) > 0 && <div className="mt-1 text-[11px] text-muted-foreground khmer-safe">{tr("Limit")} ${Number(u.approval_limit_usd).toLocaleString()} / ៛{Number(u.approval_limit_khr).toLocaleString()}</div>}
                    </td>
                    <td className="px-2 py-3 font-mono text-xs">{u.branch_code ?? tr("All branches")}</td>
                    <td className="px-2 py-3 text-xs">{u.email}</td>
                    <td className="px-2 py-3">
                      <Badge tone={u.is_active ? "emerald" : "rose"} dot>{u.is_active ? "ACTIVE" : "INACTIVE"}</Badge>
                      {u.is_locked && <div className="mt-1"><Badge tone="rose">LOCKED</Badge></div>}
                    </td>
                    <td className="space-x-1 px-2 py-3 text-right">
                      {can("users", "update") && (
                        <>
                          <Button size="sm" variant="outline" tooltip={tr("Edit")} onClick={() => {
                            setEditing(u);
                            setForm({ ...EMPTY, username: u.username, email: u.email, full_name_en: u.full_name_en, full_name_km: u.full_name_km || "", phone: u.phone, role_id: u.role_id, branch_id: u.branch_id || "", approval_limit_usd: u.approval_limit_usd, approval_limit_khr: u.approval_limit_khr });
                            setOpen(true);
                          }}>
                            <Pencil className="h-3.5 w-3.5" />
                          </Button>
                          {u.is_locked && <Button size="sm" variant="outline" tooltip={tr("Unlock")} onClick={() => act(`/users/${u.id}/unlock`)}><Unlock className="h-3.5 w-3.5" /></Button>}
                          <Button size="sm" variant="ghost" onClick={() => toggleActive(u)}>{u.is_active ? tr("Deactivate") : tr("Activate")}</Button>
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <PaginationBar page={pager.page} totalPages={pager.totalPages} totalItems={pager.totalItems} pageSize={pager.pageSize} onPageChange={pager.setPage} onPageSizeChange={pager.setPageSize} />
        </Card>
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {roles.map((r) => (
            <Card key={r.id} className="p-4">
              <div className="mb-2 flex items-center justify-between">
                <div>
                  <div className="font-semibold">{r.name_en}</div>
                  <div className="text-xs text-muted-foreground khmer-safe">{r.name_km} · {r.code}</div>
                </div>
                {can("roles", "update") && (
                  <Button size="sm" variant="outline" onClick={() => setRoleEdit(JSON.parse(JSON.stringify(r)))}>
                    <ShieldCheck className="h-3.5 w-3.5" /> {tr("Edit Permissions")}
                  </Button>
                )}
              </div>
              <div className="flex flex-wrap gap-1">
                {r.permissions.filter((p) => p.can_view || p.can_manage).map((p) => (
                  <Badge key={p.module} tone="slate">
                    {p.module}: {FLAGS.filter((f) => p[f.key]).map((f) => f.label).join("")}
                  </Badge>
                ))}
              </div>
            </Card>
          ))}
        </div>
      )}

      <Modal open={open} onClose={() => setOpen(false)} title={editing ? tr("Edit User") : tr("New User")}>
        <form onSubmit={save} className="space-y-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="text-xs font-medium text-muted-foreground">{tr("Username")}*
              <Input value={form.username} disabled={!!editing} onChange={(e) => setForm({ ...form, username: e.target.value })} required />
            </label>
            <label className="text-xs font-medium text-muted-foreground">{tr("E-mail")}*
              <Input type="email" value={form.email} disabled={!!editing} onChange={(e) => setForm({ ...form, email: e.target.value })} required />
            </label>
            <label className="text-xs font-medium text-muted-foreground">{tr("Full Name (EN)")}*
              <Input value={form.full_name_en} onChange={(e) => setForm({ ...form, full_name_en: e.target.value })} required />
            </label>
            <label className="text-xs font-medium text-muted-foreground khmer-safe">{tr("Full Name (KM)")}
              <Input value={form.full_name_km} onChange={(e) => setForm({ ...form, full_name_km: e.target.value })} />
            </label>
            <label className="text-xs font-medium text-muted-foreground">{tr("Phone")}*
              <Input value={form.phone} placeholder="012345678" onChange={(e) => setForm({ ...form, phone: e.target.value })} required />
            </label>
            <label className="text-xs font-medium text-muted-foreground">{tr("Role")}*
              <Select value={form.role_id} onChange={(e) => setForm({ ...form, role_id: e.target.value })} required>
                {roles.map((r) => <option key={r.id} value={r.id}>{r.name_en}</option>)}
              </Select>
            </label>
            <label className="text-xs font-medium text-muted-foreground khmer-safe">{tr("Branch")}
              <Select value={form.branch_id} onChange={(e) => setForm({ ...form, branch_id: e.target.value })}>
                <option value="">{tr("All branches")}</option>
                {branches.map((b) => <option key={b.id} value={b.id}>{b.code} · {b.name_en}</option>)}
              </Select>
            </label>
            {canLimits && (
              <>
                <label className="text-xs font-medium text-muted-foreground khmer-safe">{tr("Approval limit (USD)")}
                  <Input type="number" min="0" step="0.01" value={form.approval_limit_usd} onChange={(e) => setForm({ ...form, approval_limit_usd: e.target.value })} />
                </label>
                <label className="text-xs font-medium text-muted-foreground khmer-safe">{tr("Approval limit (KHR)")}
                  <Input type="number" min="0" step="1" value={form.approval_limit_khr} onChange={(e) => setForm({ ...form, approval_limit_khr: e.target.value })} />
                </label>
              </>
            )}
            <label className="text-xs font-medium text-muted-foreground sm:col-span-2">{editing ? tr("Reset Password (optional)") : tr("Password") + "*"}
              <Input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required={!editing} />
            </label>
          </div>
          {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setOpen(false)}>{tr("Cancel")}</Button>
            <Button type="submit" variant="secondary">{tr("Save")}</Button>
          </div>
        </form>
      </Modal>

      <Modal open={!!roleEdit} onClose={() => setRoleEdit(null)} title={roleEdit ? `${tr("Permissions")} — ${roleEdit.name_en}` : ""} maxWidth="max-w-4xl">
        {roleEdit && (
          <div className="space-y-3">
            <div className="max-h-[60vh] overflow-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border text-xs text-muted-foreground">
                    <th className="px-2 py-2 text-left">{tr("Module")}</th>
                    {FLAGS.map((f) => <th key={f.key} className="px-1 py-2 text-center">{f.label}</th>)}
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {roleEdit.permissions.map((p, i) => (
                    <tr key={p.module}>
                      <td className="px-2 py-1.5 font-mono text-xs">{p.module}</td>
                      {FLAGS.map((f) => (
                        <td key={f.key} className="px-1 py-1.5 text-center">
                          <input
                            type="checkbox"
                            checked={Boolean(p[f.key])}
                            onChange={(e) => {
                              const next = { ...roleEdit, permissions: [...roleEdit.permissions] };
                              next.permissions[i] = { ...p, [f.key]: e.target.checked };
                              setRoleEdit(next);
                            }}
                          />
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="text-xs text-muted-foreground">V view · C create · U update · D delete · A approve · J reject · P process · R reverse · X cancel · E export · M manage</p>
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setRoleEdit(null)}>{tr("Cancel")}</Button>
              <Button variant="secondary" onClick={saveRole}>{tr("Save")}</Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}

export default function UsersPage() {
  return (
    <React.Suspense fallback={null}>
      <UsersPageInner />
    </React.Suspense>
  );
}

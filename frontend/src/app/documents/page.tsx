"use client";
// PG-09 Document library (FR-FIL-001..006).
import React, { Suspense, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Archive, FileText, History, Link2, Lock, Search, Upload } from "lucide-react";
import { RetentionModal } from "@/components/retention";
import { useAuth } from "@/components/auth-provider";
import { apiFetch, apiFetchPage, getApiBase, PageMeta } from "@/lib/api";
import { errorText, fmtDate, fmtDateTime, statusLabel } from "@/lib/lms";
import { Badge, Button, Card, Input, Modal, PageHeader, PaginationBar, Select } from "@/components/ui";

interface Version { version_no: number; file_name: string; content_type: string; size_bytes: number; sha256: string; note?: string; uploaded_by?: string; created_at: string }
interface Doc {
  id: string; entity_type: string; entity_id: string; entity_label?: string; title: string; category_code: string; category_name_en: string;
  category_name_km?: string; classification: string; current_version: number; legal_hold: boolean; retention_until?: string; disposed_at?: string | null;
  created_by?: string; created_at: string; versions: Version[];
}
interface Category { code: string; name_en: string; name_km?: string; classification: string; retention_years: number }
interface Access { version_no: number; user?: string; action: string; client_ip?: string; at: string }

const kb = (n: number) => (n > 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);
const toneFor = (c: string) => (c === "RESTRICTED" ? "rose" : c === "CONFIDENTIAL" ? "amber" : "slate") as "rose" | "amber" | "slate";

function DocumentsInner() {
  const { tr, can, lang } = useAuth();
  const params = useSearchParams();
  const [rows, setRows] = useState<Doc[]>([]);
  const [meta, setMeta] = useState<PageMeta>({ page: 1, page_size: 25, total: 0 });
  const [cats, setCats] = useState<Category[]>([]);
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [err, setErr] = useState("");
  const [detail, setDetail] = useState<Doc | null>(null);
  const [access, setAccess] = useState<Access[]>([]);
  const [note, setNote] = useState("");
  const [holdReason, setHoldReason] = useState("");
  const [mErr, setMErr] = useState("");
  const [retention, setRetention] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    const sp = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
    if (q) sp.set("q", q);
    if (cat) sp.set("category", cat);
    const res = await apiFetchPage<Doc>(`/documents?${sp}`);
    setRows(res.data);
    setMeta(res.meta);
  }, [q, cat, page, pageSize]);

  useEffect(() => {
    const t = setTimeout(() => load().then(() => setErr("")).catch((e) => setErr(errorText(e))), 250);
    return () => clearTimeout(t);
  }, [load]);
  useEffect(() => { apiFetch<Category[]>("/document-categories").then(setCats).catch(() => setCats([])); }, []);

  const openDetail = useCallback(async (docId: string) => {
    setMErr("");
    try {
      const d = await apiFetch<Doc>(`/documents/${docId}`);
      setDetail(d);
      setAccess(await apiFetch<Access[]>(`/documents/${docId}/access-log`));
    } catch (e) {
      setErr(errorText(e));
    }
  }, []);
  useEffect(() => { const d = params.get("doc"); if (d) openDetail(d); }, [params, openDetail]);

  const openLink = async (docId: string, version?: number) => {
    try {
      const r = await apiFetch<{ url: string }>(`/documents/${docId}/link${version ? `?version_no=${version}` : ""}`, { method: "POST" });
      window.open(`${getApiBase().replace(/\/api\/v1\/?$/, "")}${r.url}`, "_blank", "noopener");
      if (detail?.id === docId) setAccess(await apiFetch<Access[]>(`/documents/${docId}/access-log`));
    } catch (e) {
      setMErr(errorText(e));
      setErr(errorText(e));
    }
  };

  const newVersion = async () => {
    if (!detail) return;
    const file = fileRef.current?.files?.[0];
    if (!file) { setMErr(tr("Choose a file")); return; }
    const fd = new FormData();
    fd.append("file", file);
    if (note) fd.append("note", note);
    try {
      const d = await apiFetch<Doc>(`/documents/${detail.id}/versions`, { method: "POST", body: fd });
      setDetail(d);
      setNote("");
      if (fileRef.current) fileRef.current.value = "";
      setAccess(await apiFetch<Access[]>(`/documents/${detail.id}/access-log`));
      load();
    } catch (e) {
      setMErr(errorText(e));
    }
  };

  const toggleHold = async () => {
    if (!detail) return;
    try {
      setDetail(await apiFetch<Doc>(`/documents/${detail.id}/legal-hold`, { method: "POST", body: JSON.stringify({ legal_hold: !detail.legal_hold, reason: holdReason }) }));
      setHoldReason("");
    } catch (e) {
      setMErr(errorText(e));
    }
  };

  const catName = (c: { category_name_en: string; category_name_km?: string }) => (lang === "km" && c.category_name_km ? c.category_name_km : c.category_name_en);

  return (
    <div className="space-y-5">
      <PageHeader icon={FileText} title="Documents" subtitle="Borrower documents with versions, signed links and an access log"
        action={can("documents", "delete") ? <Button variant="outline" onClick={() => setRetention(true)}><Archive className="size-4" /> {tr("Retention")}</Button> : undefined} />
      <RetentionModal open={retention} onClose={() => setRetention(false)} onDone={() => load().catch(() => undefined)} />
      <Card className="p-4">
        <div className="mb-4 flex flex-wrap gap-3">
          <div className="relative min-w-[240px] flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input className="pl-9" placeholder="Search by title..." value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
          </div>
          <Select className="w-60" value={cat} onChange={(e) => { setCat(e.target.value); setPage(1); }}>
            <option value="">{tr("All categories")}</option>
            {cats.map((c) => <option key={c.code} value={c.code}>{lang === "km" && c.name_km ? c.name_km : c.name_en}</option>)}
          </Select>
        </div>
        {err && <div className="mb-3 rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-border text-xs font-semibold uppercase text-muted-foreground khmer-safe">
                <th className="px-2 py-2">{tr("Title")}</th>
                <th className="px-2 py-2">{tr("Category")}</th>
                <th className="px-2 py-2">{tr("Borrower")}</th>
                <th className="px-2 py-2">{tr("Version")}</th>
                <th className="px-2 py-2">{tr("Uploaded")}</th>
                <th className="px-2 py-2 text-right">{tr("Actions")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rows.map((d) => (
                <tr key={d.id} className="hover:bg-muted/40">
                  <td className="px-2 py-3"><div className="font-medium khmer-safe">{d.title}</div>{d.legal_hold && <Badge tone="rose">Legal hold</Badge>}{d.disposed_at && <Badge tone="slate">Disposed</Badge>}</td>
                  <td className="px-2 py-3"><Badge tone={toneFor(d.classification)}>{catName(d)}</Badge></td>
                  <td className="px-2 py-3 text-xs">
                    {d.entity_type === "BORROWER" ? <Link className="text-primary hover:underline" href={`/borrowers/${d.entity_id}`}>{d.entity_label ?? d.entity_id.slice(0, 8)}</Link> : d.entity_type}
                  </td>
                  <td className="px-2 py-3 text-xs">v{d.current_version}</td>
                  <td className="px-2 py-3 text-xs">{fmtDate(d.created_at)} · {d.created_by}</td>
                  <td className="space-x-1 px-2 py-3 text-right">
                    <Button size="sm" variant="outline" tooltip={tr("Open (signed 5-minute link)")} onClick={() => openLink(d.id)}><Link2 className="size-3.5" /></Button>
                    <Button size="sm" variant="ghost" tooltip={tr("Versions and access log")} onClick={() => openDetail(d.id)}><History className="size-3.5" /></Button>
                  </td>
                </tr>
              ))}
              {rows.length === 0 && <tr><td colSpan={6} className="py-8 text-center text-sm text-muted-foreground">{tr("No records found")}</td></tr>}
            </tbody>
          </table>
        </div>
        <PaginationBar page={meta.page} totalPages={Math.max(1, Math.ceil(meta.total / meta.page_size))} totalItems={meta.total}
          pageSize={meta.page_size} onPageChange={setPage} onPageSizeChange={(s) => { setPageSize(s); setPage(1); }} />
      </Card>

      <Modal open={!!detail} onClose={() => setDetail(null)} title={detail?.title ?? ""} maxWidth="max-w-3xl">
        {detail && (
          <div className="space-y-5 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={toneFor(detail.classification)}>{catName(detail)}</Badge>
              <span className="text-xs text-muted-foreground">{tr("Retain until")} {fmtDate(detail.retention_until)}</span>
              {detail.legal_hold && <Badge tone="rose"><Lock className="mr-1 size-3" />{tr("Legal hold")}</Badge>}
            </div>
            <div>
              <h4 className="mb-2 text-xs font-semibold uppercase text-muted-foreground khmer-safe">{tr("Versions")}</h4>
              <table className="w-full">
                <tbody className="divide-y divide-border">
                  {detail.versions.map((v) => (
                    <tr key={v.version_no}>
                      <td className="py-1.5 font-mono text-xs">v{v.version_no}</td>
                      <td className="py-1.5"><div className="khmer-safe">{v.file_name}</div><div className="text-xs text-muted-foreground">{v.content_type} · {kb(v.size_bytes)}{v.note ? ` · ${v.note}` : ""}</div></td>
                      <td className="py-1.5 text-xs">{v.uploaded_by} · {fmtDateTime(v.created_at)}</td>
                      <td className="py-1.5 text-right"><Button size="sm" variant="outline" tooltip={tr("Open this version")} onClick={() => openLink(detail.id, v.version_no)}><Link2 className="size-3.5" /></Button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {can("documents", "update") && (
              <div className="flex flex-wrap items-center gap-2 rounded-lg border border-border p-3">
                <input ref={fileRef} type="file" accept="application/pdf,image/jpeg,image/png" className="text-xs" />
                <Input className="min-w-[180px] flex-1" placeholder="What changed?" value={note} onChange={(e) => setNote(e.target.value)} />
                <Button size="sm" onClick={newVersion}><Upload className="size-3.5" /> {tr("Upload new version")}</Button>
              </div>
            )}
            {can("borrowers", "approve") && (
              <div className="flex flex-wrap items-center gap-2">
                <Input className="min-w-[200px] flex-1" placeholder="Reason for legal hold change" value={holdReason} onChange={(e) => setHoldReason(e.target.value)} />
                <Button size="sm" variant={detail.legal_hold ? "outline" : "danger"} disabled={holdReason.trim().length < 3} onClick={toggleHold}>
                  <Lock className="size-3.5" /> {tr(detail.legal_hold ? "Release legal hold" : "Place legal hold")}
                </Button>
              </div>
            )}
            {mErr && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
            <div>
              <h4 className="mb-2 text-xs font-semibold uppercase text-muted-foreground khmer-safe">{tr("Access log")}</h4>
              <ul className="max-h-48 space-y-1 overflow-y-auto text-xs">
                {access.map((a, k) => (
                  <li key={k} className="flex gap-2"><span className="w-32 tabular-nums text-muted-foreground">{fmtDateTime(a.at)}</span><Badge tone="indigo">{tr(statusLabel(a.action))}</Badge><span>v{a.version_no} · {a.user ?? "—"} · {a.client_ip}</span></li>
                ))}
              </ul>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}

export default function DocumentsPage() {
  return (
    <Suspense fallback={null}>
      <DocumentsInner />
    </Suspense>
  );
}

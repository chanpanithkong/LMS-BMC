"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
// Document retention disposal (FR-DOC retention, phase 7): documents past their retention date, not on legal hold.
// Disposal destroys the stored files; the record, its hashes and the audit entry remain.
import React, { useCallback, useEffect, useState } from "react";
import { Trash2 } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { entityLabel, errorText, fmtDate } from "@/lib/lms";
import { Button, Input, Modal } from "@/components/ui";
import { Field } from "@/components/lms-ui";
import { Alert, Empty, TableHead } from "@/components/servicing";

const td = "px-2 py-2";
const BLOCK: Record<string, string> = { BORROWER_HAS_OPEN_LOAN: "Borrower still has an open loan" };

export function RetentionModal({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: () => void }) {
  const { tr, lang } = useAuth();
  const [rows, setRows] = useState<any[]>([]);
  const [sel, setSel] = useState<string[]>([]);
  const [reason, setReason] = useState("Retention period ended");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const load = useCallback(() => apiFetch<any[]>("/retention/documents").then((r) => { setRows(r); setSel([]); }).catch((e) => setErr(errorText(e))), []);
  useEffect(() => { if (open) { setMsg(""); setErr(""); load(); } }, [open, load]);
  const ok = rows.filter((r) => !r.blocked);
  return (
    <Modal open={open} onClose={onClose} title="Documents due for disposal" maxWidth="max-w-4xl">
      <div className="space-y-3">
        <p className="text-xs text-muted-foreground khmer-safe">{tr("Disposal destroys the stored files. The document record, its file hashes and the audit entry are kept.")}</p>
        <Alert err={err} msg={msg} />
        <table className="w-full text-left text-sm">
          <TableHead cols={["", "Document", "Category", "Retention until", ["Versions", "r"], "Status"]} />
          <tbody className="divide-y divide-border">
            {rows.map((r) => (
              <tr key={r.id}>
                <td className={td}><input type="checkbox" disabled={!!r.blocked} checked={sel.includes(r.id)} onChange={(e) => setSel(e.target.checked ? [...sel, r.id] : sel.filter((x) => x !== r.id))} /></td>
                <td className={`${td} text-xs khmer-safe`}>{r.title}<div className="text-muted-foreground">{tr(entityLabel(r.entity_type))}</div></td>
                <td className={`${td} text-xs khmer-safe`}>{lang === "km" && r.category_km ? r.category_km : r.category}</td>
                <td className={`${td} text-xs`}>{fmtDate(r.retention_until)}</td>
                <td className={`${td} text-right text-xs`}>{r.versions}</td>
                <td className={`${td} text-xs ${r.blocked ? "text-warning" : "text-success"} khmer-safe`}>{r.blocked ? tr(BLOCK[r.blocked] ?? r.blocked) : tr("Can be disposed of")}</td>
              </tr>
            ))}
            {rows.length === 0 && <Empty cols={6} text="No documents are due for disposal" />}
          </tbody>
        </table>
        {ok.length > 0 && (
          <div className="flex flex-wrap items-end gap-2">
            <Button size="sm" variant="outline" onClick={() => setSel(sel.length === ok.length ? [] : ok.map((r) => r.id))}>{tr(sel.length === ok.length ? "Clear selection" : "Select all")}</Button>
            <Field label="Reason" className="min-w-72 flex-1"><Input value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
            <Button variant="danger" disabled={sel.length === 0 || reason.trim().length < 5} onClick={async () => {
              if (!window.confirm(tr("Destroy the stored files of the selected documents? This cannot be undone."))) return;
              try {
                const r = await apiFetch<any>("/retention/dispose", { method: "POST", body: JSON.stringify({ document_ids: sel, reason }) });
                setMsg(`${tr("Disposed of")}: ${r.disposed.length}${r.skipped.length ? ` · ${tr("Skipped")}: ${r.skipped.length}` : ""}`); setErr(""); load(); onDone();
              } catch (e) { setErr(errorText(e)); }
            }}><Trash2 className="size-4" /> {tr("Dispose of selected")} ({sel.length})</Button>
          </div>
        )}
      </div>
    </Modal>
  );
}

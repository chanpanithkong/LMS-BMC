"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
// PG-17 Collateral detail: verification, valuations, custody, links, cross-collateral and release (FR-CLT-002..008).
import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { AlertTriangle, ArrowLeft, BadgeCheck, MoveRight, Scale, Unlock } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { VALUATION_METHODS, errorText, fmtDate, fmtDateTime, fmtMoney, statusLabel } from "@/lib/lms";
import { Badge, Button, Card, Input, Modal, Section, Select } from "@/components/ui";
import { Field, KV, StatusBadge } from "@/components/lms-ui";

type ModalKey = null | "verify" | "valuation" | "movement" | "cross" | "release_request" | "release_authorise" | "release";

export default function CollateralDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { tr, can } = useAuth();
  const [a, setA] = useState<any>(null);
  const [err, setErr] = useState("");
  const [modal, setModal] = useState<ModalKey>(null);
  const [f, setF] = useState<Record<string, any>>({});
  const [mErr, setMErr] = useState("");

  const load = useCallback(async () => {
    try { setA(await apiFetch(`/collateral/${id}`)); setErr(""); } catch (e) { setErr(errorText(e)); }
  }, [id]);
  useEffect(() => { load(); }, [load]);

  const open = (m: ModalKey, init: Record<string, any> = {}) => { setF(init); setMErr(""); setModal(m); };
  const submit = async (path: string, body: unknown) => {
    setMErr("");
    try { setA(await apiFetch(`/collateral/${id}${path}`, { method: "POST", body: JSON.stringify(body) })); setModal(null); } catch (e) { setMErr(errorText(e)); }
  };
  const ff = (k: string) => (f[k] ?? "") as string;
  const set = (k: string, v: any) => setF((x) => ({ ...x, [k]: v }));

  if (err && !a) return (
    <Card className="p-8 text-center"><p className="text-sm text-muted-foreground">{err}</p>
      <Link href="/collateral" className="mt-3 inline-block text-sm text-primary hover:underline">{tr("Back to collateral")}</Link></Card>
  );
  if (!a) return <div className="p-8 text-center text-sm text-muted-foreground">{tr("Loading...")}</div>;

  const closed = ["RELEASED", "SUBSTITUTED"].includes(a.status);
  const today = new Date().toISOString().slice(0, 10);
  const footer = (label: string, onClick: () => void, disabled = false) => (
    <>
      {mErr && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
      <div className="flex justify-end gap-2">
        <Button variant="outline" onClick={() => setModal(null)}>{tr("Cancel")}</Button>
        <Button disabled={disabled} onClick={onClick}>{tr(label)}</Button>
      </div>
    </>
  );

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link href="/collateral" className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-primary"><ArrowLeft className="size-3.5" /> {tr("Collateral")}</Link>
          <h1 className="mt-1 flex flex-wrap items-center gap-2 text-xl font-semibold khmer-safe"><span className="font-mono">{a.code}</span>
            {tr(statusLabel(a.collateral_type))} · <span className="font-mono">{a.identifier}</span><StatusBadge status={a.status} />
            {a.needs_revaluation && <Badge tone="amber">{tr("Revaluation due")}</Badge>}</h1>
          <p className="mt-1 text-sm text-muted-foreground khmer-safe">{a.description}</p>
        </div>
        {!closed && (
          <div className="flex flex-wrap gap-2">
            {can("collateral", "update") && <Button variant="outline" onClick={() => open("verify", { result: "VERIFIED" })}><BadgeCheck className="size-4" /> {tr("Verify ownership")}</Button>}
            {can("collateral", "update") && <Button variant="outline" onClick={() => open("valuation", { currency: a.currency ?? "USD", valuation_date: today, method: "MARKET_COMPARISON" })}><Scale className="size-4" /> {tr("Add valuation")}</Button>}
            {can("collateral", "process") && <Button variant="outline" onClick={() => open("movement", { movement: "IN" })}><MoveRight className="size-4" /> {tr("Custody movement")}</Button>}
            {can("collateral", "approve") && !a.cross_collateral_approved && <Button variant="outline" onClick={() => open("cross")}>{tr("Approve cross-collateral")}</Button>}
            {can("collateral", "process") && a.status !== "RELEASE_AUTHORISED" && <Button variant="outline" onClick={() => open("release_request", { exception: false })}><Unlock className="size-4" /> {tr("Request release")}</Button>}
            {can("collateral", "approve") && a.release_exception && a.status !== "RELEASE_AUTHORISED" && <Button onClick={() => open("release_authorise")}>{tr("Authorise release")}</Button>}
            {can("collateral", "process") && a.status === "RELEASE_AUTHORISED" && <Button onClick={() => open("release")}>{tr("Release to owner")}</Button>}
          </div>
        )}
      </div>
      {err && <div className="rounded-lg bg-danger-soft p-2 text-sm text-danger">{err}</div>}
      {a.release_exception && a.status !== "RELEASED" && (
        <div className="flex items-center gap-2 rounded-lg border border-warning/40 bg-warning-soft p-2 text-xs text-warning khmer-safe">
          <AlertTriangle className="size-4" /> {tr("Exceptional release requested while obligations are outstanding")}: {a.release_reason} ({a.release_requested_by})
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-3">
        <Section title="Details" className="lg:col-span-2">
          <KV rows={[
            ["Legal owner", a.owner_name], ["Branch", a.branch_code], ["Location", a.location ?? "—"],
            ["Current value", fmtMoney(a.current_value, a.currency ?? "USD")], ["Valued on", fmtDate(a.valued_on)],
            ["Verification", a.verification_result ? `${tr(statusLabel(a.verification_result))} · ${a.verified_by} · ${fmtDateTime(a.verified_at)}` : "—"],
            ["Evidence", a.verification_evidence ?? "—"], ["Cross-collateral", a.cross_collateral_approved ? `${tr("Approved")} · ${a.cross_collateral_reason}` : tr("Not approved")],
            ["Registered by", `${a.created_by ?? ""} · ${fmtDateTime(a.created_at)}`],
            ...(a.released_at ? [["Released", `${fmtDateTime(a.released_at)} · ${a.release_receipt?.received_by ?? ""}`] as [string, string]] : []),
          ]} />
        </Section>
        <Section title="Open obligations" description="Release is allowed only when these are settled">
          <ul className="space-y-1 text-sm">
            {a.open_obligations.map((o: any, i: number) => (
              <li key={i} className="flex justify-between">
                {o.loan_id ? <Link href={`/loans/${o.loan_id}`} className="font-mono text-xs text-primary hover:underline">{o.account_no}</Link>
                  : <Link href={`/applications/${o.application_id}`} className="font-mono text-xs text-primary hover:underline">{o.reference ?? tr("Draft")}</Link>}
                <StatusBadge status={o.status} />
              </li>
            ))}
            {a.open_obligations.length === 0 && <li className="text-xs text-muted-foreground">{tr("None")}</li>}
          </ul>
        </Section>
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <Section title="Pledges">
          <ul className="divide-y divide-border text-sm">
            {a.links.map((l: any) => (
              <li key={l.id} className="flex justify-between py-2">
                <span className="khmer-safe">
                  <Link href={`/applications/${l.application_id}`} className="font-mono text-xs text-primary hover:underline">{l.application_reference ?? tr("Draft")}</Link>
                  {l.account_no && <> · <Link href={`/loans/${l.loan_id}`} className="font-mono text-xs text-primary hover:underline">{l.account_no}</Link></>}
                  {" · "}{fmtMoney(l.pledged_value, l.currency)}{l.cross_collateral ? ` · ${tr("Cross-collateral")}` : ""}
                </span>
                <StatusBadge status={l.status} />
              </li>
            ))}
            {a.links.length === 0 && <li className="py-3 text-center text-xs text-muted-foreground">{tr("Not pledged")}</li>}
          </ul>
        </Section>
        <Section title="Valuations">
          <ul className="divide-y divide-border text-sm">
            {a.valuations.map((v: any) => (
              <li key={v.id} className="flex justify-between py-2">
                <span className="khmer-safe">{fmtDate(v.valuation_date)} · {tr(statusLabel(v.method))} · {v.valuer}{v.note ? ` · ${v.note}` : ""}</span>
                <span className="font-mono text-xs">{fmtMoney(v.value, v.currency)}</span>
              </li>
            ))}
            {a.valuations.length === 0 && <li className="py-3 text-center text-xs text-muted-foreground">{tr("No valuations")}</li>}
          </ul>
        </Section>
        <Section title="Custody movements">
          <ul className="divide-y divide-border text-sm">
            {[...a.movements].reverse().map((m: any) => (
              <li key={m.id} className="py-2 text-xs khmer-safe">
                <b>{tr(m.movement === "IN" ? "Received into custody" : m.movement === "OUT" ? "Released from custody" : "Transferred")}</b>
                {" · "}{fmtDateTime(m.moved_at)} · {m.from_location ?? "—"} → {m.to_location ?? "—"} · {m.responsible}{m.note ? ` · ${m.note}` : ""}
              </li>
            ))}
            {a.movements.length === 0 && <li className="py-3 text-center text-xs text-muted-foreground">{tr("No movements")}</li>}
          </ul>
        </Section>
        <Section title="History">
          <ol className="space-y-1 text-xs">
            {[...a.history].reverse().map((h: any, i: number) => (
              <li key={i} className="khmer-safe"><span className="text-muted-foreground">{fmtDateTime(h.at)}</span> · <b>{tr(statusLabel(h.action))}</b> · {h.by}{h.reason ? ` · ${h.reason}` : ""}</li>
            ))}
          </ol>
        </Section>
      </div>

      <Modal open={modal === "verify"} onClose={() => setModal(null)} title="Verify ownership">
        <div className="space-y-3">
          <Field label="Result"><Select value={ff("result")} onChange={(e) => set("result", e.target.value)}>
            <option value="VERIFIED">{tr("Verified")}</option><option value="FAILED">{tr("Failed")}</option></Select></Field>
          <Field label="Evidence (documents checked, registry reference)" required><Input value={ff("evidence")} onChange={(e) => set("evidence", e.target.value)} /></Field>
          {footer("Save", () => submit("/verify", { result: ff("result"), evidence: ff("evidence") }), ff("evidence").trim().length < 3)}
        </div>
      </Modal>

      <Modal open={modal === "valuation"} onClose={() => setModal(null)} title="Add valuation">
        <div className="grid gap-3 md:grid-cols-2">
          <Field label="Value" required><Input type="number" step="any" value={ff("value")} onChange={(e) => set("value", e.target.value)} /></Field>
          <Field label="Currency"><Select value={ff("currency")} onChange={(e) => set("currency", e.target.value)}><option>USD</option><option>KHR</option></Select></Field>
          <Field label="Valuation date" required><Input type="date" max={today} value={ff("valuation_date")} onChange={(e) => set("valuation_date", e.target.value)} /></Field>
          <Field label="Method"><Select value={ff("method")} onChange={(e) => set("method", e.target.value)}>
            {VALUATION_METHODS.map((m) => <option key={m} value={m}>{tr(statusLabel(m))}</option>)}</Select></Field>
          <Field label="Valuer" required><Input value={ff("valuer")} onChange={(e) => set("valuer", e.target.value)} /></Field>
          <Field label="Note"><Input value={ff("note")} onChange={(e) => set("note", e.target.value)} /></Field>
          <div className="space-y-3 md:col-span-2">{footer("Save", () => submit("/valuations", { value: ff("value"), currency: ff("currency"), valuation_date: ff("valuation_date"), method: ff("method"), valuer: ff("valuer"), note: ff("note") || undefined }), !(Number(ff("value")) > 0) || ff("valuer").trim().length < 2)}</div>
        </div>
      </Modal>

      <Modal open={modal === "movement"} onClose={() => setModal(null)} title="Custody movement">
        <div className="space-y-3">
          <Field label="Movement"><Select value={ff("movement")} onChange={(e) => set("movement", e.target.value)}>
            <option value="IN">{tr("Received into custody")}</option><option value="TRANSFER">{tr("Transferred")}</option><option value="OUT">{tr("Released from custody")}</option></Select></Field>
          {ff("movement") !== "OUT" && <Field label="To location" required><Input value={ff("to_location")} onChange={(e) => set("to_location", e.target.value)} placeholder={tr("e.g. PP1 vault, shelf B")} /></Field>}
          <Field label="Responsible person" required><Input value={ff("responsible")} onChange={(e) => set("responsible", e.target.value)} /></Field>
          <Field label="Note"><Input value={ff("note")} onChange={(e) => set("note", e.target.value)} /></Field>
          {footer("Save", () => submit("/movements", { movement: ff("movement"), to_location: ff("to_location") || undefined, responsible: ff("responsible"), note: ff("note") || undefined }), ff("responsible").trim().length < 2)}
        </div>
      </Modal>

      <Modal open={modal === "cross"} onClose={() => setModal(null)} title="Approve cross-collateral">
        <div className="space-y-3">
          <p className="text-xs text-muted-foreground khmer-safe">{tr("Allows this asset to secure more than one open loan or application.")}</p>
          <Field label="Reason" required><Input value={ff("reason")} onChange={(e) => set("reason", e.target.value)} /></Field>
          {footer("Approve", () => submit("/cross-collateral", { reason: ff("reason") }), ff("reason").trim().length < 3)}
        </div>
      </Modal>

      <Modal open={modal === "release_request"} onClose={() => setModal(null)} title="Request release">
        <div className="space-y-3">
          {a.open_obligations.length > 0 && <p className="rounded-lg bg-warning-soft p-2 text-xs text-warning khmer-safe">{tr("Obligations are still outstanding. Release needs an exception authorised by another user.")}</p>}
          <Field label="Reason" required><Input value={ff("reason")} onChange={(e) => set("reason", e.target.value)} /></Field>
          {a.open_obligations.length > 0 && (
            <label className="flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={!!f.exception} onChange={(e) => set("exception", e.target.checked)} /> {tr("Request an exceptional release")}</label>
          )}
          {footer("Request release", () => submit("/release-request", { reason: ff("reason"), exception: !!f.exception }), ff("reason").trim().length < 3)}
        </div>
      </Modal>

      <Modal open={modal === "release_authorise"} onClose={() => setModal(null)} title="Authorise release">
        <div className="space-y-3">
          <p className="text-xs khmer-safe">{a.release_reason} · {a.release_requested_by}</p>
          <Field label="Reason" required><Input value={ff("reason")} onChange={(e) => set("reason", e.target.value)} /></Field>
          {footer("Authorise release", () => submit("/release-authorise", { reason: ff("reason") }), ff("reason").trim().length < 3)}
        </div>
      </Modal>

      <Modal open={modal === "release"} onClose={() => setModal(null)} title="Release to owner">
        <div className="space-y-3">
          <Field label="Received by" required><Input value={ff("received_by")} onChange={(e) => set("received_by", e.target.value)} /></Field>
          <Field label="Note"><Input value={ff("note")} onChange={(e) => set("note", e.target.value)} /></Field>
          {footer("Release", () => submit("/release", { received_by: ff("received_by"), note: ff("note") || undefined }), ff("received_by").trim().length < 2)}
        </div>
      </Modal>
    </div>
  );
}

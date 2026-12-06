"use client";
/* eslint-disable @typescript-eslint/no-explicit-any */
// Write-offs (WF-15): proposals waiting for the owner's approval, and the write-off history. Proposals start on the loan.
import React, { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { errorText, statusLabel } from "@/lib/lms";
import { Card, PageHeader, Select } from "@/components/ui";
import { Alert } from "@/components/servicing";
import { WriteOffTable } from "@/components/writeoff";

export default function WriteOffsPage() {
  const { tr } = useAuth();
  const [rows, setRows] = useState<any[]>([]);
  const [status, setStatus] = useState("PENDING_APPROVAL");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const load = useCallback(() => apiFetch<any[]>(`/write-offs${status ? `?status=${status}` : ""}`).then((r) => { setRows(r); setErr(""); }).catch((e) => setErr(errorText(e))), [status]);
  useEffect(() => { load(); }, [load]);
  return (
    <div className="space-y-5">
      <PageHeader title={tr("Write-offs")} subtitle={tr("Write-off proposals, owner approval and recoveries on written-off loans")} />
      <Alert err={err} msg={msg} />
      <Select className="w-52" value={status} onChange={(e) => setStatus(e.target.value)}>
        {["PENDING_APPROVAL", "EXECUTED", "REJECTED", "CANCELLED"].map((s) => <option key={s} value={s}>{tr(statusLabel(s))}</option>)}<option value="">{tr("All")}</option></Select>
      <Card className="overflow-hidden"><div className="overflow-x-auto"><WriteOffTable rows={rows} showLoan onChanged={(m) => { setMsg(m); load(); }} onError={setErr} /></div></Card>
    </div>
  );
}

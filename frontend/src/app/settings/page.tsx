"use client";

import React, { useEffect, useState } from "react";
import { Save } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { Button, Card, Input, PageHeader, Select } from "@/components/ui";

interface Settings {
  org_name_en: string;
  org_name_km: string;
  address: string;
  phone: string;
  email: string;
  vat_tin?: string;
  default_lang: "en" | "km";
  exchange_rate_khr: number;
  vat_rate_pct: number;
  khr_rounding_step: number;
  number_prefixes: Record<string, string>;
}

export default function SettingsPage() {
  const { tr, can, setExchangeRate } = useAuth();
  const [s, setS] = useState<Settings | null>(null);
  const [msg, setMsg] = useState("");
  const editable = can("settings", "update");

  useEffect(() => {
    apiFetch<Settings>("/settings").then(setS).catch((e) => setMsg(e.message));
  }, []);

  if (!s) return <div className="text-sm text-muted-foreground">{msg || tr("Loading data...")}</div>;

  const field = (key: keyof Settings, label: string, type = "text") => (
    <label className="text-xs font-medium text-muted-foreground khmer-safe">
      {tr(label)}
      <Input
        type={type}
        disabled={!editable}
        value={String(s[key] ?? "")}
        onChange={(e) => setS({ ...s, [key]: type === "number" ? Number(e.target.value) : e.target.value })}
      />
    </label>
  );

  const save = async () => {
    setMsg("");
    try {
      const { number_prefixes, ...rest } = s;
      const res = await apiFetch<Settings>("/settings", { method: "PATCH", body: JSON.stringify({ ...rest, number_prefixes }) });
      setS(res);
      setExchangeRate(res.exchange_rate_khr);
      setMsg(tr("Settings saved"));
    } catch (e: unknown) {
      setMsg(e instanceof Error ? e.message : "Save failed");
    }
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title={tr("Settings")}
        subtitle={tr("Organisation profile, localisation, currency and document numbering")}
        action={editable && <Button variant="secondary" onClick={save}><Save className="h-4 w-4" /> {tr("Save")}</Button>}
      />
      {msg && <Card className="p-3 text-sm">{msg}</Card>}
      <Card className="p-5">
        <h2 className="mb-3 text-sm font-semibold">{tr("Organisation Profile")}</h2>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          {field("org_name_en", "Organisation Name (EN)")}
          {field("org_name_km", "Organisation Name (KM)")}
          {field("address", "Address")}
          {field("phone", "Phone")}
          {field("email", "E-mail", "email")}
          {field("vat_tin", "VAT TIN")}
        </div>
      </Card>
      <Card className="p-5">
        <h2 className="mb-3 text-sm font-semibold">{tr("Localisation & Currency")}</h2>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
          <label className="text-xs font-medium text-muted-foreground">
            {tr("Default Language")}
            <Select disabled={!editable} value={s.default_lang} onChange={(e) => setS({ ...s, default_lang: e.target.value as "en" | "km" })}>
              <option value="en">English</option>
              <option value="km">ខ្មែរ</option>
            </Select>
          </label>
          {field("exchange_rate_khr", "Exchange Rate (KHR per USD)", "number")}
          {field("vat_rate_pct", "VAT Rate (%)", "number")}
          {field("khr_rounding_step", "KHR Rounding Step", "number")}
        </div>
      </Card>
      <Card className="p-5">
        <h2 className="mb-3 text-sm font-semibold">{tr("Document Number Prefixes")}</h2>
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          {Object.entries(s.number_prefixes || {}).map(([k, v]) => (
            <label key={k} className="text-xs font-medium text-muted-foreground">
              {k}
              <Input disabled={!editable} value={v} onChange={(e) => setS({ ...s, number_prefixes: { ...s.number_prefixes, [k]: e.target.value } })} />
            </label>
          ))}
          {Object.keys(s.number_prefixes || {}).length === 0 && <p className="col-span-full text-sm text-muted-foreground">{tr("No numbered documents configured yet.")}</p>}
        </div>
      </Card>
    </div>
  );
}

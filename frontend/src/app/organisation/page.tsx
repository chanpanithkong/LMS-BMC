"use client";
// PG-22 Company, branch and system configuration (FR-ORG-002..005, FR-ORG-009).
import React, { useCallback, useEffect, useState } from "react";
import { Building, CalendarDays, Coins, Plus, ToggleLeft, Trash2 } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { errorText, fmtDate, fmtDateTime } from "@/lib/lms";
import { Badge, Button, Card, Input, Modal, PageHeader, Section, Select } from "@/components/ui";

interface Branch { id: string; code: string; name_en: string; name_km?: string; address?: string; phone?: string; manager_name?: string; cash_points: number; calendar_code: string; is_active: boolean }
interface Rate { id: string; from_currency: string; to_currency: string; rate: string; effective_date: string; source: string; created_by?: string; created_at: string }
interface Holiday { id: string; holiday_date: string; name_en: string; name_km?: string }
interface Cal { id: string; code: string; name_en: string; name_km?: string; weekend_days: number[]; confirmed_years: number[]; holiday_counts: Record<string, number>; holidays: Holiday[] }
interface Feature { key: string; name_en: string; name_km: string; enabled: boolean }
interface Currency { code: string; name_en: string; name_km?: string; symbol: string; decimals: number }

const TABS = [
  { key: "branches", label: "Branches", icon: Building },
  { key: "rates", label: "Currencies & rates", icon: Coins },
  { key: "calendar", label: "Business-day calendar", icon: CalendarDays },
  { key: "features", label: "Feature modules", icon: ToggleLeft },
] as const;
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export default function OrganisationPage() {
  const { tr, can, lang } = useAuth();
  const [tab, setTab] = useState<(typeof TABS)[number]["key"]>("branches");
  const [branches, setBranches] = useState<Branch[]>([]);
  const [rates, setRates] = useState<{ current: Rate | null; history: Rate[] }>({ current: null, history: [] });
  const [currencies, setCurrencies] = useState<Currency[]>([]);
  const [cals, setCals] = useState<Cal[]>([]);
  const [calId, setCalId] = useState("");
  const [year, setYear] = useState(new Date().getFullYear());
  const [features, setFeatures] = useState<Feature[]>([]);
  const [err, setErr] = useState("");
  const [modal, setModal] = useState<null | "branch" | "rate" | "holiday">(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const [mErr, setMErr] = useState("");
  const canEdit = can("settings", "update");
  const canFeatures = can("settings", "approve");

  const load = useCallback(async () => {
    try {
      const [b, r, c, cl, f] = await Promise.all([
        apiFetch<Branch[]>("/branches?include_inactive=true"), apiFetch<typeof rates>("/exchange-rates"),
        apiFetch<Currency[]>("/currencies"), apiFetch<Cal[]>("/holiday-calendars"), apiFetch<Feature[]>("/feature-modules"),
      ]);
      setBranches(b); setRates(r); setCurrencies(c); setCals(cl); setFeatures(f);
      setCalId((id) => id || cl[0]?.id || "");
      setErr("");
    } catch (e) {
      setErr(errorText(e));
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const cal = cals.find((c) => c.id === calId);
  const f = (k: string) => form[k] ?? "";
  const setF = (k: string, v: string) => setForm((s) => ({ ...s, [k]: v }));
  const open = (m: NonNullable<typeof modal>, init: Record<string, string>) => { setForm(init); setMErr(""); setModal(m); };
  const submit = async (path: string, body: unknown, method = "POST") => {
    setMErr("");
    try {
      await apiFetch(path, { method, body: JSON.stringify(body) });
      setModal(null);
      await load();
    } catch (e) {
      setMErr(errorText(e));
    }
  };
  const quick = async (path: string, body?: unknown, method = "POST") => {
    try {
      await apiFetch(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });
      await load();
    } catch (e) {
      setErr(errorText(e));
    }
  };

  const holidaysOfYear = (cal?.holidays ?? []).filter((h) => h.holiday_date.startsWith(String(year)));
  const years = Array.from(new Set([new Date().getFullYear() - 1, new Date().getFullYear(), new Date().getFullYear() + 1, new Date().getFullYear() + 2, ...Object.keys(cal?.holiday_counts ?? {}).map(Number)])).sort();

  return (
    <div className="space-y-5">
      <PageHeader icon={Building} title="Organisation" subtitle="Branches, currencies and exchange rates, holiday calendars and optional modules" />
      {err && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{err}</div>}
      <div className="flex flex-wrap gap-1 border-b border-border">
        {TABS.map((t) => (
          <button key={t.key} type="button" onClick={() => setTab(t.key)}
            className={`-mb-px inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-sm font-medium khmer-safe ${tab === t.key ? "border-primary text-primary" : "border-transparent text-muted-foreground hover:text-foreground"}`}>
            <t.icon className="size-4" /> {tr(t.label)}
          </button>
        ))}
      </div>

      {tab === "branches" && (
        <Section title="Branches" flush actions={canEdit && <Button size="sm" onClick={() => open("branch", { cash_points: "1", calendar_code: cals[0]?.code ?? "KH-DEFAULT" })}><Plus className="size-3.5" /> {tr("Add branch")}</Button>}>
          <table className="w-full text-left text-sm">
            <thead><tr className="border-b border-border text-xs font-semibold uppercase text-muted-foreground khmer-safe">
              <th className="px-4 py-2">{tr("Code")}</th><th className="px-2 py-2">{tr("Name")}</th><th className="px-2 py-2">{tr("Manager")}</th>
              <th className="px-2 py-2">{tr("Cash points")}</th><th className="px-2 py-2">{tr("Calendar")}</th><th className="px-2 py-2">{tr("Status")}</th><th className="px-4 py-2" />
            </tr></thead>
            <tbody className="divide-y divide-border">
              {branches.map((b) => (
                <tr key={b.id}>
                  <td className="px-4 py-2 font-mono text-xs font-semibold">{b.code}</td>
                  <td className="px-2 py-2"><div className="khmer-safe">{lang === "km" && b.name_km ? b.name_km : b.name_en}</div><div className="text-xs text-muted-foreground khmer-safe">{b.address}</div></td>
                  <td className="px-2 py-2 text-xs">{b.manager_name}</td>
                  <td className="px-2 py-2 text-xs">{b.cash_points}</td>
                  <td className="px-2 py-2 font-mono text-xs">{b.calendar_code}</td>
                  <td className="px-2 py-2"><Badge tone={b.is_active ? "emerald" : "slate"} dot>{b.is_active ? "Active" : "Inactive"}</Badge></td>
                  <td className="px-4 py-2 text-right">{canEdit && <Button size="sm" variant="outline" onClick={() => open("branch", { id: b.id, code: b.code, name_en: b.name_en, name_km: b.name_km ?? "", address: b.address ?? "", phone: b.phone ?? "", manager_name: b.manager_name ?? "", cash_points: String(b.cash_points), calendar_code: b.calendar_code, is_active: String(b.is_active) })}>{tr("Edit")}</Button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Section>
      )}

      {tab === "rates" && (
        <div className="grid gap-5 lg:grid-cols-3">
          <Section title="Currencies">
            <ul className="space-y-2 text-sm">
              {currencies.map((c) => (
                <li key={c.code} className="flex items-center justify-between"><span><b>{c.code}</b> {c.symbol} · <span className="khmer-safe">{lang === "km" && c.name_km ? c.name_km : c.name_en}</span></span><Badge>{`${c.decimals} ${tr("decimals")}`}</Badge></li>
              ))}
            </ul>
            {rates.current && (
              <Card className="mt-4 p-3">
                <div className="text-xs text-muted-foreground khmer-safe">{tr("Rate in force today")}</div>
                <div className="text-xl font-semibold tabular-nums">1 USD = ៛{Number(rates.current.rate).toLocaleString()}</div>
                <div className="text-xs text-muted-foreground">{fmtDate(rates.current.effective_date)} · {rates.current.source}</div>
              </Card>
            )}
          </Section>
          <Section title="Exchange rate history" className="lg:col-span-2" description="Rates are never edited; enter a new rate with its effective date."
            actions={canEdit && <Button size="sm" onClick={() => open("rate", { from_currency: "USD", to_currency: "KHR", effective_date: new Date().toISOString().slice(0, 10), source: "National Bank of Cambodia" })}><Plus className="size-3.5" /> {tr("New rate")}</Button>}>
            <table className="w-full text-sm">
              <thead><tr className="border-b border-border text-xs font-semibold uppercase text-muted-foreground khmer-safe"><th className="py-2 text-left">{tr("Effective")}</th><th className="text-left">{tr("Pair")}</th><th className="text-right">{tr("Rate")}</th><th className="text-left pl-4">{tr("Source")}</th><th className="text-left">{tr("Entered by")}</th></tr></thead>
              <tbody className="divide-y divide-border">
                {rates.history.map((r) => (
                  <tr key={r.id}><td className="py-2">{fmtDate(r.effective_date)}</td><td>{r.from_currency}/{r.to_currency}</td><td className="text-right tabular-nums">{Number(r.rate).toLocaleString()}</td><td className="pl-4 text-xs">{r.source}</td><td className="text-xs">{r.created_by ?? "seed"} · {fmtDateTime(r.created_at)}</td></tr>
                ))}
              </tbody>
            </table>
          </Section>
        </div>
      )}

      {tab === "calendar" && cal && (
        <div className="grid gap-5 lg:grid-cols-3">
          <Section title="Calendar">
            <Select value={calId} onChange={(e) => setCalId(e.target.value)}>{cals.map((c) => <option key={c.id} value={c.id}>{c.code} · {c.name_en}</option>)}</Select>
            <div className="mt-4 text-xs font-semibold text-muted-foreground khmer-safe">{tr("Weekend days")}</div>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {WEEKDAYS.map((d, k) => {
                const on = cal.weekend_days.includes(k + 1);
                return (
                  <button key={d} type="button" disabled={!canEdit}
                    onClick={() => quick(`/holiday-calendars/${cal.id}`, { weekend_days: on ? cal.weekend_days.filter((x) => x !== k + 1) : [...cal.weekend_days, k + 1] }, "PATCH")}
                    className={`rounded-full border px-2.5 py-1 text-xs ${on ? "border-primary bg-accent text-primary" : "border-border text-muted-foreground"}`}>{tr(d)}</button>
                );
              })}
            </div>
            <div className="mt-4 text-xs font-semibold text-muted-foreground khmer-safe">{tr("Years")}</div>
            <ul className="mt-2 space-y-1 text-sm">
              {years.map((y) => (
                <li key={y} className="flex items-center justify-between">
                  <button type="button" className={`font-medium ${y === year ? "text-primary" : ""}`} onClick={() => setYear(y)}>{y} <span className="text-xs text-muted-foreground">({cal.holiday_counts[String(y)] ?? 0})</span></button>
                  {cal.confirmed_years.includes(y) ? <Badge tone="emerald">Confirmed</Badge> : <Badge tone="amber">Not confirmed</Badge>}
                </li>
              ))}
            </ul>
          </Section>
          <Section title={`${tr("Holidays")} ${year}`} className="lg:col-span-2" description="Enter each year's holidays from the official announcement; nothing is hard-coded."
            actions={canEdit && (
              <div className="flex gap-2">
                <Button size="sm" variant="outline" onClick={() => open("holiday", { holiday_date: `${year}-01-01` })}><Plus className="size-3.5" /> {tr("Add holiday")}</Button>
                {!cal.confirmed_years.includes(year) && <Button size="sm" onClick={() => quick(`/holiday-calendars/${cal.id}/confirm-year/${year}`)}>{tr("Confirm year complete")}</Button>}
              </div>
            )}>
            {!cal.confirmed_years.includes(year) && (
              <div className="mb-3 rounded-lg bg-warning-soft p-2 text-xs text-warning khmer-safe">{tr("Schedules with dates in this year show HOLIDAY_CALENDAR_MISSING until the year is confirmed.")}</div>
            )}
            <table className="w-full text-sm">
              <tbody className="divide-y divide-border">
                {holidaysOfYear.map((h) => (
                  <tr key={h.id}>
                    <td className="w-32 py-2 tabular-nums">{fmtDate(h.holiday_date)}</td>
                    <td className="w-16 text-xs text-muted-foreground">{tr(WEEKDAYS[(new Date(h.holiday_date + "T00:00:00Z").getUTCDay() + 6) % 7])}</td>
                    <td className="khmer-safe">{lang === "km" && h.name_km ? h.name_km : h.name_en}</td>
                    <td className="w-12 text-right">{canEdit && <Button size="sm" variant="ghost" tooltip={tr("Remove")} onClick={() => quick(`/holiday-calendars/${cal.id}/holidays/${h.id}`, undefined, "DELETE")}><Trash2 className="size-3.5" /></Button>}</td>
                  </tr>
                ))}
                {holidaysOfYear.length === 0 && <tr><td className="py-4 text-center text-xs text-muted-foreground">{tr("No holidays entered for this year")}</td></tr>}
              </tbody>
            </table>
          </Section>
        </div>
      )}

      {tab === "features" && (
        <Section title="Feature modules" description="Optional modules switched on per company by the Business Owner (FR-ORG-009)">
          <ul className="divide-y divide-border">
            {features.map((x) => (
              <li key={x.key} className="flex items-center justify-between py-3">
                <span className="text-sm khmer-safe">{lang === "km" ? x.name_km : x.name_en}</span>
                <button type="button" disabled={!canFeatures} onClick={() => quick("/feature-modules", { features: { [x.key]: !x.enabled } }, "PUT")}
                  className={`relative h-6 w-11 rounded-full transition-colors disabled:opacity-50 ${x.enabled ? "bg-primary" : "bg-muted"}`} aria-pressed={x.enabled} aria-label={x.name_en}>
                  <span className={`absolute top-0.5 size-5 rounded-full bg-white shadow transition-all ${x.enabled ? "left-[22px]" : "left-0.5"}`} />
                </button>
              </li>
            ))}
          </ul>
          {!canFeatures && <p className="mt-2 text-xs text-muted-foreground khmer-safe">{tr("Only the Business Owner can change feature modules.")}</p>}
        </Section>
      )}

      <Modal open={modal === "branch"} onClose={() => setModal(null)} title={f("id") ? "Edit branch" : "Add branch"} maxWidth="max-w-2xl">
        <form className="grid gap-3 md:grid-cols-2" onSubmit={(e) => {
          e.preventDefault();
          const body = { name_en: f("name_en"), name_km: f("name_km") || null, address: f("address") || null, phone: f("phone") || null, manager_name: f("manager_name") || null, cash_points: Number(f("cash_points") || 1), calendar_code: f("calendar_code") };
          if (f("id")) submit(`/branches/${f("id")}`, { ...body, is_active: f("is_active") !== "false" }, "PATCH");
          else submit("/branches", { ...body, code: f("code") });
        }}>
          <label className="text-xs text-muted-foreground khmer-safe">{tr("Code")}<Input className="mt-1 font-mono uppercase" value={f("code")} disabled={!!f("id")} onChange={(e) => setF("code", e.target.value.toUpperCase())} required /></label>
          <label className="text-xs text-muted-foreground khmer-safe">{tr("Manager")}<Input className="mt-1" value={f("manager_name")} onChange={(e) => setF("manager_name", e.target.value)} /></label>
          <label className="text-xs text-muted-foreground khmer-safe">{tr("Name (English)")}<Input className="mt-1" value={f("name_en")} onChange={(e) => setF("name_en", e.target.value)} required /></label>
          <label className="text-xs text-muted-foreground khmer-safe">{tr("Name (Khmer)")}<Input className="mt-1" value={f("name_km")} onChange={(e) => setF("name_km", e.target.value)} /></label>
          <label className="text-xs text-muted-foreground khmer-safe md:col-span-2">{tr("Address")}<Input className="mt-1" value={f("address")} onChange={(e) => setF("address", e.target.value)} /></label>
          <label className="text-xs text-muted-foreground khmer-safe">{tr("Phone")}<Input className="mt-1" value={f("phone")} onChange={(e) => setF("phone", e.target.value)} /></label>
          <label className="text-xs text-muted-foreground khmer-safe">{tr("Cash points")}<Input type="number" min="0" className="mt-1" value={f("cash_points")} onChange={(e) => setF("cash_points", e.target.value)} /></label>
          <label className="text-xs text-muted-foreground khmer-safe">{tr("Calendar")}<Select className="mt-1" value={f("calendar_code")} onChange={(e) => setF("calendar_code", e.target.value)}>{cals.map((c) => <option key={c.code} value={c.code}>{c.code}</option>)}</Select></label>
          {f("id") && <label className="flex items-center gap-2 self-end text-xs khmer-safe"><input type="checkbox" checked={f("is_active") !== "false"} onChange={(e) => setF("is_active", String(e.target.checked))} /> {tr("Active")}</label>}
          {mErr && <div className="md:col-span-2 rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2 md:col-span-2"><Button type="button" variant="outline" onClick={() => setModal(null)}>{tr("Cancel")}</Button><Button type="submit">{tr("Save")}</Button></div>
        </form>
      </Modal>

      <Modal open={modal === "rate"} onClose={() => setModal(null)} title="New exchange rate" maxWidth="max-w-md">
        <form className="grid gap-3 md:grid-cols-2" onSubmit={(e) => { e.preventDefault(); submit("/exchange-rates", { from_currency: f("from_currency"), to_currency: f("to_currency"), rate: f("rate"), effective_date: f("effective_date"), source: f("source") }); }}>
          <label className="text-xs text-muted-foreground khmer-safe">{tr("Effective date")}<Input type="date" className="mt-1" value={f("effective_date")} onChange={(e) => setF("effective_date", e.target.value)} required /></label>
          <label className="text-xs text-muted-foreground khmer-safe">{tr("KHR per 1 USD")}<Input type="number" step="0.0001" min="0.0001" className="mt-1" value={f("rate")} onChange={(e) => setF("rate", e.target.value)} required /></label>
          <label className="text-xs text-muted-foreground khmer-safe md:col-span-2">{tr("Source")}<Input className="mt-1" value={f("source")} onChange={(e) => setF("source", e.target.value)} required /></label>
          {mErr && <div className="md:col-span-2 rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2 md:col-span-2"><Button type="button" variant="outline" onClick={() => setModal(null)}>{tr("Cancel")}</Button><Button type="submit">{tr("Save")}</Button></div>
        </form>
      </Modal>

      <Modal open={modal === "holiday"} onClose={() => setModal(null)} title="Add holiday" maxWidth="max-w-md">
        <form className="grid gap-3" onSubmit={(e) => { e.preventDefault(); if (cal) submit(`/holiday-calendars/${cal.id}/holidays`, { holiday_date: f("holiday_date"), name_en: f("name_en"), name_km: f("name_km") || null }); }}>
          <Input type="date" value={f("holiday_date")} onChange={(e) => setF("holiday_date", e.target.value)} required />
          <Input placeholder="Name (English)" value={f("name_en")} onChange={(e) => setF("name_en", e.target.value)} required />
          <Input placeholder="Name (Khmer)" value={f("name_km")} onChange={(e) => setF("name_km", e.target.value)} />
          {mErr && <div className="rounded-lg bg-danger-soft p-2 text-xs text-danger">{mErr}</div>}
          <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={() => setModal(null)}>{tr("Cancel")}</Button><Button type="submit">{tr("Save")}</Button></div>
        </form>
      </Modal>
    </div>
  );
}

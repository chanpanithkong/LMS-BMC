"use client";

import React, { useState } from "react";
import { KeyRound, ShieldCheck } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { Badge, Button, Card, Input, PageHeader, Select } from "@/components/ui";

export default function AccountPage() {
  const { user, tr, lang, setLang, refreshProfile } = useAuth();
  const [mfa, setMfa] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [code, setCode] = useState("");
  const [mfaPwd, setMfaPwd] = useState("");
  const [mfaMsg, setMfaMsg] = useState("");

  const startMfa = async () => {
    setMfaMsg("");
    try {
      setMfa(await apiFetch<{ secret: string; otpauth_uri: string }>("/auth/mfa/setup", { method: "POST" }));
    } catch (ex: unknown) {
      setMfaMsg(ex instanceof Error ? ex.message : "Failed");
    }
  };
  const enableMfa = async (e: React.FormEvent) => {
    e.preventDefault();
    setMfaMsg("");
    try {
      await apiFetch("/auth/mfa/enable", { method: "POST", body: JSON.stringify({ code }) });
      setMfa(null);
      setCode("");
      await refreshProfile();
      setMfaMsg(tr("Two-step sign-in is on"));
    } catch (ex: unknown) {
      setMfaMsg(ex instanceof Error ? ex.message : "Failed");
    }
  };
  const disableMfa = async (e: React.FormEvent) => {
    e.preventDefault();
    setMfaMsg("");
    try {
      await apiFetch("/auth/mfa/disable", { method: "POST", body: JSON.stringify({ password: mfaPwd }) });
      setMfaPwd("");
      await refreshProfile();
      setMfaMsg(tr("Two-step sign-in is off"));
    } catch (ex: unknown) {
      setMfaMsg(ex instanceof Error ? ex.message : "Failed");
    }
  };
  const [cur, setCur] = useState("");
  const [next, setNext] = useState("");
  const [msg, setMsg] = useState("");

  const change = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg("");
    try {
      await apiFetch("/auth/change-password", { method: "POST", body: JSON.stringify({ current_password: cur, new_password: next }) });
      setCur("");
      setNext("");
      setMsg(tr("Password changed"));
    } catch (ex: unknown) {
      setMsg(ex instanceof Error ? ex.message : "Failed");
    }
  };

  if (!user) return null;
  return (
    <div className="space-y-5">
      <PageHeader title={tr("My Account")} subtitle={`${user.full_name_en} · ${user.role_name_en}`} />
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card className="space-y-2 p-5 text-sm">
          <div><span className="text-muted-foreground">{tr("Username")}:</span> {user.username}</div>
          <div><span className="text-muted-foreground">{tr("E-mail")}:</span> {user.email}</div>
          <div><span className="text-muted-foreground">{tr("Phone")}:</span> {user.phone}</div>
          <label className="block pt-2 text-xs font-medium text-muted-foreground">
            {tr("Interface Language")}
            <Select value={lang} onChange={(e) => setLang(e.target.value as "en" | "km")}>
              <option value="en">English</option>
              <option value="km">ខ្មែរ</option>
            </Select>
          </label>
        </Card>
        <Card className="p-5">
          <form onSubmit={change} className="space-y-3">
            <h2 className="flex items-center gap-2 text-sm font-semibold"><KeyRound className="size-4" /> {tr("Change Password")}</h2>
            <Input type="password" placeholder="Current password" value={cur} onChange={(e) => setCur(e.target.value)} required />
            <Input type="password" placeholder="New password (8+ chars, upper, lower, digit, symbol)" value={next} onChange={(e) => setNext(e.target.value)} required />
            {msg && <p className="text-xs">{msg}</p>}
            <Button type="submit" variant="secondary">{tr("Save")}</Button>
          </form>
        </Card>
        <Card className="space-y-3 p-5 text-sm lg:col-span-2">
          <h2 className="flex items-center gap-2 text-sm font-semibold">
            <ShieldCheck className="size-4" /> {tr("Two-step sign-in")}
            <Badge tone={user.mfa_enabled ? "emerald" : user.mfa_setup_required ? "rose" : "slate"}>
              {user.mfa_enabled ? tr("On") : tr("Off")}
            </Badge>
          </h2>
          {user.mfa_setup_required && (
            <p className="rounded-md border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200">
              {tr("Your role requires two-step sign-in. Set it up now to use the rest of the system.")}
            </p>
          )}
          {!user.mfa_enabled && !mfa && (
            <Button type="button" onClick={startMfa}>{tr("Set up authenticator app")}</Button>
          )}
          {mfa && (
            <form onSubmit={enableMfa} className="space-y-2">
              <p className="text-xs text-muted-foreground">
                {tr("Add this key to an authenticator app (Google Authenticator, Microsoft Authenticator), then enter the 6-digit code it shows.")}
              </p>
              <code className="block break-all rounded-md bg-muted p-2 font-mono text-xs">{mfa.secret}</code>
              <Input inputMode="numeric" maxLength={6} placeholder="6-digit code" value={code} onChange={(e) => setCode(e.target.value)} required />
              <Button type="submit">{tr("Turn on")}</Button>
            </form>
          )}
          {user.mfa_enabled && !user.mfa_required && (
            <form onSubmit={disableMfa} className="flex flex-wrap items-center gap-2">
              <Input type="password" placeholder="Current password" value={mfaPwd} onChange={(e) => setMfaPwd(e.target.value)} required />
              <Button type="submit" variant="secondary">{tr("Turn off")}</Button>
            </form>
          )}
          {user.mfa_enabled && user.mfa_required && <p className="text-xs text-muted-foreground">{tr("Two-step sign-in is mandatory for your role.")}</p>}
          {mfaMsg && <p className="text-xs">{mfaMsg}</p>}
        </Card>
      </div>
    </div>
  );
}

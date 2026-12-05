"use client";

import React, { useState } from "react";
import { KeyRound } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { Button, Card, Input, PageHeader, Select } from "@/components/ui";

export default function AccountPage() {
  const { user, tr, lang, setLang } = useAuth();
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
      </div>
    </div>
  );
}

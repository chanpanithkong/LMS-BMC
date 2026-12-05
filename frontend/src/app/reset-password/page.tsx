"use client";

import React, { useState } from "react";
import Link from "next/link";
import { KeyRound, ArrowLeft, CheckCircle2 } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { Button, Card, Input } from "@/components/ui";

export default function ResetPasswordPage() {
  const { tr } = useAuth();
  const [step, setStep] = useState<"request" | "confirm" | "done">("request");
  const [ident, setIdent] = useState("");
  const [token, setToken] = useState("");
  const [newPwd, setNewPwd] = useState("");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const handleRequest = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      const res = await apiFetch<{ sent: boolean; reset_token?: string; message?: string }>("/auth/password-reset/request", {
        method: "POST",
        body: JSON.stringify({ username_or_email: ident }),
      });
      if (res.reset_token) {
        setToken(res.reset_token);
        setMsg(tr("Reset token generated. Enter your new password below."));
      } else {
        setMsg(res.message || tr("If an account exists, a reset token was issued."));
      }
      setStep("confirm");
    } catch (ex: unknown) {
      setErr(ex instanceof Error ? ex.message : "Failed to request reset");
    }
  };

  const handleConfirm = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr("");
    try {
      await apiFetch("/auth/password-reset/confirm", {
        method: "POST",
        body: JSON.stringify({ token, new_password: newPwd }),
      });
      setStep("done");
    } catch (ex: unknown) {
      setErr(ex instanceof Error ? ex.message : "Reset failed");
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-background p-6">
      <Card className="w-full max-w-md p-6 space-y-5">
        <div className="flex items-center gap-2.5">
          <div className="grid size-9 place-items-center rounded-lg bg-primary/10 text-primary">
            <KeyRound className="h-4 w-4" />
          </div>
          <div>
            <h1 className="text-lg font-semibold khmer-safe">{tr("Reset Password")}</h1>
            <p className="text-xs text-muted-foreground">LMS · Self-Service Recovery</p>
          </div>
        </div>

        {step === "request" && (
          <form onSubmit={handleRequest} className="space-y-3">
            <Input
              placeholder={tr("Username or Email*")}
              value={ident}
              onChange={(e) => setIdent(e.target.value)}
              required
            />
            {err && <div className="rounded-lg bg-rose-50 p-2 text-xs text-rose-700">{err}</div>}
            <Button type="submit" className="w-full" variant="secondary">{tr("Request Reset Token")}</Button>
          </form>
        )}

        {step === "confirm" && (
          <form onSubmit={handleConfirm} className="space-y-3">
            {msg && <div className="rounded-lg bg-emerald-50 p-2.5 text-xs text-emerald-800">{msg}</div>}
            <Input
              placeholder={tr("Reset Token*")}
              value={token}
              onChange={(e) => setToken(e.target.value)}
              required
            />
            <Input
              type="password"
              placeholder={tr("New Password (min 8 chars, upper+lower+digit)*")}
              value={newPwd}
              onChange={(e) => setNewPwd(e.target.value)}
              required
            />
            {err && <div className="rounded-lg bg-rose-50 p-2 text-xs text-rose-700">{err}</div>}
            <Button type="submit" className="w-full" variant="secondary">{tr("Confirm Password Reset")}</Button>
          </form>
        )}

        {step === "done" && (
          <div className="space-y-3 text-center py-4">
            <CheckCircle2 className="mx-auto h-10 w-10 text-emerald-600" />
            <p className="text-sm font-medium">{tr("Password has been reset successfully.")}</p>
            <Link href="/login">
              <Button className="w-full" variant="primary">{tr("Back to Sign In")}</Button>
            </Link>
          </div>
        )}

        <div className="border-t border-border pt-3 text-xs">
          <Link href="/login" className="inline-flex items-center gap-1.5 text-muted-foreground hover:text-foreground">
            <ArrowLeft className="h-3.5 w-3.5" /> {tr("Back to Sign In")}
          </Link>
        </div>
      </Card>
    </div>
  );
}

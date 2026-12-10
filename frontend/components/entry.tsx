"use client";

import { ArrowRight, Command, Globe2, LogOut, Moon, ShieldCheck, Sun } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Directory } from "@/components/operations";
import { Notice } from "@/components/ui";
import { Workspace } from "@/components/workspace";
import { api, errorMessage, useWorkspace, type Organization } from "@/lib/workspace";

type LoginMode = "customer" | "staff";
type EntryMode = LoginMode | "register";
type Destination = LoginMode | "demo";

const sessionModeKey = "resolveflow-entry";

export function Entry() {
  const { theme, language, toggleTheme, toggleLanguage, setScreen, setOrganization } = useWorkspace();
  const [destination, setDestination] = useState<Destination | null>(null);
  const [mode, setMode] = useState<EntryMode>("customer");
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [email, setEmail] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [restoring, setRestoring] = useState(true);
  const ar = language === "ar";
  const t = (english: string, arabic: string) => ar ? arabic : english;

  const activate = useCallback((next: Destination, memberships: Organization[] = []) => {
    setOrganizations(memberships);
    setOrganization(next === "staff" ? memberships[0] ?? null : null);
    setScreen("Overview");
    setDestination(next);
  }, [setOrganization, setScreen]);

  useEffect(() => {
    const previous = sessionStorage.getItem(sessionModeKey);
    let active = true;
    const knownMode = previous === "customer" || previous === "staff";
    const session = knownMode ? api<Organization[]>("organizations") : Promise.resolve(null);
    session
      .then((memberships) => {
        if (!active || !memberships || !knownMode) return;
        if (previous === "staff" && memberships.length === 0) {
          sessionStorage.removeItem(sessionModeKey);
          return;
        }
        activate(previous, previous === "staff" ? memberships : []);
      })
      .catch(() => { if (active) sessionStorage.removeItem(sessionModeKey); })
      .finally(() => { if (active) setRestoring(false); });
    return () => { active = false; };
  }, [activate]);

  function switchMode(next: EntryMode) {
    setMode(next);
    setError("");
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const credentials = { email: email.trim(), password: String(data.get("password")) };
    setBusy(true);
    setError("");
    let created = false;
    try {
      if (mode === "register") {
        await api("register", { method: "POST", body: credentials });
        created = true;
      }
      const next = mode === "staff" ? "staff" : "customer";
      await api("session", { method: "POST", body: credentials });
      const memberships = next === "staff" ? await api<Organization[]>("organizations") : [];
      if (next === "staff" && memberships.length === 0) {
        throw new Error(t("This account has no staff workspace membership.", "هذا الحساب ليس عضواً في مساحة عمل للموظفين."));
      }
      sessionStorage.setItem(sessionModeKey, next);
      activate(next, memberships);
    } catch (failure) {
      if (created) {
        setMode("customer");
        setError(t("Your account was created. Sign in with the same email and password.", "تم إنشاء حسابك. سجّل الدخول بالبريد الإلكتروني وكلمة المرور نفسيهما."));
      } else {
        setError(errorMessage(failure));
      }
    } finally {
      setBusy(false);
    }
  }

  async function exit() {
    setBusy(true);
    setError("");
    try {
      if (destination !== "demo") await api("signout", { method: "POST" });
      sessionStorage.removeItem(sessionModeKey);
      setDestination(null);
      setOrganization(null);
      setMode("customer");
      setEmail("");
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  if (destination === "staff" || destination === "demo") {
    return <Workspace organizations={organizations} onExit={exit} busy={busy} error={error} />;
  }

  const heading = mode === "register" ? t("Create your account", "أنشئ حسابك")
    : mode === "staff" ? t("Staff sign in", "تسجيل دخول الموظفين")
    : t("Sign in to ResolveFlow", "سجّل الدخول إلى ResolveFlow");

  return <div className="workspace entry" data-theme={theme} dir={ar ? "rtl" : "ltr"} lang={language}>
    <header className="entry-header">
      <div className="brand"><span><Command size={24} strokeWidth={2.3} /></span><div>ResolveFlow <em>AI</em></div></div>
      <div className="top-actions">
        <button className="icon-button lang" aria-label={t("Use Arabic", "Use English")} onClick={toggleLanguage}><Globe2 size={17} /><span>{ar ? "EN" : "AR"}</span></button>
        <button className="icon-button theme" aria-label={theme === "light" ? "Switch to dark mode" : "Switch to light mode"} onClick={toggleTheme}>{theme === "light" ? <Moon size={17} /> : <Sun size={17} />}</button>
        {destination === "customer" && <button className="button secondary small" onClick={exit} disabled={busy}><LogOut size={15} />{t("Sign out", "تسجيل الخروج")}</button>}
      </div>
    </header>
    {destination === "customer" ? <main className="customer-home">
      <div className="page-heading"><div><h1>{t("Customer portal", "بوابة العملاء")}</h1></div></div>
      {error && <Notice>{error}</Notice>}
      <Directory org={null} customers={false} customerCatalog />
    </main> : <main className="entry-main">
      <section className="panel entry-card">
        <span className="icon-tile mint"><ShieldCheck size={21} /></span>
        <h1>{heading}</h1>
        {mode === "staff" && <p>{t("Sign in with your organization account.", "سجّل الدخول باستخدام حساب مؤسستك.")}</p>}
        {error && <Notice>{error}</Notice>}
        {restoring ? <p role="status">{t("Checking session…", "جارٍ التحقق من الجلسة…")}</p> : <>
          <form className="form" onSubmit={submit} key={mode}>
            <label>{t("Email", "البريد الإلكتروني")}<input type="email" name="email" autoComplete="username" required value={email} onChange={(event) => setEmail(event.target.value)} dir="auto" /></label>
            <label>{t("Password", "كلمة المرور")}<input type="password" name="password" required minLength={mode === "register" ? 12 : 1} maxLength={128} autoComplete={mode === "register" ? "new-password" : "current-password"} aria-describedby={mode === "register" ? "password-hint" : undefined} /></label>
            {mode === "register" && <small id="password-hint">{t("Use at least 12 characters.", "استخدم ١٢ حرفاً على الأقل.")}</small>}
            <button className="button primary" disabled={busy}>{busy ? t("Please wait…", "يرجى الانتظار…") : mode === "register" ? t("Create account", "إنشاء حساب") : t("Sign in", "تسجيل الدخول")}<ArrowRight size={16} /></button>
          </form>
          {mode === "customer" && <p>{t("New to ResolveFlow?", "جديد في ResolveFlow؟")} <button className="entry-link" onClick={() => switchMode("register")} disabled={busy}>{t("Create an account", "أنشئ حساباً")}</button></p>}
          {mode !== "customer" && <button className="entry-link" onClick={() => switchMode("customer")} disabled={busy}>{t("Back to customer sign in", "العودة لتسجيل دخول العملاء")}</button>}
        </>}
      </section>
      {!restoring && <div className="entry-actions">
        {mode !== "staff" && <button className="entry-link" onClick={() => switchMode("staff")} disabled={busy}>{t("Staff sign in", "دخول الموظفين")}</button>}
        <button className="entry-link" onClick={() => activate("demo")} disabled={busy}>{t("Explore demo", "استكشاف العرض التجريبي")}</button>
      </div>}
    </main>}
  </div>;
}

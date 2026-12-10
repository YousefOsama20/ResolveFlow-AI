"use client";

import {
  Activity, ArrowUpRight, BookOpen, Bot, Boxes, ChevronDown, ChevronRight, CircleHelp, Command,
  Database, Gauge, Globe2, Inbox as InboxIcon, LayoutDashboard, LogOut, Menu, MessagesSquare,
  Moon, Search, ShieldCheck, Sparkles, Sun, Ticket as TicketIcon, Users, X,
} from "lucide-react";
import { useState } from "react";
import { Chat } from "@/components/chat";
import { Approvals, Directory, Inbox, Knowledge, Tickets } from "@/components/operations";
import { Overview } from "@/components/overview";
import { Notice } from "@/components/ui";
import { useWorkspace, type Organization, type Screen } from "@/lib/workspace";

const navigation = [
  { label: "Workspace", ar: "مساحة العمل", items: [
    { name: "Overview", ar: "نظرة عامة", icon: LayoutDashboard },
    { name: "Inbox", ar: "صندوق الوارد", icon: InboxIcon },
    { name: "Chat", ar: "المحادثة", icon: MessagesSquare },
    { name: "Tickets", ar: "التذاكر", icon: TicketIcon },
    { name: "Approvals", ar: "الموافقات", icon: ShieldCheck },
  ] },
  { label: "Intelligence", ar: "الذكاء", items: [
    { name: "Knowledge Base", ar: "قاعدة المعرفة", icon: BookOpen },
    { name: "Retrieval Playground", ar: "اختبار الاسترجاع", icon: Search },
    { name: "Agent Playground", ar: "اختبار المساعد", icon: Bot },
  ] },
  { label: "Business", ar: "الأعمال", items: [
    { name: "Customers", ar: "العملاء", icon: Users },
    { name: "Products", ar: "المنتجات", icon: Boxes },
  ] },
] as const;

export function Workspace({ organizations, onExit, busy, error }: {
  organizations: Organization[]; onExit: () => void; busy: boolean; error: string;
}) {
  const { screen, theme, language, organization, setScreen, toggleTheme, toggleLanguage, setOrganization } = useWorkspace();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [sessionOpen, setSessionOpen] = useState(false);
  const ar = language === "ar";
  const org = organization?.id ?? null;
  const live = Boolean(org);
  const canWrite = organization?.role !== "viewer";
  const screenLabel = navigation.flatMap((group) => [...group.items]).find((item) => item.name === screen)?.ar;
  const readableScreen = ar ? screenLabel : screen;

  function navigate(next: Screen) {
    setScreen(next);
    setMobileOpen(false);
  }

  return <div className="workspace" lang={language} dir={ar ? "rtl" : "ltr"} data-theme={theme}>
    <aside className={`sidebar ${mobileOpen ? "mobile-open" : ""}`}>
      <div className="brand"><span><Command size={24} strokeWidth={2.3} /></span><div>ResolveFlow <em>AI</em></div><button className="icon-button close-nav" aria-label="Close navigation" onClick={() => setMobileOpen(false)}><X size={19} /></button></div>
      <button className="workspace-switch" onClick={() => setSessionOpen(!sessionOpen)} aria-expanded={sessionOpen}><span className="workspace-symbol"><Activity size={17} /></span><span><strong>{organization?.name ?? (ar ? "مساحة المتجر" : "Retail workspace")}</strong><small>{organization?.role ?? (ar ? "عرض توضيحي" : "Demo organization")}</small></span><ChevronDown size={15} /></button>
      <nav aria-label={ar ? "التنقل الرئيسي" : "Main navigation"}>{navigation.map((group) => <div className="nav-group" key={group.label}><p>{ar ? group.ar : group.label}</p>
        {group.items.filter((item) => canWrite || item.name !== "Agent Playground").map(({ name, ar: label, icon: Icon }) => <button key={name} className={screen === name ? "nav-item current" : "nav-item"} aria-current={screen === name ? "page" : undefined} onClick={() => navigate(name)}><Icon size={17} />{ar ? label : name}</button>)}</div>)}</nav>
      <div className="sidebar-bottom"><div className="system"><span><i />{live ? "Live connection" : "Demo mode"}</span><span title="Workspace mode"><Gauge size={15} /></span></div>
      <div className="profile"><span className="profile-avatar">{live ? organization?.name.slice(0, 2).toUpperCase() : "RF"}</span><div><strong>{live ? organization?.name : "ResolveFlow team"}</strong><small>{live ? organization?.role : "Demo workspace"}</small></div><button className="icon-button" title="Workspace connection" aria-label="Workspace connection" onClick={() => setSessionOpen(!sessionOpen)}><CircleHelp size={17} /></button></div></div>
    </aside>
    <div className="content">
      <header className="topbar"><div className="breadcrumb"><button className="icon-button menu" aria-label="Open navigation" onClick={() => setMobileOpen(!mobileOpen)}><Menu size={21} /></button><span>{ar ? "مساحة العمل" : "Workspace"}</span><ChevronRight size={13} /><strong>{readableScreen}</strong></div>
        <div className="top-actions"><span className={`mode ${live ? "live" : ""}`}><i />{live ? "Live data" : ar ? "بيانات تجريبية" : "Demo data"}</span><button className="icon-button lang" aria-label={ar ? "Use English" : "Use Arabic"} title={ar ? "Use English" : "Use Arabic"} onClick={toggleLanguage}><Globe2 size={16} /><span>{ar ? "EN" : "AR"}</span></button>
          <button className="icon-button theme" aria-label={theme === "light" ? "Switch to dark mode" : "Switch to light mode"} onClick={toggleTheme}>{theme === "light" ? <Moon size={17} /> : <Sun size={17} />}</button>
          <button className="button secondary small" onClick={() => live ? setSessionOpen(!sessionOpen) : onExit()}><Database size={15} />{live ? "Workspace" : "Exit demo"}<ArrowUpRight size={13} /></button>
        </div>
      </header>
      {sessionOpen && <section className="session panel" aria-label="Workspace settings"><div className="panel-title"><div><h2>Workspace settings</h2></div><button className="icon-button" aria-label="Close settings" onClick={() => setSessionOpen(false)}><X size={17} /></button></div>
        {error && <Notice>{error}</Notice>}
        <div className="form">{live && <label>Organization<select value={org ?? ""} onChange={(event) => { const selected = organizations.find((item) => item.id === event.target.value); if (selected) { setOrganization(selected); setScreen("Overview"); } }}>{organizations.map((item) => <option key={item.id} value={item.id}>{item.name} ({item.role})</option>)}</select></label>}<button className="button secondary" onClick={onExit} disabled={busy}><LogOut size={16} />{live ? "Sign out" : "Exit demo"}</button></div>
      </section>}
      <main key={`${org ?? "demo"}:${screen}`}>
        {screen === "Overview" && <Overview live={live} />}
        {screen === "Inbox" && <Inbox org={org} canWrite={canWrite} />}
        {screen === "Chat" && <Chat org={null} playground={false} />}
        {screen === "Tickets" && <Tickets org={org} canWrite={canWrite} />}
        {screen === "Approvals" && <Approvals live={live} />}
        {screen === "Knowledge Base" && <Knowledge org={org} playground={false} />}
        {screen === "Retrieval Playground" && <Knowledge org={org} playground />}
        {screen === "Agent Playground" && canWrite && <Chat org={org} playground />}
        {(screen === "Customers" || screen === "Products") && <Directory org={org} customers={screen === "Customers"} />}
      </main>
      <footer><Sparkles size={14} /> ResolveFlow AI <span>·</span> Retail support workspace</footer>
    </div>
  </div>;
}

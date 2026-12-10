import { ArrowUpRight, Inbox, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";
import { statusLabel } from "@/lib/workspace";

export function Status({ value }: { value: string }) {
  return <span className={`status status-${value.toLowerCase()}`}><i />{statusLabel(value)}</span>;
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="empty"><span className="empty-icon"><Inbox size={22} /></span><strong>{title}</strong>{children && <div>{children}</div>}</div>;
}

export function Notice({ children }: { children: ReactNode }) {
  return <div role="alert" className="notice"><TriangleAlert size={16} />{children}</div>;
}

export function PanelTitle({ title, detail, children }: { title: string; detail?: string; children?: ReactNode }) {
  return <div className="panel-title"><div><h2>{title}</h2>{detail && <p>{detail}</p>}</div>{children}</div>;
}

export function SourceLink({ url }: { url: string }) {
  if (!/^https?:\/\//i.test(url)) return null;
  return <a href={url} target="_blank" rel="noreferrer" className="source-link">Open source <ArrowUpRight size={14} /></a>;
}

import { create } from "zustand";

export const screens = [
  "Overview", "Inbox", "Chat", "Tickets", "Approvals", "Knowledge Base",
  "Retrieval Playground", "Agent Playground", "Customers", "Products",
] as const;

export type Screen = typeof screens[number];
export type Role = "owner" | "admin" | "agent" | "viewer";
export type Organization = { id: string; name: string; role: Role };
export type Conversation = {
  id: string; subject: string; status: string; created_at: string;
  customer_id?: string | null; assigned_to?: string | null; handoff_reason?: string | null;
};
export type Ticket = {
  id: string; subject: string; description: string; status: string; conversation_id?: string | null;
};
export type Evidence = {
  id: string; title: string; body: string; section: string; source_url: string; score: number;
};
export type OrderEvidence = { order_id: string; status: string; tracking_ids: string[] };
export type AgentResult = {
  response: string; status: string; intent: string | null; citations: Evidence[]; order_evidence: OrderEvidence[];
};
export type ChatTurn = {
  id: string; message: string; result: AgentResult;
};

type Workspace = {
  screen: Screen;
  theme: "light" | "dark";
  language: "en" | "ar";
  organization: Organization | null;
  setScreen: (screen: Screen) => void;
  toggleTheme: () => void;
  toggleLanguage: () => void;
  setOrganization: (organization: Organization | null) => void;
};

export const useWorkspace = create<Workspace>((set) => ({
  screen: "Overview",
  theme: "light",
  language: "en",
  organization: null,
  setScreen: (screen) => set({ screen }),
  toggleTheme: () => set(({ theme }) => ({ theme: theme === "light" ? "dark" : "light" })),
  toggleLanguage: () => set(({ language }) => ({ language: language === "en" ? "ar" : "en" })),
  setOrganization: (organization) => set({ organization }),
}));

export async function api<T>(path: string, options: { organization?: string; method?: string; body?: unknown } = {}): Promise<T> {
  const headers = new Headers();
  if (options.organization) headers.set("X-Organization-ID", options.organization);
  if (options.body !== undefined) headers.set("Content-Type", "application/json");
  const response = await fetch(`/api/workspace/${path}`, {
    method: options.method ?? "GET", headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  const payload = response.status === 204 ? null : await response.json();
  if (!response.ok) {
    const message: unknown = payload?.error?.message;
    throw new Error(typeof message === "string" ? message : "The workspace request failed");
  }
  return payload as T;
}

export function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong";
}

export function statusLabel(value: string) {
  return value.toLowerCase().replaceAll("_", " ").replace(/^./, (initial) => initial.toUpperCase());
}

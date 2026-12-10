import { ArrowRight, BookOpen, Check, Headset, Plus, Search, ShieldCheck } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { conversations as examples, samplePolicy, tickets as examplesTickets } from "@/lib/demo";
import { api, errorMessage, statusLabel, type AgentResult, type Conversation, type Evidence, type Ticket } from "@/lib/workspace";
import { Empty, Notice, PanelTitle, SourceLink, Status } from "@/components/ui";

export function Inbox({ org, canWrite }: { org: string | null; canWrite: boolean }) {
  const [items, setItems] = useState<Conversation[]>(org ? [] : examples);
  const [selected, setSelected] = useState<Conversation | null>(null);
  const [query, setQuery] = useState("");
  const [summary, setSummary] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(Boolean(org));
  const [messages, setMessages] = useState<{ id: string; body: string }[]>([]);
  const [agentTurns, setAgentTurns] = useState<{ customer_message: string; result: AgentResult }[]>([]);
  useEffect(() => {
    if (!org) return;
    let active = true;
    api<Conversation[]>("conversations?limit=100", { organization: org })
      .then((value) => { if (active) setItems(value); })
      .catch((failure) => { if (active) setError(errorMessage(failure)); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [org]);

  async function select(item: Conversation) {
    setSelected(item);
    setError("");
    setSummary("");
    setMessages([]);
    setAgentTurns([]);
    setReason("");
    if (!org) {
      setSummary(`Customer statement: ${item.subject}\nVerified evidence: No live evidence in the demo.\nNext step: Review the customer request.`);
      return;
    }
    setBusy(true);
    try {
      const [result, transcript, turns] = await Promise.all([
        canWrite ? api<{ body: string | null }>(`conversations/${item.id}/summary`, { organization: org }) : null,
        api<{ id: string; body: string }[]>(`conversations/${item.id}/messages`, { organization: org }),
        canWrite ? api<{ customer_message: string; result: AgentResult }[]>(`conversations/${item.id}/agent-turns`, { organization: org }) : [],
      ]);
      setSummary(result?.body ?? "");
      setMessages(transcript);
      setAgentTurns(turns);
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function transition(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected) return;
    const resume = selected.status === "HUMAN_ASSIGNED";
    setBusy(true);
    setError("");
    try {
      let updated = { ...selected, status: resume ? "ACTIVE" : "HUMAN_ASSIGNED" };
      if (org) {
        updated = resume
          ? await api<Conversation>(`conversations/${selected.id}/resume`, { organization: org, method: "POST" })
          : (await api<{ conversation: Conversation }>(`conversations/${selected.id}/handoff`, {
              organization: org, method: "POST", body: { reason },
            })).conversation;
      }
      setSelected(updated);
      setItems((current) => current.map((item) => item.id === updated.id ? updated : item));
      setReason("");
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  const visible = items.filter((item) => [item.subject, item.id, item.status].join(" ").toLowerCase().includes(query.toLowerCase()));
  return <><PageTitle title="Inbox" detail="Review conversations and manage human handoff." />
    {error && <Notice>{error}</Notice>}
    <div className="split">
      <section className="panel"><PanelTitle title="Conversations" detail={`${visible.length} conversations`} />
        <label className="search"><Search size={16} /><input placeholder="Search conversations" aria-label="Search conversations" value={query} onChange={(event) => setQuery(event.target.value)} /></label>
        {busy && items.length === 0 ? <p role="status">Loading conversations…</p> : visible.length === 0 ? <Empty title="No conversations found" /> :
        <div className="rows">{visible.map((item) => <button key={item.id} className={selected?.id === item.id ? "row selected" : "row"} disabled={busy} onClick={() => select(item)}><span><strong>{item.subject}</strong><small>{item.id}</small></span><Status value={item.status} /></button>)}</div>}
      </section>
      <section className="panel">{selected ? <><PanelTitle title={selected.subject} detail={selected.id}><Status value={selected.status} /></PanelTitle>
        <h3>Summary</h3><p className="preformatted">{summary || "No summary available."}</p>
        {agentTurns.length > 0 && <><h3>Agent transcript</h3><div className="inbox-transcript">{agentTurns.map((turn, index) => <article key={index}><p dir="auto"><strong>Customer </strong>{turn.customer_message}</p><p dir="auto"><strong>Assistant </strong>{turn.result.response}</p></article>)}</div></>}
        {messages.length > 0 && <><h3>Staff messages</h3>{messages.map((message) => <p key={message.id} dir="auto">{message.body}</p>)}</>}
        {canWrite && ["ACTIVE", "WAITING_FOR_CUSTOMER", "HUMAN_ASSIGNED"].includes(selected.status) &&
          <form className="form" onSubmit={transition}>{selected.status !== "HUMAN_ASSIGNED" && <label>Handoff reason<input required maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} /></label>}
            <button className="button primary" disabled={busy}><Headset size={16} />{selected.status === "HUMAN_ASSIGNED" ? "Resume agent" : "Take over"}</button>
          </form>}
      </> : <Empty title="Select a conversation">The conversation summary and handoff controls appear here.</Empty>}</section>
    </div></>;
}

export function Tickets({ org, canWrite }: { org: string | null; canWrite: boolean }) {
  const [items, setItems] = useState<Ticket[]>(org ? [] : examplesTickets);
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState(Boolean(org));
  const [error, setError] = useState("");
  useEffect(() => {
    if (!org) return;
    let active = true;
    api<Ticket[]>("tickets?limit=100", { organization: org })
      .then((value) => { if (active) setItems(value); })
      .catch((failure) => { if (active) setError(errorMessage(failure)); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [org]);

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const body = { subject: String(data.get("subject")).trim(), description: String(data.get("description")).trim() };
    if (!body.subject || !body.description) return;
    setBusy(true);
    setError("");
    try {
      const ticket = org ? await api<Ticket>("tickets", { organization: org, method: "POST", body })
        : { ...body, id: `demo-${crypto.randomUUID().slice(0, 5)}`, status: "open" };
      setItems((current) => [ticket, ...current]);
      setCreating(false);
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  async function update(ticket: Ticket, status: string) {
    setBusy(true);
    setError("");
    try {
      const updated = org ? await api<Ticket>(`tickets/${ticket.id}`, { organization: org, method: "PATCH", body: { status } })
        : { ...ticket, status };
      setItems((current) => current.map((item) => item.id === ticket.id ? updated : item));
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  return <><PageTitle title="Tickets" detail="Create, review, and update customer support tickets.">
    {canWrite && <button className="button primary" onClick={() => setCreating(!creating)}><Plus size={16} />{creating ? "Close form" : "New ticket"}</button>}
    </PageTitle>
    {error && <Notice>{error}</Notice>}
    {creating && <form className="form panel" onSubmit={create}><PanelTitle title="New support ticket" />
      <label>Subject<input name="subject" required maxLength={200} /></label>
      <label>Description<textarea name="description" required maxLength={10000} /></label>
      <button className="button primary" disabled={busy}>Create ticket</button>
    </form>}
    <section className="panel ticket-panel"><PanelTitle title="Support queue" detail={`${items.length} tickets`} />
    {busy && items.length === 0 ? <p role="status">Loading tickets…</p> : items.length === 0 ? <Empty title="No tickets yet" /> :
      <div className="ticket-list">{items.map((ticket) => <article key={ticket.id}><div><span className="eyebrow">{ticket.id}</span><h3>{ticket.subject}</h3><p>{ticket.description}</p></div>
        {canWrite ? <select aria-label={`Status for ${ticket.subject}`} disabled={busy} value={ticket.status} onChange={(event) => update(ticket, event.target.value)}>{["open", "pending", "resolved", "closed"].map((status) => <option key={status} value={status}>{statusLabel(status)}</option>)}</select> : <Status value={ticket.status} />}</article>)}</div>}
    </section></>;
}

export function Approvals({ live }: { live: boolean }) {
  return <><PageTitle title="Approvals" detail="Review sensitive actions before execution." />
    <section className="panel"><PanelTitle title="Approval queue"><ShieldCheck size={21} /></PanelTitle>
      {live ? <Empty title="Approval service unavailable">Employee approval routes are pending in Phase 6.</Empty>
        : <div className="ticket-list"><article><div><span className="eyebrow">Example approval · RF-1041</span><h3>Return a damaged headset</h3><p>Youssef Hassan requested a return for a headset damaged on arrival.</p></div><Status value="WAITING_FOR_APPROVAL" /></article></div>}
    </section></>;
}

export function Knowledge({ org, playground }: { org: string | null; playground: boolean }) {
  const [hits, setHits] = useState<Evidence[] | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const query = String(data.get("query")).trim();
    if (!query) return;
    setHits(null);
    setBusy(true);
    setError("");
    try {
      if (!org) {
        setHits(data.get("kind") === "catalog" ? [] : [samplePolicy]);
      } else {
        const response = await api<{ hits: Evidence[]; insufficient_evidence: boolean }>(`knowledge/${data.get("kind")}/search`, {
          organization: org, method: "POST", body: { query, limit: 5, mode: data.get("mode") },
        });
        setHits(response.insufficient_evidence ? [] : response.hits);
      }
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  return <><PageTitle title={playground ? "Retrieval Playground" : "Knowledge Base"} detail={playground ? "Compare keyword, semantic, and hybrid evidence retrieval." : "Inspect retail policy and historical product evidence."} />
    {!playground && <section className="panel indexing"><PanelTitle title="Indexing status" detail={org ? "Live indexing totals are not available through the API." : "Illustrative demo indexing figures"}><BookOpen size={20} /></PanelTitle>
    {!org && <><div className="index-metrics">{[["Documents", "12"], ["Evidence chunks", "1,248"], ["Indexed", "1,230"], ["Pending", "18"]].map(([label, value]) => <div key={label}><span>{label}</span><strong>{value}</strong></div>)}</div>
      <div className="coverage"><span><Check size={15} /> Embedding coverage</span><strong>98.6%</strong></div><progress value={98.6} max={100} aria-label="Embedding coverage" /><p>multilingual-e5-small</p></>}
    </section>}
    <form className="panel form" onSubmit={search}><PanelTitle title="Search evidence" /><label>Query<input name="query" required maxLength={500} placeholder="How do returns work?" /></label>
      <div className="form-row"><label>Source<select name="kind"><option value="policies">Business policies</option><option value="catalog">Historical catalog</option></select></label>
      <label>Search method<select name="mode"><option value="hybrid">Hybrid</option><option value="keyword">Keyword</option><option value="semantic">Semantic</option></select></label></div>
      <button className="button primary" disabled={busy}><Search size={16} />{busy ? "Searching…" : "Search evidence"}</button>
    </form>
    {error && <Notice>{error}</Notice>}
    {hits && <section className="panel result-panel"><PanelTitle title="Retrieved evidence" />{hits.length === 0 ? <Empty title="Insufficient evidence" /> : hits.map((hit) => <article className="evidence" key={hit.id}><h3>{hit.title}</h3><span>{hit.section} · {hit.score.toFixed(3)}</span><p>{hit.body}</p><SourceLink url={hit.source_url} /></article>)}</section>}
  </>;
}

export function PageTitle({ title, detail, children }: { title: string; detail?: string; children?: React.ReactNode }) {
  return <div className="page-heading"><div><h1>{title}</h1>{detail && <p>{detail}</p>}</div>{children}</div>;
}

type DirectoryItem = {
  id: string;
  title?: string | null;
  name?: { first_name?: string; last_name?: string };
  email?: string;
};

export function Directory({ org, customers, customerCatalog = false }: { org: string | null; customers: boolean; customerCatalog?: boolean }) {
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<{ query: string; items: DirectoryItem[] } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const term = query.trim();
    if (busy || (!org && !customerCatalog) || (!customers && !term)) return;
    setError("");
    setResult(null);
    setBusy(true);
    try {
      const path = customers ? "customers?limit=50" : `catalog/search?q=${encodeURIComponent(term)}&limit=12`;
      const items = await api<DirectoryItem[]>(path, { organization: org ?? undefined });
      setResult({ query: term, items });
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return <><PageTitle title={customers ? "Customers" : "Products"} detail={customers ? "Browse customers in your organization." : "Search the historical product catalog."} />
    <section className="panel">
      {org || customerCatalog ? <form className="form" onSubmit={search}>
        {!customers && <label>Product query<input required maxLength={200} value={query} onChange={(event) => setQuery(event.target.value)} /></label>}
        <button className="button primary" disabled={busy || (!customers && !query.trim())}>{busy ? (customers ? "Loading customers…" : "Searching…") : (customers ? "Load customers" : "Search products")}<ArrowRight size={16} /></button>
      </form> : <Empty title="Connect a live workspace">Sign in to browse actual records.</Empty>}
      {error && <Notice>{error}</Notice>}
      <div className="directory-status" role="status">
        {busy && <p>{customers ? "Loading the customer directory…" : "Searching the product catalog…"}</p>}
        {result && (result.items.length === 0
          ? customers ? <Empty title="No customers found" /> : <Empty title={`No products found for “${result.query}”`}>Check the spelling or try a shorter search.</Empty>
          : <p>{customers ? `Showing ${result.items.length} customer records` : `Showing ${result.items.length} results for “${result.query}”`}</p>)}
      </div>
      {result && result.items.length > 0 && <div className="ticket-list">{result.items.map((item) => <article key={item.id}><div><h3>{(item.title ?? [item.name?.first_name, item.name?.last_name].filter(Boolean).join(" ")) || item.id}</h3><p>{item.email ?? item.id}</p></div></article>)}</div>}
    </section></>;
}

import { ArrowUp, Bot, Headset, Laptop, MessagesSquare, Package, RotateCcw, Sparkles } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { answerDemo, products } from "@/lib/demo";
import { api, errorMessage, statusLabel, useWorkspace, type AgentResult, type ChatTurn, type Conversation } from "@/lib/workspace";
import { PageTitle } from "@/components/operations";
import { Notice, SourceLink, Status } from "@/components/ui";

export function Chat({ org, playground }: { org: string | null; playground: boolean }) {
  const ar = useWorkspace((state) => state.language === "ar");
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [message, setMessage] = useState("");
  const [conversationId, setConversationId] = useState("");
  const [available, setAvailable] = useState<Conversation[]>([]);
  const [paused, setPaused] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [compare, setCompare] = useState(false);
  const [returnForm, setReturnForm] = useState(false);
  const [returnConfirmed, setReturnConfirmed] = useState(false);
  const [returnOrder, setReturnOrder] = useState("");

  useEffect(() => {
    if (!org) return;
    let active = true;
    api<Conversation[]>("conversations?limit=100", { organization: org })
      .then((items) => { if (active) setAvailable(items); })
      .catch((failure) => { if (active) setError(errorMessage(failure)); });
    return () => { active = false; };
  }, [org]);

  async function openConversation(id: string) {
    if (!org || !id) return;
    setBusy(true);
    setError("");
    try {
      const history = await api<{ customer_message: string; result: AgentResult }[]>(`conversations/${id}/agent-turns`, {
        organization: org,
      });
      setConversationId(id);
      setTurns(history.reverse().map((turn) => ({
        id: crypto.randomUUID(), message: turn.customer_message, result: turn.result,
      })));
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  const prompts = [
    { icon: Package, label: ar ? "تتبع طلبي" : "Track an order", message: ar ? "أين الطلب الخاص بي؟" : "Where is my order?" },
    { icon: RotateCcw, label: ar ? "سياسة الإرجاع" : "Review returns", message: ar ? "كيف يمكنني إرجاع منتج؟" : "How do I return an item?" },
    { icon: Laptop, label: ar ? "مقارنة أجهزة" : "Compare laptops", message: ar ? "أحتاج إلى لابتوب للبرمجة" : "I need a laptop for programming with 16 GB RAM." },
  ];

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = message.trim();
    if (!text || busy || paused) return;
    setBusy(true);
    setError("");
    try {
      let result: AgentResult;
      if (org) {
        let id = conversationId;
        if (!id) {
          const created = await api<Conversation>("conversations", {
            organization: org, method: "POST", body: { subject: [...text].slice(0, 100).join("") },
          });
          id = created.id;
          setAvailable((items) => [created, ...items]);
          setConversationId(id);
        }
        result = await api<AgentResult>("agents/execute", {
          organization: org, method: "POST", body: { conversation_id: id, message: text },
        });
      } else {
        result = answerDemo(text);
      }
      setTurns((history) => [...history, { id: crypto.randomUUID(), message: text, result }]);
      setMessage("");
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(false); }
  }

  function reset() {
    setTurns([]);
    setConversationId("");
    setPaused(false);
    setMessage("");
    setError("");
    setCompare(false);
    setReturnForm(false);
    setReturnOrder("");
    setReturnConfirmed(false);
  }

  return <>
    <PageTitle title={playground ? "Agent Playground" : ar ? "محادثة الدعم" : "Customer chat"} detail={org
      ? "Test the live support agent with a new organization conversation."
      : ar ? "جرّب تجربة دعم المتجر باللغة العربية." : "Preview the retail support experience with sample data."}>
      <button className="button secondary" onClick={reset} disabled={busy}><RotateCcw size={15} />{ar ? "محادثة جديدة" : "New chat"}</button>
    </PageTitle>
    <section className="panel chat">
      <div className="chat-header"><span className="icon-tile mint"><Bot size={21} /></span><div><strong>{ar ? "مساعد تسوّق" : "Retail assistant"}</strong><span><i />{org ? "Connected to FastAPI" : ar ? "عرض توضيحي" : "Interactive demo"}</span></div>
      {!org && <button className="button secondary small" disabled={busy || paused} onClick={() => setPaused(true)}><Headset size={16} />{ar ? "طلب موظف" : "Request a human"}</button>}</div>
      {org && <div className="chat-select form"><label>Conversation<select value={conversationId} disabled={busy} onChange={(event) => event.target.value ? openConversation(event.target.value) : reset()}>
        <option value="">Start a new conversation</option>{available.map((item) => <option key={item.id} value={item.id}>{item.subject}</option>)}
      </select></label></div>}
      <div className="thread" role="log" aria-label={ar ? "سجل المحادثة" : "Conversation history"}>
        {turns.length === 0 && <div className="chat-empty"><span className="empty-icon"><Sparkles size={25} /></span><h2>{ar ? "كيف يمكنني مساعدتك؟" : "How can I help?"}</h2>
          <div className="prompts">{prompts.map(({ icon: Icon, label, message: prompt }) => <button key={label} className="button secondary" onClick={() => setMessage(prompt)} disabled={paused}><Icon size={16} />{label}</button>)}</div>
        </div>}
        {turns.map((turn) => <div className="turn" key={turn.id}><p className="bubble customer" dir="auto">{turn.message}</p>
          <div className="assistant"><span className="icon-tile mint"><Bot size={16} /></span><div className="answer"><p className="bubble reply" dir="auto">{turn.result.response}</p>
          {playground && <div className="agent-meta"><Status value={turn.result.status} />{turn.result.intent && <span>{statusLabel(turn.result.intent)}</span>}</div>}
          {turn.result.order_evidence.map((order) => <div className="order-card" key={order.order_id}><Package size={18} /><div><strong>{order.order_id}</strong><p>{order.tracking_ids.join(", ")}</p></div><Status value={order.status} /></div>)}
          {turn.result.citations.map((hit) => <div className="citation" key={hit.id}>{hit.section} <SourceLink url={hit.source_url} /></div>)}
          {!org && turn.result.intent === "PRODUCT_RECOMMENDATION" && <><div className="products">{products.map((product) => <div className="product" key={product.id}><Laptop size={22} /><strong>{product.title}</strong><span>{product.details}</span>{compare && <span>{product.category}</span>}</div>)}</div><button className="button secondary small" onClick={() => setCompare(!compare)}>{compare ? "Hide comparison" : "Show comparison"}</button></>}
          {!org && turn.result.intent === "RETURN_REQUEST" && <button className="button secondary small" onClick={() => { setReturnForm(true); setReturnConfirmed(false); }}>Open sample return form</button>}
          </div></div></div>)}
        {busy && <p className="pending" role="status"><span />{ar ? "جارٍ إعداد الرد…" : "Waiting for the agent…"}</p>}
        {paused && <p className="pending" role="status">{ar ? "تم إيقاف المساعد في العرض التجريبي." : "Demo handoff requested. The assistant is paused."}</p>}
      </div>
      {returnForm && !paused && <form className="form sample-return" onSubmit={(event) => { event.preventDefault(); setReturnConfirmed(true); setReturnForm(false); }}>
        <label>Example order ID<input required value={returnOrder} onChange={(event) => setReturnOrder(event.target.value)} /></label>
        <label>Item or reason<input required /></label><label className="check"><input required type="checkbox" />Confirm this sample return</label><button className="button primary">Confirm sample return</button>
      </form>}
      {returnConfirmed && <p className="return-status" role="status">Sample return confirmed for {returnOrder}.</p>}
      {error && <Notice>{error}</Notice>}
      <form className="composer" onSubmit={submit}><label className="sr-only" htmlFor="chat-message">{ar ? "رسالتك" : "Your message"}</label>
        <input id="chat-message" placeholder={ar ? "اكتب رسالتك…" : "Type your message…"} value={message} maxLength={8000} onChange={(event) => setMessage(event.target.value)} disabled={paused || busy} dir="auto" />
        <button className="button primary send" aria-label={ar ? "إرسال" : "Send message"} disabled={!message.trim() || busy || paused}><ArrowUp size={19} /></button>
      </form>
      <div className="chat-footer"><MessagesSquare size={14} />{org ? "Replies appear when the agent completes the request." : ar ? "رسائل توضيحية باستخدام بيانات عينة." : "Preview conversations use illustrative responses."}</div>
    </section>
  </>;
}

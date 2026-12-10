import {
  Activity, ArrowDownRight, ArrowLeft, ArrowRight, ArrowUpRight, CalendarDays, ChevronDown,
  CircleCheck, Clock3, Headset, MessagesSquare, Sparkles,
} from "lucide-react";
import { useState } from "react";
import { conversations } from "@/lib/demo";
import { useWorkspace } from "@/lib/workspace";
import { Empty, PanelTitle, Status } from "@/components/ui";

const weeks = [
  { label: "Mon", ai: 122, human: 28, pending: 10 },
  { label: "Tue", ai: 137, human: 32, pending: 10 },
  { label: "Wed", ai: 150, human: 37, pending: 11 },
  { label: "Thu", ai: 134, human: 31, pending: 11 },
  { label: "Fri", ai: 172, human: 41, pending: 13 },
  { label: "Sat", ai: 141, human: 34, pending: 11 },
  { label: "Sun", ai: 120, human: 28, pending: 11 },
];
const directions = { en: ArrowRight, ar: ArrowLeft };

export function Overview({ live }: { live: boolean }) {
  const setScreen = useWorkspace((s) => s.setScreen);
  const language = useWorkspace((s) => s.language);
  const [period, setPeriod] = useState("last");
  const Direction = directions[language];
  const previous = period === "previous";
  const scales = previous ? { ai: 828 / 976, human: 229 / 231, pending: 81 / 77 } : { ai: 1, human: 1, pending: 1 };
  const totals = (day: typeof weeks[number]) => Math.round(
    day.ai * scales.ai + day.human * scales.human + day.pending * scales.pending,
  );

  const metrics = [
    { label: "Total conversations", icon: MessagesSquare, value: previous ? "1,138" : "1,284", change: "12.8%", color: "mint" },
    { label: "AI resolution rate", icon: Sparkles, value: previous ? "72.8%" : "76.0%", change: "3.2 pts", color: "lavender" },
    { label: "Human escalation", icon: Headset, value: previous ? "20.1%" : "18.0%", change: "2.1 pts", color: "peach", down: true },
    { label: "Tool success rate", icon: Activity, value: previous ? "96.1%" : "97.2%", change: "1.1 pts", color: "sky" },
  ];
  const outcomes = [
    { label: "AI resolved", value: previous ? "72.8%" : "76.0%", color: "var(--chart-green)" },
    { label: "Human handoff", value: previous ? "20.1%" : "18.0%", color: "var(--chart-purple)" },
    { label: "Pending", value: previous ? "7.1%" : "6.0%", color: "var(--chart-pale)" },
  ];
  const donut = previous
    ? "conic-gradient(var(--chart-green) 0 72.8%, var(--chart-purple) 72.8% 92.9%, var(--chart-pale) 92.9% 100%)"
    : "conic-gradient(var(--chart-green) 0 76%, var(--chart-purple) 76% 94%, var(--chart-pale) 94% 100%)";

  return <>
    <section className="page-heading">
      <div><h1>{language === "ar" ? "نظرة عامة على العمليات" : "Operations overview"}</h1><p>{language === "ar" ? "تابع أداء دعم العملاء والمحادثات." : "Track support conversations, agent outcomes, and operational health."}</p></div>
      {!live && <label className="period"><CalendarDays size={16} /><select aria-label="Date range" value={period} onChange={(event) => setPeriod(event.target.value)}><option value="last">Last 7 days</option><option value="previous">Previous 7 days</option></select><ChevronDown size={14} /></label>}
    </section>
    {live ? <section className="panel"><Empty title="Live analytics are unavailable">Open the inbox to review current conversations.<br /><button className="button secondary" onClick={() => setScreen("Inbox")}>Open inbox <Direction size={15} /></button></Empty></section> : <>
      <div className="metrics">
        {metrics.map(({ label, icon: Icon, value, change, color, down }) => {
          const Trend = down ? ArrowDownRight : ArrowUpRight;
          return <section className="metric" key={label}><span className={`icon-tile ${color}`}><Icon size={17} /></span><span className="metric-label">{label}</span><strong>{value}</strong>{!previous && <div><span className="trend"><Trend size={13} />{change}</span><span className="metric-caption">vs. prior period</span></div>}</section>;
        })}
      </div>
      <div className="charts">
        <section className="panel volume">
          <PanelTitle title="Conversation volume" detail="Daily conversations by outcome"><span className="chart-date">{previous ? "Nov 24 – 30" : "Dec 1 – 7"}</span></PanelTitle>
          <div className="chart" role="img" aria-label={weeks.map((day) => `${day.label}: ${totals(day)} conversations`).join(", ")}>
            <div className="axis" aria-hidden="true">{[240, 180, 120, 60, 0].map((n) => <span key={n}>{n}</span>)}</div>
            <div className="plot">
              <div className="grid-lines" aria-hidden="true">{Array.from({ length: 5 }, (_, index) => <i key={index} />)}</div>
              {weeks.map((day) => <div className="day" key={day.label}><div className="stack" title={`${day.label}: ${totals(day)}`}>{([["ai", day.ai], ["human", day.human], ["pending", day.pending]] as const).map(([key, value]) => <span className={key} key={key} style={{ height: `${value * scales[key] * 100 / 240}%` }} />)}</div><span>{day.label}</span></div>)}
            </div>
          </div>
          <div className="legend">{outcomes.map((item) => <span key={item.label}><i style={{ background: item.color }} />{item.label}</span>)}</div>
        </section>
        <section className="panel outcomes">
          <PanelTitle title="Conversation outcomes" detail="Share of conversations by status" />
          <div className="donut" role="img" aria-label={outcomes.map((item) => `${item.label}: ${item.value}`).join(", ")} style={{ background: donut }}>
            <div><strong>{previous ? "1,138" : "1,284"}</strong><span>Total conversations</span></div>
          </div>
          <div className="outcome-list">{outcomes.map((item) => <div key={item.label}><span><i style={{ background: item.color }} />{item.label}</span><strong>{item.value}</strong></div>)}</div>
        </section>
      </div>
      <section className="panel recent">
        <PanelTitle title="Recent conversations" detail="Latest activity across your support workspace"><button className="button secondary small" onClick={() => setScreen("Inbox")}>View inbox <Direction size={15} /></button></PanelTitle>
        <div className="table-wrap"><table><thead><tr><th>Customer</th><th>Conversation</th><th>Status</th><th>Updated</th></tr></thead><tbody>{conversations.map((item) => <tr key={item.id}><td><span className="person"><span className={`avatar ${item.color}`}>{item.initials}</span>{item.customer}</span></td><td>{item.subject}</td><td><Status value={item.status} /></td><td>{item.time}</td></tr>)}</tbody></table></div>
      </section>
      <div className="footnote"><CircleCheck size={14} /> Illustrative demo figures <span>·</span> <Clock3 size={14} /> Sample reporting period</div>
    </>}
  </>;
}

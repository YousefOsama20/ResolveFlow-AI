import type { AgentResult, Conversation, Evidence, Ticket } from "@/lib/workspace";

export const conversations: (Conversation & { customer: string; initials: string; color: string; time: string })[] = [
  { id: "RF-1042", subject: "Where is my order?", status: "ACTIVE", created_at: "2026-12-10T09:42:00Z", customer: "Olivia Martin", initials: "OM", color: "mint", time: "Just now" },
  { id: "RF-1041", subject: "Return a damaged headset", status: "WAITING_FOR_APPROVAL", created_at: "2026-12-10T09:28:00Z", customer: "Youssef Hassan", initials: "YH", color: "lavender", time: "12 min ago" },
  { id: "RF-1040", subject: "Laptop recommendation", status: "RESOLVED", created_at: "2026-12-10T09:15:00Z", customer: "Amelia Chen", initials: "AC", color: "peach", time: "35 min ago" },
  { id: "RF-1039", subject: "Delivery address update", status: "HUMAN_ASSIGNED", created_at: "2026-12-10T08:55:00Z", customer: "Noah Williams", initials: "NW", color: "sky", time: "1 hour ago" },
];

export const tickets: Ticket[] = [
  { id: "TK-218", subject: "Damaged headset", description: "Customer reported damage on arrival and asked about returning the headset.", status: "open", conversation_id: "RF-1041" },
  { id: "TK-217", subject: "Check alternate delivery address", description: "Confirm the address change with the carrier.", status: "pending", conversation_id: "RF-1039" },
  { id: "TK-216", subject: "Missing charging cable", description: "Replacement accessory was sent.", status: "resolved" },
];

export const samplePolicy: Evidence = {
  id: "returns-example", title: "Retail policy", section: "Return delivered items",
  body: "For delivered orders, verify the customer identity and confirm which items the customer wants to return. Review the proposed action with the customer before submitting it.",
  source_url: "", score: 0.92,
};

export const products = [
  { id: "thinkpad-demo", title: "ThinkPad E14", details: "16 GB RAM configuration", category: "Business laptop" },
  { id: "inspiron-demo", title: "Inspiron 15", details: "16 GB RAM configuration", category: "Everyday laptop" },
];

export function answerDemo(message: string): AgentResult {
  if (/return|refund|إرجاع|استرجاع/.test(message.toLowerCase())) {
    return { response: "I can help with the return process. Which delivered order and items would you like to return?", status: "needs_input", intent: "RETURN_REQUEST", citations: [samplePolicy], order_evidence: [] };
  }
  if (/laptop|programming|لابتوب/.test(message.toLowerCase())) {
    return { response: "Here are two example laptops with a 16 GB RAM configuration.", status: "completed", intent: "PRODUCT_RECOMMENDATION", citations: [], order_evidence: [] };
  }
  if (/track|order|delivery|وصل|الطلب|اوردر/.test(message.toLowerCase())) {
    const ar = /[\u0600-\u06ff]/.test(message);
    return {
      response: ar ? "طلبك التجريبي في الطريق. يمكنك متابعة الشحنة باستخدام رقم التتبع أدناه." : "Your example order is in transit. The shipment tracking reference is below.",
      status: "completed", intent: "ORDER_TRACKING", citations: [],
      order_evidence: [{ order_id: "RF-1042", status: "in_transit", tracking_ids: ["RF-DEMO-1042"] }],
    };
  }
  return { response: "I can help with an example order, return policy, or laptop comparison. What would you like to explore?", status: "needs_input", intent: null, citations: [], order_evidence: [] };
}

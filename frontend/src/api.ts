async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
  });
  const text = await res.text();
  let data: any = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { error: { message: text } };
  }
  if (!res.ok) {
    const msg =
      data?.error?.message ||
      data?.detail ||
      `HTTP ${res.status}: Yêu cầu thất bại`;
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data as T;
}

export const api = {
  health: () => request<any>("/api/health"),
  chat: (body: { session_id?: string | null; text?: string | null; quick_reply?: any }) =>
    request<any>("/api/chat", { method: "POST", body: JSON.stringify(body) }),
  getBrief: () => request<any>("/api/brief"),
  patchBriefCriterion: (field: string, value: any, match?: string) =>
    request<any>(`/api/brief/criteria/${field}`, {
      method: "PATCH",
      body: JSON.stringify({ value, match }),
    }),
  confirmBriefCriterion: (field: string) =>
    request<any>(`/api/brief/criteria/${field}/confirm`, { method: "POST" }),
  deleteBriefCriterion: (field: string) =>
    request<any>(`/api/brief/criteria/${field}`, { method: "DELETE" }),
  clearBrief: () => request<any>("/api/brief", { method: "DELETE" }),
  reviseAction: (actionId: string, params: Record<string, any>) =>
    request<any>(`/api/actions/${actionId}`, {
      method: "PATCH",
      body: JSON.stringify({ params }),
    }),
  confirmAction: (actionId: string, confirmation_token: string, params_hash: string) =>
    request<any>(`/api/actions/${actionId}/confirm`, {
      method: "POST",
      body: JSON.stringify({ confirmation_token, params_hash }),
    }),
  cancelAction: (actionId: string) =>
    request<any>(`/api/actions/${actionId}/cancel`, { method: "POST" }),
  getAudit: () => request<any>("/api/audit"),
  getPlans: () => request<any>("/api/plans"),
  getCalls: () => request<any>("/api/logs/calls"),
  exportLogs: () => request<any>("/api/logs/export"),
  getSettings: () => request<any>("/api/settings/llm"),
  putSettings: (body: {
    base_url: string;
    model: string;
    api_key?: string | null;
    secondary_model?: string | null;
    keep_existing_key?: boolean;
  }) => request<any>("/api/settings/llm", { method: "PUT", body: JSON.stringify(body) }),
  deleteKey: () => request<any>("/api/settings/llm/key", { method: "DELETE" }),
  testConnection: () => request<any>("/api/settings/llm/test", { method: "POST" }),
  getListings: () => request<any>("/api/listings"),
  getListingInsights: (listingId: string) =>
    request<any>(`/api/listings/${encodeURIComponent(listingId)}/insights`),
  compareListings: (listingIds: string[]) =>
    request<any>("/api/listings/compare", {
      method: "POST",
      body: JSON.stringify({ listing_ids: listingIds }),
    }),
  quickBookListing: (listingId: string, slot: string, sessionId?: string | null) =>
    request<any>(`/api/listings/${encodeURIComponent(listingId)}/quick-book`, {
      method: "POST",
      body: JSON.stringify({ slot, session_id: sessionId || null }),
    }),
  importListings: (payload: any, mode: "append" | "replace") =>
    request<any>(`/api/admin/listings?mode=${mode}`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  seedListings: () => request<any>("/api/admin/listings/seed", { method: "POST" }),
  newSession: () => request<any>("/api/admin/session/new", { method: "POST" }),
  resetAll: (keepListings = true) =>
    request<any>(`/api/admin/reset?keep_listings=${keepListings}`, { method: "POST" }),
  setRole: (role: "guest" | "renter" | "owner", user_id?: string | null) =>
    request<any>("/api/admin/role", {
      method: "PUT",
      body: JSON.stringify({ role, user_id }),
    }),
  setClock: (now_vn: string | null) =>
    request<any>("/api/admin/clock", { method: "PUT", body: JSON.stringify({ now_vn }) }),
  shiftClock: (days: number, hours = 0) =>
    request<any>("/api/admin/clock/shift", { method: "POST", body: JSON.stringify({ days, hours }) }),
  setTask: (task_id: string) =>
    request<any>("/api/admin/task", { method: "PUT", body: JSON.stringify({ task_id }) }),
  getHistoryUsers: () => request<any>("/api/history/users"),
  getHistoryOverview: (userId?: string) =>
    request<any>(userId ? `/api/history/overview?user_id=${encodeURIComponent(userId)}` : "/api/history/overview"),
  getHistorySession: (sessionId: string) =>
    request<any>(`/api/history/sessions/${encodeURIComponent(sessionId)}`),
  deleteHistorySession: (sessionId: string) =>
    request<any>(`/api/history/sessions/${encodeURIComponent(sessionId)}`, { method: "DELETE" }),
  toggleShortlist: (listingId: string, userId?: string) =>
    request<any>(
      userId
        ? `/api/history/shortlist/${encodeURIComponent(listingId)}?user_id=${encodeURIComponent(userId)}`
        : `/api/history/shortlist/${encodeURIComponent(listingId)}`,
      { method: "POST" }
    ),
  clearSeenHistory: (userId?: string) =>
    request<any>(
      userId ? `/api/history/seen?user_id=${encodeURIComponent(userId)}` : "/api/history/seen",
      { method: "DELETE" }
    ),
  getHistoryScenarios: () => request<any>("/api/history/scenarios"),
  loadHistoryScenario: (scenarioId: string, switchViewer = true) =>
    request<any>(`/api/history/scenarios/${encodeURIComponent(scenarioId)}/load`, {
      method: "POST",
      body: JSON.stringify({ switch_viewer: switchViewer }),
    }),
};

export function formatVnd(n: number | null | undefined): string {
  if (n == null) return "—";
  if (n >= 1_000_000) {
    const m = n / 1_000_000;
    return `${Number.isInteger(m) ? m : m.toFixed(1)} triệu`;
  }
  return `${n.toLocaleString("vi-VN")}đ`;
}

export function formatSlotShort(iso: string): string {
  if (!iso) return "";
  try {
    const d = new Date(iso);
    const days = ["CN", "T2", "T3", "T4", "T5", "T6", "T7"];
    const hh = String(d.getHours()).padStart(2, "0");
    const mm = String(d.getMinutes()).padStart(2, "0");
    const dd = String(d.getDate()).padStart(2, "0");
    const mo = String(d.getMonth() + 1).padStart(2, "0");
    return `${hh}:${mm} (${days[d.getDay()]} ${dd}/${mo})`;
  } catch {
    return iso;
  }
}

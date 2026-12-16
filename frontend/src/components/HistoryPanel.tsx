import React, { useCallback, useEffect, useState } from "react";
import { api, formatSlotShort, formatVnd } from "../api";
import {
  ActiveScenarioGuide,
  HistoryOverview,
  HistoryScenario,
  HistorySessionMessage,
  HistoryUserSummary,
  ListingDTO,
} from "../types";
import {
  IconAlert,
  IconArrowRight,
  IconBolt,
  IconBookmark,
  IconCalendar,
  IconCheck,
  IconClock,
  IconHistory,
  IconMail,
  IconPlay,
  IconPlus,
  IconTrash,
  IconUser,
} from "./Icons";

interface Props {
  refreshSignal: number;
  activeSessionId: string | null;
  onRefreshHealth: () => Promise<void>;
  onResumeSession: (sessionId: string, userId: string) => Promise<void>;
  onLaunchScenarioInChat: (sessionId: string, guide: ActiveScenarioGuide) => void;
  onAskListingInChat: (listingId: string) => void;
  onToast: (msg: string, isError?: boolean) => void;
}

type InnerTab = "sessions" | "listings" | "actions" | "brief_history";

const STAGE_LABELS: Record<string, string> = {
  explore: "Khám phá",
  shortlist: "Shortlist",
  contact: "Liên hệ & Đặt lịch",
  negotiate: "Thương lượng",
  deposit: "Đặt cọc",
};

const PRESET_USER_IDS = ["R001", "R002", "R003", "R004", "R005"];

export const HistoryPanel: React.FC<Props> = ({
  refreshSignal,
  activeSessionId,
  onRefreshHealth,
  onResumeSession,
  onLaunchScenarioInChat,
  onAskListingInChat,
  onToast,
}) => {
  const [users, setUsers] = useState<HistoryUserSummary[]>([]);
  const [scenarios, setScenarios] = useState<HistoryScenario[]>([]);
  const [overview, setOverview] = useState<HistoryOverview | null>(null);
  const [innerTab, setInnerTab] = useState<InnerTab>("sessions");
  const [selectedSessionId, setSelectedSessionId] = useState<string | null>(null);
  const [sessionMessages, setSessionMessages] = useState<HistorySessionMessage[]>([]);
  const [loadingSession, setLoadingSession] = useState(false);
  const [busyScenarioId, setBusyScenarioId] = useState<string | null>(null);
  const [customUserInput, setCustomUserInput] = useState("");
  const [busyAction, setBusyAction] = useState(false);

  const loadAll = useCallback(async () => {
    try {
      const [uRes, sRes, ovRes] = await Promise.all([
        api.getHistoryUsers(),
        api.getHistoryScenarios(),
        api.getHistoryOverview(),
      ]);
      setUsers(uRes.users || []);
      setScenarios(sRes.scenarios || []);
      setOverview(ovRes);
      const sessList = ovRes.sessions || [];
      setSelectedSessionId((prev) => {
        if (prev && sessList.some((s: any) => s.session_id === prev)) return prev;
        return sessList[0]?.session_id || null;
      });
    } catch (e: any) {
      onToast(e.message, true);
    }
  }, [onToast]);

  useEffect(() => {
    loadAll();
  }, [loadAll, refreshSignal]);

  useEffect(() => {
    if (!selectedSessionId) {
      setSessionMessages([]);
      return;
    }
    let cancelled = false;
    setLoadingSession(true);
    api
      .getHistorySession(selectedSessionId)
      .then((res) => {
        if (!cancelled) setSessionMessages(res.messages || []);
      })
      .catch(() => {
        if (!cancelled) setSessionMessages([]);
      })
      .finally(() => {
        if (!cancelled) setLoadingSession(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedSessionId, refreshSignal]);

  const handleSwitchUser = async (uid: string) => {
    const clean = uid.trim();
    if (!clean) return;
    setBusyAction(true);
    try {
      await api.setRole("renter", clean);
      setSelectedSessionId(null);
      await onRefreshHealth();
      await loadAll();
      setCustomUserInput("");
      onToast(`Đã chuyển hồ sơ người thuê sang ${clean}.`);
    } catch (e: any) {
      onToast(e.message, true);
    } finally {
      setBusyAction(false);
    }
  };

  const handleShiftClock = async (days: number) => {
    setBusyAction(true);
    try {
      const res = await api.shiftClock(days);
      const ns = await api.newSession();
      await onRefreshHealth();
      await loadAll();
      const staleNote =
        ns.staled_fields && ns.staled_fields.length > 0
          ? ` — ${ns.staled_fields.length} tiêu chí chuyển sang quá hạn (stale)!`
          : "";
      onToast(
        `Đã tua +${days} ngày tới ${res.now_vn.slice(0, 16).replace("T", " ")} và mở phiên mới${staleNote}`
      );
    } catch (e: any) {
      onToast(e.message, true);
    } finally {
      setBusyAction(false);
    }
  };

  const handleLoadScenario = async (sc: HistoryScenario, openChat: boolean) => {
    setBusyScenarioId(sc.id);
    try {
      const res = await api.loadHistoryScenario(sc.id, true);
      await onRefreshHealth();
      await loadAll();
      if (openChat) {
        onLaunchScenarioInChat(res.new_session_id, {
          code: sc.code,
          title: sc.title,
          userId: res.active_user_id,
          note: res.note,
          prompts: res.recommended_prompts || [],
        });
      } else {
        setInnerTab("sessions");
        if (res.past_session_ids?.[0]) {
          setSelectedSessionId(res.past_session_ids[0]);
        }
        onToast(res.note);
      }
    } catch (e: any) {
      onToast(e.message, true);
    } finally {
      setBusyScenarioId(null);
    }
  };

  const handleDeleteSession = async (sid: string) => {
    try {
      await api.deleteHistorySession(sid);
      if (selectedSessionId === sid) setSelectedSessionId(null);
      await loadAll();
      onToast(`Đã xóa phiên ${sid}.`);
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const handleToggleShortlist = async (listingId: string) => {
    try {
      const res = await api.toggleShortlist(listingId, overview?.user_id);
      await onRefreshHealth();
      await loadAll();
      onToast(res.in_shortlist ? `Đã lưu ${listingId} vào shortlist.` : `Đã gỡ ${listingId} khỏi shortlist.`);
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const handleClearSeen = async () => {
    try {
      await api.clearSeenHistory(overview?.user_id);
      await onRefreshHealth();
      await loadAll();
      onToast("Đã xóa danh sách tin đã xem — có thể test lại 'Có căn nào mới không?'.");
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const formatBriefVal = (field: string, val: any): string => {
    if (val === null || val === undefined) return "—";
    if (field === "budget_max_vnd" || field === "budget_min_vnd") return formatVnd(val);
    if (field === "bedrooms") return Number(val) === 0 ? "Studio" : `${val}PN`;
    if (field === "size_min_m2") return `Từ ${val}m²`;
    if (Array.isArray(val)) return val.join(", ");
    if (typeof val === "object" && val.name) return val.name;
    return String(val);
  };

  const activeUserId = overview?.user_id || "R001";
  const allUserIds = Array.from(
    new Set([...PRESET_USER_IDS, ...users.map((u) => u.user_id)])
  );
  const userMap = new Map(users.map((u) => [u.user_id, u]));
  const shortlistSet = new Set(overview?.memory.shortlist || []);
  const contactedSet = new Set(overview?.memory.contacted_ids || []);
  const selectedSession = overview?.sessions.find((s) => s.session_id === selectedSessionId) || null;
  const fieldLabels = overview?.field_labels || {};

  const renderListingMiniCard = (item: ListingDTO, badgeLabel?: string) => {
    const inShort = shortlistSet.has(item.id);
    const contacted = contactedSet.has(item.id);
    return (
      <div key={item.id} className="hist-listing-card">
        <div className="hist-listing-top">
          <div className="hist-listing-badges">
            <span className="rank-pill mono">{item.id}</span>
            {badgeLabel && <span className="tag neutral">{badgeLabel}</span>}
            {contacted && <span className="tag confirmed">Đã liên hệ</span>}
          </div>
          <strong className="mono">{formatVnd(item.price_vnd)}</strong>
        </div>
        <div className="hist-listing-title">{item.title}</div>
        <div className="hist-listing-meta">
          <span>{item.area}</span>
          <span>·</span>
          <span>{item.bedrooms === 0 ? "Studio" : `${item.bedrooms}PN`}</span>
          <span>·</span>
          <span>{Math.round(item.size_m2)}m²</span>
          <span>·</span>
          <span className="mono">{item.contact.phone}</span>
        </div>
        <div className="hist-listing-actions">
          <button
            type="button"
            className={`btn xs ${inShort ? "subtle" : "ghost"}`}
            onClick={() => handleToggleShortlist(item.id)}
          >
            <IconBookmark size={12} />
            <span>{inShort ? "Bỏ shortlist" : "Lưu shortlist"}</span>
          </button>
          <button
            type="button"
            className="btn ghost xs"
            onClick={() => onAskListingInChat(item.id)}
          >
            <span>Hỏi trong Chat</span>
            <IconArrowRight size={11} />
          </button>
        </div>
      </div>
    );
  };

  return (
    <div className="page-shell">
      <header className="page-header">
        <div>
          <p className="page-kicker mono">USER HISTORY & MEMORY LAB · {activeUserId}</p>
          <h1 className="page-title">Lịch sử người dùng & Kịch bản kiểm thử</h1>
          <p className="page-desc">
            Nạp nhanh 6 kịch bản lịch sử thực tế, đổi hồ sơ người thuê để test cách ly dữ liệu, tua thời gian test quá hạn TTL 30 ngày và tiếp tục lại mọi phiên hội thoại quá khứ.
          </p>
        </div>

        <div className="page-header-actions">
          <button
            type="button"
            className="btn sm"
            disabled={busyAction}
            onClick={() => handleShiftClock(7)}
            title="Tua đồng hồ +7 ngày và mở phiên mới"
          >
            <IconClock size={13} />
            <span>+7 ngày</span>
          </button>
          <button
            type="button"
            className="btn sm"
            disabled={busyAction}
            onClick={() => handleShiftClock(31)}
            title="Tua +31 ngày & mở phiên mới để kiểm chứng chuyển trạng thái stale (TTL >30 ngày)"
          >
            <IconClock size={13} />
            <span>+31 ngày (test TTL)</span>
          </button>
        </div>
      </header>

      {/* Multi-User Profile Switcher */}
      <section className="panel-surface">
        <div className="section-head">
          <div>
            <h2>Hồ sơ người thuê (Test cách ly bộ nhớ nhiều user)</h2>
            <p className="section-sub">
              Mỗi mã người dùng giữ riêng Search Brief, tin đã xem, shortlist, phiên hội thoại và lịch hẹn.
            </p>
          </div>
          <div className="inline-control" style={{ maxWidth: 230 }}>
            <input
              value={customUserInput}
              onChange={(e) => setCustomUserInput(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleSwitchUser(customUserInput)}
              placeholder="Mã khác (VD: R009)"
              aria-label="Nhập mã người dùng tùy chỉnh"
            />
            <button
              type="button"
              className="btn sm"
              disabled={!customUserInput.trim() || busyAction}
              onClick={() => handleSwitchUser(customUserInput)}
            >
              Chuyển
            </button>
          </div>
        </div>

        <div className="user-pill-grid">
          {allUserIds.map((uid) => {
            const u = userMap.get(uid);
            const isActive = uid === activeUserId;
            return (
              <button
                key={uid}
                type="button"
                className={`user-profile-pill ${isActive ? "active" : ""}`}
                disabled={busyAction}
                onClick={() => handleSwitchUser(uid)}
              >
                <div className="user-pill-top">
                  <span className="user-pill-id mono">
                    <IconUser size={13} />
                    {uid}
                  </span>
                  {u && u.stale_count > 0 && <span className="tag stale">{u.stale_count} stale</span>}
                  {u && u.conflicts_count > 0 && <span className="tag danger">{u.conflicts_count} mâu thuẫn</span>}
                </div>
                <div className="user-pill-brief mono">
                  {u && u.brief_compact !== "empty" ? u.brief_compact : "Bộ nhớ trống"}
                </div>
                <div className="user-pill-meta">
                  <span>{u?.sessions_count ?? 0} phiên</span>
                  <span>·</span>
                  <span>{u?.seen_count ?? 0} đã xem</span>
                  <span>·</span>
                  <span>{u?.bookings_count ?? 0} lịch hẹn</span>
                </div>
              </button>
            );
          })}
        </div>
      </section>

      {/* Active User KPIs */}
      {overview && (
        <div className="stats-strip stats-strip-5">
          <div className="stat-cell">
            <span className="stat-label">Phiên của {overview.user_id}</span>
            <strong className="stat-val mono">
              {overview.stats.sessions_count} <span className="stat-sub">({overview.stats.total_turns} lượt)</span>
            </strong>
          </div>
          <div className="stat-cell">
            <span className="stat-label">Search Brief</span>
            <strong className="stat-val mono">
              v{overview.stats.brief_version}{" "}
              <span className="stat-sub">
                ({overview.stats.confirmed_count}C / {overview.stats.inferred_count}I / {overview.stats.stale_count}S)
              </span>
            </strong>
          </div>
          <div className="stat-cell">
            <span className="stat-label">Tin đã xem</span>
            <strong className="stat-val mono">{overview.stats.seen_count}</strong>
          </div>
          <div className="stat-cell">
            <span className="stat-label">Shortlist</span>
            <strong className="stat-val mono">{overview.stats.shortlist_count}</strong>
          </div>
          <div className="stat-cell">
            <span className="stat-label">Lịch hẹn & Nhắn chủ</span>
            <strong className="stat-val mono">
              {overview.stats.bookings_count} / {overview.stats.outbox_count}
            </strong>
          </div>
        </div>
      )}

      {/* 6 Interactive User History Test Scenarios */}
      <section className="panel-surface">
        <div className="section-head">
          <div>
            <h2>Bộ 6 kịch bản kiểm thử lịch sử User (1-Click Seed)</h2>
            <p className="section-sub">
              Sinh động 100% từ dữ liệu thật trong DB hiện tại — tương thích cả bộ 76 tin mẫu lẫn file JSON giám khảo nạp vào.
            </p>
          </div>
        </div>

        <div className="scenario-grid">
          {scenarios.map((sc) => {
            const isBusy = busyScenarioId === sc.id;
            return (
              <article key={sc.id} className="scenario-card">
                <div className="scenario-head">
                  <span className="rank-pill mono is-top">{sc.code}</span>
                  <span className="tag neutral mono">User {sc.target_user_id}</span>
                </div>
                <h3 className="scenario-title">{sc.title}</h3>
                <p className="scenario-desc">{sc.summary}</p>
                <ul className="scenario-checks">
                  {sc.what_it_tests.map((line, idx) => (
                    <li key={idx}>
                      <IconCheck size={12} />
                      <span>{line}</span>
                    </li>
                  ))}
                </ul>
                <div className="scenario-actions">
                  <button
                    type="button"
                    className="btn primary sm"
                    disabled={busyScenarioId !== null}
                    onClick={() => handleLoadScenario(sc, true)}
                  >
                    <IconPlay size={12} />
                    <span>{isBusy ? "Đang nạp..." : "Nạp & Test trong Chat"}</span>
                  </button>
                  <button
                    type="button"
                    className="btn ghost sm"
                    disabled={busyScenarioId !== null}
                    onClick={() => handleLoadScenario(sc, false)}
                  >
                    Nạp & Xem tại đây
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      </section>

      {/* Persisted User History Explorer */}
      {overview && (
        <section className="panel-surface">
          <div className="history-subnav" role="tablist" aria-label="Chi tiết lịch sử người dùng">
            <button
              type="button"
              role="tab"
              aria-selected={innerTab === "sessions"}
              className={`subtab-btn ${innerTab === "sessions" ? "active" : ""}`}
              onClick={() => setInnerTab("sessions")}
            >
              <IconHistory size={14} />
              <span>Phiên hội thoại ({overview.sessions.length})</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={innerTab === "listings"}
              className={`subtab-btn ${innerTab === "listings" ? "active" : ""}`}
              onClick={() => setInnerTab("listings")}
            >
              <IconBookmark size={14} />
              <span>Đã xem & Shortlist ({overview.stats.seen_count})</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={innerTab === "actions"}
              className={`subtab-btn ${innerTab === "actions" ? "active" : ""}`}
              onClick={() => setInnerTab("actions")}
            >
              <IconCalendar size={14} />
              <span>Lịch hẹn & Nhắn chủ ({overview.stats.bookings_count + overview.stats.outbox_count})</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={innerTab === "brief_history"}
              className={`subtab-btn ${innerTab === "brief_history" ? "active" : ""}`}
              onClick={() => setInnerTab("brief_history")}
            >
              <IconClock size={14} />
              <span>Biến đổi Brief ({overview.brief_history.length})</span>
            </button>
          </div>

          {/* Inner Tab 1: Sessions & Transcripts */}
          {innerTab === "sessions" && (
            <div className="sessions-split">
              <div className="sessions-list">
                {overview.sessions.length === 0 ? (
                  <div className="empty-hint">
                    Người dùng {overview.user_id} chưa có phiên hội thoại nào. Hãy nạp một kịch bản ở trên hoặc bắt đầu chat.
                  </div>
                ) : (
                  overview.sessions.map((s) => {
                    const isSel = s.session_id === selectedSessionId;
                    const isCurrent = s.session_id === activeSessionId;
                    return (
                      <div
                        key={s.session_id}
                        className={`session-row ${isSel ? "selected" : ""}`}
                        onClick={() => setSelectedSessionId(s.session_id)}
                        role="button"
                        tabIndex={0}
                        onKeyDown={(e) => e.key === "Enter" && setSelectedSessionId(s.session_id)}
                      >
                        <div className="session-row-top">
                          <span className="mono session-id">{s.session_id}</span>
                          <div className="session-row-tags">
                            {isCurrent && <span className="tag confirmed">Đang mở</span>}
                            <span className="tag neutral">{STAGE_LABELS[s.stage] || s.stage}</span>
                          </div>
                        </div>
                        <div className="session-row-preview">
                          {s.first_user_text || "Phiên mới chưa có tin nhắn"}
                        </div>
                        <div className="session-row-foot">
                          <span className="mono">{s.turn_count} lượt · {s.message_count} tin</span>
                          <span className="mono">{s.updated_at.slice(0, 16).replace("T", " ")}</span>
                        </div>
                      </div>
                    );
                  })
                )}
              </div>

              <div className="session-transcript-pane">
                {!selectedSession ? (
                  <div className="empty-hint">Chọn một phiên bên trái để xem nội dung chi tiết hoặc tiếp tục trò chuyện.</div>
                ) : (
                  <>
                    <div className="transcript-head">
                      <div>
                        <div className="transcript-title mono">
                          {selectedSession.session_id} · {selectedSession.user_id}
                        </div>
                        <div className="cell-sub">
                          Giai đoạn: {STAGE_LABELS[selectedSession.stage] || selectedSession.stage}
                          {selectedSession.focus_listing_id ? ` · Focus: ${selectedSession.focus_listing_id}` : ""}
                        </div>
                      </div>
                      <div className="row-actions">
                        <button
                          type="button"
                          className="btn primary sm"
                          onClick={() => onResumeSession(selectedSession.session_id, selectedSession.user_id)}
                        >
                          <IconPlay size={12} />
                          <span>Tiếp tục phiên này</span>
                        </button>
                        <button
                          type="button"
                          className="btn ghost sm"
                          aria-label={`Xóa phiên ${selectedSession.session_id}`}
                          onClick={() => handleDeleteSession(selectedSession.session_id)}
                        >
                          <IconTrash size={13} />
                        </button>
                      </div>
                    </div>

                    {loadingSession ? (
                      <div className="empty-hint">Đang tải nội dung phiên...</div>
                    ) : sessionMessages.length === 0 ? (
                      <div className="empty-hint">
                        Phiên này vừa được khởi tạo và chưa có tin nhắn nào. Bấm "Tiếp tục phiên này" để chat trên bộ nhớ của {selectedSession.user_id}.
                      </div>
                    ) : (
                      <div className="transcript-stream">
                        {sessionMessages.map((m) => (
                          <div key={m.id} className={`transcript-msg ${m.role}`}>
                            <div className="transcript-msg-meta">
                              <span className="mono">
                                {m.role === "user" ? selectedSession.user_id : "GoFind"} · Lượt {m.turn}
                              </span>
                              {m.role === "assistant" && m.payload?.fastpath_used && (
                                <span className="tag confirmed">
                                  <IconBolt size={10} /> FastPath · 0 tok
                                </span>
                              )}
                              {m.role === "assistant" &&
                                !m.payload?.fastpath_used &&
                                m.payload?.turn_tokens?.total_tokens != null && (
                                  <span className="tag neutral mono">
                                    {m.payload.turn_tokens.total_tokens} tok
                                  </span>
                                )}
                              <span className="mono cell-sub">
                                {m.created_at.slice(0, 16).replace("T", " ")}
                              </span>
                            </div>
                            <div className="transcript-msg-text">{m.text}</div>
                            {Array.isArray(m.payload?.listings) && m.payload.listings.length > 0 && (
                              <div className="transcript-msg-ids mono">
                                Tin trả về: {m.payload.listings.map((l: any) => l.id).join(", ")}
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                  </>
                )}
              </div>
            </div>
          )}

          {/* Inner Tab 2: Seen & Shortlist */}
          {innerTab === "listings" && (
            <div className="history-listings-wrap">
              <div className="section-head">
                <div>
                  <h3>Shortlist ({overview.memory.shortlist_listings.length}) & Tin đã xem ({overview.memory.seen_listings.length})</h3>
                  <p className="section-sub">
                    Tin đã xem được loại trừ khi bạn hỏi "Có căn nào mới không?". Mọi số điện thoại đều tuân thủ che SĐT theo vai xem ({overview.viewer.role}).
                  </p>
                </div>
                {overview.stats.seen_count > 0 && (
                  <button type="button" className="btn ghost sm" onClick={handleClearSeen}>
                    <IconTrash size={13} />
                    <span>Xóa lịch sử đã xem</span>
                  </button>
                )}
              </div>

              {overview.memory.shortlist_listings.length > 0 && (
                <div className="hist-group">
                  <div className="hist-group-label">Shortlist đã lưu</div>
                  <div className="hist-listing-grid">
                    {overview.memory.shortlist_listings.map((item) =>
                      renderListingMiniCard(item, "Shortlist")
                    )}
                  </div>
                </div>
              )}

              <div className="hist-group">
                <div className="hist-group-label">Tất cả tin đã xem ({overview.memory.seen_listings.length})</div>
                {overview.memory.seen_listings.length === 0 ? (
                  <div className="empty-hint">Chưa có tin đăng nào trong lịch sử đã xem.</div>
                ) : (
                  <div className="hist-listing-grid">
                    {overview.memory.seen_listings.map((item) => renderListingMiniCard(item))}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Inner Tab 3: Bookings & Outbox */}
          {innerTab === "actions" && (
            <div className="history-actions-wrap">
              <div className="hist-group">
                <div className="hist-group-label">
                  <IconCalendar size={13} /> Lịch hẹn xem nhà đã xác nhận ({overview.bookings.length})
                </div>
                {overview.bookings.length === 0 ? (
                  <div className="empty-hint">Chưa có lịch hẹn xem nhà nào cho {overview.user_id}.</div>
                ) : (
                  <div className="table-scroll">
                    <table className="minimal-table">
                      <thead>
                        <tr>
                          <th>Mã đặt lịch</th>
                          <th>Căn hộ</th>
                          <th>Khung giờ xem</th>
                          <th>Thời điểm xác nhận</th>
                        </tr>
                      </thead>
                      <tbody>
                        {overview.bookings.map((b) => (
                          <tr key={b.id}>
                            <td className="mono cell-primary">{b.id}</td>
                            <td>
                              <div className="cell-primary">
                                {b.listing_id} — {b.listing_title}
                              </div>
                              <div className="cell-sub">
                                {b.listing_area}
                                {b.price_vnd ? ` · ${formatVnd(b.price_vnd)}` : ""}
                              </div>
                            </td>
                            <td className="mono">{formatSlotShort(b.slot)}</td>
                            <td className="mono cell-sub">{b.created_at.slice(0, 16).replace("T", " ")}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              <div className="hist-group">
                <div className="hist-group-label">
                  <IconMail size={13} /> Tin nhắn đã gửi chủ nhà ({overview.outbox.length})
                </div>
                {overview.outbox.length === 0 ? (
                  <div className="empty-hint">Chưa có tin nhắn nào đã xác nhận gửi cho chủ nhà.</div>
                ) : (
                  <div className="outbox-list">
                    {overview.outbox.map((o) => (
                      <div key={o.id} className="outbox-item">
                        <div className="outbox-head">
                          <span className="mono cell-primary">
                            {o.id} · {o.listing_id} → {o.owner_name} ({o.owner_id})
                          </span>
                          <span className="mono cell-sub">{o.sent_at.slice(0, 16).replace("T", " ")}</span>
                        </div>
                        <p className="outbox-text">{o.message_text}</p>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Inner Tab 4: Brief Evolution Timeline */}
          {innerTab === "brief_history" && (
            <div className="history-brief-wrap">
              {overview.memory.brief?.conflicts?.length > 0 && (
                <div className="alert-banner danger" style={{ marginBottom: 14 }}>
                  <div className="alert-head">
                    <IconAlert size={14} />
                    <strong>Đang có {overview.memory.brief.conflicts.length} mâu thuẫn chưa chốt</strong>
                  </div>
                  {overview.memory.brief.conflicts.map((c: any, idx: number) => (
                    <div key={idx} className="alert-line">
                      {fieldLabels[c.field] || c.field}: Đã chốt{" "}
                      <strong>{formatBriefVal(c.field, c.confirmed_value)}</strong> vs Mới nhắc{" "}
                      <strong>{formatBriefVal(c.field, c.candidate_value)}</strong> ({c.evidence})
                    </div>
                  ))}
                </div>
              )}

              {overview.brief_history.length === 0 ? (
                <div className="empty-hint">
                  Chưa có sự thay đổi/cập nhật nào được ghi nhận trong lịch sử Search Brief của {overview.user_id}.
                </div>
              ) : (
                <div className="table-scroll">
                  <table className="minimal-table">
                    <thead>
                      <tr>
                        <th>Thời gian</th>
                        <th>Tiêu chí</th>
                        <th>Giá trị trước</th>
                        <th>Giá trị sau</th>
                        <th>Nguồn</th>
                      </tr>
                    </thead>
                    <tbody>
                      {overview.brief_history.map((h, idx) => (
                        <tr key={idx}>
                          <td className="mono cell-sub">{h.at.slice(0, 19).replace("T", " ")}</td>
                          <td className="cell-primary">{fieldLabels[h.field] || h.field}</td>
                          <td className="cell-sub">{formatBriefVal(h.field, h.old)}</td>
                          <td className="cell-primary">{formatBriefVal(h.field, h.new)}</td>
                          <td className="mono cell-sub">{h.by}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </section>
      )}
    </div>
  );
};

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
  IconBookmark,
  IconCalendar,
  IconCheck,
  IconClock,
  IconHistory,
  IconMail,
  IconMapPin,
  IconPlay,
  IconSliders,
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
  explore: "Đang tìm hiểu",
  shortlist: "Đã chọn lọc",
  contact: "Hẹn xem nhà",
  negotiate: "Trao đổi giá",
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
  const [labOpen, setLabOpen] = useState(false);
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
      onToast(`Đã chuyển sang tài khoản ${clean}.`);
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
          ? ` (${ns.staled_fields.length} tiêu chí chuyển sang cần xác nhận lại)`
          : "";
      onToast(`Đã tua thời gian +${days} ngày tới ${res.now_vn.slice(0, 16).replace("T", " ")}${staleNote}`);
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
      onToast("Đã xóa cuộc trò chuyện.");
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const handleToggleShortlist = async (listingId: string) => {
    try {
      const res = await api.toggleShortlist(listingId, overview?.user_id);
      await onRefreshHealth();
      await loadAll();
      onToast(res.in_shortlist ? "Đã lưu căn hộ vào danh sách yêu thích." : "Đã bỏ lưu căn hộ.");
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const handleClearSeen = async () => {
    try {
      await api.clearSeenHistory(overview?.user_id);
      await onRefreshHealth();
      await loadAll();
      onToast("Đã làm mới lịch sử căn đã xem.");
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const formatBriefVal = (field: string, val: any): string => {
    if (val === null || val === undefined) return "—";
    if (field === "budget_max_vnd" || field === "budget_min_vnd") return formatVnd(val);
    if (field === "bedrooms") return Number(val) === 0 ? "Studio" : `${val} phòng ngủ`;
    if (field === "size_min_m2") return `Từ ${val}m²`;
    if (Array.isArray(val)) return val.join(", ");
    if (typeof val === "object" && val.name) return val.name;
    return String(val);
  };

  const activeUserId = overview?.user_id || "R001";
  const allUserIds = Array.from(new Set([...PRESET_USER_IDS, ...users.map((u) => u.user_id)]));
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
            <span className="tag neutral">{item.area}</span>
            {badgeLabel && <span className="tag confirmed">{badgeLabel}</span>}
            {contacted && <span className="tag inferred">Đã liên hệ</span>}
          </div>
          <strong style={{ color: "var(--accent)" }}>{formatVnd(item.price_vnd)}</strong>
        </div>
        <div className="hist-listing-title">{item.title}</div>
        {item.address_hint && (
          <div className="listing-address-line" style={{ fontSize: 12 }}>
            <IconMapPin size={12} />
            <span>{item.address_hint}</span>
          </div>
        )}
        <div className="hist-listing-meta">
          <span>{item.bedrooms === 0 ? "Studio" : `${item.bedrooms} phòng ngủ`}</span>
          <span>·</span>
          <span>{Math.round(item.size_m2)} m²</span>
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
            <span>{inShort ? "Đã lưu" : "Lưu tin"}</span>
          </button>
          <button type="button" className="btn ghost xs" onClick={() => onAskListingInChat(item.id)}>
            <span>Hỏi tiếp</span>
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
          <p className="page-kicker">HOẠT ĐỘNG CÁ NHÂN · {activeUserId}</p>
          <h1 className="page-title">Lịch sử tìm nhà & Căn hộ đã lưu</h1>
          <p className="page-desc">
            Xem lại các cuộc trò chuyện trước, danh sách căn hộ đã lưu và lịch hẹn xem nhà của bạn.
          </p>
        </div>
        <div className="page-header-actions">
          <button
            type="button"
            className={`btn sm ${labOpen ? "primary" : "subtle"}`}
            onClick={() => setLabOpen((v) => !v)}
          >
            <IconSliders size={13} />
            <span>{labOpen ? "Thu gọn kịch bản mẫu" : "Kịch bản mẫu & Đổi User (6)"}</span>
          </button>
        </div>
      </header>

      {/* Collapsible Scenario & Multi-User Testing Lab */}
      {labOpen && (
        <section className="lab-collapsible">
          <div className="lab-collapsible-body">
            <div>
              <div className="section-head">
                <div>
                  <h3 style={{ margin: 0, fontSize: 14 }}>Chuyển tài khoản người thuê & Giả lập thời gian</h3>
                  <p className="section-sub">
                    Kiểm chứng mỗi người dùng có bộ nhớ độc lập, hoặc tua +31 ngày để kiểm tra tiêu chí cũ hết hạn.
                  </p>
                </div>
                <div className="row-actions">
                  <button type="button" className="btn xs" disabled={busyAction} onClick={() => handleShiftClock(7)}>
                    <IconClock size={12} /> +7 ngày
                  </button>
                  <button type="button" className="btn xs" disabled={busyAction} onClick={() => handleShiftClock(31)}>
                    <IconClock size={12} /> +31 ngày (hết hạn TTL)
                  </button>
                  <div className="inline-control" style={{ maxWidth: 185 }}>
                    <input
                      value={customUserInput}
                      onChange={(e) => setCustomUserInput(e.target.value)}
                      onKeyDown={(e) => e.key === "Enter" && handleSwitchUser(customUserInput)}
                      placeholder="User khác (R009)"
                    />
                    <button
                      type="button"
                      className="btn xs"
                      disabled={!customUserInput.trim() || busyAction}
                      onClick={() => handleSwitchUser(customUserInput)}
                    >
                      Đổi
                    </button>
                  </div>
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
                        {u && u.stale_count > 0 && <span className="tag stale">{u.stale_count} quá hạn</span>}
                        {u && u.conflicts_count > 0 && <span className="tag danger">{u.conflicts_count} mâu thuẫn</span>}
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
            </div>

            <div style={{ borderTop: "1px solid var(--border)", paddingTop: 14 }}>
              <h3 style={{ margin: "0 0 4px", fontSize: 14 }}>Nạp nhanh 6 kịch bản lịch sử người dùng</h3>
              <p className="section-sub">
                Tự động tạo lịch sử hội thoại nhiều phiên, căn đã xem, lịch hẹn và các tình huống thực tế để trải nghiệm ngay.
              </p>
              <div className="scenario-grid">
                {scenarios.map((sc) => {
                  const isBusy = busyScenarioId === sc.id;
                  return (
                    <article key={sc.id} className="scenario-card" style={{ background: "var(--surface)" }}>
                      <div className="scenario-head">
                        <span className="rank-pill is-top">{sc.code}</span>
                        <span className="tag neutral">{sc.target_user_id}</span>
                      </div>
                      <h4 className="scenario-title">{sc.title}</h4>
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
                          <span>{isBusy ? "Đang nạp..." : "Nạp & Mở Chat"}</span>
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
            </div>
          </div>
        </section>
      )}

      {/* Clean Summary Strip */}
      {overview && (
        <div className="stats-strip">
          <div className="stat-cell">
            <span className="stat-label">Cuộc trò chuyện</span>
            <strong className="stat-val">{overview.stats.sessions_count} phiên</strong>
          </div>
          <div className="stat-cell">
            <span className="stat-label">Căn hộ đã lưu / đã xem</span>
            <strong className="stat-val">
              {overview.stats.shortlist_count} đã lưu · {overview.stats.seen_count} đã xem
            </strong>
          </div>
          <div className="stat-cell">
            <span className="stat-label">Lịch hẹn & Liên hệ</span>
            <strong className="stat-val">
              {overview.stats.bookings_count} lịch hẹn · {overview.stats.outbox_count} tin nhắn
            </strong>
          </div>
        </div>
      )}

      {/* Main Personal History Explorer */}
      {overview && (
        <section className="panel-surface">
          <div className="history-subnav" role="tablist" aria-label="Danh mục lịch sử">
            <button
              type="button"
              role="tab"
              aria-selected={innerTab === "sessions"}
              className={`subtab-btn ${innerTab === "sessions" ? "active" : ""}`}
              onClick={() => setInnerTab("sessions")}
            >
              <IconHistory size={14} />
              <span>Trò chuyện trước ({overview.sessions.length})</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={innerTab === "listings"}
              className={`subtab-btn ${innerTab === "listings" ? "active" : ""}`}
              onClick={() => setInnerTab("listings")}
            >
              <IconBookmark size={14} />
              <span>Căn đã lưu & đã xem ({overview.stats.seen_count})</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={innerTab === "actions"}
              className={`subtab-btn ${innerTab === "actions" ? "active" : ""}`}
              onClick={() => setInnerTab("actions")}
            >
              <IconCalendar size={14} />
              <span>Lịch hẹn xem nhà ({overview.stats.bookings_count + overview.stats.outbox_count})</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={innerTab === "brief_history"}
              className={`subtab-btn ${innerTab === "brief_history" ? "active" : ""}`}
              onClick={() => setInnerTab("brief_history")}
            >
              <IconClock size={14} />
              <span>Lịch sử đổi tiêu chí ({overview.brief_history.length})</span>
            </button>
          </div>

          {innerTab === "sessions" && (
            <div className="sessions-split">
              <div className="sessions-list">
                {overview.sessions.length === 0 ? (
                  <div className="empty-hint">
                    Chưa có cuộc trò chuyện nào. Bạn có thể bắt đầu tìm nhà hoặc bấm "Kịch bản mẫu & Đổi User" ở góc trên để nạp dữ liệu thử nghiệm.
                  </div>
                ) : (
                  overview.sessions.map((s, idx) => {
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
                          <span className="session-id">
                            {s.first_user_text ? s.first_user_text.slice(0, 42) : `Phiên trò chuyện #${overview.sessions.length - idx}`}
                          </span>
                          {isCurrent && <span className="tag confirmed">Đang mở</span>}
                        </div>
                        <div className="session-row-foot">
                          <span>{STAGE_LABELS[s.stage] || s.stage} · {s.turn_count} lượt</span>
                          <span>{s.updated_at.slice(0, 16).replace("T", " ")}</span>
                        </div>
                      </div>
                    );
                  })
                )}
              </div>

              <div className="session-transcript-pane">
                {!selectedSession ? (
                  <div className="empty-hint">Chọn một cuộc trò chuyện bên trái để đọc lại hoặc tiếp tục trao đổi.</div>
                ) : (
                  <>
                    <div className="transcript-head">
                      <div>
                        <div className="transcript-title">
                          {selectedSession.first_user_text || "Phiên trò chuyện mới"}
                        </div>
                        <div className="cell-sub">
                          {STAGE_LABELS[selectedSession.stage] || selectedSession.stage} · Cập nhật{" "}
                          {selectedSession.updated_at.slice(0, 16).replace("T", " ")}
                        </div>
                      </div>
                      <div className="row-actions">
                        <button
                          type="button"
                          className="btn primary sm"
                          onClick={() => onResumeSession(selectedSession.session_id, selectedSession.user_id)}
                        >
                          <IconPlay size={12} />
                          <span>Tiếp tục cuộc trò chuyện</span>
                        </button>
                        <button
                          type="button"
                          className="btn ghost sm"
                          aria-label="Xóa cuộc trò chuyện"
                          onClick={() => handleDeleteSession(selectedSession.session_id)}
                        >
                          <IconTrash size={13} />
                        </button>
                      </div>
                    </div>

                    {loadingSession ? (
                      <div className="empty-hint">Đang tải nội dung...</div>
                    ) : sessionMessages.length === 0 ? (
                      <div className="empty-hint">
                        Phiên mới chưa có tin nhắn. Bấm "Tiếp tục cuộc trò chuyện" để bắt đầu tìm nhà.
                      </div>
                    ) : (
                      <div className="transcript-stream">
                        {sessionMessages.map((m) => (
                          <div key={m.id} className={`transcript-msg ${m.role}`}>
                            <div className="transcript-msg-meta">
                              <strong>{m.role === "user" ? "Bạn" : "GoFind"}</strong>
                              <span className="cell-sub">{m.created_at.slice(11, 16)}</span>
                            </div>
                            <div className="transcript-msg-text">{m.text}</div>
                          </div>
                        ))}
                      </div>
                    )}
                  </>
                )}
              </div>
            </div>
          )}

          {innerTab === "listings" && (
            <div className="history-listings-wrap">
              <div className="section-head">
                <div>
                  <h3 style={{ margin: 0 }}>Căn hộ đã lưu ({overview.memory.shortlist_listings.length}) & Đã xem ({overview.memory.seen_listings.length})</h3>
                </div>
                {overview.stats.seen_count > 0 && (
                  <button type="button" className="btn ghost sm" onClick={handleClearSeen}>
                    <IconTrash size={13} />
                    <span>Làm mới danh sách đã xem</span>
                  </button>
                )}
              </div>

              {overview.memory.shortlist_listings.length > 0 && (
                <div className="hist-group">
                  <div className="hist-group-label">Căn hộ yêu thích đã lưu</div>
                  <div className="hist-listing-grid">
                    {overview.memory.shortlist_listings.map((item) => renderListingMiniCard(item, "Đã lưu"))}
                  </div>
                </div>
              )}

              <div className="hist-group">
                <div className="hist-group-label">Căn hộ đã xem gần đây</div>
                {overview.memory.seen_listings.length === 0 ? (
                  <div className="empty-hint">Bạn chưa xem căn hộ nào.</div>
                ) : (
                  <div className="hist-listing-grid">
                    {overview.memory.seen_listings.map((item) => renderListingMiniCard(item))}
                  </div>
                )}
              </div>
            </div>
          )}

          {innerTab === "actions" && (
            <div className="history-actions-wrap">
              <div className="hist-group">
                <div className="hist-group-label">
                  <IconCalendar size={13} /> Lịch hẹn xem nhà ({overview.bookings.length})
                </div>
                {overview.bookings.length === 0 ? (
                  <div className="empty-hint">Bạn chưa có lịch hẹn xem nhà nào.</div>
                ) : (
                  <div className="table-scroll">
                    <table className="minimal-table">
                      <thead>
                        <tr>
                          <th>Căn hộ</th>
                          <th>Khu vực</th>
                          <th>Thời gian hẹn</th>
                          <th className="num">Giá thuê</th>
                        </tr>
                      </thead>
                      <tbody>
                        {overview.bookings.map((b) => (
                          <tr key={b.id}>
                            <td className="cell-primary">{b.listing_title}</td>
                            <td>{b.listing_area}</td>
                            <td>{formatSlotShort(b.slot)}</td>
                            <td className="num">{b.price_vnd ? formatVnd(b.price_vnd) : "—"}</td>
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
                  <div className="empty-hint">Bạn chưa gửi tin nhắn nào cho chủ nhà.</div>
                ) : (
                  <div className="outbox-list">
                    {overview.outbox.map((o) => (
                      <div key={o.id} className="outbox-item">
                        <div className="outbox-head">
                          <span className="cell-primary">
                            Gửi {o.owner_name} — {o.listing_title}
                          </span>
                          <span className="cell-sub">{o.sent_at.slice(0, 16).replace("T", " ")}</span>
                        </div>
                        <p className="outbox-text">{o.message_text}</p>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}

          {innerTab === "brief_history" && (
            <div className="history-brief-wrap">
              {overview.memory.brief?.conflicts?.length > 0 && (
                <div className="alert-banner danger" style={{ marginBottom: 14 }}>
                  <div className="alert-head">
                    <IconAlert size={14} />
                    <strong>Có tiêu chí đang chờ bạn xác nhận lại</strong>
                  </div>
                  {overview.memory.brief.conflicts.map((c: any, idx: number) => (
                    <div key={idx} className="alert-line">
                      {fieldLabels[c.field] || c.field}: Đã lưu{" "}
                      <strong>{formatBriefVal(c.field, c.confirmed_value)}</strong> hay đổi sang{" "}
                      <strong>{formatBriefVal(c.field, c.candidate_value)}</strong>?
                    </div>
                  ))}
                </div>
              )}

              {overview.brief_history.length === 0 ? (
                <div className="empty-hint">Chưa có lịch sử thay đổi tiêu chí tìm nhà.</div>
              ) : (
                <div className="table-scroll">
                  <table className="minimal-table">
                    <thead>
                      <tr>
                        <th>Thời điểm</th>
                        <th>Tiêu chí</th>
                        <th>Trước đó</th>
                        <th>Cập nhật thành</th>
                      </tr>
                    </thead>
                    <tbody>
                      {overview.brief_history.map((h, idx) => (
                        <tr key={idx}>
                          <td className="cell-sub">{h.at.slice(0, 16).replace("T", " ")}</td>
                          <td className="cell-primary">{fieldLabels[h.field] || h.field}</td>
                          <td className="cell-sub">{formatBriefVal(h.field, h.old)}</td>
                          <td className="cell-primary">{formatBriefVal(h.field, h.new)}</td>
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

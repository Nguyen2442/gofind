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
  IconArrowRight,
  IconBookmark,
  IconCalendar,
  IconCheck,
  IconClock,
  IconEdit,
  IconHistory,
  IconMapPin,
  IconPlay,
  IconSliders,
  IconTrash,
  IconUser,
  IconX,
} from "./Icons";

interface Props {
  refreshSignal: number;
  activeSessionId: string | null;
  compareIds: string[];
  onRefreshHealth: () => Promise<void>;
  onResumeSession: (sessionId: string, userId: string) => Promise<void>;
  onLaunchScenarioInChat: (sessionId: string, guide: ActiveScenarioGuide) => void;
  onOpenDetail: (listingId: string) => void;
  onToggleCompare: (listingId: string) => void;
  onToast: (msg: string, isError?: boolean) => void;
}

type InnerTab = "saved" | "sessions" | "bookings";

const PRESET_USER_IDS = ["R001", "R002", "R003", "R004", "R005"];
const PET_LABELS: Record<string, string> = { cat: "Mèo", dog: "Chó" };

export const HistoryPanel: React.FC<Props> = ({
  refreshSignal,
  activeSessionId,
  compareIds,
  onRefreshHealth,
  onResumeSession,
  onLaunchScenarioInChat,
  onOpenDetail,
  onToggleCompare,
  onToast,
}) => {
  const [users, setUsers] = useState<HistoryUserSummary[]>([]);
  const [scenarios, setScenarios] = useState<HistoryScenario[]>([]);
  const [overview, setOverview] = useState<HistoryOverview | null>(null);
  const [innerTab, setInnerTab] = useState<InnerTab>("saved");
  const [labOpen, setLabOpen] = useState(false);
  const [editingField, setEditingField] = useState<string | null>(null);
  const [editVal, setEditVal] = useState("");
  const [selectedSessionId, setSelectedSessionId] = useState<string | null>(null);
  const [sessionMessages, setSessionMessages] = useState<HistorySessionMessage[]>([]);
  const [busyScenarioId, setBusyScenarioId] = useState<string | null>(null);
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
    api
      .getHistorySession(selectedSessionId)
      .then((res) => {
        if (!cancelled) setSessionMessages(res.messages || []);
      })
      .catch(() => {
        if (!cancelled) setSessionMessages([]);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedSessionId, refreshSignal]);

  const formatCrit = (field: string, val: any): string => {
    if (val === null || val === undefined) return "Chưa đặt";
    if (field === "budget_max_vnd" || field === "budget_min_vnd") return formatVnd(val);
    if (field === "bedrooms") return Number(val) === 0 ? "Studio" : `${val} phòng ngủ`;
    if (field === "size_min_m2") return `Từ ${val} m²`;
    if (field === "pets" && Array.isArray(val)) return val.map((p) => PET_LABELS[p] || p).join(", ");
    if (Array.isArray(val)) return val.join(", ");
    if (typeof val === "object" && val.name) return val.name;
    return String(val);
  };

  const startEdit = (field: string, curVal: any) => {
    setEditingField(field);
    if (Array.isArray(curVal)) setEditVal(curVal.join(", "));
    else if (typeof curVal === "object" && curVal?.id) setEditVal(curVal.id);
    else setEditVal(curVal != null ? String(curVal) : "");
  };

  const saveCriterion = async (field: string) => {
    try {
      let parsed: any = editVal.trim();
      if (field === "areas" || field === "pets") {
        parsed = parsed
          .split(",")
          .map((s: string) => s.trim())
          .filter(Boolean);
      } else if (["budget_max_vnd", "budget_min_vnd", "bedrooms", "size_min_m2"].includes(field)) {
        const num = Number(parsed.replace(/[.,\s]/g, ""));
        if (Number.isNaN(num)) throw new Error("Vui lòng nhập số hợp lệ.");
        parsed = num;
      }
      await api.patchBriefCriterion(field, parsed);
      setEditingField(null);
      await onRefreshHealth();
      await loadAll();
      onToast("Đã cập nhật tiêu chí.");
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const deleteCriterion = async (field: string) => {
    try {
      await api.deleteBriefCriterion(field);
      await onRefreshHealth();
      await loadAll();
      onToast("Đã bỏ tiêu chí.");
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const confirmCriterion = async (field: string) => {
    try {
      await api.confirmBriefCriterion(field);
      await onRefreshHealth();
      await loadAll();
      onToast("Đã xác nhận tiêu chí.");
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const handleSwitchUser = async (uid: string) => {
    setBusyAction(true);
    try {
      await api.setRole("renter", uid);
      setSelectedSessionId(null);
      await onRefreshHealth();
      await loadAll();
      onToast(`Đã chuyển sang hồ sơ ${uid}.`);
    } catch (e: any) {
      onToast(e.message, true);
    } finally {
      setBusyAction(false);
    }
  };

  const handleShiftClock = async (days: number) => {
    setBusyAction(true);
    try {
      await api.shiftClock(days);
      await api.newSession();
      await onRefreshHealth();
      await loadAll();
      onToast(`Đã tua thời gian +${days} ngày.`);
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
        if (res.past_session_ids?.[0]) setSelectedSessionId(res.past_session_ids[0]);
        onToast("Đã nạp dữ liệu mẫu.");
      }
    } catch (e: any) {
      onToast(e.message, true);
    } finally {
      setBusyScenarioId(null);
    }
  };

  const handleToggleShortlist = async (listingId: string) => {
    try {
      const res = await api.toggleShortlist(listingId, overview?.user_id);
      await onRefreshHealth();
      await loadAll();
      onToast(res.in_shortlist ? "Đã lưu căn hộ." : "Đã bỏ lưu.");
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const activeUserId = overview?.user_id || "R001";
  const allUserIds = Array.from(new Set([...PRESET_USER_IDS, ...users.map((u) => u.user_id)]));
  const shortlistSet = new Set(overview?.memory.shortlist || []);
  const fieldLabels = overview?.field_labels || {};
  const criteriaEntries = Object.entries(overview?.memory.brief?.criteria || {}) as [string, any][];
  const primaryFields = ["areas", "budget_max_vnd", "bedrooms", "pets", "commute_place", "size_min_m2"];
  const visibleCriteria = criteriaEntries.filter(
    ([f, c]) => primaryFields.includes(f) || c.status !== "missing"
  );
  const selectedSession = overview?.sessions.find((s) => s.session_id === selectedSessionId) || null;

  const renderApartmentRow = (item: ListingDTO) => {
    const isSaved = shortlistSet.has(item.id);
    const inCmp = compareIds.includes(item.id);
    return (
      <div key={item.id} className="clean-listing-row clickable" onClick={() => onOpenDetail(item.id)}>
        <div className="clean-listing-head">
          <h4 className="clean-listing-title">{item.title}</h4>
          <strong className="clean-listing-price">
            {formatVnd(item.price_vnd)}
            <span>/tháng</span>
          </strong>
        </div>
        <div className="clean-listing-addr">
          <IconMapPin size={13} />
          <span>{item.address_hint || item.area}</span>
        </div>
        <div className="clean-listing-foot" onClick={(e) => e.stopPropagation()}>
          <div className="clean-listing-specs">
            <span>{item.bedrooms === 0 ? "Studio" : `${item.bedrooms}PN`}</span>
            <span>·</span>
            <span>{Math.round(item.size_m2)} m²</span>
          </div>
          <div className="row-actions">
            <button
              type="button"
              className={`btn xs ${isSaved ? "subtle" : "ghost"}`}
              onClick={() => handleToggleShortlist(item.id)}
            >
              <IconBookmark size={12} />
              <span>{isSaved ? "Đã lưu" : "Lưu"}</span>
            </button>
            <button
              type="button"
              className={`btn xs ${inCmp ? "primary" : "ghost"}`}
              onClick={() => onToggleCompare(item.id)}
            >
              <span>{inCmp ? "Đã chọn" : "So sánh"}</span>
            </button>
            <button
              type="button"
              className="btn ghost xs"
              onClick={() => onOpenDetail(item.id)}
            >
              <span>Chi tiết</span>
              <IconArrowRight size={11} />
            </button>
          </div>
        </div>
      </div>
    );
  };

  return (
    <div className="page-shell page-narrow">
      <header className="page-header">
        <div>
          <h1 className="page-title">Hồ sơ tìm nhà của tôi</h1>
          <p className="page-desc">
            Tiêu chí đang lưu, căn hộ yêu thích, lịch hẹn xem nhà và các cuộc trò chuyện trước.
          </p>
        </div>
        <button
          type="button"
          className={`btn sm ${labOpen ? "primary" : "ghost"}`}
          onClick={() => setLabOpen((v) => !v)}
        >
          <IconSliders size={13} />
          <span>{labOpen ? "Ẩn kịch bản mẫu" : "Kịch bản mẫu"}</span>
        </button>
      </header>

      {labOpen && (
        <section className="lab-collapsible">
          <div className="lab-collapsible-body">
            <div className="section-head">
              <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
                <span className="cell-sub" style={{ marginRight: 4 }}>Đổi người dùng:</span>
                {allUserIds.map((uid) => (
                  <button
                    key={uid}
                    type="button"
                    className={`btn xs ${uid === activeUserId ? "primary" : ""}`}
                    disabled={busyAction}
                    onClick={() => handleSwitchUser(uid)}
                  >
                    <IconUser size={11} /> {uid}
                  </button>
                ))}
              </div>
              <div className="row-actions">
                <button type="button" className="btn xs" disabled={busyAction} onClick={() => handleShiftClock(31)}>
                  <IconClock size={12} /> Tua +31 ngày
                </button>
              </div>
            </div>

            <div className="scenario-grid">
              {scenarios.map((sc) => (
                <article key={sc.id} className="scenario-card" style={{ background: "var(--surface)" }}>
                  <div className="scenario-head">
                    <span className="rank-pill is-top">{sc.code}</span>
                    <span className="tag neutral">{sc.target_user_id}</span>
                  </div>
                  <h4 className="scenario-title">{sc.title}</h4>
                  <p className="scenario-desc">{sc.summary}</p>
                  <div className="scenario-actions">
                    <button
                      type="button"
                      className="btn primary xs"
                      disabled={busyScenarioId !== null}
                      onClick={() => handleLoadScenario(sc, true)}
                    >
                      <IconPlay size={11} />
                      <span>{busyScenarioId === sc.id ? "Đang nạp..." : "Thử trong Chat"}</span>
                    </button>
                    <button
                      type="button"
                      className="btn ghost xs"
                      disabled={busyScenarioId !== null}
                      onClick={() => handleLoadScenario(sc, false)}
                    >
                      Nạp dữ liệu
                    </button>
                  </div>
                </article>
              ))}
            </div>
          </div>
        </section>
      )}

      {/* Simple 2-Column Criteria Grid (Replaces 6-column table) */}
      <section className="panel-surface">
        <div className="section-head" style={{ marginBottom: 12 }}>
          <h2 style={{ margin: 0, fontSize: 15 }}>Tiêu chí tìm nhà</h2>
          {overview && overview.stats.confirmed_count + overview.stats.inferred_count + overview.stats.stale_count > 0 && (
            <button
              type="button"
              className="link-btn"
              onClick={async () => {
                await api.clearBrief();
                await onRefreshHealth();
                await loadAll();
                onToast("Đã xóa toàn bộ tiêu chí.");
              }}
            >
              Đặt lại tất cả
            </button>
          )}
        </div>

        <div className="criteria-simple-grid">
          {visibleCriteria.map(([field, crit]) => {
            const isSet = crit.status !== "missing" && crit.value != null;
            return (
              <div key={field} className={`criteria-simple-item ${isSet ? "has-val" : ""}`}>
                <div className="criteria-simple-top">
                  <span className="criteria-simple-label">{fieldLabels[field] || field}</span>
                  <div className="criteria-simple-actions">
                    {crit.status === "stale" && <span className="tag warn">Cần xem lại</span>}
                    {crit.status === "inferred" && <span className="tag inferred">Gợi ý</span>}
                    {(crit.status === "stale" || crit.status === "inferred") && (
                      <button
                        type="button"
                        className="icon-tiny"
                        title="Xác nhận giữ"
                        onClick={() => confirmCriterion(field)}
                      >
                        <IconCheck size={12} />
                      </button>
                    )}
                    <button
                      type="button"
                      className="icon-tiny"
                      title="Chỉnh sửa"
                      onClick={() => startEdit(field, crit.value)}
                    >
                      <IconEdit size={12} />
                    </button>
                    {isSet && (
                      <button
                        type="button"
                        className="icon-tiny"
                        title="Bỏ tiêu chí"
                        onClick={() => deleteCriterion(field)}
                      >
                        <IconX size={12} />
                      </button>
                    )}
                  </div>
                </div>

                {editingField === field ? (
                  <div className="inline-edit-row" style={{ marginTop: 6 }}>
                    <input
                      value={editVal}
                      onChange={(e) => setEditVal(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") saveCriterion(field);
                        if (e.key === "Escape") setEditingField(null);
                      }}
                      autoFocus
                    />
                    <button type="button" className="btn primary xs" onClick={() => saveCriterion(field)}>
                      Lưu
                    </button>
                  </div>
                ) : (
                  <div className={`criteria-simple-val ${!isSet ? "muted-text" : ""}`}>
                    {formatCrit(field, crit.value)}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </section>

      {/* Clean 3-Tab Personal Activity */}
      {overview && (
        <section className="panel-surface">
          <div className="history-subnav" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={innerTab === "saved"}
              className={`subtab-btn ${innerTab === "saved" ? "active" : ""}`}
              onClick={() => setInnerTab("saved")}
            >
              <IconBookmark size={14} />
              <span>Căn đã lưu & đã xem ({overview.stats.seen_count})</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={innerTab === "bookings"}
              className={`subtab-btn ${innerTab === "bookings" ? "active" : ""}`}
              onClick={() => setInnerTab("bookings")}
            >
              <IconCalendar size={14} />
              <span>Lịch hẹn xem nhà ({overview.bookings.length})</span>
            </button>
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
          </div>

          {innerTab === "saved" && (
            <div className="clean-listing-stack">
              {overview.memory.shortlist_listings.length === 0 &&
              overview.memory.seen_listings.length === 0 ? (
                <div className="empty-hint">Chưa có căn hộ nào đã lưu hoặc đã xem.</div>
              ) : (
                <>
                  {overview.memory.shortlist_listings.map(renderApartmentRow)}
                  {overview.memory.seen_listings
                    .filter((x) => !shortlistSet.has(x.id))
                    .map(renderApartmentRow)}
                </>
              )}
            </div>
          )}

          {innerTab === "bookings" && (
            <div className="clean-listing-stack">
              {overview.bookings.length === 0 ? (
                <div className="empty-hint">Bạn chưa có lịch hẹn xem nhà nào.</div>
              ) : (
                overview.bookings.map((b) => (
                  <div key={b.id} className="clean-listing-row">
                    <div className="clean-listing-head">
                      <h4 className="clean-listing-title">{b.listing_title}</h4>
                      <span className="tag confirmed">{formatSlotShort(b.slot)}</span>
                    </div>
                    <div className="clean-listing-specs">
                      <span>{b.listing_area}</span>
                      {b.price_vnd ? (
                        <>
                          <span>·</span>
                          <span>{formatVnd(b.price_vnd)}/tháng</span>
                        </>
                      ) : null}
                    </div>
                  </div>
                ))
              )}
            </div>
          )}

          {innerTab === "sessions" && (
            <div className="sessions-split">
              <div className="sessions-list">
                {overview.sessions.length === 0 ? (
                  <div className="empty-hint">Chưa có cuộc trò chuyện nào.</div>
                ) : (
                  overview.sessions.map((s, idx) => (
                    <div
                      key={s.session_id}
                      className={`session-row ${s.session_id === selectedSessionId ? "selected" : ""}`}
                      onClick={() => setSelectedSessionId(s.session_id)}
                      role="button"
                      tabIndex={0}
                      onKeyDown={(e) => e.key === "Enter" && setSelectedSessionId(s.session_id)}
                    >
                      <div className="session-row-top">
                        <span className="session-id">
                          {s.first_user_text
                            ? s.first_user_text.slice(0, 44)
                            : `Cuộc trò chuyện #${overview.sessions.length - idx}`}
                        </span>
                        {s.session_id === activeSessionId && (
                          <span className="tag confirmed">Hiện tại</span>
                        )}
                      </div>
                      <div className="session-row-foot">
                        <span>{s.turn_count} lượt trao đổi</span>
                        <span>{s.updated_at.slice(0, 16).replace("T", " ")}</span>
                      </div>
                    </div>
                  ))
                )}
              </div>

              <div className="session-transcript-pane">
                {!selectedSession ? (
                  <div className="empty-hint">Chọn một cuộc trò chuyện để xem lại.</div>
                ) : (
                  <>
                    <div className="transcript-head">
                      <div className="transcript-title">
                        {selectedSession.first_user_text || "Phiên trò chuyện mới"}
                      </div>
                      <div className="row-actions">
                        <button
                          type="button"
                          className="btn primary xs"
                          onClick={() => onResumeSession(selectedSession.session_id, selectedSession.user_id)}
                        >
                          <IconPlay size={11} />
                          <span>Tiếp tục</span>
                        </button>
                        <button
                          type="button"
                          className="btn ghost xs"
                          aria-label="Xóa"
                          onClick={async () => {
                            await api.deleteHistorySession(selectedSession.session_id);
                            setSelectedSessionId(null);
                            await loadAll();
                          }}
                        >
                          <IconTrash size={12} />
                        </button>
                      </div>
                    </div>

                    {sessionMessages.length === 0 ? (
                      <div className="empty-hint">Chưa có tin nhắn trong cuộc trò chuyện này.</div>
                    ) : (
                      <div className="transcript-stream">
                        {sessionMessages.map((m) => (
                          <div key={m.id} className={`transcript-msg ${m.role}`}>
                            <div className="transcript-msg-meta">
                              <strong>{m.role === "user" ? "Bạn" : "GoFind"}</strong>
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
        </section>
      )}
    </div>
  );
};

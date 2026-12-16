import React, { useEffect, useRef, useState } from "react";
import { api, formatVnd } from "../api";
import { ActiveScenarioGuide, ChatTurnResponse, PendingActionCard } from "../types";
import { ConfirmCard } from "./ConfirmCard";
import {
  IconArrowRight,
  IconBookmark,
  IconMapPin,
  IconSend,
  IconX,
} from "./Icons";

export interface ChatItem {
  id: string;
  role: "user" | "assistant";
  text: string;
  data?: ChatTurnResponse;
}

interface Props {
  sessionId: string | null;
  items: ChatItem[];
  refreshSignal: number;
  scenarioGuide?: ActiveScenarioGuide | null;
  onDismissScenarioGuide?: () => void;
  onOpenMyProfile?: () => void;
  onAppendItems: (next: ChatItem[], newSessionId: string) => void;
  onUpdateActionCard: (
    oldId: string,
    newCard: PendingActionCard,
    linkedUpdate?: PendingActionCard | null
  ) => void;
  onAfterTurn: () => Promise<void>;
  onToast: (msg: string, isError?: boolean) => void;
}

const PET_POLICY_LABEL: Record<string, string> = {
  all_ok: "Nuôi thú cưng",
  cat_ok: "Nuôi mèo",
  dog_ok: "Nuôi chó",
  none: "Không thú cưng",
  no_pets: "Không thú cưng",
  unknown: "Thú cưng: hỏi chủ",
};

const QUICK_SUGGESTIONS = [
  {
    short: "2PN Bình Thạnh / Phú Nhuận ≤ 12tr, nuôi mèo, hẹn xem T7",
    text: "Tìm cho mình căn thuê ở Bình Thạnh hoặc Phú Nhuận, tối đa 12 triệu, 2 phòng ngủ, nuôi mèo được. Chọn 3 căn tốt nhất, so sánh quãng đường tới quận 1, rồi đặt lịch xem căn tốt nhất vào thứ 7 này và soạn sẵn tin nhắn cho chủ nhà.",
  },
  {
    short: "Studio Quận 1 hoặc Thảo Điền dưới 10 triệu",
    text: "Tìm căn studio ở Quận 1 hoặc Quận 2 dưới 10 triệu, cho nuôi mèo, so sánh khoảng cách tới Bitexco",
  },
  {
    short: "Căn hộ gần sân bay / Etown dưới 11 triệu",
    text: "Tìm căn 2PN ở Tân Bình hoặc Phú Nhuận tối đa 11 triệu, so sánh khoảng cách tới Etown Cộng Hòa",
  },
  {
    short: "Có căn nào mới hợp nhu cầu của mình?",
    text: "Có căn nào mới không?",
  },
];

export const ChatPanel: React.FC<Props> = ({
  sessionId,
  items,
  refreshSignal,
  scenarioGuide,
  onDismissScenarioGuide,
  onOpenMyProfile,
  onAppendItems,
  onUpdateActionCard,
  onAfterTurn,
  onToast,
}) => {
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [briefPills, setBriefPills] = useState<string[]>([]);
  const [expandedExtras, setExpandedExtras] = useState<Record<string, boolean>>({});
  const endRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [items.length, loading]);

  useEffect(() => {
    api
      .getBrief()
      .then((res) => {
        const crit = res?.brief?.criteria || {};
        const pills: string[] = [];
        if (crit.areas?.status !== "missing" && Array.isArray(crit.areas?.value)) {
          pills.push(crit.areas.value.join(", "));
        }
        if (crit.budget_max_vnd?.status !== "missing" && crit.budget_max_vnd?.value != null) {
          pills.push(`≤ ${formatVnd(crit.budget_max_vnd.value)}`);
        }
        if (crit.bedrooms?.status !== "missing" && crit.bedrooms?.value != null) {
          pills.push(Number(crit.bedrooms.value) === 0 ? "Studio" : `${crit.bedrooms.value}PN`);
        }
        if (crit.pets?.status !== "missing" && Array.isArray(crit.pets?.value) && crit.pets.value.length) {
          const map: Record<string, string> = { cat: "mèo", dog: "chó" };
          pills.push(`Nuôi ${crit.pets.value.map((p: string) => map[p] || p).join(", ")}`);
        }
        if (crit.commute_place?.status !== "missing" && crit.commute_place?.value?.name) {
          pills.push(`Gần ${crit.commute_place.value.name}`);
        }
        setBriefPills(pills);
      })
      .catch(() => {});
  }, [refreshSignal]);

  const toggleExtra = (key: string) => {
    setExpandedExtras((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const sendMessage = async (text: string | null, quickReply?: any, labelOverride?: string) => {
    if (loading) return;
    if (!text?.trim() && !quickReply) return;
    const displayText = labelOverride || quickReply?.label || text || "";
    const userItem: ChatItem = {
      id: `u_${Date.now()}`,
      role: "user",
      text: displayText,
    };
    setLoading(true);
    setInput("");
    try {
      const res: ChatTurnResponse = await api.chat({
        session_id: sessionId,
        text: text?.trim() || null,
        quick_reply: quickReply || null,
      });
      const asstItem: ChatItem = {
        id: `a_${Date.now()}_${res.turn}`,
        role: "assistant",
        text: res.assistant_text,
        data: res,
      };
      onAppendItems([userItem, asstItem], res.session_id);
      await onAfterTurn();
    } catch (e: any) {
      onToast(e.message, true);
    } finally {
      setLoading(false);
      inputRef.current?.focus();
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage(input);
    }
  };

  const renderComposer = (centered = false) => (
    <form
      className={`composer-box ${centered ? "composer-hero" : ""}`}
      onSubmit={(e) => {
        e.preventDefault();
        sendMessage(input);
      }}
    >
      <textarea
        ref={inputRef}
        rows={centered ? 2 : 1}
        aria-label="Nhập nhu cầu tìm nhà"
        placeholder="Ví dụ: Căn 2 phòng ngủ Bình Thạnh dưới 12 triệu, cho nuôi mèo..."
        value={input}
        disabled={loading}
        onChange={(e) => setInput(e.target.value)}
        onKeyDown={handleKeyDown}
      />
      <div className="composer-simple-foot">
        <span className="composer-subtle-note">
          {briefPills.length > 0 && centered ? `Đang nhớ: ${briefPills.join(" · ")}` : ""}
        </span>
        <button
          className="send-btn"
          type="submit"
          aria-label="Tìm căn hộ"
          disabled={loading || !input.trim()}
        >
          <IconSend size={15} />
          <span>Tìm nhà</span>
        </button>
      </div>
    </form>
  );

  // Calm centered hero when conversation hasn't started
  if (items.length === 0 && !loading) {
    return (
      <div className="chat-centered-shell">
        <section className="hero-minimal">
          <h1 className="hero-minimal-title">Tìm căn hộ thuê tại TP.HCM</h1>
          <p className="hero-minimal-sub">
            Nhập khu vực, ngân sách hoặc nhu cầu ở của bạn.
          </p>

          {scenarioGuide && (
            <div className="scenario-guide-bar" style={{ textAlign: "left", marginBottom: 14 }}>
              <div className="scenario-guide-top">
                <div className="scenario-guide-title">
                  <span className="rank-pill is-top">{scenarioGuide.code}</span>
                  <strong>{scenarioGuide.title}</strong>
                </div>
                {onDismissScenarioGuide && (
                  <button
                    type="button"
                    className="icon-tiny"
                    aria-label="Đóng gợi ý"
                    onClick={onDismissScenarioGuide}
                  >
                    <IconX size={13} />
                  </button>
                )}
              </div>
              <div className="scenario-guide-chips">
                {scenarioGuide.prompts.map((pr, idx) => (
                  <button
                    key={idx}
                    type="button"
                    className="btn xs"
                    onClick={() => sendMessage(pr.text)}
                  >
                    {pr.label.replace(/\s*\(0 tok\)/g, "")}
                  </button>
                ))}
              </div>
            </div>
          )}

          {renderComposer(true)}

          <div className="hero-pills-wrap">
            {QUICK_SUGGESTIONS.map((s, idx) => (
              <button
                key={idx}
                type="button"
                className="hero-suggestion-pill"
                onClick={() => sendMessage(s.text)}
              >
                <span>{s.short}</span>
              </button>
            ))}
          </div>
        </section>
      </div>
    );
  }

  return (
    <div className="chat-centered-column">
      {briefPills.length > 0 && (
        <div className="active-criteria-bar">
          <div className="active-criteria-pills">
            <IconBookmark size={13} />
            <span>{briefPills.join("  ·  ")}</span>
          </div>
          {onOpenMyProfile && (
            <button type="button" className="link-btn" onClick={onOpenMyProfile}>
              <span>Tùy chỉnh</span>
              <IconArrowRight size={11} />
            </button>
          )}
        </div>
      )}

      <div className="chat-stream">
        {items.map((item) => {
          const cmpKey = `${item.id}_cmp`;
          const draftKey = `${item.id}_draft`;
          const placeTarget = item.data?.compare_table?.place_name;
          return (
            <article key={item.id} className={`turn-block ${item.role}`}>
              {item.role === "user" ? (
                <div className="user-bubble">{item.text}</div>
              ) : (
                <div className="assistant-entry">
                  <p className="assistant-prose">{item.text}</p>

                  {item.data?.assumptions &&
                    item.data.assumptions.some((a) => a.edit_options && a.edit_options.length > 0) && (
                      <div className="inline-assumption-chips">
                        {item.data.assumptions.map((asm) =>
                          asm.edit_options?.map((opt) => (
                            <button
                              key={`${asm.id}_${opt.label}`}
                              type="button"
                              className="subtle-chip-btn"
                              disabled={loading}
                              onClick={() => sendMessage(null, opt.quick_reply, opt.label)}
                            >
                              {opt.label}
                            </button>
                          ))
                        )}
                      </div>
                    )}

                  {item.data?.listings && item.data.listings.length > 0 && (
                    <div className="clean-listing-stack">
                      {item.data.listings.map((l, idx) => (
                        <div
                          key={l.id}
                          className={`clean-listing-row ${idx === 0 ? "is-top" : ""}`}
                        >
                          <div className="clean-listing-head">
                            <div className="clean-listing-title-wrap">
                              <span className={`clean-rank ${idx === 0 ? "is-top" : ""}`}>
                                #{idx + 1}
                              </span>
                              <h3 className="clean-listing-title">{l.title}</h3>
                            </div>
                            <strong className="clean-listing-price">
                              {formatVnd(l.price_vnd)}
                              <span>/tháng</span>
                            </strong>
                          </div>

                          <div className="clean-listing-addr">
                            <IconMapPin size={13} />
                            <span>{l.address_hint || l.area}</span>
                          </div>

                          <div className="clean-listing-foot">
                            <div className="clean-listing-specs">
                              <span>{l.bedrooms === 0 ? "Studio" : `${l.bedrooms}PN`}</span>
                              <span>·</span>
                              <span>{Math.round(l.size_m2)} m²</span>
                              <span>·</span>
                              <span>{PET_POLICY_LABEL[l.pet_policy] || l.pet_policy}</span>
                              {l.distance_km_est != null && (
                                <>
                                  <span>·</span>
                                  <span>
                                    ~{l.distance_km_est} km{placeTarget ? ` tới ${placeTarget}` : ""}
                                  </span>
                                </>
                              )}
                            </div>

                            <button
                              type="button"
                              className="link-btn"
                              disabled={loading}
                              onClick={() =>
                                sendMessage(`Cho mình xem chi tiết nội thất và chi phí điện nước căn ${l.id}`)
                              }
                            >
                              <span>Chi tiết</span>
                              <IconArrowRight size={11} />
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}

                  {/* Progressive disclosure: Compare Table & Draft Preview tucked cleanly unless clicked */}
                  {((item.data?.compare_table && item.data.compare_table.rows.length > 1) ||
                    item.data?.draft_preview) && (
                    <div className="progressive-toggles">
                      {item.data?.compare_table && item.data.compare_table.rows.length > 1 && (
                        <button
                          type="button"
                          className="subtle-chip-btn"
                          onClick={() => toggleExtra(cmpKey)}
                        >
                          {expandedExtras[cmpKey] ? "Ẩn bảng so sánh" : "Xem bảng so sánh"}
                        </button>
                      )}
                      {item.data?.draft_preview && (
                        <button
                          type="button"
                          className="subtle-chip-btn"
                          onClick={() => toggleExtra(draftKey)}
                        >
                          {expandedExtras[draftKey]
                            ? "Ẩn tin nhắn nháp"
                            : `Xem tin nhắn soạn sẵn cho ${item.data.draft_preview.owner_name}`}
                        </button>
                      )}
                    </div>
                  )}

                  {expandedExtras[cmpKey] && item.data?.compare_table && (
                    <div className="table-section">
                      <div className="table-scroll">
                        <table className="minimal-table">
                          <thead>
                            <tr>
                              <th>#</th>
                              <th>Căn hộ</th>
                              <th>Khu vực</th>
                              <th className="num">Giá thuê</th>
                              <th className="num">m²</th>
                              <th className="num">Khoảng cách</th>
                            </tr>
                          </thead>
                          <tbody>
                            {item.data.compare_table.rows.map((r) => (
                              <tr key={r.id}>
                                <td>{r.rank}</td>
                                <td>{r.title.slice(0, 40)}</td>
                                <td>{r.area}</td>
                                <td className="num">{formatVnd(r.price_vnd)}</td>
                                <td className="num">{r.size_m2}</td>
                                <td className="num">
                                  {r.distance_km_est != null ? `~${r.distance_km_est} km` : "—"}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}

                  {expandedExtras[draftKey] && item.data?.draft_preview && (
                    <div className="draft-preview-block">
                      <p className="draft-preview-text">{item.data.draft_preview.text}</p>
                    </div>
                  )}

                  {item.data?.question && (
                    <div className="clarify-simple">
                      <div className="clarify-simple-q">{item.data.question.text}</div>
                      <div className="quick-reply-row">
                        {item.data.question.options.map((opt) => (
                          <button
                            key={opt.label}
                            type="button"
                            className="qr-option"
                            disabled={loading}
                            onClick={() => sendMessage(null, opt.quick_reply, opt.label)}
                          >
                            {opt.label}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  {item.data?.pending_actions && item.data.pending_actions.length > 0 && (
                    <div className="confirm-stack">
                      {item.data.pending_actions.map((card) => (
                        <ConfirmCard
                          key={card.action_id}
                          card={card}
                          onCardUpdated={onUpdateActionCard}
                          onToast={onToast}
                          onAfterConfirm={onAfterTurn}
                        />
                      ))}
                    </div>
                  )}
                </div>
              )}
            </article>
          );
        })}

        {loading && (
          <div className="skeleton-turn" aria-live="polite">
            <div className="skel-line w-62" />
            <div className="skel-line w-85" />
          </div>
        )}
        <div ref={endRef} />
      </div>

      <div className="composer-dock">
        {scenarioGuide && (
          <div className="scenario-guide-bar">
            <div className="scenario-guide-top">
              <div className="scenario-guide-title">
                <span className="rank-pill is-top">{scenarioGuide.code}</span>
                <strong>{scenarioGuide.title}</strong>
              </div>
              {onDismissScenarioGuide && (
                <button
                  type="button"
                  className="icon-tiny"
                  aria-label="Đóng gợi ý"
                  onClick={onDismissScenarioGuide}
                >
                  <IconX size={13} />
                </button>
              )}
            </div>
            <div className="scenario-guide-chips">
              {scenarioGuide.prompts.map((pr, idx) => (
                <button
                  key={idx}
                  type="button"
                  className="btn xs"
                  disabled={loading}
                  onClick={() => sendMessage(pr.text)}
                >
                  {pr.label.replace(/\s*\(0 tok\)/g, "")}
                </button>
              ))}
            </div>
          </div>
        )}

        {renderComposer(false)}
      </div>
    </div>
  );
};

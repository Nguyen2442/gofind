import React, { useEffect, useRef, useState } from "react";
import { api, formatSlotShort, formatVnd } from "../api";
import { ActiveScenarioGuide, ChatTurnResponse, PendingActionCard } from "../types";
import { ConfirmCard } from "./ConfirmCard";
import {
  IconAlert,
  IconArrowRight,
  IconClock,
  IconHelp,
  IconMail,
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
  scenarioGuide?: ActiveScenarioGuide | null;
  onDismissScenarioGuide?: () => void;
  onOpenHistory?: () => void;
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
  all_ok: "Cho nuôi thú cưng",
  cat_ok: "Cho nuôi mèo",
  dog_ok: "Cho nuôi chó",
  none: "Không thú cưng",
  no_pets: "Không thú cưng",
  unknown: "Thú cưng: hỏi chủ",
};

const STARTER_CARDS = [
  {
    label: "Căn hộ 2 phòng ngủ · Gần trung tâm",
    title: "Tìm căn 2PN Bình Thạnh hoặc Phú Nhuận dưới 12 triệu, nuôi mèo, gần Quận 1 và hẹn xem thứ 7",
    text: "Tìm cho mình căn thuê ở Bình Thạnh hoặc Phú Nhuận, tối đa 12 triệu, 2 phòng ngủ, nuôi mèo được. Chọn 3 căn tốt nhất, so sánh quãng đường tới quận 1, rồi đặt lịch xem căn tốt nhất vào thứ 7 này và soạn sẵn tin nhắn cho chủ nhà.",
  },
  {
    label: "Studio đủ nội thất · Khu trung tâm",
    title: "Tìm căn Studio ở Quận 1 hoặc Thảo Điền dưới 10 triệu, cho nuôi mèo",
    text: "Tìm căn studio ở Quận 1 hoặc Quận 2 dưới 10 triệu, cho nuôi mèo, so sánh khoảng cách tới Bitexco",
  },
  {
    label: "Gần văn phòng & sân bay",
    title: "Căn hộ 1–2 phòng ngủ ở Tân Bình hoặc Phú Nhuận dưới 11 triệu, gần Etown",
    text: "Tìm căn 2PN ở Tân Bình hoặc Phú Nhuận tối đa 11 triệu, so sánh khoảng cách tới Etown Cộng Hòa",
  },
  {
    label: "Cập nhật theo nhu cầu đã lưu",
    title: "Có căn nào mới đăng phù hợp với nhu cầu của mình không?",
    text: "Có căn nào mới không?",
  },
];

export const ChatPanel: React.FC<Props> = ({
  sessionId,
  items,
  scenarioGuide,
  onDismissScenarioGuide,
  onAppendItems,
  onUpdateActionCard,
  onAfterTurn,
  onToast,
}) => {
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [showQuickMenu, setShowQuickMenu] = useState(false);
  const endRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [items.length, loading]);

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
    setShowQuickMenu(false);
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

  return (
    <div className="chat-column">
      <div className="chat-stream">
        {items.length === 0 && (
          <section className="empty-editorial">
            <p className="editorial-kicker">THUÊ CĂN HỘ & NHÀ Ở · TP.HCM</p>
            <h1 className="editorial-headline">
              Bạn đang tìm căn hộ như thế nào tại TP.HCM?
            </h1>
            <p className="editorial-sub">
              Chia sẻ khu vực, mức giá hoặc tiện ích mong muốn — GoFind giúp bạn chọn căn phù hợp, xem địa chỉ cụ thể và đặt lịch hẹn xem nhà.
            </p>

            <div className="starter-cards-grid">
              {STARTER_CARDS.map((p, idx) => (
                <button
                  key={idx}
                  type="button"
                  className="starter-card"
                  disabled={loading}
                  onClick={() => sendMessage(p.text)}
                >
                  <div>
                    <span className="starter-card-label">{p.label}</span>
                    <span className="starter-card-text">{p.title}</span>
                  </div>
                  <IconArrowRight size={15} className="starter-arrow" />
                </button>
              ))}
            </div>
          </section>
        )}

        {items.map((item) => (
          <article key={item.id} className={`turn-block ${item.role}`}>
            {item.role === "user" ? (
              <div className="user-bubble">{item.text}</div>
            ) : (
              <div className="assistant-entry">
                <div className="assistant-meta">
                  <span className="assistant-name">GoFind</span>
                </div>

                <p className="assistant-prose">{item.text}</p>

                {item.data?.assumptions && item.data.assumptions.length > 0 && (
                  <div className="assumptions-list">
                    {item.data.assumptions.map((asm) => (
                      <div key={asm.id} className="assumption-row">
                        <span className="assumption-label">Đang lọc theo</span>
                        <span className="assumption-text">{asm.text}</span>
                        {asm.edit_options && asm.edit_options.length > 0 && (
                          <div className="assumption-actions">
                            {asm.edit_options.map((opt) => (
                              <button
                                key={opt.label}
                                type="button"
                                className="btn xs"
                                disabled={loading}
                                onClick={() => sendMessage(null, opt.quick_reply, opt.label)}
                              >
                                {opt.label}
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}

                {item.data?.listings && item.data.listings.length > 0 && (
                  <div className="listing-grid">
                    {item.data.listings.map((l, idx) => (
                      <div
                        key={l.id}
                        className={`listing-item ${idx === 0 ? "is-top" : ""}`}
                        style={{ animationDelay: `${idx * 45}ms` }}
                      >
                        <div className="listing-item-top">
                          <div className="listing-rank-row">
                            <span className={`rank-pill ${idx === 0 ? "is-top" : ""}`}>
                              {idx === 0 ? "Phù hợp nhất" : `Lựa chọn #${idx + 1}`}
                            </span>
                            {l.stale_price && (
                              <span className="tag warn">
                                <IconAlert size={11} />
                                Giá cập nhật cũ
                              </span>
                            )}
                          </div>
                          <div className="listing-price-block">
                            <strong className="listing-price">{formatVnd(l.price_vnd)}</strong>
                            <span className="price-unit">/tháng</span>
                          </div>
                        </div>

                        <h3 className="listing-name">{l.title}</h3>

                        <div className="listing-address-line">
                          <IconMapPin size={13} />
                          <span>{l.address_hint || l.area}</span>
                        </div>

                        <div className="listing-spec-strip">
                          <span>{l.bedrooms === 0 ? "Studio" : `${l.bedrooms} phòng ngủ`}</span>
                          <span className="listing-spec-dot">·</span>
                          <span>{Math.round(l.size_m2)} m²</span>
                          <span className="listing-spec-dot">·</span>
                          <span>{PET_POLICY_LABEL[l.pet_policy] || l.pet_policy}</span>
                          {l.distance_km_est != null && (
                            <>
                              <span className="listing-spec-dot">·</span>
                              <span>~{l.distance_km_est} km</span>
                            </>
                          )}
                        </div>

                        <div className="listing-foot">
                          <div className="owner-line">
                            <span>{l.contact.name}</span>
                            <code className="phone-code">{l.contact.phone}</code>
                          </div>
                          <div className="listing-foot-row">
                            {l.viewing_slots.length > 0 ? (
                              <div className="slot-line">
                                <IconClock size={12} />
                                <span>Lịch trống: {l.viewing_slots.slice(0, 2).map(formatSlotShort).join(" · ")}</span>
                              </div>
                            ) : (
                              <span />
                            )}
                            <button
                              type="button"
                              className="link-btn"
                              disabled={loading}
                              onClick={() =>
                                sendMessage(`Cho mình hỏi chi tiết địa chỉ, nội thất và chi phí điện nước căn ${l.id}`)
                              }
                            >
                              <span>Chi tiết</span>
                              <IconArrowRight size={11} />
                            </button>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                {item.data?.compare_table && item.data.compare_table.rows.length > 0 && (
                  <div className="table-section">
                    <div className="table-caption">
                      <span>So sánh nhanh các căn phù hợp</span>
                      <span className="table-note">{item.data.compare_table.distance_note}</span>
                    </div>
                    <div className="table-scroll">
                      <table className="minimal-table">
                        <thead>
                          <tr>
                            <th>#</th>
                            <th>Căn hộ</th>
                            <th>Khu vực</th>
                            <th className="num">Giá thuê</th>
                            <th className="num">Diện tích</th>
                            <th>Thú cưng</th>
                            <th className="num">Khoảng cách</th>
                          </tr>
                        </thead>
                        <tbody>
                          {item.data.compare_table.rows.map((r) => (
                            <tr key={r.id}>
                              <td>{r.rank}</td>
                              <td>{r.title.slice(0, 42)}</td>
                              <td>{r.area}</td>
                              <td className="num">{formatVnd(r.price_vnd)}</td>
                              <td className="num">{r.size_m2} m²</td>
                              <td>{PET_POLICY_LABEL[r.pet_policy] || r.pet_policy}</td>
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

                {item.data?.draft_preview && (
                  <div className="draft-preview-block">
                    <div className="draft-preview-head">
                      <IconMail size={14} />
                      <span>Tin nhắn dự kiến gửi {item.data.draft_preview.owner_name}</span>
                    </div>
                    <p className="draft-preview-text">{item.data.draft_preview.text}</p>
                  </div>
                )}

                {item.data?.question && (
                  <div className="clarify-card">
                    <div className="clarify-question">
                      <IconHelp size={15} />
                      <span>{item.data.question.text}</span>
                    </div>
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
        ))}

        {loading && (
          <div className="skeleton-turn" aria-live="polite" aria-label="Đang tìm căn hộ phù hợp">
            <div className="skel-line w-28" />
            <div className="skel-line w-85" />
            <div className="skel-line w-62" />
            <div className="skel-grid">
              <div className="skel-card" />
              <div className="skel-card" />
            </div>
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
                <span className="tag neutral">{scenarioGuide.userId}</span>
              </div>
              {onDismissScenarioGuide && (
                <button
                  type="button"
                  className="icon-tiny"
                  aria-label="Đóng gợi ý kịch bản"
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

        {items.length > 0 && showQuickMenu && (
          <div className="quick-drawer">
            <div className="quick-drawer-head">
              <span>Câu hỏi gợi ý</span>
              <button type="button" className="link-btn" onClick={() => setShowQuickMenu(false)}>
                Đóng
              </button>
            </div>
            <div className="quick-drawer-list">
              {STARTER_CARDS.map((p, idx) => (
                <button
                  key={idx}
                  type="button"
                  className="quick-mini-btn"
                  disabled={loading}
                  onClick={() => sendMessage(p.text)}
                >
                  <span style={{ color: "var(--accent)", fontWeight: 600, fontSize: 11 }}>{p.label}</span>
                  <span>{p.title}</span>
                </button>
              ))}
            </div>
          </div>
        )}

        <form
          className="composer-box"
          onSubmit={(e) => {
            e.preventDefault();
            sendMessage(input);
          }}
        >
          <textarea
            ref={inputRef}
            rows={1}
            aria-label="Nhập nhu cầu tìm nhà"
            placeholder="Nhập khu vực, mức giá, số phòng ngủ hoặc câu hỏi về căn hộ..."
            value={input}
            disabled={loading}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
          />
          <div className="composer-foot">
            <div className="composer-left-tools">
              {items.length > 0 && (
                <button
                  type="button"
                  className="btn ghost xs"
                  onClick={() => setShowQuickMenu((v) => !v)}
                >
                  Gợi ý tìm nhanh
                </button>
              )}
            </div>
            <button
              className="send-btn"
              type="submit"
              aria-label="Gửi tin nhắn"
              disabled={loading || !input.trim()}
            >
              <IconSend size={15} />
              <span>Tìm ngay</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};

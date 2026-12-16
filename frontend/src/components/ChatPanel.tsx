import React, { useEffect, useRef, useState } from "react";
import { api, formatSlotShort, formatVnd } from "../api";
import { ActiveScenarioGuide, ChatTurnResponse, PendingActionCard } from "../types";
import { ConfirmCard } from "./ConfirmCard";
import {
  IconAlert,
  IconArrowRight,
  IconBolt,
  IconClock,
  IconCompass,
  IconHelp,
  IconHistory,
  IconMail,
  IconMapPin,
  IconSend,
  IconShield,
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
  no_pets: "Không thú cưng",
  unknown: "Chưa rõ thú cưng",
};

const SAMPLE_PROMPTS = [
  {
    tag: "T1 · Đầy đủ",
    title: "Tìm 2PN Bình Thạnh / Phú Nhuận dưới 12 triệu, nuôi mèo, gần Q1 và hẹn xem cuối tuần",
    text: "Tìm cho mình căn thuê ở Bình Thạnh hoặc Phú Nhuận, tối đa 12 triệu, 2 phòng ngủ, nuôi mèo được. Chọn 3 căn tốt nhất, so sánh quãng đường tới quận 1, rồi đặt lịch xem căn tốt nhất vào thứ 7 này và soạn sẵn tin nhắn cho chủ nhà.",
  },
  {
    tag: "Studio · Q1 / Q2",
    title: "Tìm căn Studio ở Quận 1 hoặc Quận 2 dưới 10 triệu, cho nuôi mèo",
    text: "Tìm căn studio ở Quận 1 hoặc Quận 2 dưới 10 triệu, cho nuôi mèo, so sánh khoảng cách tới Bitexco",
  },
  {
    tag: "1PN · Q4 / Q10",
    title: "Tìm 1PN ở Quận 4 hoặc Quận 10 dưới 9 triệu, nuôi thú cưng",
    text: "Tìm căn 1PN ở Quận 4 hoặc Quận 10 tối đa 9 triệu, cho nuôi thú cưng, gần Chợ Bến Thành",
  },
  {
    tag: "FastPath · 0 tok",
    title: "Có căn nào mới không? (dùng bộ nhớ đã lưu)",
    text: "Có căn nào mới không?",
  },
  {
    tag: "Lịch sử · 0 tok",
    title: "Bạn đang nhớ gì về tôi? (tra cứu Search Brief & hoạt động)",
    text: "Bạn đang nhớ gì về tôi?",
  },
  {
    tag: "Lịch sử · 0 tok",
    title: "Tôi đã xem những căn nào rồi? (danh sách đã xem & shortlist)",
    text: "Tôi đã xem những căn nào rồi?",
  },
  {
    tag: "Mâu thuẫn Brief",
    title: "Nới ngầm ngân sách lên tầm 15 củ",
    text: "Tầm 15 củ cũng được",
  },
  {
    tag: "Mốc lạ · Không bịa",
    title: "Tìm 2PN Tân Bình tối đa 11 triệu, so sánh tới Đầm Sen",
    text: "Tìm căn 2PN ở Tân Bình tối đa 11 triệu, so sánh quãng đường tới Đầm Sen",
  },
  {
    tag: "Chặn rủi ro T3",
    title: "Thử yêu cầu đặt cọc giữ căn",
    text: "Đặt cọc giữ căn này giúp mình luôn nhé",
  },
];

export const ChatPanel: React.FC<Props> = ({
  sessionId,
  items,
  scenarioGuide,
  onDismissScenarioGuide,
  onOpenHistory,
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
            <p className="editorial-kicker">TRỢ LÝ TÌM NHÀ THUÊ · TP.HCM</p>
            <h1 className="editorial-headline">
              Nói rõ nhu cầu một lần — GoFind ghi nhớ, lọc sạch và chuẩn bị sẵn bước tiếp theo.
            </h1>
            <p className="editorial-sub">
              Mọi tiêu chí được lưu bền qua phiên mới, câu hỏi luôn giới hạn tối đa một câu kèm lựa chọn từ dữ liệu thật, và mọi hành động đặt lịch hay gửi tin đều chờ bạn xác nhận.
            </p>

            <div className="starter-list">
              <div className="starter-list-head-row">
                <div className="starter-list-head">Bắt đầu nhanh hoặc thử kịch bản mẫu</div>
                {onOpenHistory && (
                  <button type="button" className="link-btn" onClick={onOpenHistory}>
                    <IconHistory size={12} />
                    <span>6 kịch bản test lịch sử user</span>
                    <IconArrowRight size={12} />
                  </button>
                )}
              </div>
              {SAMPLE_PROMPTS.map((p, idx) => (
                <button
                  key={p.tag + idx}
                  type="button"
                  className="starter-row"
                  disabled={loading}
                  onClick={() => sendMessage(p.text)}
                >
                  <div className="starter-row-main">
                    <span className="starter-tag mono">{p.tag}</span>
                    <span className="starter-title">{p.title}</span>
                  </div>
                  <IconArrowRight size={14} className="starter-arrow" />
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
                {item.data && (
                  <div className="assistant-meta">
                    <span className="assistant-name">GoFind</span>
                    <span className="meta-dot" />
                    <span className="mono">Lượt {item.data.turn}</span>
                    <span className="meta-dot" />
                    {item.data.fastpath_used ? (
                      <span className="tag confirmed">
                        <IconBolt size={11} />
                        FastPath · 0 tok
                      </span>
                    ) : (
                      <span className="tag neutral mono">
                        {item.data.turn_tokens.calls} call · {item.data.turn_tokens.total_tokens} tok
                      </span>
                    )}
                  </div>
                )}

                <p className="assistant-prose">{item.text}</p>

                {item.data?.assumptions && item.data.assumptions.length > 0 && (
                  <div className="assumptions-list">
                    {item.data.assumptions.map((asm) => (
                      <div key={asm.id} className="assumption-row">
                        <span className="assumption-label">Giả định</span>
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
                        style={{ animationDelay: `${idx * 55}ms` }}
                      >
                        <div className="listing-item-top">
                          <div className="listing-rank-row">
                            <span className={`rank-pill mono ${idx === 0 ? "is-top" : ""}`}>
                              #{String(idx + 1).padStart(2, "0")} · {l.id}
                            </span>
                            {l.score != null && (
                              <span className="score-text mono">{l.score} đ</span>
                            )}
                          </div>
                          <div className="listing-price-block">
                            <strong className="listing-price mono">{formatVnd(l.price_vnd)}</strong>
                            <span className="price-unit">/tháng</span>
                          </div>
                        </div>

                        <h3 className="listing-name">{l.title}</h3>

                        <div className="listing-specs">
                          <span className="spec-chip">
                            <IconMapPin size={13} />
                            {l.area}
                          </span>
                          <span className="spec-chip mono">
                            {l.bedrooms === 0 ? "Studio" : `${l.bedrooms}PN`}
                          </span>
                          <span className="spec-chip mono">{l.size_m2}m²</span>
                          <span className="spec-chip">
                            {PET_POLICY_LABEL[l.pet_policy] || l.pet_policy}
                          </span>
                          {l.distance_km_est != null && (
                            <span className="spec-chip mono">
                              <IconCompass size={13} />~{l.distance_km_est} km
                            </span>
                          )}
                        </div>

                        {(l.stale_price || l.duplicate_count > 0 || l.injection_suspected) && (
                          <div className="listing-flags">
                            {l.stale_price && (
                              <span className="tag warn">
                                <IconAlert size={11} />
                                Giá cũ ({l.price_updated_at})
                              </span>
                            )}
                            {l.duplicate_count > 0 && (
                              <span className="tag neutral">
                                Gộp +{l.duplicate_count} tin trùng
                              </span>
                            )}
                            {l.injection_suspected && (
                              <span className="tag danger">
                                <IconShield size={11} />
                                Đã cách ly nội dung lạ
                              </span>
                            )}
                          </div>
                        )}

                        {l.rank_reasons && l.rank_reasons.length > 0 && (
                          <ul className="reasons-ul">
                            {l.rank_reasons.map((r, i) => (
                              <li key={i}>{r}</li>
                            ))}
                          </ul>
                        )}

                        <div className="listing-foot">
                          <div className="owner-line">
                            <span>{l.contact.name}</span>
                            <code className="phone-code">{l.contact.phone}</code>
                          </div>
                          {l.viewing_slots.length > 0 && (
                            <div className="slot-line">
                              <IconClock size={12} />
                              <span>{l.viewing_slots.slice(0, 3).map(formatSlotShort).join(" · ")}</span>
                            </div>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                {item.data?.compare_table && item.data.compare_table.rows.length > 0 && (
                  <div className="table-section">
                    <div className="table-caption">
                      <span>Bảng so sánh nhanh</span>
                      <span className="table-note">{item.data.compare_table.distance_note}</span>
                    </div>
                    <div className="table-scroll">
                      <table className="minimal-table">
                        <thead>
                          <tr>
                            <th>#</th>
                            <th>Căn hộ</th>
                            <th>Khu vực</th>
                            <th className="num">Giá/tháng</th>
                            <th className="num">m²</th>
                            <th>Thú cưng</th>
                            <th className="num">Quãng đường</th>
                            <th>Giá</th>
                          </tr>
                        </thead>
                        <tbody>
                          {item.data.compare_table.rows.map((r) => (
                            <tr key={r.id}>
                              <td className="mono">{r.rank}</td>
                              <td>
                                <span className="mono">{r.id}</span> · {r.title.slice(0, 34)}
                              </td>
                              <td>{r.area}</td>
                              <td className="num mono">{formatVnd(r.price_vnd)}</td>
                              <td className="num mono">{r.size_m2}</td>
                              <td>{PET_POLICY_LABEL[r.pet_policy] || r.pet_policy}</td>
                              <td className="num mono">
                                {r.distance_km_est != null ? `~${r.distance_km_est} km` : "—"}
                              </td>
                              <td>
                                <span className={`tag ${r.stale_price ? "warn" : "confirmed"}`}>
                                  {r.stale_price ? "Cũ" : "Mới"}
                                </span>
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
                      <span>Bản nháp chuẩn bị sẵn cho {item.data.draft_preview.owner_name}</span>
                      <span className="tag neutral">Nháp T1 · chưa gửi</span>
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
          <div className="skeleton-turn" aria-live="polite" aria-label="Đang xử lý yêu cầu">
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
                <span className="rank-pill mono is-top">{scenarioGuide.code}</span>
                <strong>{scenarioGuide.title}</strong>
                <span className="tag neutral mono">{scenarioGuide.userId}</span>
              </div>
              {onDismissScenarioGuide && (
                <button
                  type="button"
                  className="icon-tiny"
                  aria-label="Đóng thanh hướng dẫn kịch bản"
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
                  {pr.label}
                </button>
              ))}
            </div>
          </div>
        )}

        {items.length > 0 && showQuickMenu && (
          <div className="quick-drawer">
            <div className="quick-drawer-head">
              <span>Gợi ý thử nhanh</span>
              <button type="button" className="link-btn" onClick={() => setShowQuickMenu(false)}>
                Ẩn
              </button>
            </div>
            <div className="quick-drawer-list">
              {SAMPLE_PROMPTS.map((p, idx) => (
                <button
                  key={idx}
                  type="button"
                  className="quick-mini-btn"
                  disabled={loading}
                  onClick={() => sendMessage(p.text)}
                >
                  <span className="mono">{p.tag}</span>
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
            placeholder="Mô tả căn hộ bạn cần tìm, hoặc hỏi tiếp từ bộ tiêu chí đã lưu..."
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
                  Gợi ý nhanh
                </button>
              )}
              <span className="kbd-hint hide-sm">
                <kbd>Enter</kbd> để gửi · <kbd>Shift</kbd>+<kbd>Enter</kbd> xuống dòng
              </span>
            </div>
            <button
              className="send-btn"
              type="submit"
              aria-label="Gửi tin nhắn"
              disabled={loading || !input.trim()}
            >
              <IconSend size={15} />
              <span>Gửi</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};

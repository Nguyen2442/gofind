import React, { useEffect, useRef, useState } from "react";
import { api, formatVnd } from "../api";
import { ActiveScenarioGuide, ChatTurnResponse, PendingActionCard } from "../types";
import { ConfirmCard } from "./ConfirmCard";
import {
  IconArrowRight,
  IconBookmark,
  IconMapPin,
  IconMic,
  IconScale,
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
  compareIds: string[];
  scenarioGuide?: ActiveScenarioGuide | null;
  onDismissScenarioGuide?: () => void;
  onOpenMyProfile?: () => void;
  onOpenDetail: (listingId: string) => void;
  onToggleCompare: (listingId: string) => void;
  onCompareBatch: (listingIds: string[]) => void;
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
  compareIds,
  scenarioGuide,
  onDismissScenarioGuide,
  onOpenMyProfile,
  onOpenDetail,
  onToggleCompare,
  onCompareBatch,
  onAppendItems,
  onUpdateActionCard,
  onAfterTurn,
  onToast,
}) => {
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [listening, setListening] = useState(false);
  const [briefChips, setBriefChips] = useState<Array<{ field: string; label: string }>>([]);
  const [budgetMaxVnd, setBudgetMaxVnd] = useState<number | null>(null);
  const [expandedExtras, setExpandedExtras] = useState<Record<string, boolean>>({});
  const endRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);
  const recogRef = useRef<any>(null);

  const hasSpeechSupport =
    typeof window !== "undefined" &&
    Boolean((window as any).SpeechRecognition || (window as any).webkitSpeechRecognition);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [items.length, loading]);

  useEffect(() => {
    api
      .getBrief()
      .then((res) => {
        const crit = res?.brief?.criteria || {};
        const chips: Array<{ field: string; label: string }> = [];
        if (crit.areas?.status !== "missing" && Array.isArray(crit.areas?.value)) {
          chips.push({ field: "areas", label: crit.areas.value.join(", ") });
        }
        if (crit.budget_max_vnd?.status !== "missing" && crit.budget_max_vnd?.value != null) {
          chips.push({ field: "budget_max_vnd", label: `≤ ${formatVnd(crit.budget_max_vnd.value)}` });
          setBudgetMaxVnd(Number(crit.budget_max_vnd.value));
        } else {
          setBudgetMaxVnd(null);
        }
        if (crit.bedrooms?.status !== "missing" && crit.bedrooms?.value != null) {
          chips.push({
            field: "bedrooms",
            label: Number(crit.bedrooms.value) === 0 ? "Studio" : `${crit.bedrooms.value}PN`,
          });
        }
        if (crit.pets?.status !== "missing" && Array.isArray(crit.pets?.value) && crit.pets.value.length) {
          const map: Record<string, string> = { cat: "mèo", dog: "chó" };
          chips.push({
            field: "pets",
            label: `Nuôi ${crit.pets.value.map((p: string) => map[p] || p).join(", ")}`,
          });
        }
        if (crit.commute_place?.status !== "missing" && crit.commute_place?.value?.name) {
          chips.push({ field: "commute_place", label: `Gần ${crit.commute_place.value.name}` });
        }
        if (crit.size_min_m2?.status !== "missing" && crit.size_min_m2?.value != null) {
          chips.push({ field: "size_min_m2", label: `≥ ${crit.size_min_m2.value}m²` });
        }
        setBriefChips(chips);
      })
      .catch(() => {});
  }, [refreshSignal]);

  const handleRemoveBriefChip = async (field: string, label: string) => {
    if (items.length > 0 && !loading) {
      await sendMessage(
        null,
        { kind: "delete_and_refresh", field, label: `Bỏ lọc ${label}` },
        `Bỏ lọc ${label}`
      );
      return;
    }
    try {
      await api.deleteBriefCriterion(field);
      setBriefChips((prev) => prev.filter((c) => c.field !== field));
      await onAfterTurn();
      onToast("Đã bỏ tiêu chí lọc.");
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const handleToggleVoice = () => {
    if (!hasSpeechSupport) return;
    if (listening && recogRef.current) {
      recogRef.current.stop();
      setListening(false);
      return;
    }
    const SpeechRec = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    const recog = new SpeechRec();
    recog.lang = "vi-VN";
    recog.interimResults = false;
    recog.maxAlternatives = 1;
    recog.onstart = () => setListening(true);
    recog.onend = () => setListening(false);
    recog.onerror = () => {
      setListening(false);
      onToast("Không nhận được âm thanh từ micro.", true);
    };
    recog.onresult = (ev: any) => {
      const transcript = ev.results?.[0]?.[0]?.transcript || "";
      if (transcript) {
        setInput((prev) => (prev ? `${prev} ${transcript}` : transcript));
        inputRef.current?.focus();
      }
    };
    recogRef.current = recog;
    recog.start();
  };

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
    if (inputRef.current) {
      inputRef.current.style.height = "";
    }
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
    // Guard against macOS/Windows Vietnamese IME (Telex/VNI) composition Enter commit
    if (e.nativeEvent.isComposing || e.keyCode === 229) {
      return;
    }
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage(input);
    }
  };

  const handleInputChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setInput(e.target.value);
    const el = e.target;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 136)}px`;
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
        onChange={handleInputChange}
        onKeyDown={handleKeyDown}
      />
      <div className="composer-simple-foot">
        <span className="composer-subtle-note">
          {briefChips.length > 0 && centered
            ? `Đang nhớ: ${briefChips.map((c) => c.label).join(" · ")}`
            : listening
            ? "Đang nghe giọng nói tiếng Việt..."
            : ""}
        </span>
        <div style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
          {hasSpeechSupport && (
            <button
              type="button"
              className={`mic-btn ${listening ? "listening" : ""}`}
              aria-label={listening ? "Dừng ghi âm" : "Nhập bằng giọng nói tiếng Việt"}
              title={listening ? "Dừng ghi âm" : "Nói nhu cầu tìm nhà (Tiếng Việt)"}
              disabled={loading}
              onClick={handleToggleVoice}
            >
              <IconMic size={15} />
            </button>
          )}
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
      {briefChips.length > 0 && (
        <div className="active-criteria-bar">
          <div className="criteria-chips-scroll">
            <IconBookmark size={13} className="criteria-chips-icon" />
            {briefChips.map((ch) => (
              <span key={ch.field} className="filter-chip-removable">
                <span>{ch.label}</span>
                <button
                  type="button"
                  aria-label={`Bỏ lọc ${ch.label}`}
                  title={`Bỏ lọc ${ch.label}`}
                  onClick={() => handleRemoveBriefChip(ch.field, ch.label)}
                >
                  <IconX size={11} />
                </button>
              </span>
            ))}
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
        {items.map((item, itemIdx) => {
          const isLatestAssistant = item.role === "assistant" && itemIdx === items.length - 1;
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
                      {item.data.listings.map((l, idx) => {
                        const inCmp = compareIds.includes(l.id);
                        return (
                          <div
                            key={l.id}
                            className={`clean-listing-row clickable ${idx === 0 ? "is-top" : ""}`}
                            onClick={() => onOpenDetail(l.id)}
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

                              <div
                                style={{ display: "inline-flex", alignItems: "center", gap: 8 }}
                                onClick={(e) => e.stopPropagation()}
                              >
                                <button
                                  type="button"
                                  className={`subtle-chip-btn ${inCmp ? "active-chip" : ""}`}
                                  onClick={() => onToggleCompare(l.id)}
                                >
                                  <IconScale size={11} />
                                  <span>{inCmp ? "Đã chọn" : "So sánh"}</span>
                                </button>
                                <button
                                  type="button"
                                  className="link-btn"
                                  onClick={() => onOpenDetail(l.id)}
                                >
                                  <span>Chi tiết & Thực chi</span>
                                  <IconArrowRight size={11} />
                                </button>
                              </div>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}

                  {/* Progressive disclosure: Instant 0-token Compare Matrix, Quick Refinements & Draft Preview */}
                  {((item.data?.listings && item.data.listings.length >= 1) ||
                    item.data?.draft_preview) && (
                    <div className="progressive-toggles">
                      {item.data?.listings && item.data.listings.length >= 2 && (
                        <button
                          type="button"
                          className="subtle-chip-btn"
                          onClick={() => onCompareBatch(item.data!.listings.slice(0, 3).map((x) => x.id))}
                        >
                          <IconScale size={12} />
                          <span>So sánh đối đầu {Math.min(3, item.data.listings.length)} căn này</span>
                        </button>
                      )}
                      {isLatestAssistant && item.data?.listings && item.data.listings.length >= 1 && (
                        <button
                          type="button"
                          className="subtle-chip-btn"
                          disabled={loading}
                          onClick={() =>
                            sendMessage(
                              null,
                              { kind: "search_new", label: "Xem căn mới chưa xem" },
                              "Xem căn mới chưa xem"
                            )
                          }
                        >
                          <span>Xem căn mới chưa xem</span>
                        </button>
                      )}
                      {isLatestAssistant &&
                        item.data?.listings &&
                        item.data.listings.length >= 1 &&
                        budgetMaxVnd != null &&
                        budgetMaxVnd > 0 && (
                          <button
                            type="button"
                            className="subtle-chip-btn"
                            disabled={loading}
                            onClick={() => {
                              const nextBudget = budgetMaxVnd + 2_000_000;
                              sendMessage(
                                null,
                                {
                                  kind: "select_criterion",
                                  field: "budget_max_vnd",
                                  value: nextBudget,
                                  label: `Nới ngân sách lên ${formatVnd(nextBudget)}`,
                                },
                                `Nới ngân sách lên ${formatVnd(nextBudget)}`
                              );
                            }}
                          >
                            <span>Nới lên {formatVnd(budgetMaxVnd + 2_000_000)}</span>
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

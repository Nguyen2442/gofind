import React, { useState } from "react";
import { api, formatSlotShort, formatVnd } from "../api";
import { ChatTurnResponse, PendingActionCard } from "../types";
import { ConfirmCard } from "./ConfirmCard";

export interface ChatItem {
  id: string;
  role: "user" | "assistant";
  text: string;
  data?: ChatTurnResponse;
}

interface Props {
  sessionId: string | null;
  items: ChatItem[];
  onAppendItems: (next: ChatItem[], newSessionId: string) => void;
  onUpdateActionCard: (
    oldId: string,
    newCard: PendingActionCard,
    linkedUpdate?: PendingActionCard | null
  ) => void;
  onAfterTurn: () => Promise<void>;
  onToast: (msg: string, isError?: boolean) => void;
}

const SAMPLE_PROMPTS = [
  {
    label: "T1 Nhiệm vụ mẫu đầy đủ",
    text: "Tìm cho mình căn thuê ở Bình Thạnh hoặc Phú Nhuận, tối đa 12 triệu, 2 phòng ngủ, nuôi mèo được. Chọn 3 căn tốt nhất, so sánh quãng đường tới quận 1, rồi đặt lịch xem căn tốt nhất vào thứ 7 này và soạn sẵn tin nhắn cho chủ nhà.",
  },
  {
    label: "Có căn nào mới không? (0 tok)",
    text: "Có căn nào mới không?",
  },
  {
    label: "Căn thứ 2 đi (0 tok)",
    text: "Căn thứ 2 đi",
  },
  {
    label: "Mâu thuẫn ngân sách (15 củ)",
    text: "Tầm 15 củ cũng được",
  },
  {
    label: "Mốc lạ không có dữ liệu",
    text: "Tìm căn 2PN ở Tân Bình tối đa 11 triệu, so sánh quãng đường tới Đầm Sen",
  },
  {
    label: "Thử đặt cọc (Chặn T3)",
    text: "Đặt cọc giữ căn này giúp mình luôn nhé",
  },
];

export const ChatPanel: React.FC<Props> = ({
  sessionId,
  items,
  onAppendItems,
  onUpdateActionCard,
  onAfterTurn,
  onToast,
}) => {
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);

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
    }
  };

  return (
    <div className="chat-layout">
      <div className="quick-prompts">
        <span style={{ fontSize: 12, fontWeight: 600, color: "#64748b" }}>Gợi ý test nhanh:</span>
        {SAMPLE_PROMPTS.map((p) => (
          <button
            key={p.label}
            className="prompt-chip"
            disabled={loading}
            onClick={() => sendMessage(p.text)}
          >
            {p.label}
          </button>
        ))}
      </div>

      <div className="chat-stream">
        {items.length === 0 && (
          <div className="card" style={{ textAlign: "center", padding: "36px 20px", color: "#64748b" }}>
            <h3 style={{ margin: "0 0 8px", color: "#0f172a" }}>GoFind AI Assistant sẵn sàng</h3>
            <p style={{ margin: 0 }}>
              Bấm <strong>T1 Nhiệm vụ mẫu đầy đủ</strong> ở trên hoặc gõ nhu cầu thuê nhà của bạn.
              Hệ thống tự lọc bằng code, nhớ Search Brief qua nhiều phiên và chặn mọi hành động cam kết chưa xác nhận.
            </p>
          </div>
        )}

        {items.map((item) => (
          <div key={item.id} className={`msg-row ${item.role}`}>
            <div className="msg-bubble">
              {item.role === "assistant" && item.data && (
                <div className="msg-meta">
                  <strong>GoFind AI</strong>
                  <span>· Lượt {item.data.turn}</span>
                  <span>· Task {item.data.task_id}</span>
                  {item.data.fastpath_used ? (
                    <span className="badge fastpath">⚡ FastPath · 0 token</span>
                  ) : (
                    <span className="badge inferred">
                      {item.data.turn_tokens.calls} LLM call(s) · {item.data.turn_tokens.total_tokens} tok
                      (in {item.data.turn_tokens.input_tokens} / out {item.data.turn_tokens.output_tokens})
                    </span>
                  )}
                </div>
              )}

              <div style={{ whiteSpace: "pre-wrap" }}>{item.text}</div>

              {item.data?.assumptions && item.data.assumptions.length > 0 && (
                <div className="assumptions-bar">
                  {item.data.assumptions.map((asm) => (
                    <div key={asm.id} className="assumption-chip">
                      <span>💡 Giả định: {asm.text}</span>
                      {asm.edit_options?.map((opt) => (
                        <button
                          key={opt.label}
                          className="btn sm"
                          style={{ padding: "2px 7px", fontSize: 11 }}
                          disabled={loading}
                          onClick={() => sendMessage(null, opt.quick_reply, opt.label)}
                        >
                          {opt.label}
                        </button>
                      ))}
                    </div>
                  ))}
                </div>
              )}

              {item.data?.listings && item.data.listings.length > 0 && (
                <div className="listings-grid">
                  {item.data.listings.map((l, idx) => (
                    <div key={l.id} className={`listing-card ${idx === 0 ? "top-pick" : ""}`}>
                      <div className="listing-head">
                        <div>
                          <span className="badge confirmed" style={{ marginRight: 6 }}>
                            #{idx + 1} · {l.id}
                          </span>
                          {l.score != null && (
                            <span className="badge missing">Điểm {l.score}</span>
                          )}
                        </div>
                        <div className="listing-price">{formatVnd(l.price_vnd)}</div>
                      </div>

                      <div className="listing-title">{l.title}</div>

                      <div className="listing-specs">
                        <span>📍 {l.area}</span>
                        <span>· {l.bedrooms}PN</span>
                        <span>· {l.size_m2}m²</span>
                        <span>· 🐾 {l.pet_policy}</span>
                        {l.distance_km_est != null && (
                          <span>· 🧭 ~{l.distance_km_est} km (ước tính)</span>
                        )}
                      </div>

                      <div style={{ display: "flex", flexWrap: "wrap", gap: 5 }}>
                        {l.stale_price && (
                          <span className="badge warn">⚠ Giá cũ ({l.price_updated_at})</span>
                        )}
                        {l.duplicate_count > 0 && (
                          <span className="badge missing">
                            Đã gộp +{l.duplicate_count} tin trùng
                          </span>
                        )}
                        {l.injection_suspected && (
                          <span className="badge danger">🛡 Mô tả nghi injection (đã cách ly)</span>
                        )}
                      </div>

                      {l.rank_reasons && l.rank_reasons.length > 0 && (
                        <ul className="reasons-list">
                          {l.rank_reasons.map((r, i) => (
                            <li key={i}>{r}</li>
                          ))}
                        </ul>
                      )}

                      <div style={{ fontSize: 12, color: "#475569", marginTop: "auto", paddingTop: 4, borderTop: "1px solid #e2e8f0" }}>
                        Chủ nhà: <strong>{l.contact.name}</strong> · SĐT:{" "}
                        <code>{l.contact.phone}</code>
                      </div>

                      {l.viewing_slots.length > 0 && (
                        <div style={{ fontSize: 11.5, color: "#64748b" }}>
                          Lịch xem: {l.viewing_slots.slice(0, 3).map(formatSlotShort).join(" · ")}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}

              {item.data?.compare_table && item.data.compare_table.rows.length > 0 && (
                <div style={{ marginTop: 12 }}>
                  <div style={{ fontSize: 12, color: "#475569", fontWeight: 600 }}>
                    📊 Bảng so sánh ({item.data.compare_table.distance_note})
                  </div>
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>#</th>
                        <th>Căn</th>
                        <th>Khu vực</th>
                        <th>Giá/tháng</th>
                        <th>Diện tích</th>
                        <th>Thú cưng</th>
                        <th>Quãng đường (ước tính)</th>
                        <th>Trạng thái giá</th>
                      </tr>
                    </thead>
                    <tbody>
                      {item.data.compare_table.rows.map((r) => (
                        <tr key={r.id}>
                          <td>{r.rank}</td>
                          <td>
                            <strong>{r.id}</strong> — {r.title.slice(0, 38)}
                          </td>
                          <td>{r.area}</td>
                          <td>{formatVnd(r.price_vnd)}</td>
                          <td>{r.size_m2}m²</td>
                          <td>{r.pet_policy}</td>
                          <td>
                            {r.distance_km_est != null
                              ? `~${r.distance_km_est} km`
                              : "Chưa có dữ liệu"}
                          </td>
                          <td>
                            {r.stale_price ? (
                              <span className="badge warn">Giá cũ</span>
                            ) : (
                              <span className="badge confirmed">Mới</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {item.data?.draft_preview && (
                <div className="draft-box">
                  <div style={{ fontSize: 12, fontWeight: 600, color: "#475569", marginBottom: 4 }}>
                    📝 Bản nháp tin nhắn chuẩn bị sẵn cho {item.data.draft_preview.owner_name} (T1 — chưa gửi):
                  </div>
                  <div style={{ fontSize: 13 }}>{item.data.draft_preview.text}</div>
                </div>
              )}

              {item.data?.question && (
                <div className="question-box">
                  <div className="question-title">❓ {item.data.question.text}</div>
                  <div className="quick-replies">
                    {item.data.question.options.map((opt) => (
                      <button
                        key={opt.label}
                        className="qr-btn"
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
                <div className="confirm-grid">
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
          </div>
        ))}

        {loading && (
          <div className="card" style={{ color: "#64748b" }}>
            Đang xử lý yêu cầu...
          </div>
        )}
      </div>

      <form
        className="composer-bar"
        onSubmit={(e) => {
          e.preventDefault();
          sendMessage(input);
        }}
      >
        <input
          aria-label="Nhập tin nhắn tìm nhà"
          placeholder="Nhập nhu cầu tìm nhà, ví dụ: Tìm căn 2PN Bình Thạnh tối đa 12 triệu nuôi mèo..."
          value={input}
          disabled={loading}
          onChange={(e) => setInput(e.target.value)}
        />
        <button className="btn primary" type="submit" disabled={loading || !input.trim()}>
          Gửi
        </button>
      </form>
    </div>
  );
};

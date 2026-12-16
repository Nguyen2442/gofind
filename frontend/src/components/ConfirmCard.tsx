import React, { useState } from "react";
import { api, formatSlotShort } from "../api";
import { PendingActionCard } from "../types";

interface Props {
  card: PendingActionCard;
  onCardUpdated: (oldId: string, newCard: PendingActionCard, linkedUpdate?: PendingActionCard | null) => void;
  onToast: (msg: string, isError?: boolean) => void;
  onAfterConfirm: () => Promise<void>;
}

export const ConfirmCard: React.FC<Props> = ({
  card,
  onCardUpdated,
  onToast,
  onAfterConfirm,
}) => {
  const [editing, setEditing] = useState(false);
  const [slotVal, setSlotVal] = useState(card.params.slot || "");
  const [textVal, setTextVal] = useState(card.params.text || "");
  const [busy, setBusy] = useState(false);

  React.useEffect(() => {
    setSlotVal(card.params.slot || "");
    setTextVal(card.params.text || "");
  }, [card.action_id, card.params.slot, card.params.text]);

  const isBook = card.action_type === "book_viewing";
  const isDone = card.status === "executed";
  const isCancelled = card.status === "cancelled";

  const handleSaveRevision = async () => {
    setBusy(true);
    try {
      const nextParams = isBook ? { slot: slotVal } : { text: textVal };
      const res = await api.reviseAction(card.action_id, nextParams);
      const updatedCard: PendingActionCard = {
        ...res.action,
        revised_notice: res.notice,
      };
      onCardUpdated(card.action_id, updatedCard, res.updated_linked_action || null);
      setEditing(false);
      onToast(res.notice);
    } catch (e: any) {
      onToast(e.message, true);
    } finally {
      setBusy(false);
    }
  };

  const handleConfirm = async () => {
    setBusy(true);
    try {
      const res = await api.confirmAction(
        card.action_id,
        card.confirmation_token,
        card.params_hash
      );
      onCardUpdated(card.action_id, {
        ...card,
        status: "executed",
        confirmed_result: res.result,
        audit_id: res.audit_id,
      });
      await onAfterConfirm();
      onToast(
        isBook
          ? `Đã đặt lịch thành công! (Audit: ${res.audit_id})`
          : `Đã gửi tin nhắn tới chủ nhà! (Audit: ${res.audit_id})`
      );
    } catch (e: any) {
      onToast(e.message, true);
    } finally {
      setBusy(false);
    }
  };

  const handleCancel = async () => {
    setBusy(true);
    try {
      await api.cancelAction(card.action_id);
      onCardUpdated(card.action_id, { ...card, status: "cancelled" });
      onToast("Đã huỷ thẻ xác nhận.");
    } catch (e: any) {
      onToast(e.message, true);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={`confirm-card ${isDone ? "executed" : ""} ${isCancelled ? "cancelled" : ""}`}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
        <strong>
          {isBook ? "📅 Xác nhận đặt lịch xem nhà (T2)" : "✉️ Xác nhận gửi tin cho chủ nhà (T2)"}
        </strong>
        <span className={`badge ${isDone ? "executed" : isCancelled ? "missing" : "warn"}`}>
          {isDone ? "Đã thực thi" : isCancelled ? "Đã huỷ" : "Chờ xác nhận"}
        </span>
      </div>

      {card.revised_notice && !isDone && (
        <div style={{ fontSize: 12, background: "#fef3c7", color: "#92400e", padding: "6px 8px", borderRadius: 6 }}>
          {card.revised_notice}
        </div>
      )}

      <div className="confirm-field">
        <label>Tin đăng</label>
        <div>
          <strong>{card.params.listing_id}</strong> — {card.params.listing_title}
        </div>
      </div>

      {isBook ? (
        <div className="confirm-field">
          <label>Khung giờ xem nhà</label>
          {editing ? (
            <select value={slotVal} onChange={(e) => setSlotVal(e.target.value)}>
              {(card.editable_slots && card.editable_slots.length > 0
                ? card.editable_slots
                : [card.params.slot]
              ).map((s: string) => (
                <option key={s} value={s}>
                  {formatSlotShort(s)} — {s}
                </option>
              ))}
            </select>
          ) : (
            <div>
              <strong>{formatSlotShort(card.params.slot)}</strong>{" "}
              <span style={{ color: "#64748b", fontSize: 11.5 }}>({card.params.slot})</span>
            </div>
          )}
        </div>
      ) : (
        <div className="confirm-field">
          <label>
            Người nhận: {card.params.owner_name} ({card.params.owner_id})
          </label>
          {editing ? (
            <textarea rows={4} value={textVal} onChange={(e) => setTextVal(e.target.value)} />
          ) : (
            <div style={{ background: "#f8fafc", padding: 8, borderRadius: 6, border: "1px solid #e2e8f0" }}>
              {card.params.text}
            </div>
          )}
        </div>
      )}

      <div style={{ fontSize: 11, color: "#64748b", fontFamily: "monospace" }}>
        ID: {card.action_id} · Hash: {card.params_hash.slice(0, 12)}… · Token 1 lần (hết hạn:{" "}
        {card.expires_at.slice(11, 16)})
      </div>

      {isDone && card.audit_id && (
        <div style={{ fontSize: 12, color: "#15803d", fontWeight: 600 }}>
          ✓ Đã ghi Audit Log: {card.audit_id}
        </div>
      )}

      {!isDone && !isCancelled && (
        <div className="confirm-actions">
          {editing ? (
            <>
              <button className="btn primary sm" disabled={busy} onClick={handleSaveRevision}>
                Lưu tham số & cấp token mới
              </button>
              <button className="btn sm" disabled={busy} onClick={() => setEditing(false)}>
                Thôi sửa
              </button>
            </>
          ) : (
            <>
              <button className="btn primary sm" disabled={busy} onClick={handleConfirm}>
                {busy ? "Đang xác nhận..." : "Xác nhận thực thi"}
              </button>
              <button className="btn sm" disabled={busy} onClick={() => setEditing(true)}>
                Sửa tham số
              </button>
              <button className="btn sm" disabled={busy} onClick={handleCancel}>
                Huỷ
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
};

import React, { useEffect, useState } from "react";
import { api, formatSlotShort } from "../api";
import { PendingActionCard } from "../types";
import { IconCalendar, IconCheck, IconEdit, IconMail, IconShield } from "./Icons";

interface Props {
  card: PendingActionCard;
  onCardUpdated: (
    oldId: string,
    newCard: PendingActionCard,
    linkedUpdate?: PendingActionCard | null
  ) => void;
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

  useEffect(() => {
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
          ? `Đã đặt lịch xem nhà thành công (${res.audit_id}).`
          : `Đã gửi tin nhắn tới chủ nhà (${res.audit_id}).`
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
      onToast("Đã huỷ yêu cầu xác nhận.");
    } catch (e: any) {
      onToast(e.message, true);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className={`confirm-slip ${isDone ? "executed" : ""} ${isCancelled ? "cancelled" : ""}`}
    >
      <div className="confirm-head">
        <div className="confirm-title">
          {isBook ? <IconCalendar size={15} /> : <IconMail size={15} />}
          <span>{isBook ? "Đặt lịch xem nhà" : "Gửi tin cho chủ nhà"}</span>
          <span className="tier-tag mono">T2</span>
        </div>
        <span className={`tag ${isDone ? "confirmed" : isCancelled ? "neutral" : "warn"}`}>
          {isDone ? "Đã thực thi" : isCancelled ? "Đã huỷ" : "Chờ xác nhận"}
        </span>
      </div>

      {card.revised_notice && !isDone && (
        <div className="inline-notice warn">{card.revised_notice}</div>
      )}

      <div className="confirm-body">
        <div className="confirm-field">
          <span className="field-label">Tin đăng</span>
          <div className="field-value">
            <span className="mono">{card.params.listing_id}</span>
            <span className="sep">·</span>
            <span>{card.params.listing_title}</span>
          </div>
        </div>

        {isBook ? (
          <div className="confirm-field">
            <label className="field-label" htmlFor={`slot-${card.action_id}`}>
              Khung giờ xem
            </label>
            {editing ? (
              <select
                id={`slot-${card.action_id}`}
                value={slotVal}
                onChange={(e) => setSlotVal(e.target.value)}
              >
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
              <div className="field-value">
                <strong>{formatSlotShort(card.params.slot)}</strong>
                <span className="muted-inline mono">{card.params.slot.slice(0, 16).replace("T", " ")}</span>
              </div>
            )}
          </div>
        ) : (
          <div className="confirm-field">
            <label className="field-label" htmlFor={`msg-${card.action_id}`}>
              Người nhận: {card.params.owner_name} ({card.params.owner_id})
            </label>
            {editing ? (
              <textarea
                id={`msg-${card.action_id}`}
                rows={4}
                value={textVal}
                onChange={(e) => setTextVal(e.target.value)}
              />
            ) : (
              <div className="draft-quote">{card.params.text}</div>
            )}
          </div>
        )}
      </div>

      <div className="confirm-proof mono">
        <IconShield size={12} />
        <span>
          {card.action_id} · sha256:{card.params_hash.slice(0, 10)} · hết hạn {card.expires_at.slice(11, 16)}
        </span>
      </div>

      {isDone && card.audit_id && (
        <div className="confirm-done-note">
          <IconCheck size={14} />
          <span>Đã ghi Audit Log: <span className="mono">{card.audit_id}</span></span>
        </div>
      )}

      {!isDone && !isCancelled && (
        <div className="confirm-actions">
          {editing ? (
            <>
              <button type="button" className="btn primary sm" disabled={busy} onClick={handleSaveRevision}>
                {busy ? "Đang lưu..." : "Lưu & cấp token mới"}
              </button>
              <button type="button" className="btn ghost sm" disabled={busy} onClick={() => setEditing(false)}>
                Thôi sửa
              </button>
            </>
          ) : (
            <>
              <button type="button" className="btn primary sm" disabled={busy} onClick={handleConfirm}>
                <IconCheck size={14} />
                <span>{busy ? "Đang xác nhận..." : "Xác nhận thực thi"}</span>
              </button>
              <button type="button" className="btn sm" disabled={busy} onClick={() => setEditing(true)}>
                <IconEdit size={13} />
                <span>Sửa</span>
              </button>
              <button type="button" className="btn ghost sm" disabled={busy} onClick={handleCancel}>
                Huỷ
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
};

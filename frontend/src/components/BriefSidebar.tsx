import React, { useEffect, useState } from "react";
import { api, formatVnd } from "../api";
import { HealthState } from "../types";
import { IconAlert, IconArrowRight, IconBookmark, IconCheck, IconHistory, IconX } from "./Icons";

interface Props {
  health: HealthState | null;
  refreshSignal: number;
  onOpenFullBrief: () => void;
  onOpenHistory: () => void;
  onOpenPlan: () => void;
  onToast: (msg: string, isError?: boolean) => void;
}

const PET_LABELS: Record<string, string> = {
  cat: "Mèo",
  dog: "Chó",
};

const STATUS_LABELS: Record<string, string> = {
  confirmed: "Đã chọn",
  inferred: "Gợi ý",
  stale: "Cần xem lại",
  missing: "Chưa chọn",
};

export const BriefSidebar: React.FC<Props> = ({
  refreshSignal,
  onOpenFullBrief,
  onOpenHistory,
  onToast,
}) => {
  const [data, setData] = useState<any>(null);
  const [busyField, setBusyField] = useState<string | null>(null);

  const load = async () => {
    try {
      const res = await api.getBrief();
      setData(res);
    } catch {
      // Quiet fail in sidebar
    }
  };

  useEffect(() => {
    load();
  }, [refreshSignal]);

  const formatVal = (field: string, val: any): string => {
    if (val === null || val === undefined) return "Chưa đặt";
    if (field === "budget_max_vnd" || field === "budget_min_vnd") return formatVnd(val);
    if (field === "pets" && Array.isArray(val)) return val.map((p) => PET_LABELS[p] || p).join(", ");
    if (Array.isArray(val)) return val.join(", ");
    if (typeof val === "object" && val.name) return val.name;
    if (field === "bedrooms") return Number(val) === 0 ? "Studio" : `${val} phòng ngủ`;
    if (field === "size_min_m2") return `Từ ${val}m²`;
    return String(val);
  };

  const handleConfirm = async (field: string) => {
    setBusyField(field);
    try {
      await api.confirmBriefCriterion(field);
      await load();
      onToast("Đã lưu tiêu chí tìm nhà.");
    } catch (e: any) {
      onToast(e.message, true);
    } finally {
      setBusyField(null);
    }
  };

  const handleDelete = async (field: string) => {
    setBusyField(field);
    try {
      await api.deleteBriefCriterion(field);
      await load();
      onToast("Đã bỏ tiêu chí lọc.");
    } catch (e: any) {
      onToast(e.message, true);
    } finally {
      setBusyField(null);
    }
  };

  const brief = data?.brief;
  const labels: Record<string, string> = data?.field_labels || {};
  const entries = Object.entries(brief?.criteria || {}) as [string, any][];
  const activeEntries = entries.filter(([, c]) => c.status !== "missing");
  const conflicts = brief?.conflicts || [];

  return (
    <aside className="context-rail" aria-label="Tiêu chí tìm nhà của bạn">
      <div className="rail-section">
        <div className="rail-head">
          <div className="rail-title">
            <IconBookmark size={14} />
            <span>Tiêu chí đang tìm</span>
          </div>
          <button type="button" className="link-btn" onClick={onOpenFullBrief}>
            Tùy chỉnh
            <IconArrowRight size={12} />
          </button>
        </div>

        {conflicts.length > 0 && (
          <div className="rail-conflict">
            <div className="rail-conflict-head">
              <IconAlert size={13} />
              <span>Xác nhận lại tiêu chí</span>
            </div>
            {conflicts.map((c: any, idx: number) => (
              <div key={idx} className="rail-conflict-body">
                {labels[c.field] || c.field}: <strong>{formatVal(c.field, c.confirmed_value)}</strong> hay{" "}
                <strong>{formatVal(c.field, c.candidate_value)}</strong>?
              </div>
            ))}
          </div>
        )}

        {activeEntries.length === 0 ? (
          <div className="rail-empty">
            Khi bạn chia sẻ khu vực, ngân sách hay loại phòng mong muốn, các tiêu chí sẽ tự động hiển thị tại đây.
          </div>
        ) : (
          <ul className="brief-list">
            {activeEntries.map(([field, crit]) => (
              <li key={field} className="brief-row">
                <div className="brief-row-top">
                  <span className="brief-row-label">{labels[field] || field}</span>
                  <div className="brief-row-actions">
                    {crit.status !== "confirmed" && (
                      <span className={`dot-status ${crit.status}`}>
                        {STATUS_LABELS[crit.status] || crit.status}
                      </span>
                    )}
                    {(crit.status === "inferred" || crit.status === "stale") && (
                      <button
                        type="button"
                        className="icon-tiny"
                        aria-label={`Xác nhận ${labels[field] || field}`}
                        title="Xác nhận giữ tiêu chí này"
                        disabled={busyField === field}
                        onClick={() => handleConfirm(field)}
                      >
                        <IconCheck size={12} />
                      </button>
                    )}
                    <button
                      type="button"
                      className="icon-tiny"
                      aria-label={`Xóa ${labels[field] || field}`}
                      title="Bỏ tiêu chí này"
                      disabled={busyField === field}
                      onClick={() => handleDelete(field)}
                    >
                      <IconX size={12} />
                    </button>
                  </div>
                </div>
                <div className="brief-row-val">{formatVal(field, crit.value)}</div>
              </li>
            ))}
          </ul>
        )}

        {data && (data.seen_count > 0 || (data.shortlist || []).length > 0) && (
          <div className="rail-meta-grid">
            <div>
              <span className="meta-k">Đã xem</span>
              <strong className="meta-v">{data.seen_count ?? 0} căn</strong>
            </div>
            <div>
              <span className="meta-k">Đã lưu</span>
              <strong className="meta-v">{(data.shortlist || []).length} căn</strong>
            </div>
          </div>
        )}

        <button type="button" className="rail-history-link" onClick={onOpenHistory}>
          <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <IconHistory size={13} />
            Lịch sử & căn hộ đã lưu
          </span>
          <IconArrowRight size={12} />
        </button>
      </div>
    </aside>
  );
};

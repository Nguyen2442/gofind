import React, { useEffect, useState } from "react";
import { api, formatVnd } from "../api";
import { HealthState } from "../types";
import { IconAlert, IconArrowRight, IconBookmark, IconCheck, IconClock, IconX } from "./Icons";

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
  confirmed: "Đã chốt",
  inferred: "Suy luận",
  stale: "Quá hạn",
  missing: "Chưa đặt",
};

export const BriefSidebar: React.FC<Props> = ({
  health,
  refreshSignal,
  onOpenFullBrief,
  onOpenHistory,
  onOpenPlan,
  onToast,
}) => {
  const [data, setData] = useState<any>(null);
  const [busyField, setBusyField] = useState<string | null>(null);

  const load = async () => {
    try {
      const res = await api.getBrief();
      setData(res);
    } catch {
      // Quiet fail in sidebar; main tab reports errors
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
      onToast("Đã chốt tiêu chí trong bộ nhớ.");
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
      onToast("Đã gỡ tiêu chí khỏi bộ nhớ.");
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
    <aside className="context-rail" aria-label="Bộ nhớ Search Brief hiện tại">
      <div className="rail-section">
        <div className="rail-head">
          <div className="rail-title">
            <IconBookmark size={14} />
            <span>Bộ nhớ tìm kiếm</span>
          </div>
          <button type="button" className="link-btn" onClick={onOpenFullBrief}>
            Chỉnh sửa
            <IconArrowRight size={12} />
          </button>
        </div>

        {conflicts.length > 0 && (
          <div className="rail-conflict">
            <div className="rail-conflict-head">
              <IconAlert size={13} />
              <span>Có mâu thuẫn chưa chốt</span>
            </div>
            {conflicts.map((c: any, idx: number) => (
              <div key={idx} className="rail-conflict-body">
                {labels[c.field] || c.field}: <strong>{formatVal(c.field, c.confirmed_value)}</strong> hay{" "}
                <strong>{formatVal(c.field, c.candidate_value)}</strong>
              </div>
            ))}
          </div>
        )}

        {activeEntries.length === 0 ? (
          <div className="rail-empty">
            Chưa có tiêu chí nào được ghi nhớ. Khi bạn mô tả nhu cầu, hệ thống sẽ lưu lại tại đây và giữ nguyên qua các phiên mới.
          </div>
        ) : (
          <ul className="brief-list">
            {activeEntries.map(([field, crit]) => (
              <li key={field} className="brief-row">
                <div className="brief-row-top">
                  <span className="brief-row-label">{labels[field] || field}</span>
                  <div className="brief-row-actions">
                    <span className={`dot-status ${crit.status}`} title={STATUS_LABELS[crit.status] || crit.status}>
                      {STATUS_LABELS[crit.status] || crit.status}
                    </span>
                    {(crit.status === "inferred" || crit.status === "stale") && (
                      <button
                        type="button"
                        className="icon-tiny"
                        aria-label={`Chốt ${labels[field] || field}`}
                        title="Chốt tiêu chí này"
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
                      title="Gỡ tiêu chí"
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

        {data && (
          <div className="rail-meta-grid">
            <div>
              <span className="meta-k">Đã xem</span>
              <strong className="meta-v mono">{data.seen_count ?? 0}</strong>
            </div>
            <div>
              <span className="meta-k">Phiên bản</span>
              <strong className="meta-v mono">v{brief?.version ?? 0}</strong>
            </div>
            <div>
              <span className="meta-k">Shortlist</span>
              <strong className="meta-v mono">{(data.shortlist || []).length}</strong>
            </div>
          </div>
        )}

        <button type="button" className="rail-history-link" onClick={onOpenHistory}>
          <span>Mở Lịch sử & 6 kịch bản test user</span>
          <IconArrowRight size={12} />
        </button>
      </div>

      <div className="rail-section">
        <div className="rail-head">
          <div className="rail-title">
            <IconClock size={14} />
            <span>Ngữ cảnh phiên</span>
          </div>
          <button type="button" className="link-btn" onClick={onOpenPlan}>
            Chi tiết
            <IconArrowRight size={12} />
          </button>
        </div>

        <dl className="kv-list">
          <div className="kv-row">
            <dt>Nhiệm vụ</dt>
            <dd className="mono">{health?.active_task_id || "T1"}</dd>
          </div>
          <div className="kv-row">
            <dt>Token đã dùng</dt>
            <dd className="mono">
              {health?.task_totals?.total_tokens ?? 0} tok ({health?.task_totals?.calls ?? 0} call)
            </dd>
          </div>
          <div className="kv-row">
            <dt>Vai trò xem</dt>
            <dd className="mono">
              {health?.viewer.role || "renter"}
              {health?.viewer.user_id ? ` · ${health.viewer.user_id}` : ""}
            </dd>
          </div>
          <div className="kv-row">
            <dt>Giờ hệ thống</dt>
            <dd className="mono">
              {health?.now_vn ? health.now_vn.slice(0, 16).replace("T", " ") : "—"}
              {health?.clock_overridden ? " (giả lập)" : ""}
            </dd>
          </div>
        </dl>
      </div>
    </aside>
  );
};

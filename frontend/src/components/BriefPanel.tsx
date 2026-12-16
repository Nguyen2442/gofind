import React, { useEffect, useState } from "react";
import { api, formatVnd } from "../api";
import { IconAlert, IconCheck, IconEdit, IconTrash } from "./Icons";

interface Props {
  refreshSignal: number;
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

export const BriefPanel: React.FC<Props> = ({ refreshSignal, onToast }) => {
  const [data, setData] = useState<any>(null);
  const [editingField, setEditingField] = useState<string | null>(null);
  const [editText, setEditText] = useState("");
  const [confirmClear, setConfirmClear] = useState(false);

  const load = async () => {
    try {
      const res = await api.getBrief();
      setData(res);
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  useEffect(() => {
    load();
  }, [refreshSignal]);

  const formatVal = (field: string, val: any) => {
    if (val === null || val === undefined) return "—";
    if (field === "budget_max_vnd" || field === "budget_min_vnd") return formatVnd(val);
    if (field === "pets" && Array.isArray(val)) return val.map((p) => PET_LABELS[p] || p).join(", ");
    if (Array.isArray(val)) return val.join(", ");
    if (typeof val === "object" && val.name) return `${val.name} (${val.id})`;
    if (field === "size_min_m2") return `Từ ${val}m²`;
    if (field === "bedrooms") return Number(val) === 0 ? "Studio" : `${val} phòng ngủ`;
    return String(val);
  };

  const startEdit = (field: string, curVal: any) => {
    setEditingField(field);
    if (Array.isArray(curVal)) setEditText(curVal.join(", "));
    else if (typeof curVal === "object" && curVal?.id) setEditText(curVal.id);
    else setEditText(curVal != null ? String(curVal) : "");
  };

  const saveEdit = async (field: string) => {
    try {
      let parsed: any = editText.trim();
      if (field === "areas" || field === "pets") {
        parsed = parsed
          .split(",")
          .map((s: string) => s.trim())
          .filter(Boolean);
      } else if (
        field === "budget_max_vnd" ||
        field === "budget_min_vnd" ||
        field === "bedrooms" ||
        field === "size_min_m2"
      ) {
        const num = Number(parsed.replace(/[.,\s]/g, ""));
        if (Number.isNaN(num)) throw new Error("Vui lòng nhập số hợp lệ.");
        parsed = num;
      }
      await api.patchBriefCriterion(field, parsed);
      setEditingField(null);
      await load();
      onToast(`Đã cập nhật tiêu chí ${field} (đã chốt).`);
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const handleConfirm = async (field: string) => {
    try {
      await api.confirmBriefCriterion(field);
      await load();
      onToast(`Đã chốt tiêu chí ${field}.`);
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const handleDelete = async (field: string) => {
    try {
      await api.deleteBriefCriterion(field);
      await load();
      onToast(`Đã xóa tiêu chí ${field}.`);
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const handleClearAll = async () => {
    try {
      await api.clearBrief();
      setConfirmClear(false);
      await load();
      onToast("Đã xóa toàn bộ bộ nhớ Search Brief.");
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  if (!data) {
    return (
      <div className="page-shell">
        <div className="panel-surface">
          <div className="skel-line w-28" />
          <div className="skel-line w-85" />
          <div className="skel-line w-62" />
        </div>
      </div>
    );
  }

  const brief = data.brief;
  const labels: Record<string, string> = data.field_labels || {};

  return (
    <div className="page-shell">
      <header className="page-header">
        <div>
          <p className="page-kicker mono">SEARCH BRIEF · {data.user_id} · v{brief.version}</p>
          <h1 className="page-title">Bộ nhớ tìm kiếm của bạn</h1>
          <p className="page-desc">
            Tiêu chí được lưu bền qua các phiên mới. Bản rút gọn gửi cho model giúp giảm token tối đa:{" "}
            <code className="inline-code">{data.compact}</code>
          </p>
        </div>

        <div className="page-header-actions">
          {!confirmClear ? (
            <button type="button" className="btn danger-outline sm" onClick={() => setConfirmClear(true)}>
              <IconTrash size={14} />
              <span>Xóa toàn bộ bộ nhớ</span>
            </button>
          ) : (
            <div className="inline-confirm-row">
              <button type="button" className="btn danger sm" onClick={handleClearAll}>
                Xác nhận xóa hết
              </button>
              <button type="button" className="btn sm" onClick={() => setConfirmClear(false)}>
                Huỷ
              </button>
            </div>
          )}
        </div>
      </header>

      <div className="stats-strip">
        <div className="stat-cell">
          <span className="stat-label">Tin đã xem</span>
          <strong className="stat-val mono">{data.seen_count}</strong>
        </div>
        <div className="stat-cell">
          <span className="stat-label">Shortlist</span>
          <strong className="stat-val mono">{(data.shortlist || []).join(", ") || "Chưa có"}</strong>
        </div>
        <div className="stat-cell">
          <span className="stat-label">Mâu thuẫn mở</span>
          <strong className="stat-val mono">{brief.conflicts?.length || 0}</strong>
        </div>
      </div>

      {brief.conflicts && brief.conflicts.length > 0 && (
        <div className="alert-banner danger">
          <div className="alert-head">
            <IconAlert size={15} />
            <strong>Có mâu thuẫn tiêu chí chưa chốt</strong>
          </div>
          {brief.conflicts.map((c: any, i: number) => (
            <div key={i} className="alert-line">
              {labels[c.field] || c.field}: Đã chốt <strong>{formatVal(c.field, c.confirmed_value)}</strong> vs Mới nhắc{" "}
              <strong>{formatVal(c.field, c.candidate_value)}</strong> ({c.evidence})
            </div>
          ))}
        </div>
      )}

      <section className="panel-surface">
        <div className="table-scroll">
          <table className="minimal-table">
            <thead>
              <tr>
                <th>Tiêu chí</th>
                <th>Giá trị hiện tại</th>
                <th>Trạng thái</th>
                <th>Nguồn & bằng chứng</th>
                <th>Cập nhật</th>
                <th className="num">Thao tác</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(brief.criteria || {}).map(([field, crit]: [string, any]) => (
                <tr key={field}>
                  <td>
                    <div className="cell-primary">{labels[field] || field}</div>
                    <div className="cell-sub mono">{field}</div>
                  </td>
                  <td>
                    {editingField === field ? (
                      <div className="inline-edit-row">
                        <input
                          value={editText}
                          onChange={(e) => setEditText(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") saveEdit(field);
                            if (e.key === "Escape") setEditingField(null);
                          }}
                          autoFocus
                        />
                        <button type="button" className="btn primary xs" onClick={() => saveEdit(field)}>
                          Lưu
                        </button>
                        <button type="button" className="btn ghost xs" onClick={() => setEditingField(null)}>
                          Huỷ
                        </button>
                      </div>
                    ) : (
                      <span className={crit.status === "missing" ? "muted-text" : "cell-primary"}>
                        {formatVal(field, crit.value)}
                      </span>
                    )}
                  </td>
                  <td>
                    <span className={`tag ${crit.status === "missing" ? "neutral" : crit.status}`}>
                      {STATUS_LABELS[crit.status] || crit.status}
                    </span>
                  </td>
                  <td className="cell-sub">
                    {crit.source || "—"}
                    {crit.evidence ? ` · “${crit.evidence}”` : ""}
                  </td>
                  <td className="cell-sub mono">
                    {crit.set_at ? crit.set_at.slice(0, 16).replace("T", " ") : "—"}
                  </td>
                  <td className="num">
                    <div className="row-actions">
                      <button
                        type="button"
                        className="btn ghost xs"
                        onClick={() => startEdit(field, crit.value)}
                      >
                        <IconEdit size={12} />
                        <span>Sửa</span>
                      </button>
                      {(crit.status === "inferred" || crit.status === "stale") && (
                        <button
                          type="button"
                          className="btn primary xs"
                          onClick={() => handleConfirm(field)}
                        >
                          <IconCheck size={12} />
                          <span>Chốt</span>
                        </button>
                      )}
                      {crit.status !== "missing" && (
                        <button
                          type="button"
                          className="btn ghost xs"
                          onClick={() => handleDelete(field)}
                        >
                          Xóa
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {brief.history && brief.history.length > 0 && (
        <section className="panel-surface">
          <div className="section-head">
            <h2>Lịch sử thay đổi tiêu chí</h2>
          </div>
          <div className="table-scroll">
            <table className="minimal-table">
              <thead>
                <tr>
                  <th>Thời gian</th>
                  <th>Tiêu chí</th>
                  <th>Trước</th>
                  <th>Sau</th>
                  <th>Nguồn</th>
                </tr>
              </thead>
              <tbody>
                {[...brief.history].reverse().map((h: any, idx: number) => (
                  <tr key={idx}>
                    <td className="mono cell-sub">{h.at?.slice(0, 19).replace("T", " ")}</td>
                    <td>{labels[h.field] || h.field}</td>
                    <td className="cell-sub">{formatVal(h.field, h.old)}</td>
                    <td className="cell-primary">{formatVal(h.field, h.new)}</td>
                    <td className="mono cell-sub">{h.by}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
};

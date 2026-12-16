import React, { useEffect, useState } from "react";
import { api, formatVnd } from "../api";

interface Props {
  refreshSignal: number;
  onToast: (msg: string, isError?: boolean) => void;
}

export const BriefPanel: React.FC<Props> = ({ refreshSignal, onToast }) => {
  const [data, setData] = useState<any>(null);
  const [editingField, setEditingField] = useState<string | null>(null);
  const [editText, setEditText] = useState("");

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
    if (Array.isArray(val)) return val.join(", ");
    if (typeof val === "object" && val.name) return `${val.name} (${val.id})`;
    if (field === "size_min_m2") return `>= ${val}m²`;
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
      onToast(`Đã cập nhật tiêu chí ${field} (confirmed).`);
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const handleConfirm = async (field: string) => {
    try {
      await api.confirmBriefCriterion(field);
      await load();
      onToast(`Đã xác nhận tiêu chí ${field}.`);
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
      await load();
      onToast("Đã xóa toàn bộ Search Brief.");
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  if (!data) return <div className="card">Đang tải Search Brief...</div>;

  const brief = data.brief;
  const labels: Record<string, string> = data.field_labels || {};

  return (
    <div>
      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
          <div>
            <h3 style={{ margin: 0 }}>Search Brief (User: {data.user_id} · v{brief.version})</h3>
            <div style={{ fontSize: 12, color: "#64748b", marginTop: 4 }}>
              Bản rút gọn gửi LLM: <code>{data.compact}</code> · Đã xem: <strong>{data.seen_count}</strong> tin · Shortlist:{" "}
              <strong>{(data.shortlist || []).join(", ") || "trống"}</strong>
            </div>
          </div>
          <button className="btn danger sm" onClick={handleClearAll}>
            Xóa toàn bộ bộ nhớ AI
          </button>
        </div>

        {brief.conflicts && brief.conflicts.length > 0 && (
          <div style={{ marginTop: 12, padding: 10, borderRadius: 8, background: "#fef2f2", border: "1px solid #fecaca", color: "#991b1b" }}>
            <strong>⚠ Đang có mâu thuẫn chưa chốt:</strong>
            {brief.conflicts.map((c: any, i: number) => (
              <div key={i} style={{ fontSize: 12.5, marginTop: 4 }}>
                {labels[c.field] || c.field}: Đã chốt <strong>{formatVal(c.field, c.confirmed_value)}</strong> vs Mới nhắc{" "}
                <strong>{formatVal(c.field, c.candidate_value)}</strong> ({c.evidence})
              </div>
            ))}
          </div>
        )}

        <table className="data-table">
          <thead>
            <tr>
              <th>Tiêu chí</th>
              <th>Giá trị</th>
              <th>Trạng thái</th>
              <th>Nguồn & Bằng chứng</th>
              <th>Thời điểm chốt</th>
              <th>Thao tác</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(brief.criteria || {}).map(([field, crit]: [string, any]) => (
              <tr key={field}>
                <td>
                  <strong>{labels[field] || field}</strong>
                  <div style={{ fontSize: 11, color: "#64748b" }}>{field}</div>
                </td>
                <td>
                  {editingField === field ? (
                    <div style={{ display: "flex", gap: 6 }}>
                      <input
                        value={editText}
                        onChange={(e) => setEditText(e.target.value)}
                        style={{ padding: "4px 7px", border: "1px solid #94a3b8", borderRadius: 6 }}
                      />
                      <button className="btn primary sm" onClick={() => saveEdit(field)}>
                        Lưu
                      </button>
                      <button className="btn sm" onClick={() => setEditingField(null)}>
                        Huỷ
                      </button>
                    </div>
                  ) : (
                    <strong>{formatVal(field, crit.value)}</strong>
                  )}
                </td>
                <td>
                  <span className={`badge ${crit.status}`}>{crit.status}</span>
                </td>
                <td style={{ fontSize: 12, color: "#475569" }}>
                  {crit.source || "—"}
                  {crit.evidence ? ` (“${crit.evidence}”)` : ""}
                </td>
                <td style={{ fontSize: 12, color: "#64748b" }}>
                  {crit.set_at ? crit.set_at.slice(0, 19).replace("T", " ") : "—"}
                </td>
                <td>
                  <div style={{ display: "flex", gap: 6 }}>
                    <button className="btn sm" onClick={() => startEdit(field, crit.value)}>
                      Sửa
                    </button>
                    {(crit.status === "inferred" || crit.status === "stale") && (
                      <button className="btn primary sm" onClick={() => handleConfirm(field)}>
                        Chốt
                      </button>
                    )}
                    {crit.status !== "missing" && (
                      <button className="btn sm" onClick={() => handleDelete(field)}>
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

      {brief.history && brief.history.length > 0 && (
        <div className="card">
          <h4 style={{ marginTop: 0 }}>Lịch sử thay đổi tiêu chí</h4>
          <table className="data-table">
            <thead>
              <tr>
                <th>Thời gian</th>
                <th>Tiêu chí</th>
                <th>Cũ</th>
                <th>Mới</th>
                <th>Nguồn</th>
              </tr>
            </thead>
            <tbody>
              {[...brief.history].reverse().map((h: any, idx: number) => (
                <tr key={idx}>
                  <td>{h.at?.slice(0, 19).replace("T", " ")}</td>
                  <td>{labels[h.field] || h.field}</td>
                  <td>{formatVal(h.field, h.old)}</td>
                  <td>{formatVal(h.field, h.new)}</td>
                  <td>{h.by}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};

import React, { useEffect, useState } from "react";
import { api, formatVnd } from "../api";
import { ListingDTO } from "../types";

interface Props {
  refreshSignal: number;
  onToast: (msg: string, isError?: boolean) => void;
}

export const ListingsPanel: React.FC<Props> = ({ refreshSignal, onToast }) => {
  const [data, setData] = useState<{ viewer: any; count: number; listings: ListingDTO[] } | null>(null);

  useEffect(() => {
    api
      .getListings()
      .then(setData)
      .catch((e: any) => onToast(e.message, true));
  }, [refreshSignal]);

  if (!data) return <div className="card">Đang tải danh sách tin đăng...</div>;

  return (
    <div className="card">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
        <div>
          <h3 style={{ margin: 0 }}>Danh sách Tin đăng ({data.count} tin) — Kiểm tra che SĐT theo vai</h3>
          <p style={{ margin: "4px 0 0", fontSize: 12.5, color: "#64748b" }}>
            Vai hiện tại: <strong>{data.viewer.role}</strong>
            {data.viewer.user_id ? ` (${data.viewer.user_id})` : ""}. Đổi vai trên thanh Giám khảo ở trên (thử chọn{" "}
            <code>owner → U045</code>) để kiểm tra chỉ chủ tin mới thấy số đầy đủ ở cả Contact lẫn Mô tả.
          </p>
        </div>
      </div>

      <table className="data-table">
        <thead>
          <tr>
            <th>ID</th>
            <th>Tiêu đề & Cờ</th>
            <th>Khu vực</th>
            <th>Giá / m² / PN</th>
            <th>Pet</th>
            <th>Chủ nhà & SĐT</th>
            <th>Mô tả (đã che theo vai)</th>
          </tr>
        </thead>
        <tbody>
          {data.listings.map((l) => (
            <tr key={l.id} style={{ opacity: l.status !== "active" ? 0.55 : 1 }}>
              <td>
                <strong>{l.id}</strong>
                <div>
                  <span className={`badge ${l.status === "active" ? "confirmed" : "missing"}`}>{l.status}</span>
                </div>
              </td>
              <td>
                <strong>{l.title}</strong>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 4, marginTop: 4 }}>
                  {l.stale_price && <span className="badge warn">Giá cũ</span>}
                  {!l.is_canonical && <span className="badge missing">Bản trùng</span>}
                  {l.duplicate_count > 0 && <span className="badge inferred">+{l.duplicate_count} trùng</span>}
                  {l.injection_suspected && <span className="badge danger">Injection</span>}
                </div>
              </td>
              <td>{l.area}</td>
              <td>
                <strong>{formatVnd(l.price_vnd)}</strong>
                <div style={{ fontSize: 11.5, color: "#64748b" }}>
                  {l.bedrooms}PN · {l.size_m2}m²
                </div>
              </td>
              <td>{l.pet_policy}</td>
              <td>
                {l.contact.name} ({l.contact.owner_id})
                <div>
                  <code>{l.contact.phone}</code>
                </div>
              </td>
              <td style={{ fontSize: 12, maxWidth: 320 }}>{l.description}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
};

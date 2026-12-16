import React, { useEffect, useMemo, useState } from "react";
import { api, formatVnd } from "../api";
import { ListingDTO } from "../types";
import { IconShield } from "./Icons";

interface Props {
  refreshSignal: number;
  onToast: (msg: string, isError?: boolean) => void;
}

const PET_LABELS: Record<string, string> = {
  all_ok: "Mọi thú cưng",
  cat_ok: "Cho mèo",
  dog_ok: "Cho chó",
  no_pets: "Không",
  unknown: "Chưa rõ",
};

export const ListingsPanel: React.FC<Props> = ({ refreshSignal, onToast }) => {
  const [data, setData] = useState<{ viewer: any; count: number; listings: ListingDTO[] } | null>(null);
  const [query, setQuery] = useState("");
  const [areaFilter, setAreaFilter] = useState("all");

  useEffect(() => {
    api
      .getListings()
      .then(setData)
      .catch((e: any) => onToast(e.message, true));
  }, [refreshSignal]);

  const areas = useMemo(() => {
    if (!data) return [];
    return Array.from(new Set(data.listings.map((l) => l.area))).sort();
  }, [data]);

  const filtered = useMemo(() => {
    if (!data) return [];
    const q = query.trim().toLowerCase();
    return data.listings.filter((l) => {
      if (areaFilter !== "all" && l.area !== areaFilter) return false;
      if (!q) return true;
      return (
        l.id.toLowerCase().includes(q) ||
        l.title.toLowerCase().includes(q) ||
        l.area.toLowerCase().includes(q) ||
        l.contact.name.toLowerCase().includes(q) ||
        l.contact.owner_id.toLowerCase().includes(q)
      );
    });
  }, [data, query, areaFilter]);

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

  return (
    <div className="page-shell">
      <header className="page-header">
        <div>
          <p className="page-kicker mono">DATASET · {data.count} LISTINGS</p>
          <h1 className="page-title">Danh sách tin đăng</h1>
          <p className="page-desc">
            Dữ liệu đi qua tầng che SĐT theo vai trò xem. Đổi vai trong mục <strong>Công cụ</strong> (thử chọn{" "}
            <code className="inline-code">owner → U045</code>) để kiểm tra chỉ chủ tin mới thấy số đầy đủ.
          </p>
        </div>
        <span className="tag neutral mono">
          <IconShield size={12} />
          {data.viewer.role}
          {data.viewer.user_id ? ` · ${data.viewer.user_id}` : ""}
        </span>
      </header>

      <section className="panel-surface">
        <div className="filter-bar">
          <input
            aria-label="Tìm theo mã, tiêu đề, khu vực hoặc chủ nhà"
            placeholder="Lọc theo mã (vd L014), tiêu đề, khu vực, chủ nhà..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <select
            aria-label="Lọc theo khu vực"
            value={areaFilter}
            onChange={(e) => setAreaFilter(e.target.value)}
          >
            <option value="all">Tất cả khu vực ({areas.length})</option>
            {areas.map((a) => (
              <option key={a} value={a}>
                {a}
              </option>
            ))}
          </select>
          <span className="filter-count mono">
            {filtered.length} / {data.count} tin
          </span>
        </div>

        <div className="table-scroll">
          <table className="minimal-table">
            <thead>
              <tr>
                <th>Mã</th>
                <th>Tiêu đề & nhãn</th>
                <th>Khu vực</th>
                <th className="num">Giá / Quy mô</th>
                <th>Thú cưng</th>
                <th>Chủ nhà & SĐT</th>
                <th>Mô tả (đã che theo vai)</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((l) => (
                <tr key={l.id} className={l.status !== "active" ? "row-muted" : ""}>
                  <td>
                    <div className="mono cell-primary">{l.id}</div>
                    <span className={`tag ${l.status === "active" ? "confirmed" : "neutral"}`}>
                      {l.status}
                    </span>
                  </td>
                  <td>
                    <div className="cell-primary">{l.title}</div>
                    {(l.stale_price || !l.is_canonical || l.duplicate_count > 0 || l.injection_suspected) && (
                      <div className="inline-tags">
                        {l.stale_price && <span className="tag warn">Giá cũ</span>}
                        {!l.is_canonical && <span className="tag neutral">Bản trùng</span>}
                        {l.duplicate_count > 0 && <span className="tag inferred">+{l.duplicate_count} trùng</span>}
                        {l.injection_suspected && <span className="tag danger">Injection</span>}
                      </div>
                    )}
                  </td>
                  <td>{l.area}</td>
                  <td className="num">
                    <div className="mono cell-primary">{formatVnd(l.price_vnd)}</div>
                    <div className="cell-sub mono">
                      {l.bedrooms === 0 ? "Studio" : `${l.bedrooms}PN`} · {l.size_m2}m²
                    </div>
                  </td>
                  <td>{PET_LABELS[l.pet_policy] || l.pet_policy}</td>
                  <td>
                    <div>{l.contact.name}</div>
                    <div className="cell-sub mono">
                      {l.contact.owner_id} · {l.contact.phone}
                    </div>
                  </td>
                  <td className="desc-cell">{l.description}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
};

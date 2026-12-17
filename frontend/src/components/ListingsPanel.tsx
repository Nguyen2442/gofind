import React, { useEffect, useMemo, useState } from "react";
import { api, formatSlotShort, formatVnd } from "../api";
import { ListingDTO } from "../types";
import { IconArrowRight, IconBookmark, IconClock, IconMapPin, IconScale } from "./Icons";

interface Props {
  refreshSignal: number;
  compareIds: string[];
  onOpenDetail: (listingId: string) => void;
  onToggleCompare: (listingId: string) => void;
  onToast: (msg: string, isError?: boolean) => void;
}

const PET_LABELS: Record<string, string> = {
  all_ok: "Cho nuôi thú cưng",
  cat_ok: "Cho nuôi mèo",
  dog_ok: "Cho nuôi chó",
  none: "Không thú cưng",
  no_pets: "Không thú cưng",
  unknown: "Thú cưng: hỏi chủ",
};

export const ListingsPanel: React.FC<Props> = ({
  refreshSignal,
  compareIds,
  onOpenDetail,
  onToggleCompare,
  onToast,
}) => {
  const [data, setData] = useState<{ viewer: any; count: number; listings: ListingDTO[] } | null>(null);
  const [shortlist, setShortlist] = useState<string[]>([]);
  const [query, setQuery] = useState("");
  const [areaFilter, setAreaFilter] = useState("all");
  const [bedroomFilter, setBedroomFilter] = useState("all");
  const [priceFilter, setPriceFilter] = useState("all");
  const [petFilter, setPetFilter] = useState("all");
  const [sortBy, setSortBy] = useState<"featured" | "price_asc" | "price_desc" | "size_desc">("featured");
  const [viewMode, setViewMode] = useState<"cards" | "table">("cards");
  const [visibleCount, setVisibleCount] = useState(24);

  useEffect(() => {
    Promise.all([api.getListings(), api.getBrief()])
      .then(([lRes, bRes]) => {
        setData(lRes);
        setShortlist(bRes.shortlist || []);
      })
      .catch((e: any) => onToast(e.message, true));
  }, [refreshSignal, onToast]);

  const areas = useMemo(() => {
    if (!data) return [];
    return Array.from(new Set(data.listings.map((l) => l.area))).sort();
  }, [data]);

  const hasActiveFilters =
    query.trim() !== "" ||
    areaFilter !== "all" ||
    bedroomFilter !== "all" ||
    priceFilter !== "all" ||
    petFilter !== "all";

  const resetFilters = () => {
    setQuery("");
    setAreaFilter("all");
    setBedroomFilter("all");
    setPriceFilter("all");
    setPetFilter("all");
    setSortBy("featured");
    setVisibleCount(24);
  };

  const filtered = useMemo(() => {
    if (!data) return [];
    const q = query.trim().toLowerCase();
    const list = data.listings.filter((l) => {
      if (viewMode === "cards" && (l.status !== "active" || !l.is_canonical)) return false;
      if (areaFilter !== "all" && l.area !== areaFilter) return false;
      if (bedroomFilter !== "all" && String(l.bedrooms) !== bedroomFilter) return false;
      if (priceFilter === "under8" && l.price_vnd > 8_000_000) return false;
      if (priceFilter === "8to12" && (l.price_vnd <= 8_000_000 || l.price_vnd > 12_000_000)) return false;
      if (priceFilter === "12to18" && (l.price_vnd <= 12_000_000 || l.price_vnd > 18_000_000)) return false;
      if (priceFilter === "over18" && l.price_vnd <= 18_000_000) return false;
      if (petFilter === "cat" && l.pet_policy !== "cat_ok" && l.pet_policy !== "all_ok") return false;
      if (petFilter === "dog" && l.pet_policy !== "dog_ok" && l.pet_policy !== "all_ok") return false;
      if (!q) return true;
      return (
        l.id.toLowerCase().includes(q) ||
        l.title.toLowerCase().includes(q) ||
        (l.address_hint || "").toLowerCase().includes(q) ||
        l.area.toLowerCase().includes(q) ||
        l.description.toLowerCase().includes(q) ||
        l.contact.name.toLowerCase().includes(q)
      );
    });
    if (sortBy === "price_asc") {
      return [...list].sort((a, b) => a.price_vnd - b.price_vnd);
    }
    if (sortBy === "price_desc") {
      return [...list].sort((a, b) => b.price_vnd - a.price_vnd);
    }
    if (sortBy === "size_desc") {
      return [...list].sort((a, b) => b.size_m2 - a.size_m2);
    }
    return list;
  }, [data, query, areaFilter, bedroomFilter, priceFilter, petFilter, sortBy, viewMode]);

  const handleToggleSave = async (listingId: string) => {
    try {
      const res = await api.toggleShortlist(listingId);
      setShortlist(res.shortlist || []);
      onToast(res.in_shortlist ? "Đã lưu vào danh sách yêu thích." : "Đã bỏ khỏi danh sách yêu thích.");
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

  const savedSet = new Set(shortlist);
  const shown = viewMode === "cards" ? filtered.slice(0, visibleCount) : filtered;

  return (
    <div className="page-shell">
      <header className="page-header">
        <div>
          <p className="page-kicker">KHÁM PHÁ BẤT ĐỘNG SẢN · TP.HCM</p>
          <h1 className="page-title">Căn hộ & nhà cho thuê</h1>
          <p className="page-desc">
            Tra cứu {data.count} căn hộ tại {areas.length} quận/khu vực với địa chỉ đường, phường, nội thất và chi phí sinh hoạt minh bạch.
          </p>
        </div>
        <div className="page-header-actions">
          <button
            type="button"
            className="btn ghost sm"
            onClick={() => setViewMode((m) => (m === "cards" ? "table" : "cards"))}
          >
            {viewMode === "cards" ? "Chế độ bảng dữ liệu" : "Chế độ thẻ căn hộ"}
          </button>
        </div>
      </header>

      <section className="panel-surface">
        <div className="filter-bar">
          <input
            aria-label="Tìm theo tên đường, phường, tòa nhà hoặc khu vực"
            placeholder="Tìm theo đường, phường, dự án (VD: Nguyễn Hữu Cảnh, Thảo Điền, Vinhomes)..."
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setVisibleCount(24);
            }}
          />
          <select
            aria-label="Chọn khu vực"
            value={areaFilter}
            onChange={(e) => {
              setAreaFilter(e.target.value);
              setVisibleCount(24);
            }}
          >
            <option value="all">Tất cả khu vực ({areas.length})</option>
            {areas.map((a) => (
              <option key={a} value={a}>
                {a}
              </option>
            ))}
          </select>
          <select
            aria-label="Chọn loại phòng"
            value={bedroomFilter}
            onChange={(e) => {
              setBedroomFilter(e.target.value);
              setVisibleCount(24);
            }}
          >
            <option value="all">Mọi loại phòng</option>
            <option value="0">Studio</option>
            <option value="1">1 phòng ngủ</option>
            <option value="2">2 phòng ngủ</option>
            <option value="3">3 phòng ngủ</option>
          </select>
          <select
            aria-label="Chọn mức giá"
            value={priceFilter}
            onChange={(e) => {
              setPriceFilter(e.target.value);
              setVisibleCount(24);
            }}
          >
            <option value="all">Mọi mức giá</option>
            <option value="under8">≤ 8 triệu/tháng</option>
            <option value="8to12">8 – 12 triệu/tháng</option>
            <option value="12to18">12 – 18 triệu/tháng</option>
            <option value="over18">Trên 18 triệu/tháng</option>
          </select>
          <select
            aria-label="Quy định thú cưng"
            value={petFilter}
            onChange={(e) => {
              setPetFilter(e.target.value);
              setVisibleCount(24);
            }}
          >
            <option value="all">Thú cưng: Tất cả</option>
            <option value="cat">Cho nuôi mèo</option>
            <option value="dog">Cho nuôi chó</option>
          </select>
          <select
            aria-label="Sắp xếp kết quả"
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value as any)}
          >
            <option value="featured">Sắp xếp: Mới cập nhật</option>
            <option value="price_asc">Giá thấp → cao</option>
            <option value="price_desc">Giá cao → thấp</option>
            <option value="size_desc">Diện tích lớn → nhỏ</option>
          </select>
          <span className="filter-count" style={{ display: "inline-flex", alignItems: "center", gap: 10 }}>
            {hasActiveFilters && (
              <button type="button" className="link-btn" onClick={resetFilters}>
                Xóa lọc
              </button>
            )}
            <span>{filtered.length} căn phù hợp</span>
          </span>
        </div>

        {filtered.length === 0 && (
          <div className="empty-inline" style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 12 }}>
            <span>Không có căn hộ nào khớp tổ hợp bộ lọc hiện tại.</span>
            {hasActiveFilters && (
              <button type="button" className="btn xs" onClick={resetFilters}>
                Đặt lại bộ lọc
              </button>
            )}
          </div>
        )}

        {viewMode === "cards" ? (
          <>
            <div className="explore-grid">
              {shown.map((l) => {
                const isSaved = savedSet.has(l.id);
                const inCmp = compareIds.includes(l.id);
                return (
                  <article
                    key={l.id}
                    className="property-card clickable"
                    onClick={() => onOpenDetail(l.id)}
                  >
                    <div className="listing-item-top">
                      <span className="tag confirmed">{l.area}</span>
                      <div className="listing-price-block">
                        <strong className="listing-price">{formatVnd(l.price_vnd)}</strong>
                        <span className="price-unit">/tháng</span>
                      </div>
                    </div>

                    <h3 className="listing-name">{l.title}</h3>

                    <div className="listing-address-line">
                      <IconMapPin size={14} />
                      <span>{l.address_hint || l.area}</span>
                    </div>

                    <div className="listing-spec-strip">
                      <span>{l.bedrooms === 0 ? "Studio" : `${l.bedrooms} phòng ngủ`}</span>
                      <span className="listing-spec-dot">·</span>
                      <span>{Math.round(l.size_m2)} m²</span>
                      <span className="listing-spec-dot">·</span>
                      <span>{PET_LABELS[l.pet_policy] || l.pet_policy}</span>
                    </div>

                    <p className="property-card-desc">{l.description}</p>

                    <div className="listing-foot" onClick={(e) => e.stopPropagation()}>
                      <div className="owner-line">
                        <span>{l.contact.name}</span>
                        <code className="phone-code">{l.contact.phone}</code>
                      </div>
                      {l.viewing_slots.length > 0 && (
                        <div className="slot-line">
                          <IconClock size={12} />
                          <span>Xem nhà: {l.viewing_slots.slice(0, 2).map(formatSlotShort).join(" · ")}</span>
                        </div>
                      )}
                      <div className="listing-foot-row" style={{ marginTop: 6 }}>
                        <div style={{ display: "inline-flex", gap: 6 }}>
                          <button
                            type="button"
                            className={`btn xs ${isSaved ? "subtle" : "ghost"}`}
                            onClick={() => handleToggleSave(l.id)}
                          >
                            <IconBookmark size={12} />
                            <span>{isSaved ? "Đã lưu" : "Lưu"}</span>
                          </button>
                          <button
                            type="button"
                            className={`btn xs ${inCmp ? "primary" : "ghost"}`}
                            onClick={() => onToggleCompare(l.id)}
                          >
                            <IconScale size={12} />
                            <span>{inCmp ? "Đã chọn" : "So sánh"}</span>
                          </button>
                        </div>
                        <button
                          type="button"
                          className="btn primary xs"
                          onClick={() => onOpenDetail(l.id)}
                        >
                          <span>Chi tiết & Thực chi</span>
                          <IconArrowRight size={11} />
                        </button>
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>

            {filtered.length > visibleCount && (
              <div style={{ display: "flex", justifyContent: "center", marginTop: 20 }}>
                <button
                  type="button"
                  className="btn"
                  onClick={() => setVisibleCount((c) => c + 24)}
                >
                  Xem thêm căn hộ ({filtered.length - visibleCount} căn còn lại)
                </button>
              </div>
            )}
          </>
        ) : (
          <div className="table-scroll" style={{ marginTop: 14 }}>
            <table className="minimal-table">
              <thead>
                <tr>
                  <th>Mã</th>
                  <th>Căn hộ & Địa chỉ</th>
                  <th>Khu vực</th>
                  <th className="num">Giá / Quy mô</th>
                  <th>Thú cưng</th>
                  <th>Liên hệ ({data.viewer.role})</th>
                  <th>Mô tả</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((l) => (
                  <tr key={l.id} className={l.status !== "active" ? "row-muted" : ""}>
                    <td>
                      <div className="mono cell-primary">{l.id}</div>
                      <span className={`tag ${l.status === "active" ? "confirmed" : "neutral"}`}>
                        {l.status}
                      </span>
                    </td>
                    <td>
                      <div className="cell-primary">{l.title}</div>
                      <div className="cell-sub">{l.address_hint}</div>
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
        )}
      </section>
    </div>
  );
};

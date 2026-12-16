import React, { useEffect, useState } from "react";
import { api, formatVnd } from "../api";
import { SideBySideComparison } from "../types";
import { IconArrowRight, IconScale, IconX } from "./Icons";

interface Props {
  open: boolean;
  listingIds: string[];
  onClose: () => void;
  onRemoveId: (id: string) => void;
  onOpenDetail: (id: string) => void;
  onToast: (msg: string, isError?: boolean) => void;
}

const PET_LABELS: Record<string, string> = {
  all_ok: "Cho nuôi chó & mèo",
  cat_ok: "Cho nuôi mèo",
  dog_ok: "Cho nuôi chó",
  none: "Không thú cưng",
  no_pets: "Không thú cưng",
  unknown: "Hỏi chủ nhà",
};

export const CompareModal: React.FC<Props> = ({
  open,
  listingIds,
  onClose,
  onRemoveId,
  onOpenDetail,
  onToast,
}) => {
  const [data, setData] = useState<SideBySideComparison | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!open || listingIds.length < 2) {
      setData(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    api
      .compareListings(listingIds)
      .then((res: SideBySideComparison) => {
        if (!cancelled) setData(res);
      })
      .catch((e: any) => {
        if (!cancelled) onToast(e.message, true);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, listingIds, onToast]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const fmtM = (n: number) => `${(n / 1_000_000).toFixed(2).replace(/\.00$/, "")} triệu`;

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal-box compare-modal-box"
        role="dialog"
        aria-label="So sánh căn hộ đối đầu"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-head">
          <div>
            <h3 style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
              <IconScale size={17} />
              So sánh căn hộ ({listingIds.length} lựa chọn)
            </h3>
            <p>Đối chiếu giá thuê gốc, tổng thực chi hàng tháng, diện tích và độ minh bạch.</p>
          </div>
          <button type="button" className="icon-btn" aria-label="Đóng so sánh" onClick={onClose}>
            <IconX size={18} />
          </button>
        </div>

        {loading || !data ? (
          <div style={{ padding: "20px 0" }}>
            <div className="skel-line w-62" />
            <div className="skel-line w-85" />
          </div>
        ) : (
          <>
            {data.verdicts.length > 0 && (
              <div className="verdict-grid">
                {data.verdicts.map((v, idx) => (
                  <div key={idx} className="verdict-card">
                    <span className="verdict-badge">{v.badge}</span>
                    <div className="verdict-title">{v.title}</div>
                    <div className="verdict-reason">{v.reason}</div>
                  </div>
                ))}
              </div>
            )}

            <div className="table-scroll" style={{ marginTop: 14 }}>
              <table className="minimal-table compare-matrix">
                <thead>
                  <tr>
                    <th style={{ minWidth: 140 }}>Tiêu chí</th>
                    {data.items.map((it) => (
                      <th key={it.listing.id} style={{ minWidth: 190, textTransform: "none", letterSpacing: 0 }}>
                        <div className="compare-col-head">
                          <span className="compare-col-title">{it.listing.title}</span>
                          {data.items.length > 2 && (
                            <button
                              type="button"
                              className="icon-tiny"
                              aria-label="Gỡ khỏi so sánh"
                              onClick={() => onRemoveId(it.listing.id)}
                            >
                              <IconX size={12} />
                            </button>
                          )}
                        </div>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td className="cell-sub">Khu vực & Địa chỉ</td>
                    {data.items.map((it) => (
                      <td key={it.listing.id}>
                        <div className="cell-primary">{it.listing.area}</div>
                        <div className="cell-sub">{it.listing.address_hint}</div>
                      </td>
                    ))}
                  </tr>
                  <tr>
                    <td className="cell-sub">Giá thuê gốc</td>
                    {data.items.map((it) => {
                      const win = data.best.lowest_rent === it.listing.id;
                      return (
                        <td key={it.listing.id} className={win ? "compare-win-cell" : ""}>
                          <strong>{formatVnd(it.listing.price_vnd)}</strong>/tháng
                          {win && <span className="tag confirmed" style={{ marginLeft: 6 }}>Tốt nhất</span>}
                        </td>
                      );
                    })}
                  </tr>
                  <tr>
                    <td className="cell-sub">Tổng thực chi ước tính</td>
                    {data.items.map((it) => {
                      const win = data.best.lowest_total_cost === it.listing.id;
                      return (
                        <td key={it.listing.id} className={win ? "compare-win-cell" : ""}>
                          <strong>{fmtM(it.cost_profile.estimated_total_vnd)}</strong>/tháng
                          {win && <span className="tag confirmed" style={{ marginLeft: 6 }}>Tiết kiệm</span>}
                          <div className="cell-sub">
                            Điện {(it.cost_profile.electricity_rate_kwh / 1000).toFixed(1)}k ·{" "}
                            {it.cost_profile.deposit_label}
                          </div>
                        </td>
                      );
                    })}
                  </tr>
                  <tr>
                    <td className="cell-sub">Diện tích & Đơn giá</td>
                    {data.items.map((it) => {
                      const winSz = data.best.largest_size === it.listing.id;
                      const winUnit = data.best.lowest_price_per_m2 === it.listing.id;
                      return (
                        <td key={it.listing.id} className={winSz || winUnit ? "compare-win-cell" : ""}>
                          <strong>{Math.round(it.listing.size_m2)} m²</strong> ·{" "}
                          {it.listing.bedrooms === 0 ? "Studio" : `${it.listing.bedrooms}PN`}
                          {winSz && <span className="tag confirmed" style={{ marginLeft: 6 }}>Rộng nhất</span>}
                          <div className="cell-sub">
                            ~{Math.round(it.market_benchmark.price_per_m2 / 1000)}k/m²
                            {winUnit ? " (tốt nhất)" : ""}
                          </div>
                        </td>
                      );
                    })}
                  </tr>
                  <tr>
                    <td className="cell-sub">
                      {data.commute_place_name ? `Cách ${data.commute_place_name}` : "Mốc gần nhất"}
                    </td>
                    {data.items.map((it) => {
                      const win = data.best.closest_commute === it.listing.id;
                      return (
                        <td key={it.listing.id} className={win ? "compare-win-cell" : ""}>
                          {it.commute_distance_km_est != null ? (
                            <>
                              <strong>~{it.commute_distance_km_est} km</strong>
                              {win && <span className="tag confirmed" style={{ marginLeft: 6 }}>Gần nhất</span>}
                            </>
                          ) : it.nearest_places[0] ? (
                            <span>
                              ~{it.nearest_places[0].distance_km_est} km tới {it.nearest_places[0].name}
                            </span>
                          ) : (
                            "—"
                          )}
                        </td>
                      );
                    })}
                  </tr>
                  <tr>
                    <td className="cell-sub">Thú cưng</td>
                    {data.items.map((it) => (
                      <td key={it.listing.id}>
                        {PET_LABELS[it.listing.pet_policy] || it.listing.pet_policy}
                      </td>
                    ))}
                  </tr>
                  <tr>
                    <td className="cell-sub">Độ minh bạch</td>
                    {data.items.map((it) => {
                      const win = data.best.highest_trust === it.listing.id;
                      return (
                        <td key={it.listing.id} className={win ? "compare-win-cell" : ""}>
                          <strong>{it.trust_passport.score}/100</strong> · {it.trust_passport.label}
                        </td>
                      );
                    })}
                  </tr>
                  <tr>
                    <td />
                    {data.items.map((it) => (
                      <td key={it.listing.id}>
                        <button
                          type="button"
                          className="btn primary xs"
                          onClick={() => {
                            onClose();
                            onOpenDetail(it.listing.id);
                          }}
                        >
                          <span>Xem & Hẹn lịch</span>
                          <IconArrowRight size={11} />
                        </button>
                      </td>
                    ))}
                  </tr>
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </div>
  );
};

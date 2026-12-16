import React, { useEffect, useMemo, useState } from "react";
import { api, formatSlotShort, formatVnd } from "../api";
import { PendingActionCard, PropertyInsights } from "../types";
import { ConfirmCard } from "./ConfirmCard";
import {
  IconAlert,
  IconBookmark,
  IconCalendar,
  IconCheck,
  IconCompass,
  IconMapPin,
  IconScale,
  IconShield,
  IconX,
} from "./Icons";

interface Props {
  listingId: string | null;
  sessionId: string | null;
  isInCompare: boolean;
  onClose: () => void;
  onToggleCompare: (listingId: string) => void;
  onAskInChat: (listingId: string) => void;
  onRefresh: () => Promise<void>;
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

const AC_LEVELS: Array<{ id: "low" | "med" | "high"; label: string; kwh: number }> = [
  { id: "low", label: "Ít", kwh: 85 },
  { id: "med", label: "Vừa", kwh: 150 },
  { id: "high", label: "Nhiều", kwh: 260 },
];

export const PropertyDetailDrawer: React.FC<Props> = ({
  listingId,
  sessionId,
  isInCompare,
  onClose,
  onToggleCompare,
  onAskInChat,
  onRefresh,
  onToast,
}) => {
  const [data, setData] = useState<PropertyInsights | null>(null);
  const [loading, setLoading] = useState(false);
  const [occupants, setOccupants] = useState(1);
  const [motos, setMotos] = useState(1);
  const [hasCar, setHasCar] = useState(false);
  const [acLevel, setAcLevel] = useState<"low" | "med" | "high">("med");
  const [bookingCards, setBookingCards] = useState<PendingActionCard[]>([]);
  const [bookingBusy, setBookingBusy] = useState(false);

  useEffect(() => {
    if (!listingId) {
      setData(null);
      setBookingCards([]);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setBookingCards([]);
    api
      .getListingInsights(listingId)
      .then((res: PropertyInsights) => {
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
  }, [listingId, onToast]);

  useEffect(() => {
    if (!listingId) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [listingId, onClose]);

  const liveCost = useMemo(() => {
    if (!data) return null;
    const c = data.cost_profile;
    const baseKwh = AC_LEVELS.find((x) => x.id === acLevel)?.kwh ?? 150;
    const totalKwh = Math.round(baseKwh * (1 + (occupants - 1) * 0.35));
    const elec = totalKwh * c.electricity_rate_kwh;
    const water = c.water_mode === "per_person" ? occupants * c.water_rate : occupants * 4 * c.water_rate;
    const mgmt = c.management_fee_vnd;
    const parking = motos * c.moto_parking_vnd + (hasCar ? c.car_parking_vnd : 0);
    const extras = elec + water + mgmt + parking;
    return {
      totalKwh,
      elec,
      water,
      mgmt,
      parking,
      extras,
      total: c.rent_vnd + extras,
      moveIn: c.move_in_cash_vnd,
    };
  }, [data, occupants, motos, hasCar, acLevel]);

  if (!listingId) return null;

  const handleToggleShortlist = async () => {
    if (!data) return;
    try {
      const res = await api.toggleShortlist(data.listing.id);
      setData((prev) => (prev ? { ...prev, in_shortlist: res.in_shortlist } : prev));
      await onRefresh();
      onToast(res.in_shortlist ? "Đã lưu căn hộ vào danh sách yêu thích." : "Đã bỏ lưu căn hộ.");
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const handleQuickBook = async (slot: string) => {
    if (!data) return;
    setBookingBusy(true);
    try {
      const res = await api.quickBookListing(data.listing.id, slot, sessionId);
      setBookingCards(res.pending_actions || []);
    } catch (e: any) {
      onToast(e.message, true);
    } finally {
      setBookingBusy(false);
    }
  };

  const handleUpdateDrawerCard = (
    oldId: string,
    newCard: PendingActionCard,
    linkedUpdate?: PendingActionCard | null
  ) => {
    setBookingCards((prev) =>
      prev.map((c) => {
        if (c.action_id === oldId) return newCard;
        if (linkedUpdate && c.action_id === linkedUpdate.supersedes_action_id) {
          return {
            ...linkedUpdate,
            revised_notice: "Giờ hẹn mới đã được cập nhật vào tin nhắn — vui lòng xác nhận lại.",
          };
        }
        return c;
      })
    );
  };

  const fmtShort = (n: number) =>
    n >= 1_000_000 ? `${(n / 1_000_000).toFixed(2).replace(/\.00$/, "")} triệu` : `${Math.round(n / 1000)}k`;

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside
        className="detail-drawer"
        role="dialog"
        aria-label="Chi tiết căn hộ"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="drawer-head">
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            {data && <span className="tag confirmed">{data.listing.area}</span>}
            {data && (
              <span
                className={`tag ${
                  data.trust_passport.tier === "high"
                    ? "confirmed"
                    : data.trust_passport.tier === "medium"
                    ? "inferred"
                    : "warn"
                }`}
              >
                <IconShield size={11} />
                {data.trust_passport.score}/100 · {data.trust_passport.label}
              </span>
            )}
          </div>
          <button type="button" className="icon-btn" aria-label="Đóng chi tiết" onClick={onClose}>
            <IconX size={18} />
          </button>
        </div>

        <div className="detail-drawer-body">
          {loading || !data ? (
            <div style={{ padding: "24px 0" }}>
              <div className="skel-line w-62" />
              <div className="skel-line w-85" />
              <div className="skel-line w-28" />
            </div>
          ) : (
            <>
              {/* Hero summary */}
              <div className="detail-hero">
                <h2 className="detail-title">{data.listing.title}</h2>
                <div className="clean-listing-addr" style={{ marginTop: 6 }}>
                  <IconMapPin size={14} />
                  <span>{data.listing.address_hint || data.listing.area}</span>
                </div>

                <div className="detail-price-row">
                  <div>
                    <strong className="detail-price">{formatVnd(data.listing.price_vnd)}</strong>
                    <span className="detail-price-unit">/tháng</span>
                  </div>
                  <span className="detail-unit-m2">
                    ~{Math.round(data.market_benchmark.price_per_m2 / 1000)}k/m² ·{" "}
                    {data.listing.bedrooms === 0 ? "Studio" : `${data.listing.bedrooms}PN`} ·{" "}
                    {Math.round(data.listing.size_m2)} m² ·{" "}
                    {PET_LABELS[data.listing.pet_policy] || data.listing.pet_policy}
                  </span>
                </div>

                <div className="detail-action-row">
                  <button
                    type="button"
                    className={`btn sm ${data.in_shortlist ? "primary" : ""}`}
                    onClick={handleToggleShortlist}
                  >
                    <IconBookmark size={13} />
                    <span>{data.in_shortlist ? "Đã lưu" : "Lưu yêu thích"}</span>
                  </button>
                  <button
                    type="button"
                    className={`btn sm ${isInCompare ? "primary" : ""}`}
                    onClick={() => onToggleCompare(data.listing.id)}
                  >
                    <IconScale size={13} />
                    <span>{isInCompare ? "Đang so sánh" : "So sánh"}</span>
                  </button>
                  <button
                    type="button"
                    className="btn ghost sm"
                    onClick={() => {
                      onClose();
                      onAskInChat(data.listing.id);
                    }}
                  >
                    Hỏi thêm AI
                  </button>
                </div>
              </div>

              {/* 1. True Monthly Cost Calculator */}
              {liveCost && (
                <section className="insight-card">
                  <div className="insight-card-head">
                    <h3>Ước tính tổng thực chi / tháng</h3>
                    <strong className="insight-total">{fmtShort(liveCost.total)}/tháng</strong>
                  </div>

                  <div className="calc-controls">
                    <div className="calc-group">
                      <span>Người ở</span>
                      <div className="seg-group">
                        {[1, 2, 3].map((n) => (
                          <button
                            key={n}
                            type="button"
                            className={`seg-btn ${occupants === n ? "active" : ""}`}
                            onClick={() => setOccupants(n)}
                          >
                            {n}
                          </button>
                        ))}
                      </div>
                    </div>

                    <div className="calc-group">
                      <span>Xe máy</span>
                      <div className="seg-group">
                        {[0, 1, 2].map((n) => (
                          <button
                            key={n}
                            type="button"
                            className={`seg-btn ${motos === n ? "active" : ""}`}
                            onClick={() => setMotos(n)}
                          >
                            {n}
                          </button>
                        ))}
                      </div>
                    </div>

                    <div className="calc-group">
                      <span>Ô tô</span>
                      <div className="seg-group">
                        <button
                          type="button"
                          className={`seg-btn ${!hasCar ? "active" : ""}`}
                          onClick={() => setHasCar(false)}
                        >
                          Không
                        </button>
                        <button
                          type="button"
                          className={`seg-btn ${hasCar ? "active" : ""}`}
                          onClick={() => setHasCar(true)}
                        >
                          Có
                        </button>
                      </div>
                    </div>

                    <div className="calc-group">
                      <span>Máy lạnh</span>
                      <div className="seg-group">
                        {AC_LEVELS.map((lv) => (
                          <button
                            key={lv.id}
                            type="button"
                            className={`seg-btn ${acLevel === lv.id ? "active" : ""}`}
                            onClick={() => setAcLevel(lv.id)}
                          >
                            {lv.label}
                          </button>
                        ))}
                      </div>
                    </div>
                  </div>

                  <dl className="cost-breakdown">
                    <div>
                      <dt>Tiền thuê gốc</dt>
                      <dd>{formatVnd(data.cost_profile.rent_vnd)}</dd>
                    </div>
                    <div>
                      <dt>
                        Điện (~{liveCost.totalKwh} kWh × {(data.cost_profile.electricity_rate_kwh / 1000).toFixed(1)}k)
                        <small>{data.cost_profile.electricity_source}</small>
                      </dt>
                      <dd>{fmtShort(liveCost.elec)}</dd>
                    </div>
                    <div>
                      <dt>
                        Nước sinh hoạt
                        <small>{data.cost_profile.water_source}</small>
                      </dt>
                      <dd>{fmtShort(liveCost.water)}</dd>
                    </div>
                    <div>
                      <dt>
                        Phí quản lý tòa nhà
                        <small>{data.cost_profile.management_source}</small>
                      </dt>
                      <dd>{liveCost.mgmt > 0 ? fmtShort(liveCost.mgmt) : "0đ"}</dd>
                    </div>
                    <div>
                      <dt>
                        Gửi xe ({motos} xe máy{hasCar ? " + 1 ô tô" : ""})
                        <small>{data.cost_profile.moto_source}</small>
                      </dt>
                      <dd>{liveCost.parking > 0 ? fmtShort(liveCost.parking) : "Miễn phí"}</dd>
                    </div>
                    <div className="cost-movein-row">
                      <dt>
                        Cần chuẩn bị khi dọn vào
                        <small>Tiền tháng đầu + {data.cost_profile.deposit_label}</small>
                      </dt>
                      <dd>{fmtShort(liveCost.moveIn)}</dd>
                    </div>
                  </dl>
                </section>
              )}

              {/* 2. District Market Price Benchmark */}
              <section className="insight-card">
                <div className="insight-card-head">
                  <h3>So với mặt bằng {data.market_benchmark.scope_label}</h3>
                  <span className="cell-sub">{data.market_benchmark.peer_count} căn cùng phân khúc</span>
                </div>

                <div className="price-gauge">
                  <div className="price-gauge-track">
                    <div
                      className={`price-gauge-marker ${data.market_benchmark.level}`}
                      style={{ left: `${data.market_benchmark.position_pct}%` }}
                    />
                  </div>
                  <div className="price-gauge-labels">
                    <span>Thấp nhất {formatVnd(data.market_benchmark.min_vnd)}</span>
                    <strong>Trung vị {formatVnd(data.market_benchmark.median_vnd)}</strong>
                    <span>Cao nhất {formatVnd(data.market_benchmark.max_vnd)}</span>
                  </div>
                </div>
                <p className="insight-verdict">{data.market_benchmark.verdict}.</p>
              </section>

              {/* 3. Nearest 3 Landmarks */}
              {data.nearest_places.length > 0 && (
                <section className="insight-card">
                  <div className="insight-card-head">
                    <h3>Địa điểm nổi bật gần đây</h3>
                    <span className="cell-sub">Ước tính đường đi</span>
                  </div>
                  <div className="nearest-places-row">
                    {data.nearest_places.map((p) => (
                      <span key={p.id} className="nearest-pill">
                        <IconCompass size={12} />
                        <strong>~{p.distance_km_est} km</strong>
                        <span>tới {p.name}</span>
                      </span>
                    ))}
                  </div>
                </section>
              )}

              {/* 4. Trust Passport Checks */}
              <section className="insight-card">
                <div className="insight-card-head">
                  <h3>Kiểm tra độ minh bạch</h3>
                  <strong>{data.trust_passport.score}/100</strong>
                </div>
                <ul className="trust-checks-list">
                  {data.trust_passport.checks.map((ch, idx) => (
                    <li key={idx} className={ch.passed ? "ok" : "warn"}>
                      {ch.passed ? <IconCheck size={13} /> : <IconAlert size={13} />}
                      <div>
                        <div className="trust-check-lbl">{ch.label}</div>
                        <div className="trust-check-det">{ch.detail}</div>
                      </div>
                    </li>
                  ))}
                </ul>
              </section>

              {/* 5. Description & Direct 1-Click Tour Scheduling (via Safe T2 Cards) */}
              <section className="insight-card">
                <div className="insight-card-head">
                  <h3>Thông tin & Hẹn lịch xem nhà</h3>
                  <span className="cell-sub">
                    {data.listing.contact.name} · <code className="phone-code">{data.listing.contact.phone}</code>
                  </span>
                </div>
                <p className="detail-desc">{data.listing.description}</p>

                {data.available_slots.length > 0 ? (
                  <div className="detail-slots-box">
                    <div className="detail-slots-label">
                      <IconCalendar size={13} />
                      <span>Chọn khung giờ trống để đặt lịch xem nhà:</span>
                    </div>
                    <div className="quick-reply-row">
                      {data.available_slots.map((slot) => (
                        <button
                          key={slot}
                          type="button"
                          className="qr-option"
                          disabled={bookingBusy}
                          onClick={() => handleQuickBook(slot)}
                        >
                          {formatSlotShort(slot)}
                        </button>
                      ))}
                    </div>
                  </div>
                ) : (
                  <div className="cell-sub">Hiện chưa có khung giờ trống sắp tới cho căn này.</div>
                )}

                {bookingCards.length > 0 && (
                  <div style={{ display: "flex", flexDirection: "column", gap: 10, marginTop: 12 }}>
                    {bookingCards.map((card) => (
                      <ConfirmCard
                        key={card.action_id}
                        card={card}
                        onCardUpdated={handleUpdateDrawerCard}
                        onToast={onToast}
                        onAfterConfirm={onRefresh}
                      />
                    ))}
                  </div>
                )}
              </section>
            </>
          )}
        </div>
      </aside>
    </div>
  );
};

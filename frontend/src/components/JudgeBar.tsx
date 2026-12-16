import React, { useEffect, useState } from "react";
import { api } from "../api";
import { HealthState } from "../types";
import {
  IconBookmark,
  IconBrandMark,
  IconBuilding,
  IconChat,
  IconDownload,
  IconHistory,
  IconKey,
  IconLayers,
  IconPlus,
  IconRefresh,
  IconSliders,
  IconUpload,
  IconX,
} from "./Icons";

export type TabId = "chat" | "brief" | "history" | "plan" | "listings" | "settings";

interface Props {
  tab: TabId;
  onSelectTab: (tab: TabId) => void;
  onOpenQuickConnect: () => void;
  health: HealthState | null;
  onRefresh: () => Promise<void>;
  onNewSession: (newSessionId: string, notice: string) => void;
  onResetAll: (newSessionId: string) => void;
  onToast: (msg: string, isError?: boolean) => void;
}

const NAV_ITEMS: Array<{ id: TabId; label: string; shortLabel: string; icon: React.FC<{ size?: number }> }> = [
  { id: "chat", label: "Tìm nhà", shortLabel: "Tìm nhà", icon: IconChat },
  { id: "listings", label: "Căn hộ", shortLabel: "Căn hộ", icon: IconBuilding },
  { id: "history", label: "Của tôi", shortLabel: "Của tôi", icon: IconBookmark },
];

export const JudgeBar: React.FC<Props> = ({
  tab,
  onSelectTab,
  onOpenQuickConnect,
  health,
  onRefresh,
  onNewSession,
  onResetAll,
  onToast,
}) => {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [taskInput, setTaskInput] = useState(health?.active_task_id || "T1");
  const [clockInput, setClockInput] = useState("2026-12-16T14:00");
  const [showImport, setShowImport] = useState(false);
  const [importText, setImportText] = useState("");
  const [importMode, setImportMode] = useState<"replace" | "append">("replace");
  const [confirmReset, setConfirmReset] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (health?.active_task_id) setTaskInput(health.active_task_id);
    if (health?.now_vn) setClockInput(health.now_vn.slice(0, 16));
  }, [health?.active_task_id, health?.now_vn]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setShowImport(false);
        setDrawerOpen(false);
        setConfirmReset(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const handleRoleChange = async (role: "guest" | "renter" | "owner", userId?: string) => {
    try {
      await api.setRole(role, userId);
      await onRefresh();
      onToast(`Đã chuyển vai xem: ${role}${userId ? ` (${userId})` : ""}`);
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const handleClockApply = async (val: string | null) => {
    try {
      const iso = val ? `${val}:00+07:00` : null;
      const res = await api.setClock(iso);
      await onRefresh();
      onToast(`Giờ hệ thống (VN): ${res.now_vn.slice(0, 16).replace("T", " ")}`);
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const handleTaskApply = async () => {
    try {
      const clean = taskInput.trim() || "T1";
      await api.setTask(clean);
      await onRefresh();
      onToast(`Đang gắn mã nhiệm vụ: ${clean}`);
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const handleNewSession = async () => {
    try {
      const res = await api.newSession();
      onNewSession(
        res.session_id,
        "Đã bắt đầu cuộc trò chuyện mới (nhu cầu tìm nhà của bạn vẫn được giữ nguyên)."
      );
      await onRefresh();
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const handleReset = async () => {
    setBusy(true);
    try {
      const res = await api.resetAll(true);
      onResetAll(res.session_id);
      setConfirmReset(false);
      setDrawerOpen(false);
      await onRefresh();
      onToast("Đã đặt lại toàn bộ phiên, bộ nhớ, kế hoạch, audit và nhật ký token.");
    } catch (e: any) {
      onToast(e.message, true);
    } finally {
      setBusy(false);
    }
  };

  const handleExportLog = async () => {
    try {
      const log = await api.exportLogs();
      const blob = new Blob([JSON.stringify(log, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `gofind_eval_log_${log.run_id || "export"}.json`;
      a.click();
      URL.revokeObjectURL(url);
      onToast("Đã tải nhật ký đánh giá JSON (không chứa API key hoặc SĐT thật).");
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const handleImportSubmit = async () => {
    setBusy(true);
    try {
      const parsed = JSON.parse(importText);
      const res = await api.importListings(parsed, importMode);
      setShowImport(false);
      setImportText("");
      await onRefresh();
      onToast(
        `Đã nạp (${importMode}): ${res.imported_listings} tin, ${res.imported_places} mốc, gộp ${res.duplicates_clustered} tin trùng.`
      );
    } catch (e: any) {
      onToast(`Lỗi nạp JSON: ${e.message}`, true);
    } finally {
      setBusy(false);
    }
  };

  const handleFileUpload = (ev: React.ChangeEvent<HTMLInputElement>) => {
    const file = ev.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => setImportText(String(reader.result || ""));
    reader.readAsText(file, "utf-8");
  };

  const handleSeedSample = async () => {
    setBusy(true);
    try {
      const res = await api.seedListings();
      setShowImport(false);
      await onRefresh();
      onToast(`Đã khôi phục bộ dữ liệu mẫu (${res.total_listings} tin).`);
    } catch (e: any) {
      onToast(e.message, true);
    } finally {
      setBusy(false);
    }
  };

  const role = health?.viewer.role || "renter";
  const ownerId = health?.viewer.user_id || health?.owners?.[0]?.owner_id || "U045";
  const isLive = health?.llm?.mode === "live";

  return (
    <>
      <header className="top-header">
        <div className="top-header-inner">
          <button
            type="button"
            className="brand-btn"
            onClick={() => onSelectTab("chat")}
            aria-label="GoFind Trang chủ"
          >
            <IconBrandMark size={22} />
            <span className="brand-wordmark">GoFind</span>
          </button>

          <nav className="desktop-nav" aria-label="Điều hướng chính">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const isActive = tab === item.id || (item.id === "history" && tab === "brief");
              return (
                <button
                  key={item.id}
                  type="button"
                  className={`nav-link ${isActive ? "active" : ""}`}
                  onClick={() => onSelectTab(item.id)}
                >
                  <Icon size={15} />
                  <span>{item.label}</span>
                </button>
              );
            })}
          </nav>

          <div className="header-actions">
            <button
              type="button"
              className="btn ghost sm"
              onClick={handleNewSession}
              title="Cuộc trò chuyện mới"
            >
              <IconPlus size={14} />
              <span className="hide-xs">Mới</span>
            </button>

            <button
              type="button"
              className={`btn sm ${drawerOpen || tab === "plan" || tab === "settings" ? "primary" : "subtle"}`}
              onClick={() => {
                setDrawerOpen((v) => !v);
                setConfirmReset(false);
              }}
              aria-expanded={drawerOpen}
              aria-label="Cài đặt & Công cụ"
            >
              <span className={`live-dot ${isLive ? "live" : "mock"}`} />
              <IconSliders size={14} />
              <span className="hide-xs">Cài đặt</span>
            </button>
          </div>
        </div>
      </header>

      {/* Collapsible Evaluation / Judge Studio Drawer */}
      {drawerOpen && (
        <div className="drawer-backdrop" onClick={() => setDrawerOpen(false)}>
          <aside
            className="studio-drawer"
            role="dialog"
            aria-label="Công cụ kiểm thử & đánh giá"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="drawer-head">
              <div>
                <h2 className="drawer-title">Công cụ kiểm thử</h2>
                <p className="drawer-sub">Điều khiển vai trò, thời gian, dữ liệu và xuất log đánh giá</p>
              </div>
              <button
                type="button"
                className="icon-btn"
                aria-label="Đóng bảng công cụ"
                onClick={() => setDrawerOpen(false)}
              >
                <IconX size={18} />
              </button>
            </div>

            <div className="drawer-body">
              <section className="drawer-group">
                <div className="drawer-group-title">Kết nối AI & Màn hình Giám khảo</div>
                <div className="drawer-btn-row">
                  <button
                    type="button"
                    className="btn primary sm"
                    onClick={() => {
                      setDrawerOpen(false);
                      onOpenQuickConnect();
                    }}
                  >
                    <IconKey size={14} />
                    <span>{isLive ? `Model: ${health?.llm?.model}` : "Nhập nhanh API Key"}</span>
                  </button>
                  <button
                    type="button"
                    className={`btn sm ${tab === "plan" ? "primary" : ""}`}
                    onClick={() => {
                      onSelectTab("plan");
                      setDrawerOpen(false);
                    }}
                  >
                    <IconLayers size={14} />
                    <span>Kế hoạch & Token ({health?.task_totals?.total_tokens ?? 0} tok)</span>
                  </button>
                  <button
                    type="button"
                    className={`btn sm ${tab === "settings" ? "primary" : ""}`}
                    onClick={() => {
                      onSelectTab("settings");
                      setDrawerOpen(false);
                    }}
                  >
                    <span>Cấu hình nâng cao</span>
                  </button>
                  <button
                    type="button"
                    className={`btn sm ${tab === "brief" ? "primary" : ""}`}
                    onClick={() => {
                      onSelectTab("brief");
                      setDrawerOpen(false);
                    }}
                  >
                    <span>Bảng Search Brief</span>
                  </button>
                </div>
              </section>

              <section className="drawer-group">
                <div className="drawer-group-title">Phiên & Dữ liệu</div>
                <div className="drawer-btn-row">
                  <button
                    type="button"
                    className="btn sm"
                    onClick={() => {
                      setShowImport(true);
                      setDrawerOpen(false);
                    }}
                  >
                    <IconUpload size={14} />
                    <span>Nạp JSON ({health?.listings_count ?? 0} tin)</span>
                  </button>
                  <button type="button" className="btn sm" onClick={handleNewSession}>
                    <IconPlus size={14} />
                    <span>Phiên mới</span>
                  </button>
                  <button type="button" className="btn primary sm" onClick={handleExportLog}>
                    <IconDownload size={14} />
                    <span>Xuất Log JSON</span>
                  </button>
                </div>
              </section>

              <section className="drawer-group">
                <div className="drawer-group-title">Vai trò xem & Che SĐT</div>
                <div className="form-field">
                  <label htmlFor="studio-role">Vai trò hiện tại</label>
                  <select
                    id="studio-role"
                    value={role}
                    onChange={(e) => {
                      const nextRole = e.target.value as "guest" | "renter" | "owner";
                      handleRoleChange(
                        nextRole,
                        nextRole === "owner"
                          ? health?.owners?.[0]?.owner_id || "U045"
                          : nextRole === "renter"
                          ? "R001"
                          : undefined
                      );
                    }}
                  >
                    <option value="renter">renter (người thuê — che SĐT)</option>
                    <option value="guest">guest (khách — che SĐT, chặn T2)</option>
                    <option value="owner">owner (chủ nhà — hiện SĐT tin của mình)</option>
                  </select>
                </div>
                {role === "renter" && (
                  <div className="form-field">
                    <label htmlFor="studio-renter">Hồ sơ người thuê (test nhiều user)</label>
                    <select
                      id="studio-renter"
                      value={health?.viewer.user_id || "R001"}
                      onChange={(e) => handleRoleChange("renter", e.target.value)}
                    >
                      {["R001", "R002", "R003", "R004", "R005"].map((uid) => (
                        <option key={uid} value={uid}>
                          {uid}
                        </option>
                      ))}
                    </select>
                  </div>
                )}
                {role === "owner" && (
                  <div className="form-field">
                    <label htmlFor="studio-owner">Tài khoản chủ nhà</label>
                    <select
                      id="studio-owner"
                      value={ownerId}
                      onChange={(e) => handleRoleChange("owner", e.target.value)}
                    >
                      {(health?.owners || []).map((o) => (
                        <option key={o.owner_id} value={o.owner_id}>
                          {o.owner_id} — {o.name} ({o.listings_count} tin)
                        </option>
                      ))}
                    </select>
                  </div>
                )}
              </section>

              <section className="drawer-group">
                <div className="drawer-group-title">Giả lập giờ Việt Nam (UTC+7)</div>
                <div className="form-field">
                  <label htmlFor="studio-clock">Thời điểm tham chiếu</label>
                  <div className="inline-control">
                    <input
                      id="studio-clock"
                      type="datetime-local"
                      value={clockInput}
                      onChange={(e) => setClockInput(e.target.value)}
                    />
                    <button type="button" className="btn sm" onClick={() => handleClockApply(clockInput)}>
                      Áp dụng
                    </button>
                  </div>
                </div>
                <div className="drawer-btn-row">
                  <button
                    type="button"
                    className="btn ghost sm"
                    onClick={() => handleClockApply("2026-12-16T14:00")}
                  >
                    16/12/2026 14:00 (mẫu)
                  </button>
                  <button
                    type="button"
                    className="btn ghost sm"
                    onClick={async () => {
                      try {
                        const res = await api.shiftClock(31);
                        await onRefresh();
                        onToast(`Đã tua +31 ngày tới ${res.now_vn.slice(0, 16).replace("T", " ")} (bấm Phiên mới để test TTL).`);
                      } catch (e: any) {
                        onToast(e.message, true);
                      }
                    }}
                  >
                    +31 ngày (test TTL)
                  </button>
                  {health?.clock_overridden && (
                    <button type="button" className="btn ghost sm" onClick={() => handleClockApply(null)}>
                      Về giờ thật
                    </button>
                  )}
                </div>
              </section>

              <section className="drawer-group">
                <div className="drawer-group-title">Mã nhiệm vụ & Thống kê</div>
                <div className="form-field">
                  <label htmlFor="studio-task">Nhãn Task trong nhật ký token</label>
                  <div className="inline-control">
                    <input
                      id="studio-task"
                      value={taskInput}
                      onChange={(e) => setTaskInput(e.target.value)}
                      onKeyDown={(e) => e.key === "Enter" && handleTaskApply()}
                      placeholder="T1, T2..."
                    />
                    <button type="button" className="btn sm" onClick={handleTaskApply}>
                      Gắn mã
                    </button>
                  </div>
                </div>
                <div className="drawer-metric">
                  <span>Tổng token của {health?.active_task_id || "T1"}</span>
                  <strong className="mono">
                    {health?.task_totals?.total_tokens ?? 0} tok · {health?.task_totals?.calls ?? 0} call(s)
                  </strong>
                </div>
              </section>

              <section className="drawer-group danger-zone">
                <div className="drawer-group-title">Đặt lại dữ liệu phiên</div>
                {!confirmReset ? (
                  <button
                    type="button"
                    className="btn danger-outline sm"
                    onClick={() => setConfirmReset(true)}
                  >
                    <IconRefresh size={14} />
                    <span>Reset toàn bộ trạng thái</span>
                  </button>
                ) : (
                  <div className="inline-confirm">
                    <p>Xóa toàn bộ hội thoại, Search Brief, kế hoạch, audit và nhật ký token? (Giữ API key và danh sách tin)</p>
                    <div className="drawer-btn-row">
                      <button type="button" className="btn danger sm" disabled={busy} onClick={handleReset}>
                        {busy ? "Đang đặt lại..." : "Xác nhận Reset"}
                      </button>
                      <button type="button" className="btn sm" onClick={() => setConfirmReset(false)}>
                        Huỷ
                      </button>
                    </div>
                  </div>
                )}
              </section>
            </div>
          </aside>
        </div>
      )}

      {/* Import Listings JSON Modal */}
      {showImport && (
        <div className="modal-backdrop" onClick={() => setShowImport(false)}>
          <div className="modal-box" role="dialog" aria-label="Nạp dữ liệu tin đăng" onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <div>
                <h3>Nạp dữ liệu tin đăng</h3>
                <p>Hỗ trợ định dạng JSON chuẩn GoFind (places & listings).</p>
              </div>
              <button
                type="button"
                className="icon-btn"
                aria-label="Đóng hộp thoại nạp JSON"
                onClick={() => setShowImport(false)}
              >
                <IconX size={18} />
              </button>
            </div>

            <div className="import-mode-row">
              <label className={`radio-pill ${importMode === "replace" ? "active" : ""}`}>
                <input
                  type="radio"
                  checked={importMode === "replace"}
                  onChange={() => setImportMode("replace")}
                />
                <span>Thay thế toàn bộ (replace)</span>
              </label>
              <label className={`radio-pill ${importMode === "append" ? "active" : ""}`}>
                <input
                  type="radio"
                  checked={importMode === "append"}
                  onChange={() => setImportMode("append")}
                />
                <span>Nạp bổ sung (append)</span>
              </label>
              <button type="button" className="btn ghost sm" onClick={handleSeedSample} disabled={busy}>
                Khôi phục 220 tin mẫu
              </button>
            </div>

            <div className="form-field">
              <label htmlFor="json-file">Chọn tệp .json từ máy</label>
              <input id="json-file" type="file" accept=".json,application/json" onChange={handleFileUpload} />
            </div>

            <div className="form-field" style={{ marginTop: 12 }}>
              <label htmlFor="json-raw">Hoặc dán trực tiếp nội dung JSON</label>
              <textarea
                id="json-raw"
                rows={9}
                className="mono-area"
                placeholder='{"places": [...], "listings": [...]}'
                value={importText}
                onChange={(e) => setImportText(e.target.value)}
              />
            </div>

            <div className="modal-foot">
              <button type="button" className="btn" onClick={() => setShowImport(false)}>
                Đóng
              </button>
              <button
                type="button"
                className="btn primary"
                disabled={busy || !importText.trim()}
                onClick={handleImportSubmit}
              >
                {busy ? "Đang nạp..." : "Nạp dữ liệu"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Mobile Fixed Bottom Navigation */}
      <nav className="mobile-bottom-nav" aria-label="Điều hướng di động">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.id}
              type="button"
              className={`mobile-nav-item ${tab === item.id ? "active" : ""}`}
              onClick={() => onSelectTab(item.id)}
            >
              <Icon size={18} />
              <span>{item.shortLabel}</span>
            </button>
          );
        })}
      </nav>
    </>
  );
};

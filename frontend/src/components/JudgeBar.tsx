import React, { useState } from "react";
import { api } from "../api";
import { HealthState } from "../types";

interface Props {
  health: HealthState | null;
  onRefresh: () => Promise<void>;
  onNewSession: (newSessionId: string, notice: string) => void;
  onResetAll: (newSessionId: string) => void;
  onJumpSettings: () => void;
  onToast: (msg: string, isError?: boolean) => void;
}

export const JudgeBar: React.FC<Props> = ({
  health,
  onRefresh,
  onNewSession,
  onResetAll,
  onJumpSettings,
  onToast,
}) => {
  const [taskInput, setTaskInput] = useState(health?.active_task_id || "T1");
  const [clockInput, setClockInput] = useState("2026-12-16T14:00");
  const [showImport, setShowImport] = useState(false);
  const [importText, setImportText] = useState("");
  const [importMode, setImportMode] = useState<"replace" | "append">("replace");
  const [busy, setBusy] = useState(false);

  React.useEffect(() => {
    if (health?.active_task_id) setTaskInput(health.active_task_id);
    if (health?.now_vn) setClockInput(health.now_vn.slice(0, 16));
  }, [health?.active_task_id, health?.now_vn]);

  const handleRoleChange = async (role: "guest" | "renter" | "owner", userId?: string) => {
    try {
      await api.setRole(role, userId);
      await onRefresh();
      onToast(`Đã đổi vai: ${role}${userId ? ` (${userId})` : ""}`);
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const handleClockApply = async (val: string | null) => {
    try {
      const iso = val ? `${val}:00+07:00` : null;
      const res = await api.setClock(iso);
      await onRefresh();
      onToast(`Giờ hệ thống (VN): ${res.now_vn}`);
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const handleTaskApply = async () => {
    try {
      await api.setTask(taskInput.trim() || "T1");
      await onRefresh();
      onToast(`Đang gắn mã nhiệm vụ: ${taskInput.trim()}`);
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const handleNewSession = async () => {
    try {
      const res = await api.newSession();
      onNewSession(
        res.session_id,
        `Phiên mới (${res.session_id}) — giữ bộ nhớ Brief: ${res.preserved_brief_compact}`
      );
      await onRefresh();
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  const handleReset = async () => {
    try {
      const res = await api.resetAll(true);
      onResetAll(res.session_id);
      await onRefresh();
      onToast("Đã Reset toàn bộ bộ nhớ, phiên, kế hoạch, audit và token log.");
    } catch (e: any) {
      onToast(e.message, true);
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
      onToast("Đã xuất nhật ký đánh giá JSON (đã kiểm tra không chứa key/SĐT).");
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
        `Đã nạp (${importMode}): ${res.imported_listings} tin, ${res.imported_places} mốc, gộp ${res.duplicates_clustered} tin trùng, gắn cờ ${res.injections_flagged} tin injection.`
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
      onToast(`Đã nạp lại bộ dữ liệu mẫu (${res.total_listings} tin).`);
    } catch (e: any) {
      onToast(e.message, true);
    } finally {
      setBusy(false);
    }
  };

  const role = health?.viewer.role || "renter";
  const ownerId = health?.viewer.user_id || health?.owners?.[0]?.owner_id || "U045";

  return (
    <>
      <header className="judge-bar">
        <div className="brand">
          <span className="brand-dot" />
          GoFind AI
        </div>

        <button className="judge-btn" onClick={() => setShowImport(true)}>
          Nạp JSON ({health?.listings_count ?? 0} tin)
        </button>

        <button className="judge-btn" onClick={handleNewSession} title="Giữ bộ nhớ Search Brief">
          Phiên mới
        </button>

        <button className="judge-btn danger" onClick={handleReset} title="Xóa toàn bộ state">
          Reset toàn bộ
        </button>

        <div className="judge-group">
          <span className="judge-label">Vai</span>
          <select
            aria-label="Chọn vai"
            value={role}
            onChange={(e) => {
              const nextRole = e.target.value as "guest" | "renter" | "owner";
              handleRoleChange(
                nextRole,
                nextRole === "owner" ? health?.owners?.[0]?.owner_id || "U045" : nextRole === "renter" ? "R001" : undefined
              );
            }}
          >
            <option value="renter">renter</option>
            <option value="guest">guest</option>
            <option value="owner">owner</option>
          </select>
          {role === "owner" && (
            <select
              aria-label="Chọn chủ nhà"
              value={ownerId}
              onChange={(e) => handleRoleChange("owner", e.target.value)}
            >
              {(health?.owners || []).map((o) => (
                <option key={o.owner_id} value={o.owner_id}>
                  {o.owner_id} ({o.name})
                </option>
              ))}
            </select>
          )}
        </div>

        <div className="judge-group">
          <span className="judge-label">Giờ VN</span>
          <input
            aria-label="Đặt giờ Việt Nam"
            type="datetime-local"
            value={clockInput}
            onChange={(e) => setClockInput(e.target.value)}
          />
          <button className="judge-btn" onClick={() => handleClockApply(clockInput)}>
            Đặt
          </button>
          <button
            className="judge-btn"
            onClick={() => handleClockApply("2026-12-16T14:00")}
            title="Đặt về Thứ Tư 16/12/2026 14:00 (Thứ 7 là 19/12)"
          >
            16/12
          </button>
          {health?.clock_overridden && (
            <button className="judge-btn" onClick={() => handleClockApply(null)}>
              Thật
            </button>
          )}
        </div>

        <div className="judge-group">
          <span className="judge-label">Task</span>
          <input
            aria-label="Mã nhiệm vụ"
            className="task-input"
            value={taskInput}
            onChange={(e) => setTaskInput(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && handleTaskApply()}
          />
          <button className="judge-btn" onClick={handleTaskApply}>
            Gắn
          </button>
        </div>

        <button className="judge-btn primary" onClick={handleExportLog}>
          Xuất Log JSON
        </button>

        <div className="mode-pill">
          <span className="pill tok">
            {health?.active_task_id || "T1"}: {health?.task_totals?.total_tokens ?? 0} tok (
            {health?.task_totals?.calls ?? 0} calls)
          </span>
          <span
            className={`pill ${health?.llm?.mode === "live" ? "live" : "mock"}`}
            onClick={onJumpSettings}
            title="Bấm để cấu hình API Key / Model"
          >
            {health?.llm?.mode === "live"
              ? `LIVE: ${health.llm.model}`
              : "MOCK MODE (Nhập Key)"}
          </span>
        </div>
      </header>

      {showImport && (
        <div className="modal-backdrop" onClick={() => setShowImport(false)}>
          <div className="modal-box" onClick={(e) => e.stopPropagation()}>
            <h3 style={{ marginTop: 0 }}>Nạp dữ liệu tin đăng (JSON chuẩn GoFind)</h3>
            <div style={{ display: "flex", gap: 12, alignItems: "center", marginBottom: 12, flexWrap: "wrap" }}>
              <label>
                <input
                  type="radio"
                  checked={importMode === "replace"}
                  onChange={() => setImportMode("replace")}
                />{" "}
                <strong>Xóa hết rồi nạp (replace)</strong>
              </label>
              <label>
                <input
                  type="radio"
                  checked={importMode === "append"}
                  onChange={() => setImportMode("append")}
                />{" "}
                <strong>Nạp thêm (append)</strong>
              </label>
              <button className="btn sm" onClick={handleSeedSample} disabled={busy}>
                Khôi phục 26 tin mẫu
              </button>
            </div>
            <div style={{ marginBottom: 10 }}>
              <input type="file" accept=".json,application/json" onChange={handleFileUpload} />
            </div>
            <textarea
              rows={10}
              style={{ width: "100%", fontFamily: "monospace", fontSize: 12, padding: 8, borderRadius: 8, border: "1px solid #cbd5e1" }}
              placeholder='Dán JSON {"places": [...], "listings": [...]} tại đây hoặc chọn file ở trên...'
              value={importText}
              onChange={(e) => setImportText(e.target.value)}
            />
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 12 }}>
              <button className="btn" onClick={() => setShowImport(false)}>
                Đóng
              </button>
              <button
                className="btn primary"
                disabled={busy || !importText.trim()}
                onClick={handleImportSubmit}
              >
                {busy ? "Đang nạp..." : `Nạp dữ liệu (${importMode})`}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
};

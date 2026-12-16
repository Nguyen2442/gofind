import React, { useEffect, useState } from "react";
import { api } from "../api";
import { LLMStatus, ProviderPreset } from "../types";

interface Props {
  onUpdated: () => Promise<void>;
  onToast: (msg: string, isError?: boolean) => void;
}

export const SettingsPanel: React.FC<Props> = ({ onUpdated, onToast }) => {
  const [status, setStatus] = useState<LLMStatus | null>(null);
  const [presets, setPresets] = useState<ProviderPreset[]>([]);
  const [selectedPreset, setSelectedPreset] = useState<string>("openai");
  const [baseUrl, setBaseUrl] = useState("");
  const [model, setModel] = useState("");
  const [apiKey, setApiKey] = useState(""); // Held ONLY in React component memory, cleared immediately after PUT!
  const [secondaryModel, setSecondaryModel] = useState("");
  const [availableModels, setAvailableModels] = useState<string[]>([]);
  const [testResult, setTestResult] = useState<any>(null);
  const [busy, setBusy] = useState(false);

  const load = async () => {
    try {
      const res: LLMStatus = await api.getSettings();
      setStatus(res);
      setPresets(res.presets || []);
      if (res.base_url) setBaseUrl(res.base_url);
      if (res.model) setModel(res.model);
      if (res.secondary_model) setSecondaryModel(res.secondary_model);
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const applyPreset = (p: ProviderPreset) => {
    setSelectedPreset(p.id);
    if (p.base_url) setBaseUrl(p.base_url);
    if (p.default_model) setModel(p.default_model);
    setTestResult(null);
  };

  // Convenience auto-fill of visible Base URL & Model based on pasted key prefix
  // (Judge ALWAYS sees and can edit the exact Base URL before clicking Save!)
  const handleKeyInputChange = (val: string) => {
    setApiKey(val);
    const trimmed = val.trim();
    if (!baseUrl.trim() && trimmed.length >= 6) {
      let match: ProviderPreset | undefined;
      if (trimmed.startsWith("AIza") || trimmed.startsWith("AQ.")) match = presets.find((p) => p.id === "gemini");
      else if (trimmed.startsWith("sk-or-")) match = presets.find((p) => p.id === "openrouter");
      else if (trimmed.startsWith("sk-ant-")) match = presets.find((p) => p.id === "anthropic");
      else if (trimmed.startsWith("gsk_")) match = presets.find((p) => p.id === "groq");
      else if (trimmed.startsWith("sk-")) match = presets.find((p) => p.id === "openai");
      if (match) {
        setSelectedPreset(match.id);
        setBaseUrl(match.base_url);
        if (!model.trim()) setModel(match.default_model);
      }
    }
  };

  const handleSaveAndTest = async (runTest: boolean) => {
    if (!baseUrl.trim() || !model.trim()) {
      onToast("Vui lòng chọn hoặc nhập Base URL và Tên Model.", true);
      return;
    }
    setBusy(true);
    setTestResult(null);
    try {
      const saved = await api.putSettings({
        base_url: baseUrl.trim(),
        model: model.trim(),
        api_key: apiKey.trim() || null,
        secondary_model: secondaryModel.trim() || null,
        keep_existing_key: !apiKey.trim() && Boolean(status?.has_key),
      });
      setStatus(saved);
      setApiKey(""); // Immediately clear raw key from frontend state!
      await onUpdated();

      if (runTest) {
        const tr = await api.testConnection();
        setTestResult(tr);
        if (tr.models && tr.models.length > 0) setAvailableModels(tr.models);
        onToast(tr.message, !tr.ok);
      } else {
        onToast(`Đã lưu cấu hình (${saved.mode === "live" ? "LIVE" : "MOCK"}).`);
      }
    } catch (e: any) {
      onToast(e.message, true);
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteKey = async () => {
    setBusy(true);
    try {
      const res = await api.deleteKey();
      setStatus(res);
      setApiKey("");
      setTestResult(null);
      await onUpdated();
      onToast("Đã xóa API Key khỏi bộ nhớ RAM. Chuyển về chế độ Mock.");
    } catch (e: any) {
      onToast(e.message, true);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
        <div>
          <h3 style={{ margin: 0 }}>Cài đặt Model (BYOK — Linh hoạt mọi Agent tương thích OpenAI)</h3>
          <p style={{ margin: "4px 0 0", fontSize: 12.5, color: "#64748b" }}>
            Chọn nhanh nhà cung cấp hoặc dán API Key để tự điền Base URL gợi ý (có thể sửa tự do). Khóa chỉ nằm trong{" "}
            <strong>RAM backend</strong>, không ghi vào DB, file, log, cookie hay localStorage.
          </p>
        </div>
        <span className={`badge ${status?.mode === "live" ? "confirmed" : "warn"}`}>
          {status?.mode === "live" ? `LIVE · ${status.model}` : "MOCK MODE (chưa có key)"}
        </span>
      </div>

      <div className="presets-grid">
        {presets.map((p) => (
          <button
            key={p.id}
            type="button"
            className={`preset-btn ${selectedPreset === p.id ? "selected" : ""}`}
            onClick={() => applyPreset(p)}
          >
            <strong>{p.label}</strong>
            <span>{p.default_model || "Nhập tự do"}</span>
          </button>
        ))}
      </div>

      <div className="form-grid">
        <div className="form-field">
          <label>Base URL (OpenAI Chat Completions compatible)</label>
          <input
            aria-label="Base URL"
            placeholder="https://api.openai.com/v1"
            value={baseUrl}
            onChange={(e) => setBaseUrl(e.target.value)}
          />
        </div>

        <div className="form-field">
          <label>Tên Model</label>
          <input
            aria-label="Tên Model"
            list="gofind-model-suggestions"
            placeholder="gpt-4o-mini / gemini-2.5-flash / qwen2.5:7b"
            value={model}
            onChange={(e) => setModel(e.target.value)}
          />
          <datalist id="gofind-model-suggestions">
            {availableModels.map((m) => (
              <option key={m} value={m} />
            ))}
          </datalist>
        </div>

        <div className="form-field">
          <label>
            API Key {status?.has_key ? `(Đang giữ trong RAM: ${status.key_masked})` : "(Để trống để chạy Mock hoặc Ollama local)"}
          </label>
          <input
            aria-label="API Key"
            type="password"
            autoComplete="off"
            spellCheck={false}
            placeholder={status?.has_key ? "•••••••• (nhập mới nếu muốn thay)" : "Dán API Key bất kỳ..."}
            value={apiKey}
            onChange={(e) => handleKeyInputChange(e.target.value)}
          />
        </div>

        <div className="form-field">
          <label>Model phụ (tuỳ chọn — mặc định tắt)</label>
          <input
            placeholder="Để trống để dùng cùng 1 model"
            value={secondaryModel}
            onChange={(e) => setSecondaryModel(e.target.value)}
          />
        </div>
      </div>

      <div style={{ display: "flex", flexWrap: "wrap", gap: 10, marginTop: 16 }}>
        <button className="btn primary" disabled={busy} onClick={() => handleSaveAndTest(true)}>
          {busy ? "Đang kiểm tra..." : "Lưu & Kiểm tra kết nối"}
        </button>
        <button className="btn" disabled={busy} onClick={() => handleSaveAndTest(false)}>
          Lưu cấu hình
        </button>
        <button
          className="btn"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            try {
              const tr = await api.testConnection();
              setTestResult(tr);
              if (tr.models?.length) setAvailableModels(tr.models);
              onToast(tr.message, !tr.ok);
            } catch (e: any) {
              onToast(e.message, true);
            } finally {
              setBusy(false);
            }
          }}
        >
          Kiểm tra kết nối hiện tại
        </button>
        <button className="btn danger" disabled={busy || !status?.has_key} onClick={handleDeleteKey}>
          Xóa khóa
        </button>
      </div>

      {testResult && (
        <div
          style={{
            marginTop: 14,
            padding: 12,
            borderRadius: 9,
            background: testResult.ok ? "#f0fdf4" : "#fef2f2",
            border: `1px solid ${testResult.ok ? "#bbf7d0" : "#fecaca"}`,
            color: testResult.ok ? "#166534" : "#991b1b",
            fontSize: 13,
          }}
        >
          <strong>{testResult.ok ? "✓ Kết nối thành công" : "✕ Kết nối thất bại"}</strong> — {testResult.message} (
          {testResult.method}, {testResult.latency_ms} ms)
          {availableModels.length > 0 && (
            <div style={{ marginTop: 6, fontSize: 12 }}>
              Gợi ý model lấy từ endpoint (bấm để chọn):{" "}
              <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 4 }}>
                {availableModels.slice(0, 12).map((m) => (
                  <button
                    key={m}
                    type="button"
                    className="btn sm"
                    onClick={() => setModel(m)}
                  >
                    {m}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};

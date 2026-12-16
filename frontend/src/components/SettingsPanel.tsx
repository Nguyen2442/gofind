import React, { useEffect, useState } from "react";
import { api } from "../api";
import { LLMStatus, ProviderPreset } from "../types";
import { IconCheck, IconShield, IconTrash } from "./Icons";

interface Props {
  onUpdated: () => Promise<void>;
  onToast: (msg: string, isError?: boolean) => void;
}

export const SettingsPanel: React.FC<Props> = ({ onUpdated, onToast }) => {
  const [status, setStatus] = useState<LLMStatus | null>(null);
  const [presets, setPresets] = useState<ProviderPreset[]>([]);
  const [selectedPreset, setSelectedPreset] = useState<string>("gemini");
  const [baseUrl, setBaseUrl] = useState("");
  const [model, setModel] = useState("");
  const [apiKey, setApiKey] = useState("");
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
      onToast("Vui lòng chọn nhà cung cấp hoặc nhập Base URL và tên Model.", true);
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
      setApiKey("");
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

  const isLive = status?.mode === "live";

  return (
    <div className="page-shell narrow">
      <header className="page-header">
        <div>
          <p className="page-kicker mono">BYOK · OPENAI-COMPATIBLE GATEWAY</p>
          <h1 className="page-title">Kết nối Model AI</h1>
          <p className="page-desc">
            Dán bất kỳ API key nào (OpenAI, Gemini, OpenRouter, Claude, DeepSeek, Groq, Ollama local hoặc endpoint tuỳ chỉnh) để chạy trực tiếp.
          </p>
        </div>
        <span className={`tag ${isLive ? "confirmed" : "warn"}`}>
          {isLive
            ? `LIVE · ${status?.model}${status?.credential_source === "env" ? " (ENV)" : ""}`
            : "MOCK MODE"}
        </span>
      </header>

      <div className="security-strip">
        <IconShield size={15} />
        <span>
          API Key chỉ lưu trong <strong>RAM backend</strong> — không ghi vào SQLite, tệp tin, nhật ký token, cookie hay localStorage.
        </span>
      </div>

      <section className="panel-surface">
        <div className="section-head">
          <h2>Chọn nhanh nhà cung cấp</h2>
        </div>

        <div className="presets-grid">
          {presets.map((p) => (
            <button
              key={p.id}
              type="button"
              className={`preset-tile ${selectedPreset === p.id ? "selected" : ""}`}
              onClick={() => applyPreset(p)}
            >
              <strong className="preset-name">{p.label}</strong>
              <span className="preset-model mono">{p.default_model || "Tuỳ chỉnh"}</span>
            </button>
          ))}
        </div>

        <div className="form-grid">
          <div className="form-field">
            <label htmlFor="cfg-baseurl">Base URL</label>
            <input
              id="cfg-baseurl"
              placeholder="https://api.openai.com/v1"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
            />
            <span className="field-hint">Tương thích chuẩn OpenAI Chat Completions.</span>
          </div>

          <div className="form-field">
            <label htmlFor="cfg-model">Tên Model</label>
            <input
              id="cfg-model"
              list="gofind-model-suggestions"
              placeholder="gpt-4o-mini · gemini-3.5-flash-lite · qwen2.5:7b"
              value={model}
              onChange={(e) => setModel(e.target.value)}
            />
            <datalist id="gofind-model-suggestions">
              {availableModels.map((m) => (
                <option key={m} value={m} />
              ))}
            </datalist>
            <span className="field-hint">Có thể nhập tên bất kỳ hoặc chọn từ gợi ý sau khi kiểm tra kết nối.</span>
          </div>

          <div className="form-field">
            <label htmlFor="cfg-key">
              API Key{" "}
              {status?.has_key ? (
                <span className="mono muted-inline">(đang giữ trong RAM: {status.key_masked})</span>
              ) : null}
            </label>
            <input
              id="cfg-key"
              type="password"
              autoComplete="off"
              spellCheck={false}
              placeholder={status?.has_key ? "•••••••• (nhập mới nếu muốn thay)" : "Dán API Key để tự gợi ý Base URL..."}
              value={apiKey}
              onChange={(e) => handleKeyInputChange(e.target.value)}
            />
            <span className="field-hint">Để trống nếu dùng Ollama local hoặc chạy Mock.</span>
          </div>

          <div className="form-field">
            <label htmlFor="cfg-model-2">Model phụ (tuỳ chọn)</label>
            <input
              id="cfg-model-2"
              placeholder="Để trống để dùng chung 1 model"
              value={secondaryModel}
              onChange={(e) => setSecondaryModel(e.target.value)}
            />
            <span className="field-hint">Tách riêng model cho bước soạn văn bản nếu cần.</span>
          </div>
        </div>

        <div className="form-actions">
          <button type="button" className="btn primary" disabled={busy} onClick={() => handleSaveAndTest(true)}>
            <IconCheck size={15} />
            <span>{busy ? "Đang kiểm tra..." : "Lưu & Kiểm tra kết nối"}</span>
          </button>
          <button type="button" className="btn" disabled={busy} onClick={() => handleSaveAndTest(false)}>
            Lưu cấu hình
          </button>
          <button
            type="button"
            className="btn ghost"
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
            Kiểm tra lại
          </button>
          <button
            type="button"
            className="btn danger-outline"
            disabled={busy || !status?.has_key}
            onClick={handleDeleteKey}
          >
            <IconTrash size={14} />
            <span>Xóa khóa</span>
          </button>
        </div>

        {testResult && (
          <div className={`alert-banner ${testResult.ok ? "confirmed" : "danger"}`} style={{ marginTop: 18 }}>
            <div className="alert-head">
              <strong>{testResult.ok ? "Kết nối thành công" : "Kết nối thất bại"}</strong>
              <span className="mono muted-inline">
                {testResult.method} · {testResult.latency_ms} ms
              </span>
            </div>
            <div className="alert-line">{testResult.message}</div>
            {availableModels.length > 0 && (
              <div className="model-pick-list">
                <span className="field-hint">Gợi ý model từ endpoint (bấm để chọn):</span>
                <div className="model-pick-chips">
                  {availableModels.slice(0, 12).map((m) => (
                    <button key={m} type="button" className="btn xs" onClick={() => setModel(m)}>
                      {m}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </section>

      <section className="panel-surface">
        <div className="section-head">
          <div>
            <h2>Khởi chạy nhanh bằng biến môi trường (Code / Docker CLI)</h2>
            <p className="section-sub">
              Giám khảo có thể nạp trực tiếp API Key vào RAM container mà không cần nhập tay trên UI — hỗ trợ tự nhận diện nhà cung cấp.
            </p>
          </div>
        </div>
        <pre className="json-pre" style={{ marginTop: 0 }}>{`# OpenAI
OPENAI_API_KEY=sk-... docker compose up

# Google Gemini (OpenAI-compat)
GEMINI_API_KEY=AIza... docker compose up

# OpenRouter / Claude / DeepSeek / Groq / Custom
GOFIND_LLM_API_KEY=<key> GOFIND_LLM_BASE_URL=<url> GOFIND_LLM_MODEL=<model> docker compose up`}</pre>
      </section>
    </div>
  );
};

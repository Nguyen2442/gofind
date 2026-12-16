import React, { useEffect, useState } from "react";
import { api } from "../api";
import { LLMStatus, ProviderPreset } from "../types";
import { IconCheck, IconKey, IconShield, IconTrash, IconX } from "./Icons";

interface Props {
  open: boolean;
  onClose: () => void;
  onUpdated: () => Promise<void>;
  onOpenAdvanced: () => void;
  onToast: (msg: string, isError?: boolean) => void;
}

export const QuickConnectModal: React.FC<Props> = ({
  open,
  onClose,
  onUpdated,
  onOpenAdvanced,
  onToast,
}) => {
  const [status, setStatus] = useState<LLMStatus | null>(null);
  const [presets, setPresets] = useState<ProviderPreset[]>([]);
  const [selectedPreset, setSelectedPreset] = useState<string>("");
  const [detectedLabel, setDetectedLabel] = useState<string | null>(null);
  const [baseUrl, setBaseUrl] = useState("");
  const [model, setModel] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [availableModels, setAvailableModels] = useState<string[]>([]);
  const [testResult, setTestResult] = useState<any>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    setTestResult(null);
    setDetectedLabel(null);
    api
      .getSettings()
      .then((res: LLMStatus) => {
        setStatus(res);
        setPresets(res.presets || []);
        setBaseUrl(res.base_url || "");
        setModel(res.model || "");
        const matched = (res.presets || []).find((p) => p.base_url && p.base_url === res.base_url);
        if (matched) setSelectedPreset(matched.id);
      })
      .catch((e: any) => onToast(e.message, true));
  }, [open, onToast]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const applyPreset = (p: ProviderPreset) => {
    setSelectedPreset(p.id);
    setDetectedLabel(null);
    if (p.base_url) setBaseUrl(p.base_url);
    if (p.default_model) setModel(p.default_model);
    setTestResult(null);
  };

  const handleKeyChange = (val: string) => {
    setApiKey(val);
    const trimmed = val.trim();
    if (trimmed.length >= 6) {
      let match: ProviderPreset | undefined;
      if (trimmed.startsWith("AIza") || trimmed.startsWith("AQ.")) match = presets.find((p) => p.id === "gemini");
      else if (trimmed.startsWith("sk-or-")) match = presets.find((p) => p.id === "openrouter");
      else if (trimmed.startsWith("sk-ant-")) match = presets.find((p) => p.id === "anthropic");
      else if (trimmed.startsWith("gsk_")) match = presets.find((p) => p.id === "groq");
      else if (trimmed.startsWith("sk-")) match = presets.find((p) => p.id === "openai");

      if (match) {
        setSelectedPreset(match.id);
        setDetectedLabel(match.label);
        setBaseUrl(match.base_url);
        setModel(match.default_model);
      }
    }
  };

  const handleConnect = async () => {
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
        keep_existing_key: !apiKey.trim() && Boolean(status?.has_key),
      });
      setStatus(saved);
      setApiKey("");
      await onUpdated();

      const tr = await api.testConnection();
      setTestResult(tr);
      if (tr.models?.length) setAvailableModels(tr.models);
      if (tr.ok) {
        onToast(`Đã kết nối LIVE: ${saved.model} (${tr.latency_ms} ms)`);
      } else {
        onToast(tr.message, true);
      }
    } catch (e: any) {
      onToast(e.message, true);
    } finally {
      setBusy(false);
    }
  };

  const handleClearKey = async () => {
    setBusy(true);
    try {
      const res = await api.deleteKey();
      setStatus(res);
      setApiKey("");
      setTestResult(null);
      await onUpdated();
      onToast("Đã xóa API Key khỏi RAM. Chuyển về Mock mode.");
    } catch (e: any) {
      onToast(e.message, true);
    } finally {
      setBusy(false);
    }
  };

  const isLive = status?.mode === "live";

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal-box quick-byok-modal"
        role="dialog"
        aria-label="Kết nối nhanh API Key (BYOK)"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-head">
          <div>
            <div className="quick-byok-kicker mono">
              <IconKey size={13} />
              <span>BYOK · MỌI AGENT TƯƠNG THÍCH OPENAI</span>
            </div>
            <h3>Kết nối Model AI trong 5 giây</h3>
            <p>
              Dán API Key bất kỳ để tự nhận diện nhà cung cấp, hoặc chọn preset bên dưới. Bạn luôn kiểm soát chính xác Base URL và Model.
            </p>
          </div>
          <button type="button" className="icon-btn" aria-label="Đóng" onClick={onClose}>
            <IconX size={18} />
          </button>
        </div>

        <div className="security-strip compact" style={{ marginBottom: 14 }}>
          <IconShield size={14} />
          <span>
            Chỉ giữ trong <strong>RAM backend</strong> — không lưu DB, file, log hay trình duyệt.
            {isLive && status?.credential_source && status.credential_source !== "none" && (
              <>
                {" "}
                Đang dùng nguồn:{" "}
                <strong className="mono">
                  {status.credential_source === "env" ? "Biến môi trường" : "UI"}
                </strong>
              </>
            )}
          </span>
        </div>

        <div className="form-field" style={{ marginBottom: 14 }}>
          <div className="label-row">
            <label htmlFor="quick-api-key">
              API Key {status?.has_key ? <span className="mono muted-inline">({status.key_masked} trong RAM)</span> : ""}
            </label>
            {detectedLabel && <span className="tag confirmed">Tự nhận diện: {detectedLabel}</span>}
          </div>
          <input
            id="quick-api-key"
            type="password"
            autoComplete="off"
            spellCheck={false}
            autoFocus
            placeholder={
              status?.has_key
                ? "•••••••• (để trống để giữ khóa hiện tại, hoặc dán khóa mới)"
                : "Dán key OpenAI (sk-), Gemini (AIza / AQ.), OpenRouter (sk-or-), Claude, Groq..."
            }
            value={apiKey}
            onChange={(e) => handleKeyChange(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && handleConnect()}
          />
        </div>

        <div className="preset-pills-row">
          {presets.map((p) => (
            <button
              key={p.id}
              type="button"
              className={`preset-chip ${selectedPreset === p.id ? "selected" : ""}`}
              onClick={() => applyPreset(p)}
            >
              {p.label}
            </button>
          ))}
        </div>

        <div className="form-grid" style={{ marginTop: 12 }}>
          <div className="form-field">
            <label htmlFor="quick-base-url">Base URL (có thể sửa tự do)</label>
            <input
              id="quick-base-url"
              placeholder="https://api.openai.com/v1"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
            />
          </div>
          <div className="form-field">
            <label htmlFor="quick-model">Tên Model</label>
            <input
              id="quick-model"
              list="quick-model-list"
              placeholder="gpt-4o-mini / gemini-3.5-flash-lite"
              value={model}
              onChange={(e) => setModel(e.target.value)}
            />
            <datalist id="quick-model-list">
              {availableModels.map((m) => (
                <option key={m} value={m} />
              ))}
            </datalist>
          </div>
        </div>

        {testResult && (
          <div className={`alert-banner ${testResult.ok ? "confirmed" : "danger"}`} style={{ marginTop: 14 }}>
            <div className="alert-head">
              <strong>{testResult.ok ? "Kết nối thành công" : "Kết nối thất bại"}</strong>
              <span className="mono muted-inline">
                {testResult.method} · {testResult.latency_ms} ms
              </span>
            </div>
            <div className="alert-line">{testResult.message}</div>
            {availableModels.length > 0 && (
              <div className="model-pick-chips" style={{ marginTop: 8 }}>
                {availableModels.slice(0, 8).map((m) => (
                  <button key={m} type="button" className="btn xs" onClick={() => setModel(m)}>
                    {m}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}

        <div className="modal-foot between">
          <div style={{ display: "flex", gap: 8 }}>
            <button
              type="button"
              className="btn ghost sm"
              onClick={() => {
                onClose();
                onOpenAdvanced();
              }}
            >
              Cài đặt nâng cao
            </button>
            {status?.has_key && (
              <button type="button" className="btn danger-outline sm" disabled={busy} onClick={handleClearKey}>
                <IconTrash size={13} />
                <span>Xóa khóa</span>
              </button>
            )}
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            {testResult?.ok ? (
              <button type="button" className="btn primary" onClick={onClose}>
                <IconCheck size={15} />
                <span>Bắt đầu trò chuyện</span>
              </button>
            ) : (
              <>
                <button type="button" className="btn" onClick={onClose}>
                  Để sau
                </button>
                <button type="button" className="btn primary" disabled={busy} onClick={handleConnect}>
                  <IconCheck size={15} />
                  <span>{busy ? "Đang kiểm tra..." : "Kết nối & Kiểm tra"}</span>
                </button>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

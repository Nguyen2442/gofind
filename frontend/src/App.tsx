import React, { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { BriefPanel } from "./components/BriefPanel";
import { ChatItem, ChatPanel } from "./components/ChatPanel";
import { JudgeBar } from "./components/JudgeBar";
import { ListingsPanel } from "./components/ListingsPanel";
import { PlanPanel } from "./components/PlanPanel";
import { SettingsPanel } from "./components/SettingsPanel";
import { HealthState, PendingActionCard } from "./types";

type TabId = "chat" | "brief" | "plan" | "settings" | "listings";

export const App: React.FC = () => {
  const [tab, setTab] = useState<TabId>("chat");
  const [health, setHealth] = useState<HealthState | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [chatItems, setChatItems] = useState<ChatItem[]>([]);
  const [refreshSignal, setRefreshSignal] = useState(0);
  const [toast, setToast] = useState<{ msg: string; isError: boolean } | null>(null);

  const showToast = useCallback((msg: string, isError = false) => {
    setToast({ msg, isError });
    window.setTimeout(() => {
      setToast((cur) => (cur?.msg === msg ? null : cur));
    }, 4500);
  }, []);

  const refreshHealth = useCallback(async () => {
    try {
      const h = await api.health();
      setHealth(h);
      setRefreshSignal((s) => s + 1);
    } catch (e: any) {
      showToast(e.message, true);
    }
  }, [showToast]);

  useEffect(() => {
    refreshHealth();
  }, [refreshHealth]);

  const handleUpdateActionCard = useCallback(
    (oldId: string, newCard: PendingActionCard, linkedUpdate?: PendingActionCard | null) => {
      setChatItems((prev) =>
        prev.map((item) => {
          if (!item.data?.pending_actions?.length) return item;
          const nextActions = item.data.pending_actions.map((c) => {
            if (c.action_id === oldId) return newCard;
            if (linkedUpdate && c.action_id === linkedUpdate.supersedes_action_id) {
              return {
                ...linkedUpdate,
                revised_notice: "Giờ hẹn đã tự cập nhật vào tin nhắn (0 token) — cần xác nhận lại.",
              };
            }
            return c;
          });
          return {
            ...item,
            data: { ...item.data, pending_actions: nextActions },
          };
        })
      );
    },
    []
  );

  return (
    <div className="app-shell">
      <JudgeBar
        health={health}
        onRefresh={refreshHealth}
        onNewSession={(newSid, notice) => {
          setSessionId(newSid);
          setChatItems([]);
          showToast(notice);
        }}
        onResetAll={(newSid) => {
          setSessionId(newSid);
          setChatItems([]);
        }}
        onJumpSettings={() => setTab("settings")}
        onToast={showToast}
      />

      <nav className="nav-tabs">
        <button
          className={`nav-tab ${tab === "chat" ? "active" : ""}`}
          onClick={() => setTab("chat")}
        >
          💬 Trò chuyện
        </button>
        <button
          className={`nav-tab ${tab === "brief" ? "active" : ""}`}
          onClick={() => setTab("brief")}
        >
          🧠 Search Brief
        </button>
        <button
          className={`nav-tab ${tab === "plan" ? "active" : ""}`}
          onClick={() => setTab("plan")}
        >
          📋 Kế hoạch & Nhật ký
        </button>
        <button
          className={`nav-tab ${tab === "settings" ? "active" : ""}`}
          onClick={() => setTab("settings")}
        >
          🔑 Cài đặt Model (BYOK)
        </button>
        <button
          className={`nav-tab ${tab === "listings" ? "active" : ""}`}
          onClick={() => setTab("listings")}
        >
          🏠 Danh sách Tin ({health?.listings_count ?? 0})
        </button>
      </nav>

      <main className="main-container">
        {tab === "chat" && (
          <ChatPanel
            sessionId={sessionId}
            items={chatItems}
            onAppendItems={(next, newSid) => {
              setSessionId(newSid);
              setChatItems((prev) => [...prev, ...next]);
            }}
            onUpdateActionCard={handleUpdateActionCard}
            onAfterTurn={refreshHealth}
            onToast={showToast}
          />
        )}
        {tab === "brief" && <BriefPanel refreshSignal={refreshSignal} onToast={showToast} />}
        {tab === "plan" && <PlanPanel refreshSignal={refreshSignal} onToast={showToast} />}
        {tab === "settings" && <SettingsPanel onUpdated={refreshHealth} onToast={showToast} />}
        {tab === "listings" && <ListingsPanel refreshSignal={refreshSignal} onToast={showToast} />}
      </main>

      {toast && <div className={`toast ${toast.isError ? "error" : ""}`}>{toast.msg}</div>}
    </div>
  );
};

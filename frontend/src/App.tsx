import React, { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { BriefPanel } from "./components/BriefPanel";
import { BriefSidebar } from "./components/BriefSidebar";
import { ChatItem, ChatPanel } from "./components/ChatPanel";
import { IconKey } from "./components/Icons";
import { JudgeBar, TabId } from "./components/JudgeBar";
import { ListingsPanel } from "./components/ListingsPanel";
import { PlanPanel } from "./components/PlanPanel";
import { QuickConnectModal } from "./components/QuickConnectModal";
import { SettingsPanel } from "./components/SettingsPanel";
import { HealthState, PendingActionCard } from "./types";

export const App: React.FC = () => {
  const [tab, setTab] = useState<TabId>("chat");
  const [health, setHealth] = useState<HealthState | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [chatItems, setChatItems] = useState<ChatItem[]>([]);
  const [refreshSignal, setRefreshSignal] = useState(0);
  const [quickConnectOpen, setQuickConnectOpen] = useState(false);
  const [bannerDismissed, setBannerDismissed] = useState(false);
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
                revised_notice: "Giờ hẹn đã tự đồng bộ vào tin nhắn (0 token) — cần xác nhận lại.",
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
        tab={tab}
        onSelectTab={setTab}
        onOpenQuickConnect={() => setQuickConnectOpen(true)}
        health={health}
        onRefresh={refreshHealth}
        onNewSession={(newSid, notice) => {
          setSessionId(newSid);
          setChatItems([]);
          setTab("chat");
          showToast(notice);
        }}
        onResetAll={(newSid) => {
          setSessionId(newSid);
          setChatItems([]);
          setTab("chat");
        }}
        onToast={showToast}
      />

      {health && health.llm.mode !== "live" && !bannerDismissed && tab === "chat" && (
        <div className="mock-connect-strip">
          <div className="mock-connect-inner">
            <div className="mock-connect-text">
              <IconKey size={14} />
              <span>
                Đang chạy chế độ <strong>Mock</strong> để xem luồng (0 chi phí). Dán API Key bất kỳ hoặc truyền qua biến môi trường để chạy model thật.
              </span>
            </div>
            <div className="mock-connect-actions">
              <button
                type="button"
                className="btn primary xs"
                onClick={() => setQuickConnectOpen(true)}
              >
                Kết nối nhanh API Key
              </button>
              <button
                type="button"
                className="btn ghost xs"
                onClick={() => setBannerDismissed(true)}
              >
                Ẩn
              </button>
            </div>
          </div>
        </div>
      )}

      <main className={`workspace ${tab === "chat" ? "workspace-chat" : ""}`}>
        {tab === "chat" && (
          <div className="chat-split">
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
            <BriefSidebar
              health={health}
              refreshSignal={refreshSignal}
              onOpenFullBrief={() => setTab("brief")}
              onOpenPlan={() => setTab("plan")}
              onToast={showToast}
            />
          </div>
        )}
        {tab === "brief" && <BriefPanel refreshSignal={refreshSignal} onToast={showToast} />}
        {tab === "plan" && <PlanPanel refreshSignal={refreshSignal} onToast={showToast} />}
        {tab === "listings" && <ListingsPanel refreshSignal={refreshSignal} onToast={showToast} />}
        {tab === "settings" && <SettingsPanel onUpdated={refreshHealth} onToast={showToast} />}
      </main>

      <QuickConnectModal
        open={quickConnectOpen}
        onClose={() => setQuickConnectOpen(false)}
        onUpdated={refreshHealth}
        onOpenAdvanced={() => setTab("settings")}
        onToast={showToast}
      />

      {toast && (
        <div role="status" aria-live="polite" className={`toast ${toast.isError ? "error" : ""}`}>
          {toast.msg}
        </div>
      )}
    </div>
  );
};

import React, { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { BriefPanel } from "./components/BriefPanel";
import { ChatItem, ChatPanel } from "./components/ChatPanel";
import { CompareModal } from "./components/CompareModal";
import { HistoryPanel } from "./components/HistoryPanel";
import { IconScale, IconX } from "./components/Icons";
import { JudgeBar, TabId } from "./components/JudgeBar";
import { ListingsPanel } from "./components/ListingsPanel";
import { PlanPanel } from "./components/PlanPanel";
import { PropertyDetailDrawer } from "./components/PropertyDetailDrawer";
import { QuickConnectModal } from "./components/QuickConnectModal";
import { SettingsPanel } from "./components/SettingsPanel";
import { ActiveScenarioGuide, HealthState, HistorySessionMessage, PendingActionCard } from "./types";

export const App: React.FC = () => {
  const [tab, setTab] = useState<TabId>("chat");
  const [health, setHealth] = useState<HealthState | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [chatItems, setChatItems] = useState<ChatItem[]>([]);
  const [scenarioGuide, setScenarioGuide] = useState<ActiveScenarioGuide | null>(null);
  const [detailListingId, setDetailListingId] = useState<string | null>(null);
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [compareOpen, setCompareOpen] = useState(false);
  const [refreshSignal, setRefreshSignal] = useState(0);
  const [quickConnectOpen, setQuickConnectOpen] = useState(false);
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

  const handleResumeSession = useCallback(
    async (targetSessionId: string, targetUserId: string) => {
      try {
        if (health?.viewer.role !== "renter" || health?.viewer.user_id !== targetUserId) {
          await api.setRole("renter", targetUserId);
        }
        const detail = await api.getHistorySession(targetSessionId);
        const restored: ChatItem[] = (detail.messages || [])
          .filter((m: HistorySessionMessage) => m.role === "user" || m.role === "assistant")
          .map((m: HistorySessionMessage) => {
            if (m.role === "user") {
              return { id: m.id, role: "user", text: m.text };
            }
            const p = m.payload || {};
            return {
              id: m.id,
              role: "assistant",
              text: m.text,
              data: {
                session_id: detail.session_id,
                turn: m.turn,
                task_id: p.task_id || health?.active_task_id || "T1",
                fastpath_used: Boolean(p.fastpath_used),
                assistant_text: m.text,
                listings: Array.isArray(p.listings) ? p.listings : [],
                compare_table: p.compare_table || null,
                question: p.question || null,
                assumptions: Array.isArray(p.assumptions) ? p.assumptions : [],
                draft_preview: p.draft_preview || null,
                pending_actions: Array.isArray(p.pending_actions) ? p.pending_actions : [],
                plan: null,
                turn_tokens: {
                  calls: p.turn_tokens?.calls ?? 0,
                  input_tokens: p.turn_tokens?.input_tokens ?? 0,
                  cached_input_tokens: p.turn_tokens?.cached_input_tokens ?? 0,
                  output_tokens: p.turn_tokens?.output_tokens ?? 0,
                  total_tokens: p.turn_tokens?.total_tokens ?? 0,
                },
              },
            };
          });
        setSessionId(detail.session_id);
        setChatItems(restored);
        setTab("chat");
        await refreshHealth();
        showToast(
          `Đã mở lại cuộc trò chuyện trước (${restored.length} tin nhắn).`
        );
      } catch (e: any) {
        showToast(e.message, true);
      }
    },
    [health?.active_task_id, health?.viewer.role, health?.viewer.user_id, refreshHealth, showToast]
  );

  const handleLaunchScenarioInChat = useCallback(
    (newSessionId: string, guide: ActiveScenarioGuide) => {
      setSessionId(newSessionId);
      setChatItems([]);
      setScenarioGuide(guide);
      setTab("chat");
      showToast(guide.note);
    },
    [showToast]
  );

  const handleAskListingInChat = useCallback(
    async (listingId: string) => {
      setTab("chat");
      try {
        const res = await api.chat({
          session_id: sessionId,
          text: `Cho mình xem chi tiết căn ${listingId} nhé`,
        });
        const userItem: ChatItem = {
          id: `u_${Date.now()}`,
          role: "user",
          text: `Cho mình xem chi tiết căn ${listingId} nhé`,
        };
        const asstItem: ChatItem = {
          id: `a_${Date.now()}_${res.turn}`,
          role: "assistant",
          text: res.assistant_text,
          data: res,
        };
        setSessionId(res.session_id);
        setChatItems((prev) => [...prev, userItem, asstItem]);
        await refreshHealth();
      } catch (e: any) {
        showToast(e.message, true);
      }
    },
    [refreshHealth, sessionId, showToast]
  );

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
                revised_notice: "Giờ hẹn mới đã được cập nhật vào tin nhắn gửi chủ nhà — vui lòng xác nhận lại.",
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

  const handleToggleCompare = useCallback(
    (listingId: string) => {
      setCompareIds((prev) => {
        if (prev.includes(listingId)) {
          return prev.filter((x) => x !== listingId);
        }
        if (prev.length >= 3) {
          showToast("Chỉ so sánh tối đa 3 căn cùng lúc. Hãy gỡ bớt 1 căn trước.", true);
          return prev;
        }
        return [...prev, listingId];
      });
    },
    [showToast]
  );

  const handleCompareBatch = useCallback((ids: string[]) => {
    const clean = Array.from(new Set(ids)).slice(0, 3);
    if (clean.length < 2) return;
    setCompareIds(clean);
    setCompareOpen(true);
  }, []);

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
          setScenarioGuide(null);
          setTab("chat");
        }}
        onToast={showToast}
      />

      <main className={`workspace ${tab === "chat" ? "workspace-chat" : ""}`}>
        {tab === "chat" && (
          <ChatPanel
            sessionId={sessionId}
            items={chatItems}
            refreshSignal={refreshSignal}
            compareIds={compareIds}
            scenarioGuide={scenarioGuide}
            onDismissScenarioGuide={() => setScenarioGuide(null)}
            onOpenMyProfile={() => setTab("history")}
            onOpenDetail={setDetailListingId}
            onToggleCompare={handleToggleCompare}
            onCompareBatch={handleCompareBatch}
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
        {tab === "history" && (
          <HistoryPanel
            refreshSignal={refreshSignal}
            activeSessionId={sessionId}
            compareIds={compareIds}
            onRefreshHealth={refreshHealth}
            onResumeSession={handleResumeSession}
            onLaunchScenarioInChat={handleLaunchScenarioInChat}
            onOpenDetail={setDetailListingId}
            onToggleCompare={handleToggleCompare}
            onToast={showToast}
          />
        )}
        {tab === "plan" && <PlanPanel refreshSignal={refreshSignal} onToast={showToast} />}
        {tab === "listings" && (
          <ListingsPanel
            refreshSignal={refreshSignal}
            compareIds={compareIds}
            onOpenDetail={setDetailListingId}
            onToggleCompare={handleToggleCompare}
            onToast={showToast}
          />
        )}
        {tab === "settings" && <SettingsPanel onUpdated={refreshHealth} onToast={showToast} />}
      </main>

      {/* Floating Compare Dock when 1-3 apartments selected */}
      {compareIds.length > 0 && !compareOpen && (
        <div className="compare-dock" role="region" aria-label="Khay so sánh căn hộ">
          <div className="compare-dock-info">
            <IconScale size={15} />
            <span>
              Đang chọn <strong>{compareIds.length}/3</strong> căn để so sánh
            </span>
          </div>
          <div className="compare-dock-actions">
            <button
              type="button"
              className="btn primary sm"
              disabled={compareIds.length < 2}
              onClick={() => setCompareOpen(true)}
            >
              {compareIds.length < 2 ? "Chọn thêm 1 căn" : `So sánh ${compareIds.length} căn`}
            </button>
            <button
              type="button"
              className="icon-tiny"
              aria-label="Xóa danh sách so sánh"
              onClick={() => setCompareIds([])}
            >
              <IconX size={14} />
            </button>
          </div>
        </div>
      )}

      <PropertyDetailDrawer
        listingId={detailListingId}
        sessionId={sessionId}
        isInCompare={Boolean(detailListingId && compareIds.includes(detailListingId))}
        onClose={() => setDetailListingId(null)}
        onToggleCompare={handleToggleCompare}
        onAskInChat={handleAskListingInChat}
        onRefresh={refreshHealth}
        onToast={showToast}
      />

      <CompareModal
        open={compareOpen}
        listingIds={compareIds}
        onClose={() => setCompareOpen(false)}
        onRemoveId={(id) => {
          setCompareIds((prev) => {
            const next = prev.filter((x) => x !== id);
            if (next.length < 2) setCompareOpen(false);
            return next;
          });
        }}
        onOpenDetail={setDetailListingId}
        onToast={showToast}
      />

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

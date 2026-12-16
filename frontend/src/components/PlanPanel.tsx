import React, { useEffect, useState } from "react";
import { api } from "../api";
import { PlanView } from "../types";
import { IconAlert, IconRefresh } from "./Icons";

interface Props {
  refreshSignal: number;
  onToast: (msg: string, isError?: boolean) => void;
}

export const PlanPanel: React.FC<Props> = ({ refreshSignal, onToast }) => {
  const [plans, setPlans] = useState<PlanView[]>([]);
  const [calls, setCalls] = useState<any[]>([]);
  const [audit, setAudit] = useState<any>(null);
  const [selectedPlanIdx, setSelectedPlanIdx] = useState(0);
  const [showRawJson, setShowRawJson] = useState(false);

  const load = async () => {
    try {
      const [pRes, cRes, aRes] = await Promise.all([
        api.getPlans(),
        api.getCalls(),
        api.getAudit(),
      ]);
      setPlans(pRes.plans || []);
      setCalls(cRes.calls || []);
      setAudit(aRes);
    } catch (e: any) {
      onToast(e.message, true);
    }
  };

  useEffect(() => {
    load();
  }, [refreshSignal]);

  const activePlan = plans[selectedPlanIdx] || null;
  const pct =
    activePlan && activePlan.token_budget > 0
      ? Math.min(100, Math.round((activePlan.tokens_used / activePlan.token_budget) * 100))
      : 0;

  const totalCalls = calls.length;
  const totalIn = calls.reduce((acc, c) => acc + (c.input_tokens || 0), 0);
  const totalOut = calls.reduce((acc, c) => acc + (c.output_tokens || 0), 0);

  return (
    <div className="page-shell">
      <header className="page-header">
        <div>
          <p className="page-kicker mono">ORCHESTRATION & TELEMETRY</p>
          <h1 className="page-title">Kế hoạch, Token & Kiểm toán</h1>
          <p className="page-desc">
            Theo dõi trực tiếp đồ thị bước thực thi (DAG), mức tiêu thụ token của từng lời gọi model và nhật ký hành động cam kết T2/T3.
          </p>
        </div>
        <div className="page-header-actions">
          <button type="button" className="btn sm" onClick={load}>
            <IconRefresh size={14} />
            <span>Làm mới</span>
          </button>
        </div>
      </header>

      <div className="stats-strip">
        <div className="stat-cell">
          <span className="stat-label">Tổng lượt gọi LLM</span>
          <strong className="stat-val mono">{totalCalls}</strong>
        </div>
        <div className="stat-cell">
          <span className="stat-label">Input / Output tokens</span>
          <strong className="stat-val mono">
            {totalIn} / {totalOut} ({totalIn + totalOut})
          </strong>
        </div>
        <div className="stat-cell">
          <span className="stat-label">Hành động Audit</span>
          <strong className="stat-val mono">{audit?.audit_log?.length ?? 0}</strong>
        </div>
      </div>

      {/* DAG Plan Section */}
      <section className="panel-surface">
        <div className="section-head">
          <div>
            <h2>Kế hoạch nhiệm vụ nhiều bước (DAG)</h2>
            {activePlan && (
              <p className="section-sub">{activePlan.plan.user_goal}</p>
            )}
          </div>
          <div className="section-controls">
            {plans.length > 1 && (
              <select
                aria-label="Chọn kế hoạch"
                value={selectedPlanIdx}
                onChange={(e) => setSelectedPlanIdx(Number(e.target.value))}
              >
                {plans.map((p, idx) => (
                  <option key={p.plan_id} value={idx}>
                    {p.plan_id} ({p.task_id} · {p.status})
                  </option>
                ))}
              </select>
            )}
            {activePlan && (
              <button type="button" className="btn ghost sm" onClick={() => setShowRawJson((v) => !v)}>
                {showRawJson ? "Ẩn JSON" : "Xem JSON"}
              </button>
            )}
          </div>
        </div>

        {!activePlan ? (
          <div className="empty-inline">
            Chưa có kế hoạch nhiều bước nào. Gửi một yêu cầu tìm nhà ở mục Trò chuyện để xem đồ thị thực thi.
          </div>
        ) : (
          <>
            <div className="plan-summary-bar">
              <div className="plan-badges">
                <span className="mono cell-primary">{activePlan.plan_id}</span>
                <span className="tag inferred mono">{activePlan.task_id}</span>
                <span className={`tag ${activePlan.status === "done" ? "confirmed" : activePlan.status === "waiting_user" ? "warn" : "neutral"}`}>
                  {activePlan.status}
                </span>
              </div>
              <div className="plan-parallel cell-sub">
                Song song:{" "}
                <span className="mono">
                  {(activePlan.plan.parallel_groups || []).map((g: string[]) => g.join(" || ")).join(", ") || "tuần tự"}
                </span>
              </div>
            </div>

            <div className="budget-meter">
              <div className="budget-meter-top">
                <span>Ngân sách token của kế hoạch</span>
                <span className="mono">
                  <strong>{activePlan.tokens_used}</strong> / {activePlan.token_budget} tok ({pct}%)
                </span>
              </div>
              <div className="meter-track">
                <div
                  className={`meter-fill ${pct >= 100 ? "danger" : pct >= 80 ? "warn" : ""}`}
                  style={{ width: `${pct}%` }}
                />
              </div>
            </div>

            {activePlan.replan_log && activePlan.replan_log.length > 0 && (
              <div className="alert-banner warn">
                <div className="alert-head">
                  <IconAlert size={14} />
                  <strong>Replan đã kích hoạt</strong>
                </div>
                {activePlan.replan_log.map((r, i) => (
                  <div key={i} className="alert-line">
                    <code className="inline-code">{r.trigger}</code> → {r.action}
                  </div>
                ))}
              </div>
            )}

            <div className="table-scroll">
              <table className="minimal-table">
                <thead>
                  <tr>
                    <th>Bước</th>
                    <th>Mục tiêu & điều kiện hoàn thành</th>
                    <th>Thực thi bởi</th>
                    <th>Phụ thuộc</th>
                    <th>Rủi ro</th>
                    <th>Trạng thái</th>
                    <th className="num">Token / Hạn mức</th>
                  </tr>
                </thead>
                <tbody>
                  {(activePlan.plan.subtasks || []).map((spec: any) => {
                    const st = activePlan.subtasks.find((s) => s.id === spec.id);
                    const statusVal = st?.status || "pending";
                    return (
                      <tr key={spec.id}>
                        <td className="mono cell-primary">{spec.id}</td>
                        <td>
                          <div>{spec.goal}</div>
                          <div className="cell-sub mono" style={{ marginTop: 2 }}>
                            {spec.done_when}
                          </div>
                        </td>
                        <td>
                          <code className="inline-code">{spec.agent}</code>
                        </td>
                        <td className="mono cell-sub">{(spec.depends_on || []).join(", ") || "—"}</td>
                        <td>
                          {spec.needs_confirmation ? (
                            <span className="tag warn">Xác nhận ({spec.risk_tier})</span>
                          ) : (
                            <span className="mono cell-sub">{spec.risk_tier || "T0"}</span>
                          )}
                        </td>
                        <td>
                          <span
                            className={`tag ${
                              statusVal === "done"
                                ? "confirmed"
                                : statusVal === "waiting_user"
                                ? "warn"
                                : statusVal === "failed" || statusVal === "blocked_budget"
                                ? "danger"
                                : "neutral"
                            }`}
                          >
                            {statusVal}
                          </span>
                        </td>
                        <td className="num mono">
                          <strong>{st?.tokens_used ?? 0}</strong> / {st?.token_budget ?? 0}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {showRawJson && (
              <pre className="json-pre">{JSON.stringify(activePlan.plan, null, 2)}</pre>
            )}
          </>
        )}
      </section>

      {/* LLM Calls Table */}
      <section className="panel-surface">
        <div className="section-head">
          <h2>Nhật ký gọi Model (TokenMeter)</h2>
        </div>
        {calls.length === 0 ? (
          <div className="empty-inline">Chưa có lần gọi model nào được ghi nhận.</div>
        ) : (
          <div className="table-scroll">
            <table className="minimal-table">
              <thead>
                <tr>
                  <th>Call</th>
                  <th>Task</th>
                  <th className="num">Lượt</th>
                  <th>Vai / Bước</th>
                  <th>Model</th>
                  <th className="num">In (Cache)</th>
                  <th className="num">Out</th>
                  <th>Nguồn</th>
                  <th>Retry</th>
                  <th className="num">Độ trễ</th>
                </tr>
              </thead>
              <tbody>
                {calls.map((c) => (
                  <tr key={c.call_id}>
                    <td className="mono cell-primary">{c.call_id}</td>
                    <td className="mono">{c.task_id}</td>
                    <td className="num mono">{c.turn}</td>
                    <td>
                      {c.agent} {c.subtask_id ? <span className="mono cell-sub">/ {c.subtask_id}</span> : ""}
                    </td>
                    <td>
                      <code className="inline-code">{c.model}</code>
                    </td>
                    <td className="num mono">
                      {c.input_tokens} ({c.cached_input_tokens})
                    </td>
                    <td className="num mono">{c.output_tokens}</td>
                    <td>
                      <span className={`tag ${c.usage_source === "provider" ? "confirmed" : "inferred"}`}>
                        {c.usage_source}
                      </span>
                    </td>
                    <td className="mono cell-sub">{c.retry_of || "—"}</td>
                    <td className="num mono cell-sub">{c.latency_ms} ms</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Audit Log Section */}
      <section className="panel-surface">
        <div className="section-head">
          <h2>Nhật ký Kiểm toán (Cam kết T2 & Chặn T3)</h2>
        </div>
        {!audit || (audit.audit_log || []).length === 0 ? (
          <div className="empty-inline">Chưa có hành động cam kết hoặc chặn rủi ro nào.</div>
        ) : (
          <div className="table-scroll">
            <table className="minimal-table">
              <thead>
                <tr>
                  <th>Mã</th>
                  <th>Thời gian</th>
                  <th>Tác nhân</th>
                  <th>Hành động</th>
                  <th>Tầng</th>
                  <th>Kết quả</th>
                  <th>Chi tiết</th>
                </tr>
              </thead>
              <tbody>
                {audit.audit_log.map((a: any) => (
                  <tr key={a.id}>
                    <td className="mono">{a.id}</td>
                    <td className="mono cell-sub">{a.at?.slice(0, 19).replace("T", " ")}</td>
                    <td className="mono">
                      {a.user_id} ({a.role})
                    </td>
                    <td>{a.action_type}</td>
                    <td className="mono">{a.risk_tier}</td>
                    <td>
                      <span
                        className={`tag ${
                          a.result_status === "executed"
                            ? "confirmed"
                            : a.result_status === "blocked_t3" || a.result_status === "rejected"
                            ? "danger"
                            : "neutral"
                        }`}
                      >
                        {a.result_status}
                      </span>
                    </td>
                    <td className="cell-sub">{a.result_detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {audit && ((audit.bookings || []).length > 0 || (audit.outbox || []).length > 0) && (
          <div className="audit-split">
            <div>
              <h3 className="sub-h3">Lịch xem đã xác nhận ({audit.bookings.length})</h3>
              {audit.bookings.map((b: any) => (
                <div key={b.id} className="audit-record">
                  <strong className="mono">{b.id}</strong> · {b.listing_id} ·{" "}
                  <span className="mono">{b.slot}</span> (Renter: {b.renter_id})
                </div>
              ))}
            </div>
            <div>
              <h3 className="sub-h3">Tin nhắn đã gửi chủ nhà ({audit.outbox.length})</h3>
              {audit.outbox.map((m: any) => (
                <div key={m.id} className="audit-record">
                  <strong className="mono">{m.id}</strong> → {m.owner_id} ({m.listing_id}): {m.message_text}
                </div>
              ))}
            </div>
          </div>
        )}
      </section>
    </div>
  );
};

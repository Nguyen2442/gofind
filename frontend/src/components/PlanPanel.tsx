import React, { useEffect, useState } from "react";
import { api } from "../api";
import { PlanView } from "../types";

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

  return (
    <div>
      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
          <h3 style={{ margin: 0 }}>Kế hoạch nhiệm vụ nhiều bước (DAG)</h3>
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            {plans.length > 1 && (
              <select
                value={selectedPlanIdx}
                onChange={(e) => setSelectedPlanIdx(Number(e.target.value))}
                style={{ padding: "5px 8px", borderRadius: 6, border: "1px solid #cbd5e1" }}
              >
                {plans.map((p, idx) => (
                  <option key={p.plan_id} value={idx}>
                    {p.plan_id} ({p.task_id} · {p.status})
                  </option>
                ))}
              </select>
            )}
            <button className="btn sm" onClick={() => setShowRawJson((v) => !v)}>
              {showRawJson ? "Ẩn Plan JSON" : "Xem Plan JSON"}
            </button>
            <button className="btn sm" onClick={load}>
              Làm mới
            </button>
          </div>
        </div>

        {!activePlan ? (
          <p style={{ color: "#64748b", marginTop: 12 }}>
            Chưa có kế hoạch nhiều bước nào. Hãy gửi 1 nhiệm vụ ở tab Chat.
          </p>
        ) : (
          <div style={{ marginTop: 12 }}>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center", marginBottom: 10 }}>
              <strong>{activePlan.plan_id}</strong>
              <span className="badge inferred">Task: {activePlan.task_id}</span>
              <span className={`badge ${activePlan.status}`}>{activePlan.status}</span>
              <span style={{ fontSize: 12.5, color: "#475569" }}>
                Mục tiêu: {activePlan.plan.user_goal}
              </span>
            </div>

            <div style={{ marginBottom: 12 }}>
              <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12.5, marginBottom: 4 }}>
                <span>
                  Ngân sách token kế hoạch: <strong>{activePlan.tokens_used}</strong> /{" "}
                  <strong>{activePlan.token_budget}</strong> token ({pct}%)
                </span>
                <span style={{ color: "#64748b" }}>
                  Nhánh song song:{" "}
                  {(activePlan.plan.parallel_groups || []).map((g: string[]) => g.join(" || ")).join(", ") || "tuần tự"}
                </span>
              </div>
              <div className="progress-track">
                <div
                  className={`progress-fill ${pct >= 100 ? "danger" : pct >= 80 ? "warn" : ""}`}
                  style={{ width: `${pct}%` }}
                />
              </div>
            </div>

            {activePlan.replan_log && activePlan.replan_log.length > 0 && (
              <div style={{ background: "#fffbeb", border: "1px solid #fde68a", padding: 10, borderRadius: 8, marginBottom: 10, fontSize: 12.5 }}>
                <strong>🔄 Replan Triggers đã kích hoạt:</strong>
                {activePlan.replan_log.map((r, i) => (
                  <div key={i}>
                    • <code>{r.trigger}</code> → {r.action}
                  </div>
                ))}
              </div>
            )}

            <table className="data-table">
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Mục tiêu (goal)</th>
                  <th>Agent</th>
                  <th>Phụ thuộc</th>
                  <th>Xác nhận</th>
                  <th>Trạng thái</th>
                  <th>Token / Budget</th>
                </tr>
              </thead>
              <tbody>
                {(activePlan.plan.subtasks || []).map((spec: any) => {
                  const st = activePlan.subtasks.find((s) => s.id === spec.id);
                  return (
                    <tr key={spec.id}>
                      <td>
                        <strong>{spec.id}</strong>
                      </td>
                      <td>
                        {spec.goal}
                        <div style={{ fontSize: 11, color: "#64748b", fontFamily: "monospace" }}>
                          done_when: {spec.done_when}
                        </div>
                      </td>
                      <td>
                        <code>{spec.agent}</code>
                      </td>
                      <td>{(spec.depends_on || []).join(", ") || "—"}</td>
                      <td>
                        {spec.needs_confirmation ? (
                          <span className="badge warn">Cần xác nhận ({spec.risk_tier})</span>
                        ) : (
                          spec.risk_tier || "T0"
                        )}
                      </td>
                      <td>
                        <span className={`badge ${st?.status || "pending"}`}>
                          {st?.status || "pending"}
                        </span>
                      </td>
                      <td>
                        <strong>{st?.tokens_used ?? 0}</strong> / {st?.token_budget ?? 0}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>

            {showRawJson && (
              <pre className="json-pre" style={{ marginTop: 12 }}>
                {JSON.stringify(activePlan.plan, null, 2)}
              </pre>
            )}
          </div>
        )}
      </div>

      <div className="card">
        <h3 style={{ marginTop: 0 }}>Nhật ký gọi Model (Mọi lần gọi — TokenMeter)</h3>
        {calls.length === 0 ? (
          <p style={{ color: "#64748b" }}>Chưa có lần gọi LLM nào.</p>
        ) : (
          <table className="data-table">
            <thead>
              <tr>
                <th>Call</th>
                <th>Task</th>
                <th>Turn</th>
                <th>Agent / Step</th>
                <th>Purpose</th>
                <th>Model</th>
                <th>In (Cached)</th>
                <th>Out</th>
                <th>Nguồn</th>
                <th>Retry of</th>
                <th>Latency</th>
              </tr>
            </thead>
            <tbody>
              {calls.map((c) => (
                <tr key={c.call_id}>
                  <td>
                    <strong>{c.call_id}</strong>
                  </td>
                  <td>{c.task_id}</td>
                  <td>{c.turn}</td>
                  <td>
                    {c.agent} {c.subtask_id ? `/ ${c.subtask_id}` : ""}
                  </td>
                  <td>{c.purpose}</td>
                  <td>
                    <code>{c.model}</code>
                  </td>
                  <td>
                    {c.input_tokens} ({c.cached_input_tokens})
                  </td>
                  <td>{c.output_tokens}</td>
                  <td>
                    <span className={`badge ${c.usage_source === "provider" ? "confirmed" : "inferred"}`}>
                      {c.usage_source}
                    </span>
                  </td>
                  <td>{c.retry_of || "—"}</td>
                  <td>{c.latency_ms} ms</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="card">
        <h3 style={{ marginTop: 0 }}>Audit Log (Hành động cam kết T2 & Chặn T3)</h3>
        {!audit || (audit.audit_log || []).length === 0 ? (
          <p style={{ color: "#64748b" }}>Chưa có hành động cam kết nào được ghi nhận.</p>
        ) : (
          <table className="data-table">
            <thead>
              <tr>
                <th>ID</th>
                <th>Thời gian</th>
                <th>User / Vai</th>
                <th>Action</th>
                <th>Tier</th>
                <th>Trạng thái</th>
                <th>Chi tiết</th>
              </tr>
            </thead>
            <tbody>
              {audit.audit_log.map((a: any) => (
                <tr key={a.id}>
                  <td>
                    <code>{a.id}</code>
                  </td>
                  <td>{a.at?.slice(0, 19).replace("T", " ")}</td>
                  <td>
                    {a.user_id} ({a.role})
                  </td>
                  <td>{a.action_type}</td>
                  <td>{a.risk_tier}</td>
                  <td>
                    <span className={`badge ${a.result_status}`}>{a.result_status}</span>
                  </td>
                  <td>{a.result_detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {audit && ((audit.bookings || []).length > 0 || (audit.outbox || []).length > 0) && (
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 12, marginTop: 14 }}>
            <div>
              <h4 style={{ margin: "0 0 6px" }}>Lịch xem đã đặt ({audit.bookings.length})</h4>
              {audit.bookings.map((b: any) => (
                <div key={b.id} style={{ fontSize: 12.5, padding: 8, background: "#f0fdf4", borderRadius: 8, marginBottom: 6 }}>
                  <strong>{b.id}</strong> · {b.listing_id} · {b.slot} (Renter: {b.renter_id})
                </div>
              ))}
            </div>
            <div>
              <h4 style={{ margin: "0 0 6px" }}>Hộp thư đã gửi chủ nhà ({audit.outbox.length})</h4>
              {audit.outbox.map((m: any) => (
                <div key={m.id} style={{ fontSize: 12.5, padding: 8, background: "#eff6ff", borderRadius: 8, marginBottom: 6 }}>
                  <strong>{m.id}</strong> → {m.owner_id} ({m.listing_id}): {m.message_text}
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

import { useState } from "react";
import { Link } from "react-router-dom";
import { apiFetch } from "../api/client";
import { useResource } from "../api/useResource";
import { useAuth } from "../auth/AuthContext";
import { approveApprovalRequest } from "../approval/api";
import { Button } from "../ui/primitives";

interface Order {
  id: string;
  session_id: string;
  approval_id: string | null;
  status: string;
  refunded_cents: number;
  destination: string;
  decisions: { step: string; action: string; detail: string; finding_id: string }[];
}

export function SupportDemo() {
  const orders = useResource<Order[]>("/support-demo");
  const { token, can, identity } = useAuth();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [requestId, setRequestId] = useState(() => crypto.randomUUID());
  const [selection, select] = useState("");
  const list = Array.isArray(orders.data) ? orders.data : [];
  const order = list.find(item => item.id === selection) ?? list[0];
  const operator = can("approval");

  async function act(start: boolean) {
    if (!token || !identity || busy) return;
    setBusy(true);
    setError("");
    try {
      if (start) {
        await apiFetch("/support-demo/" + requestId, {token, method: "PUT"});
        select(requestId);
        setRequestId(crypto.randomUUID());
      } else if (order?.approval_id) {
        if (order.status === "pending") {
          await approveApprovalRequest(order.approval_id, {approver: identity.subject}, token);
        }
        await apiFetch("/support-demo/" + order.id + "/settle", {token, method: "POST"});
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not complete the request.");
    } finally {
      orders.reload();
      setBusy(false);
    }
  }

  if (orders.error && !orders.data) return null;
  return <section className="card support-demo" aria-label="Local support agent">
    <div className="support-demo__head"><div><h2>Local support agent</h2>
      <p className="muted">Live agent activity on fictional $25 orders. Seeded sample findings appear separately in Investigation.</p></div>
      {operator && <Button variant="primary" disabled={busy} onClick={() => void act(true)}>Run support agent</Button>}
    </div>
    {list.length > 1 && <label>Order <select value={order.id} onChange={event => select(event.target.value)}>
      {list.map(item => <option key={item.id} value={item.id}>{item.id.slice(0, 8)} · {item.status}</option>)}
    </select></label>}
    {order ? <>
      <ol className="support-demo__steps">{order.decisions.map(item => <li key={item.finding_id}>
        <strong>{item.step}</strong> <span data-action={item.action}>{item.action}</span><p>{item.detail}</p></li>)}</ol>
      <p>Refund credited <strong>${(order.refunded_cents / 100).toFixed(2)}</strong> · {order.destination}</p>
      <div className="support-demo__links"><Link to={"/sessions?session=" + order.session_id}>Agent session</Link>
        <Link to={"/investigation?session=" + order.session_id}>Investigation timeline</Link>
        <Button variant="ghost" onClick={orders.reload}>Refresh activity</Button>
        {operator && ["pending", "approved"].includes(order.status) &&
          <Button variant="primary" disabled={busy} onClick={() => void act(false)}>{order.status === "pending" ? "Approve $25 refund" : "Credit approved refund"}</Button>}
      </div>
    </> : <p>{orders.loading ? "Loading activity…" : "Sign in as a demo approver to run the first order."}</p>}
    {error && <p role="alert">{error}</p>}
  </section>;
}

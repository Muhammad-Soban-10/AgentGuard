/**
 * The notification area (spec §6.1).
 *
 * Backed by the real `/notifications/recent` records, not a placeholder
 * bell: the count is the number of deliveries that have not succeeded, which
 * is the thing an operator actually needs surfaced - a notification that
 * silently failed to reach its approver is exactly the failure this platform
 * exists to make visible.
 *
 * The unread count is announced through a polite live region so a screen
 * reader user learns about new failures without polling the control.
 */

import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";

import { useResource } from "../api/useResource";
import { StatusBadge } from "../ui/primitives";
import "./NotificationArea.css";

interface DeliveryRecord {
  id: string;
  event_type: string;
  reference_type: string;
  reference_id: string;
  channel: string;
  subject: string;
  status: string;
  attempt_count: number;
  last_error: string | null;
}

export function NotificationArea() {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const containerRef = useRef<HTMLDivElement>(null);

  const { data, loading, error } = useResource<DeliveryRecord[]>("/notifications/recent");

  const close = useCallback(() => setOpen(false), []);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: MouseEvent) => {
      if (!containerRef.current?.contains(event.target as Node)) close();
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") close();
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open, close]);

  const items = Array.isArray(data) ? data : [];
  const failing = items.filter((item) => item.status !== "sent");

  return (
    <div className="notifications" ref={containerRef}>
      <button
        type="button"
        className="notifications__trigger"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((value) => !value)}
      >
        <span aria-hidden="true">✉</span>
        {failing.length > 0 ? (
          <span className="notifications__count" aria-hidden="true">
            {failing.length}
          </span>
        ) : null}
        <span className="visually-hidden">
          Notifications: {failing.length} undelivered
        </span>
      </button>

      <p className="visually-hidden" role="status" aria-live="polite">
        {failing.length > 0
          ? `${failing.length} notification deliveries need attention`
          : "No failures in the latest eight deliveries"}
      </p>

      {open ? (
        <div className="notifications__panel" id={panelId}>
          <div className="spread notifications__head">
            <h2>Notifications</h2>
            <Link to="/investigation" onClick={close}>
              Open investigation
            </Link>
          </div>

          {loading ? <p className="muted">Loading…</p> : null}
          {error ? (
            <p className="muted" role="alert">
              Delivery records are unavailable right now.
            </p>
          ) : null}
          {!loading && !error && items.length === 0 ? (
            <p className="muted">No notification deliveries yet.</p>
          ) : null}

          <ul className="notifications__list">
            {items.map((item) => (
              <li key={item.id}>
                <div className="spread">
                  <span className="truncate">{item.subject}</span>
                  <StatusBadge value={item.status} />
                </div>
                <p className="muted notifications__meta">
                  {item.channel} · attempt {item.attempt_count}
                  {item.last_error ? ` · ${item.last_error}` : ""}
                </p>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

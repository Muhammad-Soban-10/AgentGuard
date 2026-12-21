/**
 * The application shell (spec §6.1).
 *
 *   "Responsive React application with a left navigation, page header,
 *    organization/workspace context, global search, notification area and
 *    user profile menu."
 *
 * All six live here. Each is a real, wired control rather than decoration:
 * the organization context reads the identity the backend resolved, global
 * search navigates to the matching view with its filter pre-applied,
 * the notification area polls real delivery records, and the profile menu
 * exposes the signed-in roles and sign-out.
 *
 * Responsiveness (§6.1's "responsive"): the sidebar is a permanent column on
 * desktop, an icon rail on tablet, and an off-canvas drawer on phones. The
 * drawer traps nothing and closes on Escape and on navigation, so a keyboard
 * user is never stranded inside it.
 */

import { useCallback, useEffect, useId, useRef, useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";

import { useAuth } from "../auth/AuthContext";
import { branding } from "../config/branding";
import { NAV_SECTIONS } from "./navigation";
import { NotificationArea } from "./NotificationArea";
import { GlobalSearch } from "./GlobalSearch";
import { ThemeToggle } from "./ThemeToggle";
import "./AppShell.css";

export function AppShell() {
  const { identity, signOut, can } = useAuth();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const navigate = useNavigate();

  const closeDrawer = useCallback(() => setDrawerOpen(false), []);

  useEffect(() => {
    if (!drawerOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setDrawerOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [drawerOpen]);

  return (
    <div className="shell" data-drawer-open={drawerOpen ? "true" : "false"}>
      <a className="skip-link" href="#main-content">
        Skip to main content
      </a>

      <Sidebar onNavigate={closeDrawer} />

      {/* Scrim: clicking outside the drawer closes it. Presentational only -
          Escape and the toggle button are the accessible paths. */}
      {drawerOpen ? (
        <div className="shell__scrim" aria-hidden="true" onClick={closeDrawer} />
      ) : null}

      <div className="shell__main">
        <header className="topbar">
          <button
            type="button"
            className="topbar__menu"
            aria-expanded={drawerOpen}
            aria-controls="primary-navigation"
            onClick={() => setDrawerOpen((open) => !open)}
          >
            <span aria-hidden="true">☰</span>
            <span className="visually-hidden">
              {drawerOpen ? "Close navigation" : "Open navigation"}
            </span>
          </button>

          <OrganizationContext />
          <GlobalSearch onNavigate={(to) => navigate(to)} />

          <div className="topbar__right">
            <ThemeToggle />
            {can("connector_admin") ? <NotificationArea /> : null}
            <ProfileMenu
              subject={identity?.subject ?? "unknown"}
              email={identity?.email ?? null}
              roles={identity?.roles ?? []}
              onSignOut={signOut}
            />
          </div>
        </header>

        <main id="main-content" className="content" tabIndex={-1}>
          <Outlet />
        </main>

        <footer className="footer">
          <p className="muted">{branding.footerText}</p>
        </footer>
      </div>
    </div>
  );
}

function Sidebar({ onNavigate }: { onNavigate: () => void }) {
  const { can } = useAuth();

  return (
    <nav id="primary-navigation" className="sidebar" aria-label="Primary">
      <div className="sidebar__brand">
        <span
          className="sidebar__mark"
          aria-hidden="true"
          dangerouslySetInnerHTML={{ __html: branding.markSvg }}
        />
        <span className="sidebar__brand-text">
          <span className="sidebar__product">{branding.productName}</span>
          <span className="sidebar__tagline muted">{branding.tagline}</span>
        </span>
      </div>

      <div className="sidebar__sections">
        {NAV_SECTIONS.map((section) => {
          const visible = section.items.filter((item) => can(item.permission));
          if (visible.length === 0) return null;
          return (
            <div key={section.id} className="sidebar__section">
              <h2 className="sidebar__section-label">{section.label}</h2>
              <ul>
                {visible.map((item) => (
                  <li key={item.to}>
                    <NavLink
                      to={item.to}
                      end={item.to === "/"}
                      className={({ isActive }) =>
                        isActive ? "sidebar__link sidebar__link--active" : "sidebar__link"
                      }
                      title={item.description}
                      // Closing here rather than in an effect that watches
                      // the route: the click is the event that should close
                      // the drawer, and reacting to the route instead would
                      // set state during render.
                      onClick={onNavigate}
                    >
                      <span aria-hidden="true" className="sidebar__icon">
                        {item.icon}
                      </span>
                      <span className="sidebar__label">{item.label}</span>
                    </NavLink>
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </div>
    </nav>
  );
}

/**
 * The organization/workspace context §6.1 requires. It is deliberately a
 * read-only display, not a picker: the organization is derived from the
 * authenticated token's own claim, and §8.1 is explicit that "callers cannot
 * select an arbitrary organization by changing request data". Offering a
 * dropdown here would imply an ability the backend correctly refuses.
 */
function OrganizationContext() {
  const { identity } = useAuth();
  if (!identity) return null;
  return (
    <div className="org-context">
      <span className="org-context__label muted">Organization</span>
      <span className="org-context__value mono truncate" title={identity.organization_id}>
        {identity.organization_id.slice(0, 8)}
      </span>
    </div>
  );
}

function ProfileMenu({
  subject,
  email,
  roles,
  onSignOut,
}: {
  subject: string;
  email: string | null;
  roles: string[];
  onSignOut: () => void;
}) {
  const [open, setOpen] = useState(false);
  const menuId = useId();
  const containerRef = useRef<HTMLDivElement>(null);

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

  const initials = (email ?? subject).slice(0, 2).toUpperCase();

  return (
    <div className="profile" ref={containerRef}>
      <button
        type="button"
        className="profile__trigger"
        aria-expanded={open}
        aria-haspopup="menu"
        aria-controls={menuId}
        onClick={() => setOpen((value) => !value)}
      >
        <span className="profile__avatar" aria-hidden="true">
          {initials}
        </span>
        <span className="visually-hidden">Account menu for {email ?? subject}</span>
      </button>

      {open ? (
        <div className="profile__menu" id={menuId} role="menu">
          <p className="profile__identity truncate">{email ?? subject}</p>
          <p className="muted profile__roles">
            {roles.length > 0 ? roles.join(", ") : "no roles assigned"}
          </p>
          <button type="button" role="menuitem" className="profile__item" onClick={onSignOut}>
            Sign out
          </button>
        </div>
      ) : null}
    </div>
  );
}

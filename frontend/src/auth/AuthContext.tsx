/**
 * Authentication and identity context.
 *
 * Holds the bearer token and, once signed in, the identity the backend
 * resolves from it (`GET /whoami`: subject, email, organization, roles).
 * Every other part of the shell reads identity from here rather than
 * decoding the token itself - a client-side JWT decode would be reading
 * unverified claims, and the backend has already verified them.
 *
 * The token lives in `sessionStorage` only: it is cleared when the tab
 * closes and never written to durable storage. `readStoredToken` tolerates
 * a `sessionStorage` that throws (locked-down webviews, private modes) by
 * falling back to no persisted token rather than crashing the app over a
 * convenience feature.
 */

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { ApiError, apiFetch } from "../api/client";
import type { Permission } from "../shell/navigation";
import { permissionsForRoles } from "../shell/navigation";

const STORAGE_KEY = "agentguard.session_token";

export interface Identity {
  subject: string;
  email: string | null;
  organization_id: string;
  roles: string[];
}

interface AuthContextValue {
  token: string | null;
  setToken: (token: string | null) => void;
  identity: Identity | null;
  identityLoading: boolean;
  /** Set when a token was supplied but the backend rejected it. */
  identityError: string | null;
  permissions: Set<Permission>;
  can: (permission: Permission) => boolean;
  signOut: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

function readStoredToken(): string | null {
  try {
    return window.sessionStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

/** One resolved identity lookup, tagged with the token it belongs to. */
interface IdentityOutcome {
  token: string;
  identity: Identity | null;
  error: string | null;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setTokenState] = useState<string | null>(() => readStoredToken());
  const [outcome, setOutcome] = useState<IdentityOutcome | null>(null);

  const setToken = useCallback((next: string | null) => {
    setTokenState(next);
    if (!next) {
      setOutcome(null);
    }
    try {
      if (next) {
        window.sessionStorage.setItem(STORAGE_KEY, next);
      } else {
        window.sessionStorage.removeItem(STORAGE_KEY);
      }
    } catch {
      // Best-effort persistence; in-memory state is the source of truth.
    }
  }, []);

  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();

    apiFetch<Identity>("/whoami", { token, signal: controller.signal })
      .then((result) => {
        if (controller.signal.aborted) return;
        setOutcome({ token, identity: result, error: null });
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        setOutcome({
          token,
          identity: null,
          error:
            error instanceof ApiError && error.isUnauthenticated
              ? "Your session expired. Please sign in again."
              : "Could not verify the session with the API.",
        });
      });

    return () => controller.abort();
  }, [token]);

  // Derived, not stored: the lookup is "loading" precisely while the held
  // outcome does not belong to the current token. Setting a loading flag in
  // the effect body would add a cascading render for the same information.
  const isCurrent = outcome?.token === token;
  const identity = isCurrent ? outcome.identity : null;
  const identityError = isCurrent ? outcome.error : null;
  const identityLoading = Boolean(token) && !isCurrent;

  const permissions = useMemo(
    () => permissionsForRoles(identity?.roles ?? []),
    [identity?.roles],
  );

  const can = useCallback(
    (permission: Permission) => permissions.has(permission),
    [permissions],
  );

  const signOut = useCallback(() => setToken(null), [setToken]);

  const value = useMemo(
    () => ({
      token,
      setToken,
      identity,
      identityLoading,
      identityError,
      permissions,
      can,
      signOut,
    }),
    [token, setToken, identity, identityLoading, identityError, permissions, can, signOut],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (context === null) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return context;
}

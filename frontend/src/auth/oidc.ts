/**
 * OIDC authorization-code flow with PKCE (spec §8.2).
 *
 *   "Use OIDC/OAuth2 with short-lived access tokens and secure session
 *    handling." / "No custom password-authentication implementation."
 *
 * This closes `KNOWN_LIMITATIONS.md` §9 ("no live Keycloak login flow in the
 * frontend"): the application now redirects to the configured issuer and
 * exchanges the returned code for a token, instead of asking a user to paste
 * one.
 *
 * Why PKCE and not a client secret: this is a public client - anything
 * shipped in a browser bundle is readable - so there is no secret to hold.
 * PKCE (RFC 7636) is what makes an intercepted authorization code useless to
 * anyone who did not generate the original verifier.
 *
 * Why the verifier lives in `sessionStorage`: it must survive a full-page
 * redirect to the issuer and back, which rules out component state, and it
 * must not outlive the tab, which rules out `localStorage`. It is deleted the
 * moment it is redeemed, so a replayed callback URL cannot reuse it.
 */

const env = import.meta.env;

export interface OidcConfig {
  issuer: string;
  clientId: string;
  providerName: string;
  scope: string;
}

export const oidcConfig: OidcConfig = {
  issuer: env.VITE_OIDC_ISSUER ?? "http://localhost:8080/realms/agentguard-dev",
  clientId: env.VITE_OIDC_CLIENT_ID ?? "agentguard-ui",
  providerName: env.VITE_OIDC_PROVIDER_NAME ?? "Keycloak",
  scope: env.VITE_OIDC_SCOPE ?? "openid profile email",
};

const VERIFIER_KEY = "agentguard.pkce_verifier";
const STATE_KEY = "agentguard.oidc_state";

function randomUrlSafeString(byteLength = 64): string {
  const bytes = new Uint8Array(byteLength);
  crypto.getRandomValues(bytes);
  return base64UrlEncode(bytes.buffer);
}

function base64UrlEncode(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

async function challengeFor(verifier: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
  return base64UrlEncode(digest);
}

function redirectUri(): string {
  // The bare origin, with no path: a callback URI containing the current
  // route would have to be pre-registered per route at the issuer.
  return `${window.location.origin}/`;
}

/** Redirects the browser to the identity provider's authorization endpoint. */
export async function beginOidcLogin(): Promise<void> {
  const verifier = randomUrlSafeString();
  const state = randomUrlSafeString(16);
  const challenge = await challengeFor(verifier);

  try {
    window.sessionStorage.setItem(VERIFIER_KEY, verifier);
    window.sessionStorage.setItem(STATE_KEY, state);
  } catch {
    throw new Error(
      "Enable session storage in your browser to sign in.",
    );
  }

  const params = new URLSearchParams({
    response_type: "code",
    client_id: oidcConfig.clientId,
    redirect_uri: redirectUri(),
    scope: oidcConfig.scope,
    state,
    code_challenge: challenge,
    code_challenge_method: "S256",
  });

  window.location.assign(
    `${oidcConfig.issuer.replace(/\/$/, "")}/protocol/openid-connect/auth?${params}`,
  );
}

interface TokenResponse {
  access_token?: string;
  error_description?: string;
  error?: string;
}

/**
 * If the current URL is an OIDC callback, exchanges the code for an access
 * token and returns it. Returns `null` when this is an ordinary page load.
 */
export async function completeOidcLoginIfReturning(): Promise<string | null> {
  const url = new URL(window.location.href);
  const code = url.searchParams.get("code");
  const returnedState = url.searchParams.get("state");
  const errorParam = url.searchParams.get("error");

  if (errorParam) {
    clearCallbackParams();
    throw new Error(url.searchParams.get("error_description") ?? `Sign-in failed: ${errorParam}`);
  }
  if (!code) return null;

  const verifier = readAndClear(VERIFIER_KEY);
  const expectedState = readAndClear(STATE_KEY);
  clearCallbackParams();

  if (!verifier) {
    throw new Error("Sign-in could not be completed: the request was not started in this tab.");
  }
  // CSRF defence: a callback whose state does not match the one this tab
  // generated was not initiated here, so its code must not be redeemed.
  if (!expectedState || expectedState !== returnedState) {
    throw new Error("Sign-in could not be completed: the security state did not match.");
  }

  const response = await fetch(
    `${oidcConfig.issuer.replace(/\/$/, "")}/protocol/openid-connect/token`,
    {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({
        grant_type: "authorization_code",
        client_id: oidcConfig.clientId,
        code,
        redirect_uri: redirectUri(),
        code_verifier: verifier,
      }),
    },
  );

  const payload = (await response.json().catch(() => ({}))) as TokenResponse;
  if (!response.ok || !payload.access_token) {
    throw new Error(payload.error_description ?? "The identity provider rejected the sign-in.");
  }
  return payload.access_token;
}

function readAndClear(key: string): string | null {
  try {
    const value = window.sessionStorage.getItem(key);
    window.sessionStorage.removeItem(key);
    return value;
  } catch {
    return null;
  }
}

/** Strips the authorization code from the address bar so it is not kept in
 *  history, bookmarked, or leaked by a later referer header. */
function clearCallbackParams(): void {
  const url = new URL(window.location.href);
  for (const key of ["code", "state", "session_state", "iss", "error", "error_description"]) {
    url.searchParams.delete(key);
  }
  window.history.replaceState({}, "", `${url.pathname}${url.search}${url.hash}`);
}

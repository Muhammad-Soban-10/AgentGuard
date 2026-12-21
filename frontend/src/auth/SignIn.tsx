import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { branding } from "../config/branding";
import { Button, Card, Field } from "../ui/primitives";
import { useAuth } from "./AuthContext";
import { beginOidcLogin, completeOidcLoginIfReturning, oidcConfig } from "./oidc";
import "./SignIn.css";

export function SignIn({ error }: { error?: string }) {
  const { setToken } = useAuth();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const exchange = useRef<Promise<string | null> | null>(null);
  useEffect(() => {
    let active = true;
    exchange.current ??= completeOidcLoginIfReturning();
    exchange.current.then(token => {
      if (active && token) setToken(token);
    }).catch(() => {
      if (active) setMessage("Sign-in expired. Please try again.");
    });
    return () => { active = false; };
  }, [setToken]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setMessage("");
    try {
      if (import.meta.env.VITE_OIDC_ISSUER) {
        await beginOidcLogin();
        return;
      }
      const response = await fetch("/local-login", {
        method: "POST",
        body: new URLSearchParams({
          grant_type: "password",
          client_id: oidcConfig.clientId,
          username: String(form.get("username")).trim(),
          password: String(form.get("password")),
          scope: oidcConfig.scope,
        }),
      });
      const result = await response.json();
      if (response.ok && typeof result.access_token === "string") setToken(result.access_token);
      else if (result.error === "invalid_grant") setMessage("Username or password is incorrect.");
      else setMessage("Sign-in is unavailable. Please try again shortly.");
    } catch {
      setMessage("Could not reach the sign-in service. Please try again shortly.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="signin">
      <Card as="div">
        <div className="signin__brand">
          <span className="signin__mark" aria-hidden="true" dangerouslySetInnerHTML={{ __html: branding.markSvg }} />
          <h1>{branding.productName}</h1>
        </div>
        <h2>Sign in</h2>
        <form className="signin__actions" onSubmit={submit}>
          {!import.meta.env.VITE_OIDC_ISSUER && <>
            <Field label="Username" htmlFor="username">
              <input id="username" type="text" name="username" autoComplete="username" autoCapitalize="none" spellCheck={false} required />
            </Field>
            <Field label="Password" htmlFor="password">
              <input id="password" name="password" type="password" autoComplete="current-password" required />
            </Field>
          </>}
          {(message || error) && <p className="signin__error" role="alert">{message || error}</p>}
          <Button type="submit" variant="primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</Button>
        </form>
      </Card>
    </main>
  );
}

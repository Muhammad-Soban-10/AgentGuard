import { useState } from "react";
import { apiFetch } from "../api/client";
import { useAuth } from "../auth/AuthContext";

export function OrganizationLookup() {
  const { identity, token } = useAuth();
  const [result, setResult] = useState("");
  if (!identity?.roles.includes("organization_admin") || !token) return null;
  return <form className="policy-admin-panel" onSubmit={async event => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    setResult("");
    try {
      const org = await apiFetch<{name: string | null; slug: string | null}>("/organization-admin/lookup", {
        token, method: "POST", body: values,
      });
      setResult(org.name ? org.name + " · " + org.slug : "No matching organization.");
    } catch { setResult("Lookup failed. Check the organization ID and reason."); }
  }}>
    <h2>Organization directory</h2>
    <label>Organization ID<input name="organization_id" type="text" required /></label>
    <label>Reason for access<input name="reason" type="text" minLength={8} maxLength={240} required /></label>
    <button type="submit">Look up organization</button><p role="status">{result}</p>
  </form>;
}

import "./styles/glass.css";
/**
 * Application root: providers, router and the route table.
 *
 * Routes are URL-addressable (spec §6.4's "filters ... represented in the URL
 * where practical"), which the previous in-memory tab switch could not do: a
 * filtered list is now linkable, the browser's back button works, and
 * returning from a detail view restores the list you left.
 *
 * Route guarding is *presentational only*. §6.1 is explicit that "the backend
 * remains authoritative for authorization; UI controls only improve
 * presentation" - `RequirePermission` renders the permission-denied state
 * instead of a blank page, but the API would refuse the underlying call
 * regardless of what this component decides.
 */

import { useEffect } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

import { AuthProvider, useAuth } from "./auth/AuthContext";
import { SignIn } from "./auth/SignIn";
import { applyBranding } from "./config/branding";
import { AppShell } from "./shell/AppShell";
import type { Permission } from "./shell/navigation";
import { ApprovalQueue } from "./approval/ApprovalQueue";
import { InvestigationWorkspace } from "./investigation/InvestigationWorkspace";
import { PolicyAdmin } from "./policyAdmin/PolicyAdmin";
import { Knowledge } from "./views/Knowledge";
import { PromptRagInspector } from "./promptRagSecurity/PromptRagInspector";
import { RegistryInventory } from "./registry/RegistryInventory";
import { ToolAuthorizationInspector } from "./toolAuthorization/ToolAuthorizationInspector";
import { AgentSessions } from "./views/AgentSessions";
import { AuditTrail } from "./views/AuditTrail";
import { Connectors } from "./views/Connectors";
import { Dashboard } from "./views/Dashboard";
import { GatewayDecisions } from "./views/GatewayDecisions";
import { McpTrust } from "./views/McpTrust";
import { MemoryRisk } from "./views/MemoryRisk";
import { OutputDlp } from "./views/OutputDlp";
import { LoadingState, PageHeader, PermissionDeniedState } from "./ui/primitives";

import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/views.css";
import "./styles/legacy-modules.css";

function RequirePermission({
  permission,
  capability,
  children,
}: {
  permission: Permission;
  capability: string;
  children: React.ReactNode;
}) {
  const { can, identityLoading, identity } = useAuth();
  // Wait for identity before judging: rendering "denied" while `/whoami` is
  // still in flight would flash a false refusal on every page load.
  if (identityLoading && !identity) {
    return <LoadingState label="Checking permissions…" />;
  }
  if (!can(permission)) {
    return <PermissionDeniedState capability={capability} />;
  }
  return <>{children}</>;
}

function NotFound() {
  return (
    <PageHeader
      title="Page not found"
      description="That view does not exist. Use the navigation to pick a section."
    />
  );
}

function AuthenticatedApp() {
  const { token, identity, identityLoading, identityError } = useAuth();

  if (!token) {
    return <SignIn />;
  }
  // A token that the backend rejects must return the user to sign-in with the
  // reason, not strand them in a shell whose every request will 401.
  if (identityError) {
    return <SignIn error={identityError} />;
  }
  if (identityLoading && !identity) {
    return <LoadingState label="Signing in…" />;
  }

  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<Dashboard />} />
        <Route path="registry" element={<RegistryInventory />} />
        <Route path="mcp-trust" element={<McpTrust />} />
        <Route path="gateway" element={<GatewayDecisions />} />
        <Route path="sessions" element={<AgentSessions />} />
        <Route path="knowledge" element={
          <RequirePermission permission="connector_admin" capability="the document library">
            <Knowledge />
          </RequirePermission>
        } />
        <Route path="prompt-rag" element={<PromptRagInspector />} />
        <Route path="tool-authorization" element={<ToolAuthorizationInspector />} />
        <Route path="memory" element={<MemoryRisk />} />
        <Route
          path="approvals"
          element={
            <RequirePermission permission="approval" capability="the approval inbox">
              <ApprovalQueue />
            </RequirePermission>
          }
        />
        <Route path="output-dlp" element={<OutputDlp />} />
        <Route path="investigation" element={<InvestigationWorkspace />} />
        <Route
          path="audit"
          element={
            <RequirePermission permission="audit_read" capability="the audit trail">
              <AuditTrail />
            </RequirePermission>
          }
        />
        <Route
          path="policies"
          element={
            <RequirePermission permission="policy_edit" capability="policy administration">
              <PolicyAdmin />
            </RequirePermission>
          }
        />
        <Route
          path="connectors"
          element={
            <RequirePermission permission="connector_admin" capability="connector administration">
              <Connectors />
            </RequirePermission>
          }
        />
        <Route path="404" element={<NotFound />} />
        <Route path="*" element={<Navigate to="/404" replace />} />
      </Route>
    </Routes>
  );
}

export function App() {
  useEffect(() => applyBranding(), []);

  return (
    <BrowserRouter>
      <AuthProvider>
        <AuthenticatedApp />
      </AuthProvider>
    </BrowserRouter>
  );
}

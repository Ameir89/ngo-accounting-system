// frontend/src/components/Auth/RouteGuards.jsx - route-level guards used by src/routes.jsx and App.jsx.
import { Navigate } from "react-router";
import { useAuth } from "../../hooks/useAuth";
import LoadingSpinner from "../UI/LoadingSpinner";
import PasswordChangeRequired from "../Security/PasswordChangeRequired";
import TwoFactorSetupRequired from "../Security/TwoFactorSetupRequired";

// Route-level permission guard. The server enforces permissions on every
// API call; this keeps users from landing on pages they cannot use.
// anyOf: the page is open with at least one of these permissions.
export const RequirePermission = ({ permission, anyOf, children }) => {
  const { hasPermission } = useAuth();
  const denied =
    (permission && !hasPermission(permission)) ||
    (anyOf && !anyOf.some((p) => hasPermission(p)));
  if (denied) {
    return (
      <div className="flex flex-col items-center justify-center py-24 text-center">
        <h2 className="text-xl font-semibold text-gray-900 dark:text-gray-100">
          Access denied
        </h2>
        <p className="mt-2 text-gray-600 dark:text-gray-400">
          You do not have permission to view this page.
        </p>
      </div>
    );
  }
  return children;
};

// Protected Route: waits for the session check (GET /auth/me), then shows the
// app, the mandatory password change or 2FA setup, or sends the visitor to
// the login page.
export const ProtectedRoute = ({ children }) => {
  const { user, loading, twoFactorSetupRequired, passwordChangeRequired } = useAuth();

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-gray-50 dark:bg-gray-900">
        <LoadingSpinner size="lg" message="Loading your dashboard..." />
      </div>
    );
  }

  if (!user) return <Navigate to="/login" replace />;
  if (passwordChangeRequired) return <PasswordChangeRequired />;
  if (twoFactorSetupRequired) return <TwoFactorSetupRequired />;
  return children;
};

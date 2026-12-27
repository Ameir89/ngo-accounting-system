// frontend/src/App.jsx - Optimized Version
import { QueryClientProvider } from "@tanstack/react-query";
import { queryClient } from "./services/queryClient";
import { ReactQueryDevtools } from "@tanstack/react-query-devtools";
import { lazy, Suspense, useEffect, useState } from "react";
import { Toaster } from "react-hot-toast";
import {
  Navigate,
  Route,
  BrowserRouter as Router,
  Routes,
} from "react-router-dom";

// Context Providers
import { AuthProvider } from "./contexts/AuthContext";
import { LanguageProvider } from "./contexts/LanguageContext";
import { SecurityProvider } from "./contexts/SecurityContext";

// Layout Components
import ErrorBoundary from "./components/ErrorBoundary";
import Layout from "./components/Layout/Layout";
import LoadingSpinner from "./components/UI/LoadingSpinner";
import TwoFactorSetupRequired from "./components/Security/TwoFactorSetupRequired";
import PasswordChangeRequired from "./components/Security/PasswordChangeRequired";
import LoginPage from "./pages/Login";
import { ForgotPasswordPage, ResetPasswordPage } from "./pages/PasswordReset";

// Hooks
import { useAuth } from "./hooks/useAuth";

// Lazy load pages for better performance
const Dashboard = lazy(() => import("./pages/Dashboard"));
const ChartOfAccounts = lazy(() => import("./pages/ChartOfAccounts"));
const JournalEntries = lazy(() => import("./pages/JournalEntries"));
const CostCenters = lazy(() => import("./pages/CostCenters"));
const Suppliers = lazy(() => import("./pages/Suppliers"));
const Projects = lazy(() => import("./pages/Projects"));
const Grants = lazy(() => import("./pages/Grants"));
const FixedAssets = lazy(() => import("./pages/FixedAssets"));
const Reports = lazy(() => import("./pages/Reports"));
const Settings = lazy(() => import("./pages/Settings"));
const BudgetManagement = lazy(() => import("./pages/BudgetManagement"));
const AuditTrail = lazy(() => import("./pages/AuditTrail"));
const UserManagement = lazy(() => import("./pages/UserManagement"));
const Treasury = lazy(() => import("./pages/Treasury"));
const Procurement = lazy(() => import("./pages/Procurement"));

// The app's QueryClient is shared with non-React code (services/queryClient.js)

// Route-level permission guard. The server enforces permissions on every
// API call; this keeps users from landing on pages they cannot use.
// anyOf: the page is open with at least one of these permissions.
const RequirePermission = ({ permission, anyOf, children }) => {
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
const ProtectedRoute = ({ children }) => {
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

// Page Loading Fallback
const PageFallback = () => (
  <div className="min-h-screen flex items-center justify-center">
    <LoadingSpinner size="lg" message="Loading page..." />
  </div>
);

// Main App Component
const App = () => {
  const [isDarkMode, setIsDarkMode] = useState(() => {
    // Initialize from localStorage or system preference
    const saved = localStorage.getItem("theme");
    if (saved) return saved === "dark";
    return window.matchMedia("(prefers-color-scheme: dark)").matches;
  });

  useEffect(() => {
    // Apply theme to document
    const root = document.documentElement;
    if (isDarkMode) {
      root.classList.add("dark");
      localStorage.setItem("theme", "dark");
    } else {
      root.classList.remove("dark");
      localStorage.setItem("theme", "light");
    }

    // Update meta theme-color for mobile browsers
    const metaThemeColor = document.querySelector('meta[name="theme-color"]');
    if (metaThemeColor) {
      metaThemeColor.setAttribute(
        "content",
        isDarkMode ? "#1f2937" : "#4f46e5"
      );
    }
  }, [isDarkMode]);

  // Listen for system theme changes
  useEffect(() => {
    const mediaQuery = window.matchMedia("(prefers-color-scheme: dark)");
    const handleChange = (e) => {
      if (!localStorage.getItem("theme")) {
        setIsDarkMode(e.matches);
      }
    };

    mediaQuery.addEventListener("change", handleChange);
    return () => mediaQuery.removeEventListener("change", handleChange);
  }, []);

  const toggleDarkMode = () => {
    setIsDarkMode(!isDarkMode);
  };

  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <LanguageProvider>
          <AuthProvider>
            <SecurityProvider>
              <Router>
                <div
                  className={`min-h-screen bg-gray-50 dark:bg-gray-900 transition-colors duration-200`}
                >
                  <Routes>
                    <Route path="/login" element={<LoginPage />} />
                    <Route path="/forgot-password" element={<ForgotPasswordPage />} />
                    <Route path="/reset-password" element={<ResetPasswordPage />} />
                    <Route
                      path="/*"
                      element={
                        <ProtectedRoute>
                          <Layout
                            toggleDarkMode={toggleDarkMode}
                            isDarkMode={isDarkMode}
                          >
                            <Suspense fallback={<PageFallback />}>
                              <Routes>
                                <Route path="/" element={
                                    <RequirePermission permission="dashboard_read">
                                      <Dashboard />
                                    </RequirePermission>
                                  } />
                                <Route
                                  path="/accounts"
                                  element={
                                    <RequirePermission permission="account_read">
                                      <ChartOfAccounts />
                                    </RequirePermission>
                                  }
                                />
                                <Route
                                  path="/journal-entries"
                                  element={
                                    <RequirePermission permission="journal_read">
                                      <JournalEntries />
                                    </RequirePermission>
                                  }
                                />
                                <Route
                                  path="/cost-centers"
                                  element={
                                    <RequirePermission permission="cost_center_read">
                                      <CostCenters />
                                    </RequirePermission>
                                  }
                                />
                                <Route
                                  path="/audit-trail"
                                  element={
                                    <RequirePermission permission="audit_read">
                                      <AuditTrail />
                                    </RequirePermission>
                                  }
                                />
                                <Route
                                  path="/users"
                                  element={
                                    <RequirePermission permission="user_read">
                                      <UserManagement />
                                    </RequirePermission>
                                  }
                                />
                                <Route
                                  path="/projects"
                                  element={
                                    <RequirePermission permission="project_read">
                                      <Projects />
                                    </RequirePermission>
                                  }
                                />
                                <Route
                                  path="/budgets"
                                  element={
                                    <RequirePermission permission="budget_read">
                                      <BudgetManagement />
                                    </RequirePermission>
                                  }
                                />
                                <Route
                                  path="/suppliers"
                                  element={
                                    <RequirePermission permission="supplier_read">
                                      <Suppliers />
                                    </RequirePermission>
                                  }
                                />
                                <Route
                                  path="/treasury"
                                  element={
                                    <RequirePermission anyOf={["bank_account_read", "voucher_read", "advance_read"]}>
                                      <Treasury />
                                    </RequirePermission>
                                  }
                                />
                                <Route
                                  path="/procurement"
                                  element={
                                    <RequirePermission anyOf={["requisition_read", "purchase_order_read"]}>
                                      <Procurement />
                                    </RequirePermission>
                                  }
                                />
                                <Route path="/grants" element={
                                    <RequirePermission permission="grant_read">
                                      <Grants />
                                    </RequirePermission>
                                  } />
                                <Route
                                  path="/fixed-assets"
                                  element={
                                    <RequirePermission permission="asset_read">
                                      <FixedAssets />
                                    </RequirePermission>
                                  }
                                />
                                <Route path="/reports" element={
                                    <RequirePermission permission="reports_read">
                                      <Reports />
                                    </RequirePermission>
                                  } />
                                {/* Open to every user: profile, password and
                                    2FA tabs; the other tabs check permissions. */}
                                <Route path="/settings" element={<Settings />} />
                                <Route
                                  path="*"
                                  element={<Navigate to="/" replace />}
                                />
                              </Routes>
                            </Suspense>
                          </Layout>
                        </ProtectedRoute>
                      }
                    />
                  </Routes>
                </div>
              </Router>

              {/* Enhanced Toast Notifications */}
              <Toaster
                position="top-right"
                gutter={8}
                containerClassName="z-50"
                toastOptions={{
                  duration: 4000,
                  className:
                    "bg-white dark:bg-gray-800 text-gray-900 dark:text-gray-100 border border-gray-200 dark:border-gray-700 shadow-lg",
                  success: {
                    duration: 3000,
                    iconTheme: {
                      primary: "#10b981",
                      secondary: "#ffffff",
                    },
                  },
                  error: {
                    duration: 5000,
                    iconTheme: {
                      primary: "#ef4444",
                      secondary: "#ffffff",
                    },
                  },
                  loading: {
                    duration: Infinity,
                  },
                }}
              />
            </SecurityProvider>
          </AuthProvider>
        </LanguageProvider>

        {/* React Query DevTools - Only in development */}
        {process.env.NODE_ENV === "development" && (
          <ReactQueryDevtools initialIsOpen={false} position="bottom-right" />
        )}
      </QueryClientProvider>
    </ErrorBoundary>
  );
};

export default App;

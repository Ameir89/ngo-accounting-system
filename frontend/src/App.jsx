// frontend/src/App.jsx - providers, the public pages and the signed-in shell.
import { QueryClientProvider } from "@tanstack/react-query";
import { queryClient } from "./services/queryClient";
import { ReactQueryDevtools } from "@tanstack/react-query-devtools";
import { Suspense, useEffect, useState } from "react";
import { Toaster } from "react-hot-toast";
import { Route, BrowserRouter as Router, Routes } from "react-router";

// Context Providers
import { AuthProvider } from "./contexts/AuthContext";
import { LanguageProvider } from "./contexts/LanguageContext";
import { SecurityProvider } from "./contexts/SecurityContext";

// Layout Components
import ErrorBoundary from "./components/ErrorBoundary";
import Layout from "./components/Layout/Layout";
import LoadingSpinner from "./components/UI/LoadingSpinner";
import { ProtectedRoute } from "./components/Auth/RouteGuards";
import LoginPage from "./pages/Login";
import { ForgotPasswordPage, ResetPasswordPage } from "./pages/PasswordReset";
import { AuthenticatedRoutes } from "./routes";

// The app's QueryClient is shared with non-React code (services/queryClient.js)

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
                              <AuthenticatedRoutes />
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

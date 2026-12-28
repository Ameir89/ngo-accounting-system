// frontend/src/services/api.js - API client (cookie sessions + CSRF)
//
// Authentication lives in httpOnly cookies set by the server
// (access_token_cookie, refresh_token_cookie). JavaScript never sees or
// stores a token. State-changing requests echo the readable CSRF cookie
// (csrf_access_token) in the X-CSRF-TOKEN header (double-submit); the
// refresh call echoes csrf_refresh_token.
import axios from "axios";
import toast from "react-hot-toast";

// -----------------------------
// Cookies, legacy storage and in-memory session state
// -----------------------------
export const CSRF_ACCESS_COOKIE = "csrf_access_token";
export const CSRF_REFRESH_COOKIE = "csrf_refresh_token";
const CSRF_HEADER = "X-CSRF-TOKEN";
const SAFE_METHODS = ["get", "head", "options"];

export const readCookie = (name) => {
  if (typeof document === "undefined" || !document.cookie) return null;
  const prefix = `${name}=`;
  const found = document.cookie
    .split(";")
    .map((part) => part.trim())
    .find((part) => part.startsWith(prefix));
  return found ? decodeURIComponent(found.slice(prefix.length)) : null;
};

// Keys written by older versions of the app (tokens in localStorage). They are
// deleted on startup and never read.
const LEGACY_STORAGE_KEYS = [
  "authToken",
  "refreshToken",
  "tokenExpiry",
  "accessToken",
  "access_token",
  "refresh_token",
  "user",
];

export const clearLegacyAuthStorage = () => {
  [window.localStorage, window.sessionStorage].forEach((storage) => {
    try {
      LEGACY_STORAGE_KEYS.forEach((key) => storage.removeItem(key));
    } catch {
      // storage unavailable (private mode): nothing to clear
    }
  });
};

if (typeof window !== "undefined") {
  clearLegacyAuthStorage();
}

// Only the access token lifetime is tracked, in memory, to refresh it a little
// before it runs out. Nothing here is a secret.
const session = {
  accessExpiresAt: null, // epoch ms
  refreshPromise: null, // single-flight refresh
  authFailureHandled: false,
};
const REFRESH_LEEWAY_MS = 60 * 1000;

export const setAccessExpiry = (expiresInSeconds) => {
  const seconds = Number(expiresInSeconds);
  session.accessExpiresAt =
    Number.isFinite(seconds) && seconds > 0 ? Date.now() + seconds * 1000 : null;
};

const setAccessExpiryAt = (epochSeconds) => {
  const seconds = Number(epochSeconds);
  session.accessExpiresAt =
    Number.isFinite(seconds) && seconds > 0 ? seconds * 1000 : null;
};

const resetSessionState = () => {
  session.accessExpiresAt = null;
  session.refreshPromise = null;
};

// Auth endpoints answer 401 for wrong credentials / codes: never refresh on them.
const AUTH_ENDPOINTS = [
  "/auth/login",
  "/auth/login/2fa",
  "/auth/refresh",
  "/auth/logout",
];
const isAuthEndpoint = (url = "") =>
  AUTH_ENDPOINTS.some((path) => url === path || url.endsWith(path));

// -----------------------------
// Axios Configuration
// -----------------------------
const API_CONFIG = {
  // REACT_APP_API_URL is read at build/start time. Set it in frontend/.env.local
  // (e.g. REACT_APP_API_URL=http://localhost:5000/api/v1) or in the deployment.
  // Never hardcode a server address here.
  development: {
    baseURL: import.meta.env.REACT_APP_API_URL || "http://localhost:5000/api/v1",
    timeout: 30000,
  },
  production: {
    baseURL: import.meta.env.REACT_APP_API_URL || "/api/v1",
    timeout: 30000,
  },
};

const config = API_CONFIG[import.meta.env.MODE] || API_CONFIG.development;

// Create main Axios instance. withCredentials sends the auth cookies.
const api = axios.create({
  ...config,
  withCredentials: true,
  headers: {
    "Content-Type": "application/json",
    Accept: "application/json",
  },
});

// -----------------------------
// Session refresh (single-flight)
// -----------------------------
// Every caller that needs a fresh access cookie awaits the same promise, so
// concurrent 401s trigger one /auth/refresh and are all retried after it.
function refreshSession() {
  if (session.refreshPromise) return session.refreshPromise;

  const csrfRefresh = readCookie(CSRF_REFRESH_COOKIE);
  if (!csrfRefresh) {
    return Promise.reject(new Error("No refresh session"));
  }

  // Plain axios call: it must not go through the interceptors below.
  session.refreshPromise = axios
    .post(`${config.baseURL}/auth/refresh`, null, {
      timeout: 15000,
      withCredentials: true,
      headers: {
        Accept: "application/json",
        [CSRF_HEADER]: csrfRefresh,
      },
    })
    .then((response) => {
      setAccessExpiry(response.data?.expires_in);
      return true;
    })
    .catch((error) => {
      session.accessExpiresAt = null;
      throw error;
    })
    .finally(() => {
      session.refreshPromise = null;
    });

  return session.refreshPromise;
}

// -----------------------------
// Request Interceptor
// -----------------------------
api.interceptors.request.use(
  async (config) => {
    // Proactive refresh shortly before the access cookie expires.
    if (
      !isAuthEndpoint(config.url) &&
      session.accessExpiresAt &&
      Date.now() >= session.accessExpiresAt - REFRESH_LEEWAY_MS
    ) {
      try {
        await refreshSession();
      } catch {
        // The 401 handling below takes over if the cookie really expired.
      }
    }

    // Double-submit CSRF on state-changing requests. Re-read on every send:
    // a refresh replaces the cookie, and retried requests must use the new one.
    const method = (config.method || "get").toLowerCase();
    if (!SAFE_METHODS.includes(method)) {
      const csrf = readCookie(CSRF_ACCESS_COOKIE);
      if (csrf) config.headers[CSRF_HEADER] = csrf;
    }

    config.metadata = {
      requestId: Math.random().toString(36).slice(2, 11),
      startTime: Date.now(),
    };

    if (import.meta.env.MODE === "development") {
      console.log(`🚀 API Request [${config.metadata.requestId}]:`, {
        method: method.toUpperCase(),
        url: config.url,
      });
    }

    return config;
  },
  (error) => {
    console.error("❌ Request interceptor error:", error);
    return Promise.reject(error);
  }
);

// -----------------------------
// Response Interceptor
// -----------------------------
api.interceptors.response.use(
  (response) => {
    if (import.meta.env.MODE === "development") {
      const requestId = response.config.metadata?.requestId;
      const duration = Date.now() - (response.config.metadata?.startTime || 0);
      console.log(`✅ API Response [${requestId}]:`, {
        status: response.status,
        duration: `${duration}ms`,
      });
    }
    return response;
  },
  async (error) => {
    const originalRequest = error.config;

    // Handle network errors
    if (!error.response) {
      console.error("🌐 Network Error:", error.message);
      toast.error("Network error. Please check your connection.");
      return Promise.reject(new Error("Network error"));
    }

    const { status, data } = error.response;

    // Requests flagged authRequest (login, 2FA login, logout) report their
    // own errors and never trigger a refresh.
    if (originalRequest?.authRequest || isAuthEndpoint(originalRequest?.url)) {
      return Promise.reject(error);
    }

    // -----------------------------
    // 401: refresh once, then retry
    // -----------------------------
    if (status === 401 && originalRequest) {
      if (!originalRequest._retry) {
        originalRequest._retry = true;
        try {
          await refreshSession();
        } catch (refreshError) {
          if (!originalRequest.silentAuthFailure) {
            handleAuthFailure("token_refresh_failed");
          }
          return Promise.reject(error);
        }
        return api(originalRequest);
      }
      // Still 401 right after a successful refresh: the session is gone.
      if (!originalRequest.silentAuthFailure) {
        handleAuthFailure("session_invalid");
      }
      return Promise.reject(error);
    }

    // -----------------------------
    // 403 two_factor_setup_required: the role needs 2FA and the user has
    // not set it up. The app shows the (mandatory) setup screen instead of
    // an "insufficient permissions" toast.
    // -----------------------------
    if (status === 403 && data?.code === "two_factor_setup_required") {
      window.dispatchEvent(
        new CustomEvent("auth:2fa-required", { detail: { message: data?.message } })
      );
      return Promise.reject(error);
    }

    // 403 password_change_required (Phase 7): the password was set by an
    // administrator; the app shows the mandatory change screen.
    if (status === 403 && data?.code === "password_change_required") {
      window.dispatchEvent(
        new CustomEvent("auth:password-change-required", { detail: { message: data?.message } })
      );
      return Promise.reject(error);
    }

    // Phase 4: requests sent with { quiet403: true } handle a 403 themselves
    // (organization-wide figures refused to unit-scoped users), so no toast.
    if (!(status === 403 && originalRequest?.quiet403)) {
      handleApiError(status, data, error);
    }
    return Promise.reject(error);
  }
);

// -----------------------------
// Error Handling Functions
// -----------------------------
function handleApiError(status, data, originalError) {
  const message = data?.message || "An error occurred";

  switch (status) {
    case 400:
      toast.error(message || "Invalid request data");
      break;
    case 403:
      toast.error(
        message || "You do not have permission to perform this action"
      );
      break;
    case 404:
      toast.error(message || "Resource not found");
      break;
    case 422:
      handleValidationErrors(data);
      break;
    case 429:
      toast.error(data?.message || "Too many requests. Please try again later.");
      break;
    case 500:
      toast.error(message || "Internal server error. Please try again later.");
      break;
    case 503:
      toast.error("Service temporarily unavailable. Please try again later.");
      break;
    default:
      if (status >= 500) {
        toast.error("Server error. Please try again later.");
      } else if (status >= 400) {
        toast.error(message);
      }
  }

  if (import.meta.env.MODE === "development") {
    console.error(`❌ API Error [${status}]:`, {
      message,
      url: originalError?.config?.url,
      method: originalError?.config?.method?.toUpperCase(),
    });
  }
}

function handleValidationErrors(data) {
  if (data?.errors && typeof data.errors === "object") {
    Object.entries(data.errors).forEach(([field, messages]) => {
      const errorMessages = Array.isArray(messages) ? messages : [messages];
      errorMessages.forEach((msg) => {
        toast.error(`${field}: ${msg}`);
      });
    });
  } else {
    toast.error(data?.message || "Validation failed");
  }
}

// The session could not be refreshed: drop the client-side auth state and let
// the app route to the login page (AuthContext listens for auth:logout).
function handleAuthFailure(reason) {
  if (session.authFailureHandled) return;
  session.authFailureHandled = true;

  logSecurityEvent("AUTH_FAILURE", {
    reason,
    timestamp: new Date().toISOString(),
  });

  resetSessionState();
  toast.error("Your session has expired. Please login again.");

  window.dispatchEvent(
    new CustomEvent("auth:logout", {
      detail: { reason },
    })
  );
}

// Called after a successful sign-in so a later expiry is reported again.
const markSignedIn = (expiresIn) => {
  session.authFailureHandled = false;
  setAccessExpiry(expiresIn);
};

function logSecurityEvent(eventType, details) {
  try {
    const events = JSON.parse(localStorage.getItem("securityEvents") || "[]");
    events.push({
      eventType,
      ...details,
      userAgent: navigator.userAgent.substring(0, 100), // Truncate for storage
    });

    // Keep only last 100 events
    localStorage.setItem("securityEvents", JSON.stringify(events.slice(-100)));
  } catch (error) {
    console.warn("Failed to log security event:", error);
  }
}

// A successful login (password step without 2FA, or the 2FA step) sets the
// cookies and returns { expires_in, user }.
const completeLogin = (response, username) => {
  const { expires_in, user } = response.data || {};
  if (!user) {
    throw new Error("Invalid login response");
  }
  markSignedIn(expires_in);
  logSecurityEvent("LOGIN_SUCCESS", {
    username: username || user.username,
    timestamp: new Date().toISOString(),
  });
  return { user, requires2fa: false };
};

// -----------------------------
// API Service Endpoints
// -----------------------------
export const apiService = {
  // Auth endpoints
  auth: {
    // -> { user, requires2fa: false } or
    //    { requires2fa: true, mfaToken, expiresIn } (2FA on: no cookies yet)
    login: async (credentials) => {
      const response = await api.post("/auth/login", credentials, {
        authRequest: true,
      });
      if (response.data?.requires_2fa) {
        return {
          requires2fa: true,
          mfaToken: response.data.mfa_token,
          expiresIn: response.data.expires_in,
        };
      }
      return completeLogin(response, credentials?.username);
    },

    // { mfa_token, code } or { mfa_token, recovery_code } -> { user }
    loginTwoFactor: async (data) => {
      const response = await api.post("/auth/login/2fa", data, {
        authRequest: true,
      });
      return completeLogin(response);
    },

    logout: async () => {
      try {
        // Clears the httpOnly cookies server-side, even with an expired token.
        await api.post("/auth/logout", null, { authRequest: true });
      } catch (error) {
        console.warn("Logout API call failed:", error);
      }

      logSecurityEvent("LOGOUT", {
        reason: "user_initiated",
        timestamp: new Date().toISOString(),
      });

      resetSessionState();
    },

    refreshSession: () => refreshSession(),
    // silent: used to restore the session on load; no "session expired" toast.
    getMe: ({ silent = false } = {}) =>
      api.get("/auth/me", { silentAuthFailure: silent }).then((response) => {
        const expiresAt = response.data?.session_info?.token_expires_at;
        if (expiresAt) setAccessExpiryAt(expiresAt);
        session.authFailureHandled = false;
        return response;
      }),
    changePassword: (data) => api.put("/auth/change-password", data),
    forgotPassword: (data) => api.post("/auth/forgot-password", data),
    resetPassword: (data) => api.post("/auth/reset-password", data),

    // Two-factor authentication (own account)
    // -> { enabled, enabled_at, required_by_role, setup_pending, recovery_codes_remaining }
    getTwoFactorStatus: () => api.get("/auth/2fa"),
    // -> { secret, otpauth_uri, qr_code (data: URI) }
    setupTwoFactor: () => api.post("/auth/2fa/setup"),
    // { code } -> { message, recovery_codes, ...status }
    enableTwoFactor: (data) => api.post("/auth/2fa/enable", data),
    // { password, code | recovery_code } -> status
    disableTwoFactor: (data) => api.post("/auth/2fa/disable", data),
    // { password, code | recovery_code } -> { recovery_codes, ...status }
    regenerateRecoveryCodes: (data) =>
      api.post("/auth/2fa/recovery-codes", data),
  },

  // Dashboard endpoints
  dashboard: {
    getOverview: (params = {}) => api.get("/dashboard/overview", { params }),
    getFinancialSummary: (params = {}) =>
      api.get("/dashboard/financial-summary", { params }),
    getRevenueChart: (params = {}) =>
      api.get("/dashboard/charts/revenue-trend", { params }),
    getExpenseChart: (params = {}) =>
      api.get("/dashboard/charts/expense-breakdown", { params }),

    // New comprehensive method for dashboard data
    getComprehensiveData: async (params = {}) => {
      try {
        const [overview, financialSummary, revenueChart, expenseChart] =
          await Promise.allSettled([
            api.get("/dashboard/overview", { params, quiet403: true }),
            api.get("/dashboard/financial-summary", { params, quiet403: true }),
            api.get("/dashboard/charts/revenue-trend", { params, quiet403: true }),
            api.get("/dashboard/charts/expense-breakdown", { params, quiet403: true }),
          ]);
        const parts = [overview, financialSummary, revenueChart, expenseChart];

        return {
          // Phase 4: every part refused with 403 (unit data scope)
          forbidden: parts.every(
            (part) =>
              part.status === "rejected" &&
              part.reason?.response?.status === 403
          ),
          overview:
            overview.status === "fulfilled" ? overview.value.data : null,
          financialSummary:
            financialSummary.status === "fulfilled"
              ? financialSummary.value.data
              : null,
          revenueChart:
            revenueChart.status === "fulfilled"
              ? revenueChart.value.data
              : null,
          expenseChart:
            expenseChart.status === "fulfilled"
              ? expenseChart.value.data
              : null,
        };
      } catch (error) {
        console.error("Failed to fetch comprehensive dashboard data:", error);
        throw error;
      }
    },
  },

  // Other endpoints... (keep existing ones)
  journalEntries: {
    getAll: (params = {}) => api.get("/journal-entries", { params }),
    getById: (id) => api.get(`/journal-entries/${id}`),
    create: (data) => api.post("/journal-entries", data),
    update: (id, data) => api.put(`/journal-entries/${id}`, data),
    delete: (id) => api.delete(`/journal-entries/${id}`),
    // Workflow: draft -> submitted -> approved -> posted (reject returns it to draft)
    submit: (id) => api.post(`/journal-entries/${id}/submit`),
    approve: (id, data = {}) =>
      api.post(`/journal-entries/${id}/approve`, data),
    reject: (id, data) => api.post(`/journal-entries/${id}/reject`, data),
    post: (id) => api.post(`/journal-entries/${id}/post`),
    // Posted entries are corrected by a reversing entry ({reason, reversal_date?})
    reverse: (id, data) => api.post(`/journal-entries/${id}/reverse`, data),
  },

  accounts: {
    getAll: (params = {}) => api.get("/accounts", { params }),
    getById: (id) => api.get(`/accounts/${id}`),
    getHierarchy: () => api.get("/accounts/hierarchy"),
    create: (data) => api.post("/accounts", data),
    update: (id, data) => api.put(`/accounts/${id}`, data),
    delete: (id) => api.delete(`/accounts/${id}`),
  },

  // Add other endpoints as needed...
  suppliers: {
    getAll: (params = {}) => api.get("/suppliers", { params }),
    getById: (id) => api.get(`/suppliers/${id}`),
    create: (data) => api.post("/suppliers", data),
    update: (id, data) => api.put(`/suppliers/${id}`, data),
    delete: (id) => api.delete(`/suppliers/${id}`),
    // Purchase orders (lines: description, quantity, unit_price, account_id?, budget_line_id?)
    getPurchaseOrders: (supplierId) =>
      api.get(`/suppliers/${supplierId}/purchase-orders`),
    getPurchaseOrder: (id) => api.get(`/suppliers/purchase-orders/${id}`),
    createPurchaseOrder: (data) => api.post("/suppliers/purchase-orders", data),
    // { status } - approving returns budget_warnings; 403 for the preparer
    updatePurchaseOrderStatus: (id, data) =>
      api.put(`/suppliers/purchase-orders/${id}/status`, data),
    // Supplier invoices: draft -> (approve) pending -> partial -> paid
    getInvoices: (supplierId) => api.get(`/suppliers/${supplierId}/invoices`),
    getInvoice: (id) => api.get(`/suppliers/invoices/${id}`),
    createInvoice: (data) => api.post("/suppliers/invoices", data),
    approveInvoice: (id) => api.post(`/suppliers/invoices/${id}/approve`),
    cancelInvoice: (id) => api.post(`/suppliers/invoices/${id}/cancel`),
    getInvoicePayments: (id) => api.get(`/suppliers/invoices/${id}/payments`),
    // { payment_date, amount, bank_account_id, exchange_rate?, payment_method?, reference_number?, notes? }
    recordPayment: (id, data) =>
      api.post(`/suppliers/invoices/${id}/payments`, data),
    // Accounts payable ledger vs open invoices: { as_of_date? }
    getApReconciliation: (params = {}) =>
      api.get("/suppliers/reconciliation/ap", { params }),
  },

  // Supporting documents (entity_type: journal_entry, supplier_invoice,
  // voucher, advance, purchase_order, bank_statement)
  attachments: {
    getAll: (params) => api.get("/attachments", { params }),
    // FormData: entity_type, entity_id, file, description?
    upload: (formData) =>
      api.post("/attachments", formData, {
        headers: { "Content-Type": "multipart/form-data" },
      }),
    download: (id) =>
      api.get(`/attachments/${id}/download`, { responseType: "blob" }),
    delete: (id) => api.delete(`/attachments/${id}`),
  },

  // Treasury: bank accounts, vouchers, statements/reconciliation, advances
  treasury: {
    getBankAccounts: () => api.get("/treasury/bank-accounts"),
    createBankAccount: (data) => api.post("/treasury/bank-accounts", data),
    updateBankAccount: (id, data) =>
      api.put(`/treasury/bank-accounts/${id}`, data),
    getVouchers: (params = {}) => api.get("/treasury/vouchers", { params }),
    getVoucher: (id) => api.get(`/treasury/vouchers/${id}`),
    createVoucher: (data) => api.post("/treasury/vouchers", data),
    approveVoucher: (id) => api.post(`/treasury/vouchers/${id}/approve`),
    cancelVoucher: (id) => api.post(`/treasury/vouchers/${id}/cancel`),
    getStatements: (bankId) =>
      api.get(`/treasury/bank-accounts/${bankId}/statements`),
    // JSON { statement_date, opening_balance, closing_balance, lines } or
    // FormData with a CSV file and the same fields
    importStatement: (bankId, data) =>
      api.post(
        `/treasury/bank-accounts/${bankId}/statements`,
        data,
        data instanceof FormData
          ? { headers: { "Content-Type": "multipart/form-data" } }
          : undefined
      ),
    getStatement: (id) => api.get(`/treasury/statements/${id}`),
    autoMatch: (id) => api.post(`/treasury/statements/${id}/auto-match`),
    matchLine: (lineId, data) =>
      api.post(`/treasury/statement-lines/${lineId}/match`, data),
    unmatchLine: (lineId) =>
      api.post(`/treasury/statement-lines/${lineId}/unmatch`),
    getReconciliation: (bankId, params = {}) =>
      api.get(`/treasury/bank-accounts/${bankId}/reconciliation`, { params }),
    getAdvances: (params = {}) => api.get("/treasury/advances", { params }),
    getAdvance: (id) => api.get(`/treasury/advances/${id}`),
    createAdvance: (data) => api.post("/treasury/advances", data),
    approveAdvance: (id, data = {}) =>
      api.post(`/treasury/advances/${id}/approve`, data),
    settleAdvance: (id, data) =>
      api.post(`/treasury/advances/${id}/settle`, data),
    refundAdvance: (id, data) =>
      api.post(`/treasury/advances/${id}/refund`, data),
  },

  grants: {
    getAll: (params = {}) => api.get("/grants", { params }),
    getById: (id) => api.get(`/grants/${id}`),
    getUtilization: (id) => api.get(`/grants/${id}/utilization`),
    getSummary: () => api.get("/grants/summary"),
    create: (data) => api.post("/grants", data),
    update: (id, data) => api.put(`/grants/${id}`, data),
    delete: (id) => api.delete(`/grants/${id}`),
  },

  // ---- Phase 4: grants and projects (G22 grant management) ----
  grantManagement: {
    getTerms: (grantId) => api.get(`/grants/${grantId}/terms`),
    updateTerms: (grantId, data) => api.put(`/grants/${grantId}/terms`, data),
    getTranches: (grantId) => api.get(`/grants/${grantId}/tranches`),
    createTranche: (grantId, data) =>
      api.post(`/grants/${grantId}/tranches`, data),
    updateTranche: (trancheId, data) =>
      api.put(`/grants/tranches/${trancheId}`, data),
    cancelTranche: (trancheId) =>
      api.post(`/grants/tranches/${trancheId}/cancel`),
    receiveTranche: (trancheId, data) =>
      api.post(`/grants/tranches/${trancheId}/receive`, data),
    recognize: (grantId, data = {}) =>
      api.post(`/grants/${grantId}/recognize`, data),
    getCategories: (grantId) => api.get(`/grants/${grantId}/categories`),
    createCategory: (grantId, data) =>
      api.post(`/grants/${grantId}/categories`, data),
    updateCategory: (categoryId, data) =>
      api.put(`/grants/categories/${categoryId}`, data),
    deleteCategory: (categoryId) =>
      api.delete(`/grants/categories/${categoryId}`),
    getRules: (grantId) => api.get(`/grants/${grantId}/rules`),
    createRule: (grantId, data) => api.post(`/grants/${grantId}/rules`, data),
    getDonorRules: (params = {}) => api.get("/grants/donor-rules", { params }),
    createDonorRule: (data) => api.post("/grants/donor-rules", data),
    updateRule: (ruleId, data) => api.put(`/grants/rules/${ruleId}`, data),
    deactivateRule: (ruleId) => api.delete(`/grants/rules/${ruleId}`),
    release: (grantId, data = {}) =>
      api.post(`/grants/${grantId}/release`, data),
    releaseAll: (data = {}) => api.post("/grants/release", data),
    getFinancialReport: (grantId, params = {}) =>
      api.get(`/grants/${grantId}/financial-report`, { params }),
    // CSV download of the donor report (blob, through the authenticated client)
    downloadFinancialReport: (grantId, params = {}) =>
      api.get(`/grants/${grantId}/financial-report`, {
        params: { ...params, format: "csv" },
        responseType: "blob",
      }),
    getCloseoutPreview: (grantId, params = {}) =>
      api.get(`/grants/${grantId}/closeout-preview`, { params }),
    closeout: (grantId, data) => api.post(`/grants/${grantId}/closeout`, data),
  },

  // ---- Phase 4: grants and projects (G23 project management / MEL) ----
  projectManagement: {
    setLifecycle: (projectId, data) =>
      api.put(`/projects/${projectId}/lifecycle`, data),
    getClosureCheck: (projectId) =>
      api.get(`/projects/${projectId}/closure-check`),
    close: (projectId, data = {}) =>
      api.post(`/projects/${projectId}/close`, data),
    reopen: (projectId, data) => api.post(`/projects/${projectId}/reopen`, data),
    getMilestones: (projectId) => api.get(`/projects/${projectId}/milestones`),
    createMilestone: (projectId, data) =>
      api.post(`/projects/${projectId}/milestones`, data),
    updateMilestone: (milestoneId, data) =>
      api.put(`/projects/milestones/${milestoneId}`, data),
    deleteMilestone: (milestoneId) =>
      api.delete(`/projects/milestones/${milestoneId}`),
    getLogframe: (projectId) => api.get(`/projects/${projectId}/logframe`),
    createLogframeItem: (projectId, data) =>
      api.post(`/projects/${projectId}/logframe`, data),
    updateLogframeItem: (itemId, data) =>
      api.put(`/projects/logframe/${itemId}`, data),
    deleteLogframeItem: (itemId) => api.delete(`/projects/logframe/${itemId}`),
    getIndicators: (projectId) => api.get(`/projects/${projectId}/indicators`),
    createIndicator: (projectId, data) =>
      api.post(`/projects/${projectId}/indicators`, data),
    updateIndicator: (indicatorId, data) =>
      api.put(`/projects/indicators/${indicatorId}`, data),
    addMeasurement: (indicatorId, data) =>
      api.post(`/projects/indicators/${indicatorId}/measurements`, data),
    deleteMeasurement: (measurementId) =>
      api.delete(`/projects/measurements/${measurementId}`),
    getProgress: (projectId) => api.get(`/projects/${projectId}/progress`),
    getFunding: (projectId) => api.get(`/projects/${projectId}/funding`),
    getFinalReport: (projectId) => api.get(`/projects/${projectId}/final-report`),
  },
  // ---- end Phase 4: grants and projects ----

  fixedAssets: {
    getAll: (params = {}) => api.get("/assets", { params }),
    getById: (id) => api.get(`/assets/${id}`),
    getDepreciation: (id) => api.get(`/assets/${id}/depreciation`),
    getSummary: () => api.get("/assets/summary"),
    create: (data) => api.post("/assets", data),
    update: (id, data) => api.put(`/assets/${id}`, data),
    delete: (id) => api.delete(`/assets/${id}`),
    // Monthly depreciation into the ledger (G21). period = 'YYYY-MM';
    // omitted = last month.
    previewDepreciation: (period) =>
      api.get("/assets/depreciation/preview", { params: period ? { period } : {} }),
    runDepreciation: (data) => api.post("/assets/depreciation/run", data),
    discardDepreciationEntry: (entryId) =>
      api.delete(`/assets/depreciation/entries/${entryId}`),
  },

  costCenters: {
    getAll: (params = {}) => api.get("/cost-centers", { params }),
    getById: (id) => api.get(`/cost-centers/${id}`),
    create: (data) => api.post("/cost-centers", data),
    update: (id, data) => api.put(`/cost-centers/${id}`, data),
    delete: (id) => api.delete(`/cost-centers/${id}`),
  },

  projects: {
    getAll: (params = {}) => api.get("/projects", { params }),
    getById: (id) => api.get(`/projects/${id}`),
    getExpenses: (id, params = {}) =>
      api.get(`/projects/${id}/expenses`, { params }),
    create: (data) => api.post("/projects", data),
    update: (id, data) => api.put(`/projects/${id}`, data),
    delete: (id) => api.delete(`/projects/${id}`),
    // Project activities (line dimension): { code, name } / { name?, is_active? }
    getActivities: (id) => api.get(`/projects/${id}/activities`),
    createActivity: (id, data) => api.post(`/projects/${id}/activities`, data),
    updateActivity: (activityId, data) =>
      api.put(`/projects/activities/${activityId}`, data),
  },

  budgets: {
    getAll: (params = {}) => api.get("/budgets", { params }),
    getById: (id) => api.get(`/budgets/${id}`),
    getLines: (budgetId) => api.get(`/budgets/${budgetId}/lines`),
    getVarianceAnalysis: (budgetId) =>
      api.get(`/budgets/${budgetId}/variance-analysis`),
    create: (data) => api.post("/budgets", data),
    update: (id, data) => api.put(`/budgets/${id}`, data),
    delete: (id) => api.delete(`/budgets/${id}`),
    // Workflow: draft -> submitted -> approved (reject returns it to draft)
    submit: (id) => api.post(`/budgets/${id}/submit`),
    approve: (id, data = {}) => api.post(`/budgets/${id}/approve`, data),
    reject: (id, data) => api.post(`/budgets/${id}/reject`, data),
    // Budget control on approved budgets
    getAvailability: (id) => api.get(`/budgets/${id}/availability`),
    // { from_line_id, to_line_id, amount, reason }
    createTransfer: (id, data) => api.post(`/budgets/${id}/transfers`, data),
    getRevisions: (id) => api.get(`/budgets/${id}/revisions`),
    // { reason, lines: [{ line_id, budgeted_amount } | { account_id, cost_center_id?, budgeted_amount }] }
    proposeRevision: (id, data) => api.post(`/budgets/${id}/revisions`, data),
    approveRevision: (revisionId, data = {}) =>
      api.post(`/budgets/revisions/${revisionId}/approve`, data),
    rejectRevision: (revisionId, data) =>
      api.post(`/budgets/revisions/${revisionId}/reject`, data),
  },

  reports: {
    trialBalance: (params = {}) =>
      api.get("/reports/trial-balance", { params }),
    balanceSheet: (params = {}) =>
      api.get("/reports/balance-sheet", { params }),
    incomeStatement: (params = {}) =>
      api.get("/reports/income-statement", { params }),
    cashFlow: (params = {}) => api.get("/reports/cash-flow", { params }),
    grantUtilization: (params = {}) =>
      api.get("/reports/grant-utilization", { params }),
    projectFinancialSummary: (params = {}) =>
      api.get("/reports/project-financial-summary", { params }),
    budgetComparison: (params = {}) =>
      api.get("/reports/budget-comparison", { params }),
  },

  donors: {
    getAll: (params = {}) => api.get("/donors", { params }),
    create: (data) => api.post("/donors", data),
    update: (id, data) => api.put(`/donors/${id}`, data),
    delete: (id) => api.delete(`/donors/${id}`),
  },

  currencies: {
    getAll: (params = {}) => api.get("/currencies", { params }),
    // FX revaluation of foreign balances: { as_of_date, rates?, dry_run? }
    revalue: (data) => api.post("/currencies/revaluation", data),
  },

  // Fiscal years and accounting periods (monthly periods per year)
  fiscalYears: {
    getAll: () => api.get("/fiscal-years"),
    getById: (id) => api.get(`/fiscal-years/${id}`),
    create: (data) => api.post("/fiscal-years", data),
    getClosingPreview: (id) => api.get(`/fiscal-years/${id}/closing-preview`),
    close: (id) => api.post(`/fiscal-years/${id}/close`),
    closePeriod: (periodId) =>
      api.post(`/fiscal-years/periods/${periodId}/close`),
    reopenPeriod: (periodId) =>
      api.post(`/fiscal-years/periods/${periodId}/reopen`),
    lockPeriod: (periodId) =>
      api.post(`/fiscal-years/periods/${periodId}/lock`),
  },

  users: {
    getAll: (params = {}) => api.get("/users", { params }),
    getById: (id) => api.get(`/users/${id}`),
    create: (data) => api.post("/users", data),
    update: (id, data) => api.put(`/users/${id}`, data),
    resetPassword: (id, data = {}) =>
      api.post(`/users/${id}/reset-password`, data),
    getActivity: (id, params = {}) =>
      api.get(`/users/${id}/activity`, { params }),
    getRoles: () => api.get("/users/roles"),
    createRole: (data) => api.post("/users/roles", data),
    updateRole: (id, data) => api.put(`/users/roles/${id}`, data),
    // { required: bool } -> { id, name, require_two_factor, users_without_two_factor }
    setRoleTwoFactor: (id, data) =>
      api.put(`/users/roles/${id}/two-factor`, data),
    // Turns the user's 2FA off and ends their sessions
    resetTwoFactor: (id) => api.post(`/users/${id}/two-factor/reset`),
    // Clears the failed logins that locked the account
    unlock: (id) => api.post(`/users/${id}/unlock`),
  },

  organization: {
    getSettings: () => api.get("/organization/settings"),
    updateSettings: (data) => api.put("/organization/settings", data),
    getSystemHealth: () => api.get("/organization/system-health"),
  },

  audit: {
    getAll: (params = {}) => api.get("/audit/logs", { params }),
    getById: (id) => api.get(`/audit/logs/${id}`),
    getAnalytics: (params = {}) => api.get("/audit/analytics", { params }),
    export: (params = {}) =>
      api.get("/audit/export", { params, responseType: "blob" }),
  },

  dataExchange: {
    backupDatabase: () => api.post("/data-exchange/backup/database"),
    exportTrialBalance: (params = {}) =>
      api.get("/data-exchange/export/trial-balance", {
        params,
        responseType: "blob",
      }),
    exportFinancialStatements: (params = {}) =>
      api.get("/data-exchange/export/financial-statements", {
        params,
        responseType: "blob",
      }),
    // Phase 6 parallel run: legacy trial balance vs this system (multipart form)
    compareParallelRun: (formData, asExcel = false) =>
      api.post("/data-exchange/parallel-run/compare", formData, {
        headers: { "Content-Type": "multipart/form-data" },
        ...(asExcel ? { responseType: "blob" } : {}),
      }),
  },

  // ---- Phase 4: procurement and governance (G24 procurement) ----
  procurement: {
    getThresholds: () => api.get("/procurement/thresholds"),
    createThreshold: (data) => api.post("/procurement/thresholds", data),
    updateThreshold: (id, data) =>
      api.put(`/procurement/thresholds/${id}`, data),
    getRequisitions: (params = {}) =>
      api.get("/procurement/requisitions", { params }),
    getRequisition: (id) => api.get(`/procurement/requisitions/${id}`),
    createRequisition: (data) => api.post("/procurement/requisitions", data),
    updateRequisition: (id, data) =>
      api.put(`/procurement/requisitions/${id}`, data),
    deleteRequisition: (id) => api.delete(`/procurement/requisitions/${id}`),
    submitRequisition: (id) =>
      api.post(`/procurement/requisitions/${id}/submit`),
    approveRequisition: (id, data = {}) =>
      api.post(`/procurement/requisitions/${id}/approve`, data),
    rejectRequisition: (id, data) =>
      api.post(`/procurement/requisitions/${id}/reject`, data),
    cancelRequisition: (id, data = {}) =>
      api.post(`/procurement/requisitions/${id}/cancel`, data),
    // { closing_date? } -> RFQ
    createRfq: (id, data = {}) =>
      api.post(`/procurement/requisitions/${id}/rfq`, data),
    // { supplier_id, unit_prices? } (only when the threshold allows 1 quotation)
    directPurchaseOrder: (id, data) =>
      api.post(`/procurement/requisitions/${id}/purchase-order`, data),
    getRequisitionThreshold: (id) =>
      api.get(`/procurement/requisitions/${id}/threshold`),
    getRfqs: (params = {}) => api.get("/procurement/rfqs", { params }),
    getRfq: (id) => api.get(`/procurement/rfqs/${id}`),
    addQuotation: (id, data) =>
      api.post(`/procurement/rfqs/${id}/quotations`, data),
    getComparison: (id) => api.get(`/procurement/rfqs/${id}/comparison`),
    // { quotation_id, justification? } -> { rfq, purchase_order }
    awardRfq: (id, data) => api.post(`/procurement/rfqs/${id}/award`, data),
    cancelRfq: (id) => api.post(`/procurement/rfqs/${id}/cancel`),
    getPurchaseOrders: (params = {}) =>
      api.get("/procurement/purchase-orders", { params }),
    getReceipts: (poId) =>
      api.get(`/procurement/purchase-orders/${poId}/receipts`),
    // { receipt_date?, notes?, lines: [{ po_line_id, quantity_received, quantity_accepted }] }
    createReceipt: (poId, data) =>
      api.post(`/procurement/purchase-orders/${poId}/receipts`, data),
    getMatching: (poId) =>
      api.get(`/procurement/purchase-orders/${poId}/matching`),
  },

  // ---- Phase 4: procurement and governance (G25 governance) ----
  governance: {
    getOrgUnits: () => api.get("/governance/org-units"),
    createOrgUnit: (data) => api.post("/governance/org-units", data),
    updateOrgUnit: (id, data) => api.put(`/governance/org-units/${id}`, data),
    // { org_unit_id, data_scope: 'all' | 'unit' }
    setUserScope: (userId, data) =>
      api.put(`/governance/users/${userId}/scope`, data),
    setProjectOrgUnit: (projectId, data) =>
      api.put(`/governance/projects/${projectId}/org-unit`, data),
    getApprovalRules: (params = {}) =>
      api.get("/governance/approval-rules", { params }),
    createApprovalRule: (data) => api.post("/governance/approval-rules", data),
    updateApprovalRule: (id, data) =>
      api.put(`/governance/approval-rules/${id}`, data),
    deactivateApprovalRule: (id) =>
      api.delete(`/governance/approval-rules/${id}`),
    getDelegations: () => api.get("/governance/delegations"),
    createDelegation: (data) => api.post("/governance/delegations", data),
    revokeDelegation: (id) =>
      api.post(`/governance/delegations/${id}/revoke`),
    getMyAuthority: () => api.get("/governance/my-authority"),
  },
  // ---- end Phase 4: procurement and governance ----

  health: {
    check: () => api.get("/health"),
  },
};

// -----------------------------
// Utility Functions & Exports
// -----------------------------
// Session helpers for the auth layer. There are no token getters: the tokens
// are httpOnly cookies that JavaScript cannot read.
export const sessionUtils = {
  refreshSession: () => refreshSession(),
  hasRefreshCookie: () => !!readCookie(CSRF_REFRESH_COOKIE),
  clearSessionState: () => resetSessionState(),
  getAccessExpiry: () => session.accessExpiresAt,
};

export default api;

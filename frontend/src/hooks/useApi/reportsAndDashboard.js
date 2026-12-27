// frontend/src/hooks/useApi/reportsAndDashboard.js - Dashboard and reports hooks
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiService } from "../../services/api";
import { createOptimisticUpdate, handleMutationError } from "./core";

// ===== DASHBOARD HOOKS =====
export const useDashboardData = (params = {}) => {
  return useQuery({
    queryKey: ["dashboard", "overview", params],
    queryFn: () => apiService.dashboard.getOverview(params),
    select: (data) => data.data,
    staleTime: 2 * 60 * 1000,
    retry: 2,
    retryDelay: 1000,
  });
};

export const useDashboardOverview = (params = {}) => {
  return useQuery({
    queryKey: ["dashboard", "overview", params],
    queryFn: () => apiService.dashboard.getOverview(params),
    select: (data) => data.data,
    staleTime: 2 * 60 * 1000,
  });
};

export const useDashboardFinancialSummary = (params = {}) => {
  return useQuery({
    queryKey: ["dashboard", "financial-summary", params],
    queryFn: () => apiService.dashboard.getFinancialSummary(params),
    select: (data) => data.data,
    staleTime: 2 * 60 * 1000,
  });
};

export const useDashboardCharts = (params = {}) => {
  return useQuery({
    queryKey: ["dashboard", "charts", params],
    queryFn: async () => {
      const [revenueChart, expenseChart] = await Promise.allSettled([
        apiService.dashboard.getRevenueChart(params),
        apiService.dashboard.getExpenseChart(params),
      ]);

      return {
        revenueChart:
          revenueChart.status === "fulfilled" ? revenueChart.value.data : null,
        expenseChart:
          expenseChart.status === "fulfilled" ? expenseChart.value.data : null,
      };
    },
    staleTime: 5 * 60 * 1000,
  });
};

// Returns { overview, financialSummary, revenueChart, expenseChart }; a part
// is null when its endpoint failed (the api.js interceptor reports the error).
export const useComprehensiveDashboard = (params = {}, options = {}) => {
  return useQuery({
    queryKey: ["dashboard", "comprehensive", params],
    queryFn: () => apiService.dashboard.getComprehensiveData(params),
    staleTime: 2 * 60 * 1000,
    refetchInterval: 5 * 60 * 1000,
    refetchIntervalInBackground: false,
    retry: 1,
    ...options,
  });
};

// ===== REPORTS HOOKS =====
export const useTrialBalance = (params = {}) => {
  return useQuery({
    queryKey: ["reports", "trial-balance", params],
    queryFn: () => apiService.reports.trialBalance(params),
    select: (data) => data.data,
    enabled: false, // Only run when explicitly requested
    staleTime: 0, // Always fresh for reports
  });
};

export const useBalanceSheet = (params = {}) => {
  return useQuery({
    queryKey: ["reports", "balance-sheet", params],
    queryFn: () => apiService.reports.balanceSheet(params),
    select: (data) => data.data,
    enabled: false,
    staleTime: 0,
  });
};

export const useIncomeStatement = (params = {}) => {
  return useQuery({
    queryKey: ["reports", "income-statement", params],
    queryFn: () => apiService.reports.incomeStatement(params),
    select: (data) => data.data,
    enabled: false,
    staleTime: 0,
  });
};

export const useCashFlow = (params = {}) => {
  return useQuery({
    queryKey: ["reports", "cash-flow", params],
    queryFn: () => apiService.reports.cashFlow(params),
    select: (data) => data.data,
    enabled: false,
    staleTime: 0,
  });
};

// Report id (as used by pages/Reports.jsx) -> backend call
const REPORT_FETCHERS = {
  "trial-balance": apiService.reports.trialBalance,
  "balance-sheet": apiService.reports.balanceSheet,
  "income-statement": apiService.reports.incomeStatement,
  "cash-flow": apiService.reports.cashFlow,
  "grant-utilization": apiService.reports.grantUtilization,
  "project-financial-summary": apiService.reports.projectFinancialSummary,
  "budget-comparison": apiService.reports.budgetComparison,
};

// Drop empty params so the backend applies its own defaults.
const cleanParams = (params = {}) =>
  Object.fromEntries(
    Object.entries(params).filter(
      ([, value]) => value !== "" && value !== null && value !== undefined
    )
  );

/**
 * Generate a report on demand: mutate({ reportType, params }) resolves with
 * the report JSON. HTTP errors are toasted by the api.js interceptor.
 */
export const useGenerateReport = () => {
  return useMutation({
    mutationFn: async ({ reportType, params }) => {
      const fetcher = REPORT_FETCHERS[reportType];
      if (!fetcher) throw new Error(`Unknown report: ${reportType}`);
      const response = await fetcher(cleanParams(params));
      return response.data;
    },
    onError: (error) => console.error("Report generation failed:", error),
  });
};

const downloadBlob = (blob, filename) => {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
};

const EXPORT_EXTENSIONS = { excel: "xlsx", csv: "csv", pdf: "pdf" };

/**
 * Download a report file from /data-exchange/export/*.
 * mutate({ kind: 'trial-balance' | 'financial-statements', format, params })
 */
export const useExportReport = () => {
  return useMutation({
    mutationFn: async ({ kind, format, params }) => {
      const query = cleanParams({ ...params, format });
      const response =
        kind === "trial-balance"
          ? await apiService.dataExchange.exportTrialBalance(query)
          : await apiService.dataExchange.exportFinancialStatements(query);
      const stamp = Object.values(cleanParams(params)).join("_") || "export";
      const filename = `${kind.replace("-", "_")}_${stamp}.${
        EXPORT_EXTENSIONS[format] || format
      }`;
      downloadBlob(response.data, filename);
      return filename;
    },
    onError: (error) => console.error("Report export failed:", error),
  });
};

/**
 * Parallel run (Phase 6): reconcile a legacy trial balance with this system's.
 * mutate({ legacyFile, mappingFile, asOfDate, tolerance, excel })
 * -> the reconciliation JSON, or downloads the Excel workbook when excel is true.
 */
export const useParallelRunCompare = () => {
  return useMutation({
    mutationFn: async ({ legacyFile, mappingFile, asOfDate, tolerance, excel }) => {
      const form = new FormData();
      form.append("legacy_file", legacyFile);
      if (mappingFile) form.append("mapping_file", mappingFile);
      form.append("as_of_date", asOfDate);
      if (tolerance) form.append("tolerance", tolerance);
      if (excel) form.append("format", "excel");
      const response = await apiService.dataExchange.compareParallelRun(form, excel);
      if (excel) {
        downloadBlob(response.data, `parallel_run_${asOfDate.replace(/-/g, "")}.xlsx`);
        return null;
      }
      return response.data;
    },
  });
};

// Selector options for report filters; only fetched when the user may read them.
export const useReportProjects = (enabled = true) => {
  return useQuery({
    queryKey: ["projects", { per_page: 200, is_active: true }],
    queryFn: () => apiService.projects.getAll({ per_page: 200, is_active: true }),
    select: (data) => data.data?.projects || [],
    enabled,
    staleTime: 5 * 60 * 1000,
  });
};

export const useReportBudgets = (enabled = true) => {
  return useQuery({
    queryKey: ["budgets", { per_page: 200 }],
    queryFn: () => apiService.budgets.getAll({ per_page: 200 }),
    select: (data) => data.data?.budgets || [],
    enabled,
    staleTime: 5 * 60 * 1000,
  });
};

// ===== UTILITY HOOKS =====
export const useApiHealth = () => {
  return useQuery({
    queryKey: ["api", "health"],
    queryFn: () => apiService.health.check(),
    select: (data) => data.data,
    refetchInterval: 30000, // Check every 30 seconds
    refetchIntervalInBackground: false,
    retry: 1,
  });
};

export const useAdvancedApi = () => {
  const queryClient = useQueryClient();

  const useAdvancedQuery = (key, queryFn, options = {}) => {
    return useQuery({
      queryKey: key,
      queryFn,
      staleTime: 5 * 60 * 1000,
      gcTime: 10 * 60 * 1000,
      retry: (failureCount, error) => {
        if (error.response?.status >= 400 && error.response?.status < 500) {
          return false;
        }
        return failureCount < 3;
      },
      retryDelay: (attemptIndex) => Math.min(1000 * 2 ** attemptIndex, 30000),
      ...options,
    });
  };

  const useOptimisticMutation = (mutationFn, options = {}) => {
    return useMutation({
      mutationFn,
      ...createOptimisticUpdate(options.queryKey, options.optimisticUpdate),
      onSuccess: (data, variables, context) => {
        if (options.onSuccess) {
          options.onSuccess(data, variables, context);
        }
      },
      onError: (error, variables, context) => {
        if (options.onError) {
          options.onError(error, variables, context);
        } else {
          handleMutationError(error, "Operation failed");
        }
      },
    });
  };

  return {
    useAdvancedQuery,
    useOptimisticMutation,
  };
};

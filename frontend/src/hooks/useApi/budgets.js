import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import toast from "react-hot-toast";
import { apiService } from "../../services/api";
import { defaultQueryOptions } from "./core";

// HTTP errors are already reported by the api.js interceptor, so the
// mutations below only log them (no second toast).
const logError = (label) => (error) => console.error(label, error);

// Every budget mutation refreshes the budget lists/details and the dashboard.
const useBudgetMutation = (mutationFn, successMessage, errorLabel) => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: (response) => {
      queryClient.invalidateQueries({ queryKey: ["budgets"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      toast.success(response?.data?.message || successMessage);
      return response.data;
    },
    onError: logError(errorLabel),
  });
};

// ===== BUDGETS HOOKS =====
export const useBudgets = (params = {}) => {
  return useQuery({
    queryKey: ["budgets", params],
    queryFn: () => apiService.budgets.getAll(params),
    select: (data) => data.data,
    keepPreviousData: true,
    ...defaultQueryOptions,
  });
};

export const useBudget = (id) => {
  return useQuery({
    queryKey: ["budgets", id],
    queryFn: () => apiService.budgets.getById(id),
    select: (data) => data.data,
    enabled: !!id,
    ...defaultQueryOptions,
  });
};

export const useCreateBudget = () =>
  useBudgetMutation(
    (data) => apiService.budgets.create(data),
    "Budget created successfully",
    "Create budget failed:"
  );

export const useUpdateBudget = () =>
  useBudgetMutation(
    ({ id, data }) => apiService.budgets.update(id, data),
    "Budget updated successfully",
    "Update budget failed:"
  );

export const useDeleteBudget = () =>
  useBudgetMutation(
    (id) => apiService.budgets.delete(id),
    "Budget deleted successfully",
    "Delete budget failed:"
  );

export const useSubmitBudget = () =>
  useBudgetMutation(
    (id) => apiService.budgets.submit(id),
    "Budget submitted for approval",
    "Submit budget failed:"
  );

// Accepts either an id or { id, notes }
export const useApproveBudget = () =>
  useBudgetMutation(
    (arg) => {
      const { id, notes } = typeof arg === "object" ? arg : { id: arg };
      return apiService.budgets.approve(id, notes ? { notes } : {});
    },
    "Budget approved",
    "Approve budget failed:"
  );

export const useRejectBudget = () =>
  useBudgetMutation(
    ({ id, reason }) => apiService.budgets.reject(id, { reason }),
    "Budget returned to draft",
    "Reject budget failed:"
  );

export const useBudgetLines = (budgetId) => {
  return useQuery({
    queryKey: ["budgets", budgetId, "lines"],
    queryFn: () => apiService.budgets.getLines(budgetId),
    select: (data) => data.data,
    enabled: !!budgetId,
    ...defaultQueryOptions,
  });
};

export const useBudgetVarianceAnalysis = (budgetId) => {
  return useQuery({
    queryKey: ["budgets", budgetId, "variance"],
    queryFn: () => apiService.budgets.getVarianceAnalysis(budgetId),
    select: (data) => data.data,
    enabled: !!budgetId,
    staleTime: 2 * 60 * 1000,
  });
};

// ===== BUDGET CONTROL (approved budgets) =====
// GET /budgets/<id>/availability ->
//   { version, status, control_mode, lines: [{ budget_line_id?, id, account_code,
//     account_name, budgeted, actual, committed, available }], totals }
export const useBudgetAvailability = (budgetId, options = {}) =>
  useQuery({
    queryKey: ["budgets", budgetId, "availability"],
    queryFn: () => apiService.budgets.getAvailability(budgetId),
    select: (data) => data.data,
    enabled: !!budgetId,
    ...defaultQueryOptions,
    staleTime: 30 * 1000,
    ...options,
  });

// GET /budgets/<id>/revisions -> { revisions, transfers }
export const useBudgetRevisions = (budgetId, options = {}) =>
  useQuery({
    queryKey: ["budgets", budgetId, "revisions"],
    queryFn: () => apiService.budgets.getRevisions(budgetId),
    select: (data) => data.data,
    enabled: !!budgetId,
    ...defaultQueryOptions,
    staleTime: 30 * 1000,
    ...options,
  });

// { id, from_line_id, to_line_id, amount, reason } (409 when the source line
// has no free budget)
export const useBudgetTransfer = () =>
  useBudgetMutation(
    ({ id, ...data }) => apiService.budgets.createTransfer(id, data),
    "Budget transferred between lines",
    "Budget transfer failed:"
  );

// { id, reason, lines }
export const useProposeBudgetRevision = () =>
  useBudgetMutation(
    ({ id, ...data }) => apiService.budgets.proposeRevision(id, data),
    "Budget revision submitted for review",
    "Propose revision failed:"
  );

// { revisionId, notes? } - 403 for the proposer
export const useApproveBudgetRevision = () =>
  useBudgetMutation(
    ({ revisionId, notes }) =>
      apiService.budgets.approveRevision(revisionId, notes ? { notes } : {}),
    "Budget revision approved",
    "Approve revision failed:"
  );

// { revisionId, reason }
export const useRejectBudgetRevision = () =>
  useBudgetMutation(
    ({ revisionId, reason }) =>
      apiService.budgets.rejectRevision(revisionId, { reason }),
    "Budget revision rejected",
    "Reject revision failed:"
  );

// Lines of APPROVED budgets, for the budget-line selector of document lines
// (journal, invoice, voucher, settlement). Each line carries its budget's
// name, project and period so the selector can filter and label it.
export const useApprovedBudgetLines = (options = {}) => {
  const enabled = options.enabled !== false;
  const budgetsQuery = useQuery({
    queryKey: ["budgets", { status: "approved", per_page: 100 }],
    queryFn: () => apiService.budgets.getAll({ status: "approved", per_page: 100 }),
    select: (data) => data.data?.budgets || [],
    enabled,
    ...defaultQueryOptions,
  });
  const budgets = budgetsQuery.data || [];
  const lineQueries = useQueries({
    queries: budgets.map((budget) => ({
      queryKey: ["budgets", budget.id, "lines"],
      queryFn: () => apiService.budgets.getLines(budget.id),
      select: (data) => data.data,
      enabled,
      ...defaultQueryOptions,
    })),
  });
  const lines = [];
  lineQueries.forEach((query, index) => {
    const budget = budgets[index];
    (query.data?.budget_lines || []).forEach((line) =>
      lines.push({
        ...line,
        budget_id: budget.id,
        budget_name: budget.name,
        budget_project_id: budget.project_id,
        budget_start: budget.start_date,
        budget_end: budget.end_date,
      })
    );
  });
  return {
    lines,
    isLoading: budgetsQuery.isLoading || lineQueries.some((q) => q.isLoading),
  };
};

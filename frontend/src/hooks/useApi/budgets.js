import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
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

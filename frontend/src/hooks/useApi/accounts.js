import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import toast from "react-hot-toast";
import { apiService } from "../../services/api";
import { defaultQueryOptions } from "./core";

// ===== ACCOUNTS HOOKS =====
// Backend filters: page, per_page, type (asset|liability|equity|revenue|expense), search.
// Response: { accounts, total, pages, current_page }.
export const useAccounts = (params = {}) => {
  return useQuery({
    queryKey: ["accounts", params],
    queryFn: () => apiService.accounts.getAll(params),
    select: (data) => data.data,
    keepPreviousData: true,
    ...defaultQueryOptions,
  });
};

export const useAccount = (id) => {
  return useQuery({
    queryKey: ["accounts", "detail", id],
    queryFn: () => apiService.accounts.getById(id),
    select: (data) => data.data,
    enabled: !!id,
    staleTime: 10 * 60 * 1000,
  });
};

export const useAccountsHierarchy = () => {
  return useQuery({
    queryKey: ["accounts", "hierarchy"],
    queryFn: () => apiService.accounts.getHierarchy(),
    select: (data) => data.data,
    staleTime: 15 * 60 * 1000,
  });
};

// HTTP errors are already toasted by the api.js interceptor, so the mutations
// below only log them (no second toast).
const useAccountMutation = (mutationFn, successMessage, errorLabel) => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: (response) => {
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      toast.success(response?.data?.message || successMessage);
      return response.data;
    },
    onError: (error) => console.error(errorLabel, error),
  });
};

export const useCreateAccount = () =>
  useAccountMutation(
    (data) => apiService.accounts.create(data),
    "Account created successfully",
    "Failed to create account"
  );

// The backend only updates name, name_ar, description and is_active.
export const useUpdateAccount = () =>
  useAccountMutation(
    ({ id, data }) => apiService.accounts.update(id, data),
    "Account updated successfully",
    "Failed to update account"
  );

// Soft delete (deactivates); refused for accounts with children or journal lines.
export const useDeleteAccount = () =>
  useAccountMutation(
    (id) => apiService.accounts.delete(id),
    "Account deleted successfully",
    "Failed to delete account"
  );

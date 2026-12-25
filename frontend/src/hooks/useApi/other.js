import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import toast from "react-hot-toast";
import { apiService } from "../../services/api";
import { defaultQueryOptions } from "./core";

// HTTP errors are already toasted by the axios interceptor in services/api.js,
// so these mutations only report success.
const useInvalidatingMutation = (mutationFn, queryKeys, successMessage) => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: (response) => {
      queryKeys.forEach((queryKey) =>
        queryClient.invalidateQueries({ queryKey })
      );
      toast.success(response?.data?.message || successMessage);
      return response?.data;
    },
  });
};

// ===== SUPPLIERS HOOKS =====
export const useSuppliers = (params = {}) => {
  return useQuery({
    queryKey: ["suppliers", params],
    queryFn: () => apiService.suppliers.getAll(params),
    select: (data) => data.data,
    keepPreviousData: true,
    ...defaultQueryOptions,
  });
};

export const useSupplier = (id) => {
  return useQuery({
    queryKey: ["suppliers", id],
    queryFn: () => apiService.suppliers.getById(id),
    select: (data) => data.data,
    enabled: !!id,
  });
};

export const useCreateSupplier = () =>
  useInvalidatingMutation(
    (data) => apiService.suppliers.create(data),
    [["suppliers"]],
    "Supplier created successfully"
  );

export const useUpdateSupplier = () =>
  useInvalidatingMutation(
    ({ id, data }) => apiService.suppliers.update(id, data),
    [["suppliers"]],
    "Supplier updated successfully"
  );

export const useDeleteSupplier = () =>
  useInvalidatingMutation(
    (id) => apiService.suppliers.delete(id),
    [["suppliers"]],
    "Supplier deleted successfully"
  );

// ===== GRANTS HOOKS =====
export const useGrants = (params = {}, options = {}) => {
  return useQuery({
    queryKey: ["grants", "list", params],
    queryFn: () => apiService.grants.getAll(params),
    select: (data) => data.data,
    keepPreviousData: true,
    ...defaultQueryOptions,
    ...options,
  });
};

export const useGrant = (id) => {
  return useQuery({
    queryKey: ["grants", "detail", id],
    queryFn: () => apiService.grants.getById(id),
    select: (data) => data.data,
    enabled: !!id,
  });
};

export const useGrantUtilization = (id) => {
  return useQuery({
    queryKey: ["grants", "utilization", id],
    queryFn: () => apiService.grants.getUtilization(id),
    select: (data) => data.data,
    enabled: !!id,
    staleTime: 2 * 60 * 1000,
  });
};

export const useGrantsSummary = () => {
  return useQuery({
    queryKey: ["grants", "summary"],
    queryFn: () => apiService.grants.getSummary(),
    select: (data) => data.data,
    ...defaultQueryOptions,
  });
};

export const useCreateGrant = () =>
  useInvalidatingMutation(
    (data) => apiService.grants.create(data),
    [["grants"], ["dashboard"]],
    "Grant created successfully"
  );

export const useUpdateGrant = () =>
  useInvalidatingMutation(
    ({ id, data }) => apiService.grants.update(id, data),
    [["grants"], ["dashboard"]],
    "Grant updated successfully"
  );

export const useDeleteGrant = () =>
  useInvalidatingMutation(
    (id) => apiService.grants.delete(id),
    [["grants"], ["dashboard"]],
    "Grant deleted successfully"
  );

// ===== FIXED ASSETS HOOKS =====
export const useFixedAssets = (params = {}) => {
  return useQuery({
    queryKey: ["fixed-assets", "list", params],
    queryFn: () => apiService.fixedAssets.getAll(params),
    select: (data) => data.data,
    keepPreviousData: true,
    ...defaultQueryOptions,
  });
};

export const useFixedAsset = (id) => {
  return useQuery({
    queryKey: ["fixed-assets", "detail", id],
    queryFn: () => apiService.fixedAssets.getById(id),
    select: (data) => data.data,
    enabled: !!id,
  });
};

export const useFixedAssetDepreciation = (id) => {
  return useQuery({
    queryKey: ["fixed-assets", "depreciation", id],
    queryFn: () => apiService.fixedAssets.getDepreciation(id),
    select: (data) => data.data,
    enabled: !!id,
  });
};

export const useFixedAssetsSummary = () => {
  return useQuery({
    queryKey: ["fixed-assets", "summary"],
    queryFn: () => apiService.fixedAssets.getSummary(),
    select: (data) => data.data,
    ...defaultQueryOptions,
  });
};

export const useCreateFixedAsset = () =>
  useInvalidatingMutation(
    (data) => apiService.fixedAssets.create(data),
    [["fixed-assets"], ["dashboard"]],
    "Fixed asset created successfully"
  );

export const useUpdateFixedAsset = () =>
  useInvalidatingMutation(
    ({ id, data }) => apiService.fixedAssets.update(id, data),
    [["fixed-assets"], ["dashboard"]],
    "Fixed asset updated successfully"
  );

export const useDeleteFixedAsset = () =>
  useInvalidatingMutation(
    (id) => apiService.fixedAssets.delete(id),
    [["fixed-assets"], ["dashboard"]],
    "Fixed asset deleted successfully"
  );

// ===== MONTHLY DEPRECIATION (G21) =====
// GET /assets/depreciation/preview?period=YYYY-MM
export const useDepreciationPreview = (period, options = {}) => {
  return useQuery({
    queryKey: ["fixed-assets", "depreciation-preview", period],
    queryFn: () => apiService.fixedAssets.previewDepreciation(period),
    select: (data) => data.data,
    enabled: !!period,
    staleTime: 0,
    ...options,
  });
};

// Run / discard report their own (translated) success messages in the page.
const useDepreciationMutation = (mutationFn) => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: () => {
      [["fixed-assets"], ["dashboard"], ["journal-entries"]].forEach((queryKey) =>
        queryClient.invalidateQueries({ queryKey })
      );
    },
  });
};

// POST /assets/depreciation/run { period: 'YYYY-MM' }
export const useRunDepreciation = () =>
  useDepreciationMutation((period) => apiService.fixedAssets.runDepreciation({ period }));

// DELETE /assets/depreciation/entries/<journal_entry_id> (unposted only)
export const useDiscardDepreciationEntry = () =>
  useDepreciationMutation((entryId) => apiService.fixedAssets.discardDepreciationEntry(entryId));

// ===== LOOKUPS (used by forms) =====
export const useDonors = (params = {}, options = {}) => {
  return useQuery({
    queryKey: ["donors", params],
    queryFn: () => apiService.donors.getAll(params),
    select: (data) => data.data,
    ...defaultQueryOptions,
    ...options,
  });
};

export const useCurrencies = (params = {}, options = {}) => {
  return useQuery({
    queryKey: ["currencies", params],
    queryFn: () => apiService.currencies.getAll(params),
    select: (data) => data.data,
    staleTime: 30 * 60 * 1000,
    ...options,
  });
};

// ===== COST CENTERS HOOKS =====
export const useCostCenters = (params = {}, options = {}) => {
  return useQuery({
    queryKey: ["cost-centers", params],
    queryFn: () => apiService.costCenters.getAll(params),
    select: (data) => data.data,
    staleTime: 10 * 60 * 1000,
    ...options,
  });
};

export const useCostCenter = (id) => {
  return useQuery({
    queryKey: ["cost-centers", id],
    queryFn: () => apiService.costCenters.getById(id),
    select: (data) => data.data,
    enabled: !!id,
    staleTime: 10 * 60 * 1000,
  });
};

export const useCreateCostCenter = () =>
  useInvalidatingMutation(
    (data) => apiService.costCenters.create(data),
    [["cost-centers"], ["dashboard"]],
    "Cost center created successfully"
  );

export const useUpdateCostCenter = () =>
  useInvalidatingMutation(
    ({ id, data }) => apiService.costCenters.update(id, data),
    [["cost-centers"], ["dashboard"]],
    "Cost center updated successfully"
  );

export const useDeleteCostCenter = () =>
  useInvalidatingMutation(
    (id) => apiService.costCenters.delete(id),
    [["cost-centers"], ["dashboard"]],
    "Cost center deleted successfully"
  );

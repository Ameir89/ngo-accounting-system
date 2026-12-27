// frontend/src/hooks/useApi/admin.js - users, roles, audit log, organization
// settings and system data exchange. Shapes follow backend/api/users.py,
// audit.py, organization.py and data_exchange.py.
//
// HTTP errors are already toasted by the axios interceptor in services/api.js,
// so these hooks only toast on success.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import toast from "react-hot-toast";
import { apiService } from "../../services/api";
import { defaultQueryOptions } from "./core";

const pickData = (response) => response.data;

// Drop empty filter values so they are not sent as `?key=`.
export const cleanParams = (params = {}) =>
  Object.fromEntries(
    Object.entries(params).filter(
      ([, value]) => value !== "" && value !== null && value !== undefined
    )
  );

/**
 * Save a blob response (axios, responseType "blob") as a file. The file name
 * comes from Content-Disposition when the browser can read it, otherwise the
 * fallback is used.
 */
export const downloadBlobResponse = (response, fallbackName) => {
  const disposition = response?.headers?.["content-disposition"] || "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition);
  const filename = match ? decodeURIComponent(match[1]) : fallbackName;

  const blob =
    response.data instanceof Blob ? response.data : new Blob([response.data]);
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
};

// React Query logs failed mutations to the console in development, and the
// axios error carries the request body. Strip it for requests with passwords.
const withoutRequestBody = (promise) =>
  promise.catch((error) => {
    if (error?.config) error.config = { ...error.config, data: undefined };
    throw error;
  });

// ===== USERS =====
// GET /users -> { users, pagination, summary }
export const useUsers = (params = {}, options = {}) =>
  useQuery({
    queryKey: ["users", "list", params],
    queryFn: () => apiService.users.getAll(cleanParams(params)),
    select: pickData,
    keepPreviousData: true,
    ...defaultQueryOptions,
    ...options,
  });

// GET /users/roles -> { roles, total_roles }
export const useRoles = (options = {}) =>
  useQuery({
    queryKey: ["users", "roles"],
    queryFn: () => apiService.users.getRoles(),
    select: pickData,
    ...defaultQueryOptions,
    ...options,
  });

export const useCreateUser = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data) => withoutRequestBody(apiService.users.create(data)),
    onSuccess: (response) => {
      queryClient.invalidateQueries({ queryKey: ["users"] });
      toast.success(response.data?.message || "User created successfully");
    },
  });
};

export const useUpdateUser = ({ silent = false } = {}) => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }) => apiService.users.update(id, data),
    onSuccess: (response) => {
      queryClient.invalidateQueries({ queryKey: ["users"] });
      if (!silent) {
        toast.success(response.data?.message || "User updated successfully");
      }
    },
  });
};

// POST /users/:id/reset-password -> { message, temporary_password, instructions }
export const useResetUserPassword = () =>
  useMutation({
    mutationFn: (id) => apiService.users.resetPassword(id),
  });

export const useCreateRole = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data) => apiService.users.createRole(data),
    onSuccess: (response) => {
      queryClient.invalidateQueries({ queryKey: ["users"] });
      toast.success(response.data?.message || "Role created successfully");
    },
  });
};

export const useUpdateRole = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }) => apiService.users.updateRole(id, data),
    onSuccess: (response) => {
      queryClient.invalidateQueries({ queryKey: ["users"] });
      toast.success(response.data?.message || "Role updated successfully");
    },
  });
};

// PUT /users/roles/:id/two-factor { required } ->
// { id, name, require_two_factor, users_without_two_factor }
export const useSetRoleTwoFactor = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, required }) =>
      apiService.users.setRoleTwoFactor(id, { required }),
    retry: false,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["users"] }),
  });
};

// POST /users/:id/two-factor/reset -> { message, user_id }
export const useResetUserTwoFactor = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id) => apiService.users.resetTwoFactor(id),
    retry: false,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["users"] }),
  });
};

// POST /users/:id/unlock -> { message, user_id, was_locked } (Phase 7)
export const useUnlockUser = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id) => apiService.users.unlock(id),
    retry: false,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["users"] }),
  });
};

// ===== AUDIT LOG =====
// GET /audit/logs -> { audit_logs, pagination, filters_applied }
export const useAuditLogs = (params = {}, options = {}) =>
  useQuery({
    queryKey: ["audit", "logs", params],
    queryFn: () => apiService.audit.getAll(cleanParams(params)),
    select: pickData,
    keepPreviousData: true,
    ...defaultQueryOptions,
    staleTime: 30 * 1000,
    ...options,
  });

// GET /audit/logs/:id -> { audit_log, change_analysis, related_entries }
export const useAuditLog = (id) =>
  useQuery({
    queryKey: ["audit", "log", id],
    queryFn: () => apiService.audit.getById(id),
    select: pickData,
    enabled: !!id,
    ...defaultQueryOptions,
  });

// GET /audit/analytics?days= -> { overview, activity_breakdown, ... }
export const useAuditAnalytics = (params = {}, options = {}) =>
  useQuery({
    queryKey: ["audit", "analytics", params],
    queryFn: () => apiService.audit.getAnalytics(cleanParams(params)),
    select: pickData,
    ...defaultQueryOptions,
    staleTime: 60 * 1000,
    ...options,
  });

// ===== ORGANIZATION =====
// GET /organization/settings -> { organization_info, financial_settings,
//   system_settings, metadata, available_options }
export const useOrganizationSettings = (options = {}) =>
  useQuery({
    queryKey: ["organization", "settings"],
    queryFn: () => apiService.organization.getSettings(),
    select: pickData,
    ...defaultQueryOptions,
    ...options,
  });

export const useUpdateOrganizationSettings = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data) => apiService.organization.updateSettings(data),
    onSuccess: (response) => {
      queryClient.invalidateQueries({ queryKey: ["organization"] });
      toast.success(
        response.data?.message || "Organization settings updated successfully"
      );
    },
  });
};

// GET /organization/system-health -> { overall_status, health_checks, checked_at }
export const useSystemHealth = (options = {}) =>
  useQuery({
    queryKey: ["organization", "system-health"],
    queryFn: () => apiService.organization.getSystemHealth(),
    select: pickData,
    ...defaultQueryOptions,
    staleTime: 60 * 1000,
    ...options,
  });

// ===== DATA EXCHANGE =====
export const useBackupDatabase = () =>
  useMutation({
    mutationFn: () => apiService.dataExchange.backupDatabase(),
    onSuccess: (response) => {
      toast.success(
        response.data?.message || "Database backup completed successfully"
      );
    },
  });

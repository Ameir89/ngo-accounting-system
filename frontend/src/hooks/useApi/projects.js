import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import toast from "react-hot-toast";
import { apiService } from "../../services/api";
import { defaultQueryOptions } from "./core";

// HTTP errors are already reported by the api.js interceptor, so the
// mutations below only log them (no second toast).
const useProjectMutation = (mutationFn, successMessage, errorLabel) => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: (response) => {
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      queryClient.invalidateQueries({ queryKey: ["cost-centers"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      toast.success(response?.data?.message || successMessage);
      return response.data;
    },
    onError: (error) => console.error(errorLabel, error),
  });
};

// ===== PROJECTS HOOKS =====
export const useProjects = (params = {}, options = {}) => {
  return useQuery({
    queryKey: ["projects", params],
    queryFn: () => apiService.projects.getAll(params),
    select: (data) => data.data,
    keepPreviousData: true,
    ...defaultQueryOptions,
    ...options,
  });
};

export const useProject = (id) => {
  return useQuery({
    queryKey: ["projects", id],
    queryFn: () => apiService.projects.getById(id),
    select: (data) => data.data,
    enabled: !!id,
    ...defaultQueryOptions,
  });
};

export const useCreateProject = () =>
  useProjectMutation(
    (data) => apiService.projects.create(data),
    "Project created successfully",
    "Create project failed:"
  );

export const useUpdateProject = () =>
  useProjectMutation(
    ({ id, data }) => apiService.projects.update(id, data),
    "Project updated successfully",
    "Update project failed:"
  );

export const useDeleteProject = () =>
  useProjectMutation(
    (id) => apiService.projects.delete(id),
    "Project deleted successfully",
    "Delete project failed:"
  );

export const useProjectExpenses = (id, params = {}) => {
  return useQuery({
    queryKey: ["projects", id, "expenses", params],
    queryFn: () => apiService.projects.getExpenses(id, params),
    select: (data) => data.data,
    enabled: !!id,
    staleTime: 2 * 60 * 1000,
  });
};

// ===== PROJECT ACTIVITIES (line dimension) =====
// GET /projects/<id>/activities -> { activities: [{ id, project_id, code, name, is_active }] }
export const useProjectActivities = (projectId, options = {}) =>
  useQuery({
    queryKey: ["projects", projectId, "activities"],
    queryFn: () => apiService.projects.getActivities(projectId),
    select: (data) => data.data?.activities || [],
    enabled: !!projectId,
    ...defaultQueryOptions,
    staleTime: 5 * 60 * 1000,
    ...options,
  });

// { projectId, code, name }
export const useCreateProjectActivity = () =>
  useProjectMutation(
    ({ projectId, ...data }) => apiService.projects.createActivity(projectId, data),
    "Activity added",
    "Create activity failed:"
  );

// { activityId, name?, is_active? }
export const useUpdateProjectActivity = () =>
  useProjectMutation(
    ({ activityId, ...data }) => apiService.projects.updateActivity(activityId, data),
    "Activity updated",
    "Update activity failed:"
  );

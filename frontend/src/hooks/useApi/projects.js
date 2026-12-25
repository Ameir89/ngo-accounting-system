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

// ===== PHASE 4: PROJECT MANAGEMENT / MEL (G23) =====
// backend/api/project_management.py. Every key lives under ["projects", id],
// so useProjectMutation's invalidation refreshes them all.
const pm = apiService.projectManagement;

const projectQuery = (projectId, key, queryFn, options = {}) => ({
  queryKey: ["projects", projectId, ...key],
  queryFn,
  select: (data) => data.data,
  enabled: !!projectId,
  ...defaultQueryOptions,
  staleTime: 30 * 1000,
  ...options,
});

// { projectId, status: planning|active|on_hold }
export const useSetProjectLifecycle = () =>
  useProjectMutation(
    ({ projectId, status }) => pm.setLifecycle(projectId, { status }),
    "Project status updated",
    "Update project status failed:"
  );

export const useProjectClosureCheck = (projectId) =>
  useQuery(projectQuery(projectId, ["closure-check"], () => pm.getClosureCheck(projectId), { staleTime: 0 }));

// { projectId, notes? }
export const useCloseProject = () =>
  useProjectMutation(
    ({ projectId, ...data }) => pm.close(projectId, data),
    "Project closed",
    "Close project failed:"
  );

// { projectId, reason }
export const useReopenProject = () =>
  useProjectMutation(
    ({ projectId, ...data }) => pm.reopen(projectId, data),
    "Project reopened",
    "Reopen project failed:"
  );

// Milestones -> { milestones: [...] }
export const useProjectMilestones = (projectId) =>
  useQuery(projectQuery(projectId, ["milestones"], () => pm.getMilestones(projectId)));

export const useCreateMilestone = () =>
  useProjectMutation(
    ({ projectId, data }) => pm.createMilestone(projectId, data),
    "Milestone added",
    "Create milestone failed:"
  );

export const useUpdateMilestone = () =>
  useProjectMutation(
    ({ milestoneId, data }) => pm.updateMilestone(milestoneId, data),
    "Milestone updated",
    "Update milestone failed:"
  );

export const useDeleteMilestone = () =>
  useProjectMutation(
    (milestoneId) => pm.deleteMilestone(milestoneId),
    "Milestone deleted",
    "Delete milestone failed:"
  );

// Logframe -> { tree, items, unlinked_indicators }
export const useProjectLogframe = (projectId) =>
  useQuery(projectQuery(projectId, ["logframe"], () => pm.getLogframe(projectId)));

export const useCreateLogframeItem = () =>
  useProjectMutation(
    ({ projectId, data }) => pm.createLogframeItem(projectId, data),
    "Logframe row added",
    "Create logframe row failed:"
  );

export const useUpdateLogframeItem = () =>
  useProjectMutation(
    ({ itemId, data }) => pm.updateLogframeItem(itemId, data),
    "Logframe row updated",
    "Update logframe row failed:"
  );

export const useDeleteLogframeItem = () =>
  useProjectMutation(
    (itemId) => pm.deleteLogframeItem(itemId),
    "Logframe row deleted",
    "Delete logframe row failed:"
  );

// Indicators -> { indicators: [...] }
export const useProjectIndicators = (projectId) =>
  useQuery(projectQuery(projectId, ["indicators"], () => pm.getIndicators(projectId)));

export const useCreateIndicator = () =>
  useProjectMutation(
    ({ projectId, data }) => pm.createIndicator(projectId, data),
    "Indicator added",
    "Create indicator failed:"
  );

export const useUpdateIndicator = () =>
  useProjectMutation(
    ({ indicatorId, data }) => pm.updateIndicator(indicatorId, data),
    "Indicator updated",
    "Update indicator failed:"
  );

// { indicatorId, measured_on, value, notes? }
export const useAddMeasurement = () =>
  useProjectMutation(
    ({ indicatorId, ...data }) => pm.addMeasurement(indicatorId, data),
    "Measurement recorded",
    "Record measurement failed:"
  );

export const useDeleteMeasurement = () =>
  useProjectMutation(
    (measurementId) => pm.deleteMeasurement(measurementId),
    "Measurement deleted",
    "Delete measurement failed:"
  );

// Reports
export const useProjectProgress = (projectId) =>
  useQuery(projectQuery(projectId, ["progress"], () => pm.getProgress(projectId)));

export const useProjectFunding = (projectId) =>
  useQuery(projectQuery(projectId, ["funding"], () => pm.getFunding(projectId)));

export const useProjectFinalReport = (projectId, options = {}) =>
  useQuery(projectQuery(projectId, ["final-report"], () => pm.getFinalReport(projectId), options));

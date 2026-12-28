// frontend/src/components/Forms/LineDimensions.jsx
// Optional reporting dimensions of a document line (G14): project, cost
// center, grant, project activity and budget line. Used by the journal entry
// form and the invoice / voucher / advance settlement line editors.
//
// Server rules (backend/services/dimensions.py): an activity must belong to
// the line's project; a budget line must belong to an APPROVED budget and be
// for the same account; a grant or budget tied to a project fixes the project.
import { useEffect, useMemo } from "react";
import { useAuth } from "../../contexts/AuthContext";
import { useApprovedBudgetLines } from "../../hooks/useApi/budgets";
import { useCostCenters, useGrants } from "../../hooks/useApi/other";
import { useProjectActivities, useProjects } from "../../hooks/useApi/projects";

export const DIMENSION_FIELDS = [
  "project_id",
  "cost_center_id",
  "grant_id",
  "activity_id",
  "budget_line_id",
];

export const emptyDimensions = () =>
  Object.fromEntries(DIMENSION_FIELDS.map((field) => [field, ""]));

// API line -> form strings
export const dimensionsFromLine = (line = {}) =>
  Object.fromEntries(
    DIMENSION_FIELDS.map((field) => [field, line[field] ? String(line[field]) : ""])
  );

// Form strings -> payload ids (null when empty)
export const dimensionPayload = (line = {}) =>
  Object.fromEntries(
    DIMENSION_FIELDS.map((field) => [field, line[field] ? Number(line[field]) : null])
  );

export const hasDimensions = (line = {}) => DIMENSION_FIELDS.some((field) => !!line[field]);

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Lookup lists for the selectors; call once per form. */
export const useDimensionOptions = () => {
  const { hasPermission } = useAuth();
  // Only ask for lists the user may read (a 403 would be toasted).
  const { data: projectsData } = useProjects(
    { per_page: 100 },
    { enabled: hasPermission("project_read") }
  );
  const { data: costCentersData } = useCostCenters(
    { per_page: 100 },
    { enabled: hasPermission("cost_center_read") }
  );
  const { data: grantsData } = useGrants(
    { per_page: 100 },
    { enabled: hasPermission("grant_read") }
  );
  const budget = useApprovedBudgetLines({ enabled: hasPermission("budget_read") });
  // budget.lines is rebuilt every render; its ids identify it
  const budgetLinesKey = budget.lines.map((l) => l.id).join(",");

  return useMemo(
    () => ({
      projects: (projectsData?.projects || []).filter((p) => p.is_active !== false),
      costCenters: (costCentersData?.cost_centers || []).filter((c) => c.is_active !== false),
      grants: grantsData?.grants || [],
      budgetLines: budget.lines,
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- keyed on budgetLinesKey, see above
    [projectsData, costCentersData, grantsData, budgetLinesKey]
  );
};

const Select = ({ label, value, onChange, disabled, children }) => (
  <div>
    <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">{label}</label>
    <select
      className="form-select text-sm"
      value={value || ""}
      onChange={(e) => onChange(e.target.value)}
      disabled={disabled}
    >
      {children}
    </select>
  </div>
);

/**
 * value: the line ({ account_id, project_id, cost_center_id, grant_id,
 * activity_id, budget_line_id } as strings); onChange(field, value).
 */
const LineDimensions = ({ value = {}, onChange, options, disabled = false }) => {
  const projectId = value.project_id || "";
  const { data: activities = [] } = useProjectActivities(projectId || null);

  const budgetLines = useMemo(() => {
    const accountId = value.account_id ? Number(value.account_id) : null;
    return (options?.budgetLines || []).filter(
      (line) =>
        accountId !== null &&
        line.account_id === accountId &&
        (!projectId || !line.budget_project_id || String(line.budget_project_id) === String(projectId))
    );
  }, [options, value.account_id, projectId]);

  // A budget line must match the account (and project): drop a stale choice.
  useEffect(() => {
    if (
      value.budget_line_id &&
      options?.budgetLines?.length &&
      !budgetLines.some((line) => String(line.id) === String(value.budget_line_id))
    ) {
      onChange("budget_line_id", "");
    }
  }, [budgetLines, value.budget_line_id, options?.budgetLines?.length, onChange]);

  // An activity belongs to one project: drop it when the project changes.
  useEffect(() => {
    if (
      value.activity_id &&
      projectId &&
      activities.length &&
      !activities.some((a) => String(a.id) === String(value.activity_id))
    ) {
      onChange("activity_id", "");
    }
  }, [activities, projectId, value.activity_id, onChange]);

  const set = (field) => (next) => {
    onChange(field, next);
    if (field === "project_id" && !next && value.activity_id) onChange("activity_id", "");
  };

  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
      <Select label="Project" value={projectId} onChange={set("project_id")} disabled={disabled}>
        <option value="">No project</option>
        {(options?.projects || []).map((project) => (
          <option key={project.id} value={project.id}>
            {project.code ? `${project.code} - ` : ""}
            {project.name}
          </option>
        ))}
      </Select>
      <Select label="Cost center" value={value.cost_center_id} onChange={set("cost_center_id")} disabled={disabled}>
        <option value="">No cost center</option>
        {(options?.costCenters || []).map((center) => (
          <option key={center.id} value={center.id}>
            {center.code ? `${center.code} - ` : ""}
            {center.name}
          </option>
        ))}
      </Select>
      <Select label="Grant" value={value.grant_id} onChange={set("grant_id")} disabled={disabled}>
        <option value="">No grant</option>
        {(options?.grants || []).map((grant) => (
          <option key={grant.id} value={grant.id}>
            {grant.grant_number} - {grant.title}
          </option>
        ))}
      </Select>
      <Select
        label="Activity"
        value={value.activity_id}
        onChange={set("activity_id")}
        disabled={disabled || !projectId}
      >
        <option value="">{projectId ? "No activity" : "Select a project first"}</option>
        {activities
          .filter((a) => a.is_active || String(a.id) === String(value.activity_id))
          .map((activity) => (
            <option key={activity.id} value={activity.id}>
              {activity.code} - {activity.name}
            </option>
          ))}
      </Select>
      <Select
        label="Budget line"
        value={value.budget_line_id}
        onChange={set("budget_line_id")}
        disabled={disabled || !value.account_id}
      >
        <option value="">
          {!value.account_id
            ? "Select an account first"
            : budgetLines.length
              ? "No budget line"
              : "No approved budget line for this account"}
        </option>
        {budgetLines.map((line) => (
          <option key={line.id} value={line.id}>
            {line.budget_name}
            {line.cost_center_name ? ` / ${line.cost_center_name}` : ""}
            {line.period_month ? ` (${MONTHS[line.period_month - 1]})` : ""}
          </option>
        ))}
      </Select>
    </div>
  );
};

export default LineDimensions;

/** Read-only labels of a saved line's grant, activity and budget line. */
export const DimensionTags = ({ line, options }) => {
  const { data: activities = [] } = useProjectActivities(
    line?.activity_id && line?.project_id ? line.project_id : null
  );
  if (!line) return null;
  const tags = [];
  if (line.grant_id) {
    const grant = (options?.grants || []).find((g) => g.id === line.grant_id);
    tags.push(`Grant: ${grant ? grant.grant_number : `#${line.grant_id}`}`);
  }
  if (line.activity_id) {
    const activity = activities.find((a) => a.id === line.activity_id);
    tags.push(`Activity: ${activity ? `${activity.code} - ${activity.name}` : `#${line.activity_id}`}`);
  }
  if (line.budget_line_id) {
    const budgetLine = (options?.budgetLines || []).find((b) => b.id === line.budget_line_id);
    tags.push(`Budget: ${budgetLine ? budgetLine.budget_name : `line #${line.budget_line_id}`}`);
  }
  if (!tags.length) return null;
  return (
    <div className="mt-1 flex flex-wrap gap-1">
      {tags.map((tag) => (
        <span key={tag} className="badge badge-gray text-xs">
          {tag}
        </span>
      ))}
    </div>
  );
};

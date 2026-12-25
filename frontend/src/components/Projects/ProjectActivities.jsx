// frontend/src/components/Projects/ProjectActivities.jsx
// Activities of a project: the work plan (G23) and a reporting dimension of
// journal, invoice, voucher and settlement lines (G14).
import { Edit, Plus, Save } from "lucide-react";
import { useState } from "react";
import { useAuth } from "../../contexts/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import { useUsers } from "../../hooks/useApi/admin";
import {
  useCreateProjectActivity,
  useProjectActivities,
  useUpdateProjectActivity,
} from "../../hooks/useApi/projects";
import { InlinePanel, numOrNull, ProgressBar, SectionTitle, useFmtDate } from "../Grants/shared";
import { EmptyRow, Field } from "../Treasury/shared";
import LoadingSpinner from "../UI/LoadingSpinner";

export const ACTIVITY_STATUSES = ["planned", "in_progress", "completed", "cancelled"];
const ACTIVITY_BADGES = {
  planned: "badge-gray",
  in_progress: "badge-info",
  completed: "badge-success",
  cancelled: "badge-danger",
};

export const useActivityStatusLabel = () => {
  const { t } = useLanguage();
  return (status) =>
    ({
      planned: t("pmActPlanned", "Planned"),
      in_progress: t("pmActInProgress", "In progress"),
      completed: t("pmActCompleted", "Completed"),
      cancelled: t("pmActCancelled", "Cancelled"),
    }[status] || status);
};

export const ActivityStatusBadge = ({ status }) => {
  const label = useActivityStatusLabel();
  return <span className={`badge ${ACTIVITY_BADGES[status] || "badge-gray"}`}>{label(status)}</span>;
};

/** Users for the "responsible" select, only when the user may list them. */
const useResponsibleUsers = () => {
  const { hasPermission } = useAuth();
  const allowed = hasPermission("user_read");
  const { data } = useUsers({ per_page: 100 }, { enabled: allowed });
  return { allowed, users: data?.users || [] };
};

const userName = (user) => {
  if (!user) return "";
  const info = user.personal_info || user;
  return [info.first_name, info.last_name].filter(Boolean).join(" ") || user.username;
};

const ProjectActivities = ({ projectId, canUpdate }) => {
  const { t, formatCurrency } = useLanguage();
  const fmtDate = useFmtDate();
  const { data: activities = [], isLoading } = useProjectActivities(projectId);
  const updateActivity = useUpdateProjectActivity();
  const { allowed: showUsers, users } = useResponsibleUsers();
  const [editing, setEditing] = useState(null); // activity or {} for a new one

  const toggleActive = async (activity) => {
    try {
      await updateActivity.mutateAsync({ activityId: activity.id, is_active: !activity.is_active });
    } catch {
      // Reported by the api.js interceptor
    }
  };

  const responsible = (id) => {
    if (!id) return "-";
    return userName(users.find((u) => u.id === id)) || `#${id}`;
  };

  return (
    <div className="space-y-3">
      <SectionTitle
        action={
          canUpdate &&
          !editing && (
            <button className="btn-primary btn-sm" onClick={() => setEditing({})}>
              <Plus className="h-4 w-4 mr-1" />
              {t("pmAddActivity", "Add activity")}
            </button>
          )
        }
      >
        {t("pmWorkPlan", "Activities (work plan)")} ({activities.length})
      </SectionTitle>
      <p className="text-xs text-gray-500 dark:text-gray-400">
        {t("pmActivitiesHelp", "Activities also let you tag expenses with the project activity they fund.")}
      </p>

      {editing && (
        <InlinePanel
          title={editing.id ? t("pmEditActivity", "Edit activity") : t("pmAddActivity", "Add activity")}
          onClose={() => setEditing(null)}
        >
          <ActivityForm
            key={editing.id || "new"}
            projectId={projectId}
            activity={editing.id ? editing : null}
            users={showUsers ? users : null}
            onDone={() => setEditing(null)}
          />
        </InlinePanel>
      )}

      {isLoading ? (
        <LoadingSpinner size="sm" message={t("pmLoadingActivities", "Loading activities...")} />
      ) : (
        <div className="overflow-x-auto">
          <table className="table">
            <thead className="bg-gray-50 dark:bg-gray-700">
              <tr>
                <th className="table-header">{t("pmActivity", "Activity")}</th>
                <th className="table-header">{t("pmSchedule", "Schedule")}</th>
                <th className="table-header text-right">{t("pmPlannedBudget", "Planned budget")}</th>
                {showUsers && <th className="table-header">{t("pmResponsible", "Responsible")}</th>}
                <th className="table-header">{t("pmStatus", "Status")}</th>
                <th className="table-header">{t("pmProgress", "Progress")}</th>
                {canUpdate && <th className="table-header">{t("pmActions", "Actions")}</th>}
              </tr>
            </thead>
            <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
              {activities.length === 0 ? (
                <EmptyRow colSpan={7}>{t("pmNoActivities", "No activities yet")}</EmptyRow>
              ) : (
                activities.map((activity) => (
                  <tr key={activity.id} className={activity.is_active ? "" : "opacity-60"}>
                    <td className="table-cell">
                      <div className="text-sm font-medium">
                        {activity.code} - {activity.name}
                      </div>
                      {activity.description && (
                        <div className="text-xs text-gray-500 max-w-xs truncate" title={activity.description}>
                          {activity.description}
                        </div>
                      )}
                      {!activity.is_active && (
                        <span className="badge badge-gray mt-1">{t("inactive", "Inactive")}</span>
                      )}
                    </td>
                    <td className="table-cell text-xs">
                      {fmtDate(activity.start_date)} - {fmtDate(activity.end_date)}
                    </td>
                    <td className="table-cell text-right text-sm">
                      {formatCurrency(activity.planned_budget || 0)}
                    </td>
                    {showUsers && (
                      <td className="table-cell text-sm">{responsible(activity.responsible_user_id)}</td>
                    )}
                    <td className="table-cell">
                      <ActivityStatusBadge status={activity.status} />
                    </td>
                    <td className="table-cell">
                      <ProgressBar value={activity.progress_pct} color="bg-indigo-500" />
                    </td>
                    {canUpdate && (
                      <td className="table-cell">
                        <div className="flex items-center gap-x-2">
                          <button
                            className="text-indigo-600 hover:text-indigo-900"
                            title={t("edit", "Edit")}
                            onClick={() => setEditing(activity)}
                          >
                            <Edit className="h-4 w-4" />
                          </button>
                          <button
                            className="text-gray-600 hover:text-gray-900 text-xs"
                            disabled={updateActivity.isLoading}
                            onClick={() => toggleActive(activity)}
                          >
                            {activity.is_active ? t("pmDeactivate", "Deactivate") : t("pmActivate", "Activate")}
                          </button>
                        </div>
                      </td>
                    )}
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};

const ActivityForm = ({ projectId, activity, users, onDone }) => {
  const { t } = useLanguage();
  const statusLabel = useActivityStatusLabel();
  const createActivity = useCreateProjectActivity();
  const updateActivity = useUpdateProjectActivity();
  const [values, setValues] = useState({
    code: activity?.code || "",
    name: activity?.name || "",
    description: activity?.description || "",
    start_date: activity?.start_date || "",
    end_date: activity?.end_date || "",
    planned_budget: activity?.planned_budget ?? "",
    responsible_user_id: activity?.responsible_user_id ? String(activity.responsible_user_id) : "",
    status: activity?.status || "planned",
    progress_pct: activity?.progress_pct ?? 0,
  });
  const loading = createActivity.isLoading || updateActivity.isLoading;
  const setField = (name, value) => setValues((prev) => ({ ...prev, [name]: value }));
  const valid =
    values.code.trim() &&
    values.name.trim() &&
    !(values.start_date && values.end_date && values.end_date < values.start_date);

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!valid) return;
    const data = {
      name: values.name.trim(),
      description: values.description.trim() || null,
      start_date: values.start_date || null,
      end_date: values.end_date || null,
      planned_budget: numOrNull(values.planned_budget) ?? 0,
      status: values.status,
      progress_pct: numOrNull(values.progress_pct) ?? 0,
    };
    if (users) data.responsible_user_id = values.responsible_user_id ? Number(values.responsible_user_id) : null;
    try {
      if (activity) await updateActivity.mutateAsync({ activityId: activity.id, ...data });
      else await createActivity.mutateAsync({ projectId, code: values.code.trim(), ...data });
      onDone();
    } catch {
      // Reported by the api.js interceptor
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
        <Field label={`${t("code", "Code")} *`}>
          <input
            type="text"
            maxLength={20}
            className="form-input"
            value={values.code}
            disabled={!!activity}
            onChange={(e) => setField("code", e.target.value)}
          />
        </Field>
        <Field label={`${t("name", "Name")} *`} className="sm:col-span-3">
          <input
            type="text"
            maxLength={200}
            className="form-input"
            value={values.name}
            onChange={(e) => setField("name", e.target.value)}
          />
        </Field>
        <Field label={t("pmStartDate", "Start date")}>
          <input
            type="date"
            className="form-input"
            value={values.start_date}
            onChange={(e) => setField("start_date", e.target.value)}
          />
        </Field>
        <Field label={t("pmEndDate", "End date")}>
          <input
            type="date"
            className="form-input"
            value={values.end_date}
            min={values.start_date || undefined}
            onChange={(e) => setField("end_date", e.target.value)}
          />
        </Field>
        <Field label={t("pmPlannedBudget", "Planned budget")}>
          <input
            type="number"
            min="0"
            step="0.01"
            className="form-input"
            value={values.planned_budget}
            onChange={(e) => setField("planned_budget", e.target.value)}
          />
        </Field>
        {users ? (
          <Field label={t("pmResponsible", "Responsible")}>
            <select
              className="form-select"
              value={values.responsible_user_id}
              onChange={(e) => setField("responsible_user_id", e.target.value)}
            >
              <option value="">-</option>
              {users.map((user) => (
                <option key={user.id} value={user.id}>
                  {userName(user)}
                </option>
              ))}
            </select>
          </Field>
        ) : (
          <div />
        )}
        <Field label={t("pmStatus", "Status")}>
          <select
            className="form-select"
            value={values.status}
            onChange={(e) => {
              setField("status", e.target.value);
              if (e.target.value === "completed") setField("progress_pct", 100);
            }}
          >
            {ACTIVITY_STATUSES.map((status) => (
              <option key={status} value={status}>
                {statusLabel(status)}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("pmProgressPct", "Progress %")}>
          <input
            type="number"
            min="0"
            max="100"
            step="1"
            className="form-input"
            value={values.progress_pct}
            onChange={(e) => setField("progress_pct", e.target.value)}
          />
        </Field>
      </div>
      <Field label={t("description", "Description")}>
        <textarea
          rows={2}
          className="form-textarea"
          value={values.description}
          onChange={(e) => setField("description", e.target.value)}
        />
      </Field>
      <div className="flex justify-end gap-x-3">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={loading}>
          {t("cancel", "Cancel")}
        </button>
        <button type="submit" className="btn-primary" disabled={loading || !valid}>
          <Save className="h-4 w-4 mr-2" />
          {loading ? t("gmSaving", "Saving...") : t("save", "Save")}
        </button>
      </div>
    </form>
  );
};

export default ProjectActivities;

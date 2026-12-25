// frontend/src/components/Projects/ProjectMilestones.jsx - project milestones
// with overdue flags; add / edit / delete and mark achieved.
import { CheckCircle, Edit, Plus, Save, Trash2 } from "lucide-react";
import { useState } from "react";
import { useLanguage } from "../../contexts/LanguageContext";
import {
  useCreateMilestone,
  useDeleteMilestone,
  useProjectActivities,
  useProjectMilestones,
  useUpdateMilestone,
} from "../../hooks/useApi/projects";
import { InlinePanel, SectionTitle, useFmtDate } from "../Grants/shared";
import { EmptyRow, Field, todayIso } from "../Treasury/shared";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";

const MILESTONE_BADGES = { pending: "badge-warning", achieved: "badge-success", cancelled: "badge-gray" };

const useMilestoneStatusLabel = () => {
  const { t } = useLanguage();
  return (status) =>
    ({
      pending: t("pmPending", "Pending"),
      achieved: t("pmAchieved", "Achieved"),
      cancelled: t("pmActCancelled", "Cancelled"),
    }[status] || status);
};

const ProjectMilestones = ({ project, can }) => {
  const { t } = useLanguage();
  const fmtDate = useFmtDate();
  const statusLabel = useMilestoneStatusLabel();
  const { data, isLoading, error, refetch } = useProjectMilestones(project.id);
  const { data: activities = [] } = useProjectActivities(project.id);
  const updateMilestone = useUpdateMilestone();
  const deleteMilestone = useDeleteMilestone();
  const [editing, setEditing] = useState(null);

  if (isLoading) return <LoadingSpinner message={t("pmLoadingMilestones", "Loading milestones...")} />;
  if (error) return <ErrorMessage message={error.response?.data?.message || error.message} onRetry={refetch} />;

  const milestones = data?.milestones || [];
  const activityName = (id) => {
    const activity = activities.find((a) => a.id === id);
    return activity ? `${activity.code} - ${activity.name}` : "-";
  };

  const markAchieved = async (milestone) => {
    try {
      await updateMilestone.mutateAsync({
        milestoneId: milestone.id,
        data: { status: "achieved", achieved_date: todayIso() },
      });
    } catch {
      // Reported by the api.js interceptor
    }
  };

  const handleDelete = async (milestone) => {
    if (!window.confirm(`${t("pmDeleteMilestoneConfirm", "Delete milestone")} "${milestone.name}"?`)) return;
    try {
      await deleteMilestone.mutateAsync(milestone.id);
    } catch {
      // Reported by the api.js interceptor
    }
  };

  return (
    <div className="space-y-3">
      <SectionTitle
        action={
          can.update &&
          !editing && (
            <button className="btn-primary btn-sm" onClick={() => setEditing({})}>
              <Plus className="h-4 w-4 mr-1" />
              {t("pmAddMilestone", "Add milestone")}
            </button>
          )
        }
      >
        {t("pmMilestones", "Milestones")} ({milestones.length})
      </SectionTitle>

      {editing && (
        <InlinePanel
          title={editing.id ? t("pmEditMilestone", "Edit milestone") : t("pmAddMilestone", "Add milestone")}
          onClose={() => setEditing(null)}
        >
          <MilestoneForm
            key={editing.id || "new"}
            projectId={project.id}
            milestone={editing.id ? editing : null}
            activities={activities}
            onDone={() => setEditing(null)}
          />
        </InlinePanel>
      )}

      <div className="overflow-x-auto">
        <table className="table">
          <thead className="bg-gray-50 dark:bg-gray-700">
            <tr>
              <th className="table-header">{t("name", "Name")}</th>
              <th className="table-header">{t("pmDueDate", "Due date")}</th>
              <th className="table-header">{t("pmActivity", "Activity")}</th>
              <th className="table-header">{t("pmStatus", "Status")}</th>
              <th className="table-header">{t("pmAchievedDate", "Achieved on")}</th>
              {can.update && <th className="table-header">{t("pmActions", "Actions")}</th>}
            </tr>
          </thead>
          <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
            {milestones.length === 0 ? (
              <EmptyRow colSpan={6}>{t("pmNoMilestones", "No milestones yet")}</EmptyRow>
            ) : (
              milestones.map((milestone) => (
                <tr key={milestone.id}>
                  <td className="table-cell">
                    <div className="text-sm font-medium">{milestone.name}</div>
                    {milestone.notes && <div className="text-xs text-gray-500">{milestone.notes}</div>}
                  </td>
                  <td className="table-cell text-sm">{fmtDate(milestone.due_date)}</td>
                  <td className="table-cell text-sm">{activityName(milestone.activity_id)}</td>
                  <td className="table-cell">
                    <span className={`badge ${MILESTONE_BADGES[milestone.status] || "badge-gray"}`}>
                      {statusLabel(milestone.status)}
                    </span>
                    {milestone.overdue && (
                      <span className="badge badge-danger ms-1">{t("gmOverdue", "Overdue")}</span>
                    )}
                  </td>
                  <td className="table-cell text-sm">{fmtDate(milestone.achieved_date)}</td>
                  {can.update && (
                    <td className="table-cell">
                      <div className="flex items-center gap-x-2">
                        {milestone.status === "pending" && (
                          <button
                            className="text-green-600 hover:text-green-800"
                            title={t("pmMarkAchieved", "Mark achieved")}
                            disabled={updateMilestone.isLoading}
                            onClick={() => markAchieved(milestone)}
                          >
                            <CheckCircle className="h-4 w-4" />
                          </button>
                        )}
                        <button
                          className="text-indigo-600 hover:text-indigo-900"
                          title={t("edit", "Edit")}
                          onClick={() => setEditing(milestone)}
                        >
                          <Edit className="h-4 w-4" />
                        </button>
                        <button
                          className="text-red-600 hover:text-red-800"
                          title={t("delete", "Delete")}
                          disabled={deleteMilestone.isLoading}
                          onClick={() => handleDelete(milestone)}
                        >
                          <Trash2 className="h-4 w-4" />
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
    </div>
  );
};

const MilestoneForm = ({ projectId, milestone, activities, onDone }) => {
  const { t } = useLanguage();
  const statusLabel = useMilestoneStatusLabel();
  const createMilestone = useCreateMilestone();
  const updateMilestone = useUpdateMilestone();
  const [values, setValues] = useState({
    name: milestone?.name || "",
    due_date: milestone?.due_date || "",
    activity_id: milestone?.activity_id ? String(milestone.activity_id) : "",
    status: milestone?.status || "pending",
    achieved_date: milestone?.achieved_date || "",
    notes: milestone?.notes || "",
  });
  const loading = createMilestone.isLoading || updateMilestone.isLoading;
  const setField = (name, value) => setValues((prev) => ({ ...prev, [name]: value }));
  const valid = values.name.trim() && values.due_date;

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!valid) return;
    const data = {
      name: values.name.trim(),
      due_date: values.due_date,
      activity_id: values.activity_id ? Number(values.activity_id) : null,
      status: values.status,
      notes: values.notes.trim() || null,
    };
    if (values.status === "achieved" && values.achieved_date) data.achieved_date = values.achieved_date;
    try {
      if (milestone) await updateMilestone.mutateAsync({ milestoneId: milestone.id, data });
      else await createMilestone.mutateAsync({ projectId, data });
      onDone();
    } catch {
      // Reported by the api.js interceptor
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <Field label={`${t("name", "Name")} *`}>
          <input
            type="text"
            maxLength={200}
            className="form-input"
            value={values.name}
            onChange={(e) => setField("name", e.target.value)}
          />
        </Field>
        <Field label={`${t("pmDueDate", "Due date")} *`}>
          <input
            type="date"
            className="form-input"
            value={values.due_date}
            onChange={(e) => setField("due_date", e.target.value)}
          />
        </Field>
        <Field label={t("pmActivity", "Activity")}>
          <select
            className="form-select"
            value={values.activity_id}
            onChange={(e) => setField("activity_id", e.target.value)}
          >
            <option value="">-</option>
            {activities.map((activity) => (
              <option key={activity.id} value={activity.id}>
                {activity.code} - {activity.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("pmStatus", "Status")}>
          <select className="form-select" value={values.status} onChange={(e) => setField("status", e.target.value)}>
            {["pending", "achieved", "cancelled"].map((status) => (
              <option key={status} value={status}>
                {statusLabel(status)}
              </option>
            ))}
          </select>
        </Field>
        {values.status === "achieved" && (
          <Field label={t("pmAchievedDate", "Achieved on")}>
            <input
              type="date"
              className="form-input"
              max={todayIso()}
              value={values.achieved_date}
              onChange={(e) => setField("achieved_date", e.target.value)}
            />
          </Field>
        )}
      </div>
      <Field label={t("gmNotes", "Notes")}>
        <textarea rows={2} className="form-textarea" value={values.notes} onChange={(e) => setField("notes", e.target.value)} />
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

export default ProjectMilestones;

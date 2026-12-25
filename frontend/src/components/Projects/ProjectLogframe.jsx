// frontend/src/components/Projects/ProjectLogframe.jsx - the logical framework
// of a project: goal > outcome > output > activity, with the indicators
// attached to each row.
import { Edit, Plus, Save, Trash2 } from "lucide-react";
import { useState } from "react";
import { useLanguage } from "../../contexts/LanguageContext";
import {
  useCreateLogframeItem,
  useDeleteLogframeItem,
  useProjectActivities,
  useProjectLogframe,
  useUpdateLogframeItem,
} from "../../hooks/useApi/projects";
import { InlinePanel, ProgressBar, SectionTitle } from "../Grants/shared";
import { Field } from "../Treasury/shared";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";

const CHILD_LEVEL = { goal: "outcome", outcome: "output", output: "activity" };
const LEVEL_BADGES = {
  goal: "badge-primary",
  outcome: "badge-success",
  output: "badge-warning",
  activity: "badge-gray",
};

export const useLevelLabel = () => {
  const { t } = useLanguage();
  return (level) =>
    ({
      goal: t("pmGoal", "Goal"),
      outcome: t("pmOutcome", "Outcome"),
      output: t("pmOutput", "Output"),
      activity: t("pmActivity", "Activity"),
    }[level] || level);
};

const ProjectLogframe = ({ project, can }) => {
  const { t } = useLanguage();
  const levelLabel = useLevelLabel();
  const { data, isLoading, error, refetch } = useProjectLogframe(project.id);
  const { data: activities = [] } = useProjectActivities(project.id);
  const deleteItem = useDeleteLogframeItem();
  // { mode: 'add', level, parent } | { mode: 'edit', item }
  const [form, setForm] = useState(null);

  if (isLoading) return <LoadingSpinner message={t("pmLoadingLogframe", "Loading logframe...")} />;
  if (error) return <ErrorMessage message={error.response?.data?.message || error.message} onRetry={refetch} />;

  const tree = data?.tree || [];
  const unlinked = data?.unlinked_indicators || [];

  const handleDelete = async (item) => {
    if (!window.confirm(`${t("pmDeleteRowConfirm", "Delete logframe row")} ${item.code}?`)) return;
    try {
      await deleteItem.mutateAsync(item.id);
    } catch {
      // Reported by the api.js interceptor (409 while it has children or indicators)
    }
  };

  const renderNode = (node, depth) => (
    <li key={node.id}>
      <div
        className="rounded-md border border-gray-200 dark:border-gray-700 p-3 bg-white dark:bg-gray-800"
        style={{ marginInlineStart: `${depth * 1.25}rem` }}
      >
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="flex items-center gap-x-2">
              <span className={`badge ${LEVEL_BADGES[node.level] || "badge-gray"}`}>{levelLabel(node.level)}</span>
              <span className="text-sm font-semibold">{node.code}</span>
            </div>
            <p className="text-sm text-gray-800 dark:text-gray-200 mt-1">{node.statement}</p>
            {node.assumptions && (
              <p className="text-xs text-gray-500 mt-1">
                {t("pmAssumptions", "Assumptions")}: {node.assumptions}
              </p>
            )}
            {node.activity_id && (
              <p className="text-xs text-gray-500 mt-1">
                {t("pmWorkPlanActivity", "Work plan activity")}:{" "}
                {(() => {
                  const a = activities.find((x) => x.id === node.activity_id);
                  return a ? `${a.code} - ${a.name}` : `#${node.activity_id}`;
                })()}
              </p>
            )}
          </div>
          {can.update && (
            <div className="flex items-center gap-x-2 flex-shrink-0">
              {CHILD_LEVEL[node.level] && (
                <button
                  className="text-indigo-600 hover:text-indigo-900 text-xs flex items-center"
                  onClick={() => setForm({ mode: "add", level: CHILD_LEVEL[node.level], parent: node })}
                >
                  <Plus className="h-3 w-3 mr-0.5" />
                  {levelLabel(CHILD_LEVEL[node.level])}
                </button>
              )}
              <button
                className="text-indigo-600 hover:text-indigo-900"
                title={t("edit", "Edit")}
                onClick={() => setForm({ mode: "edit", item: node })}
              >
                <Edit className="h-4 w-4" />
              </button>
              <button
                className="text-red-600 hover:text-red-800"
                title={t("delete", "Delete")}
                disabled={deleteItem.isLoading}
                onClick={() => handleDelete(node)}
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </div>
          )}
        </div>
        {(node.indicators || []).length > 0 && (
          <IndicatorMiniList indicators={node.indicators} />
        )}
      </div>
      {(node.children || []).length > 0 && (
        <ul className="mt-2 space-y-2">{node.children.map((child) => renderNode(child, depth + 1))}</ul>
      )}
    </li>
  );

  return (
    <div className="space-y-3">
      <SectionTitle
        action={
          can.update && (
            <button className="btn-primary btn-sm" onClick={() => setForm({ mode: "add", level: "goal", parent: null })}>
              <Plus className="h-4 w-4 mr-1" />
              {t("pmAddGoal", "Add goal")}
            </button>
          )
        }
      >
        {t("pmLogframe", "Logframe")}
      </SectionTitle>

      {form && (
        <InlinePanel
          title={
            form.mode === "edit"
              ? `${t("edit", "Edit")} ${levelLabel(form.item.level)} ${form.item.code}`
              : `${t("add", "Add")} ${levelLabel(form.level)}${form.parent ? ` (${form.parent.code})` : ""}`
          }
          onClose={() => setForm(null)}
        >
          <LogframeForm
            key={form.mode === "edit" ? form.item.id : `new-${form.level}-${form.parent?.id || 0}`}
            projectId={project.id}
            form={form}
            activities={activities}
            onDone={() => setForm(null)}
          />
        </InlinePanel>
      )}

      {tree.length === 0 ? (
        <p className="text-sm text-gray-500">{t("pmNoLogframe", "No logframe yet. Start with the project goal.")}</p>
      ) : (
        <ul className="space-y-2">{tree.map((node) => renderNode(node, 0))}</ul>
      )}

      {unlinked.length > 0 && (
        <div>
          <SectionTitle>{t("pmUnlinkedIndicators", "Indicators not linked to a logframe row")}</SectionTitle>
          <IndicatorMiniList indicators={unlinked} />
        </div>
      )}
    </div>
  );
};

const IndicatorMiniList = ({ indicators }) => {
  const { t } = useLanguage();
  return (
    <ul className="mt-2 border-t border-gray-100 dark:border-gray-700 pt-2 space-y-1">
      {indicators.map((indicator) => (
        <li key={indicator.id} className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <span className="text-gray-700 dark:text-gray-300">
            <span className="font-medium">{indicator.code}</span> {indicator.name} - {t("pmTarget", "Target")}{" "}
            {indicator.target_value}
            {indicator.unit ? ` ${indicator.unit}` : ""}
            {indicator.latest_value !== null && indicator.latest_value !== undefined
              ? ` | ${t("pmLatest", "Latest")} ${indicator.latest_value}`
              : ""}
          </span>
          <span className="w-32">
            <ProgressBar value={indicator.achievement_pct} color="bg-indigo-500" />
          </span>
        </li>
      ))}
    </ul>
  );
};

const LogframeForm = ({ projectId, form, activities, onDone }) => {
  const { t } = useLanguage();
  const createItem = useCreateLogframeItem();
  const updateItem = useUpdateLogframeItem();
  const item = form.mode === "edit" ? form.item : null;
  const level = item ? item.level : form.level;
  const [values, setValues] = useState({
    code: item?.code || "",
    statement: item?.statement || "",
    assumptions: item?.assumptions || "",
    activity_id: item?.activity_id ? String(item.activity_id) : "",
  });
  const loading = createItem.isLoading || updateItem.isLoading;
  const setField = (name, value) => setValues((prev) => ({ ...prev, [name]: value }));
  const valid = values.code.trim() && values.statement.trim();

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!valid) return;
    const data = {
      code: values.code.trim(),
      statement: values.statement.trim(),
      assumptions: values.assumptions.trim() || null,
    };
    if (level === "activity") data.activity_id = values.activity_id ? Number(values.activity_id) : null;
    try {
      if (item) await updateItem.mutateAsync({ itemId: item.id, data });
      else
        await createItem.mutateAsync({
          projectId,
          data: { ...data, level, parent_id: form.parent ? form.parent.id : null },
        });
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
            onChange={(e) => setField("code", e.target.value)}
          />
        </Field>
        <Field label={`${t("pmStatement", "Statement")} *`} className="sm:col-span-3">
          <input
            type="text"
            className="form-input"
            value={values.statement}
            onChange={(e) => setField("statement", e.target.value)}
          />
        </Field>
      </div>
      <Field label={t("pmAssumptions", "Assumptions")}>
        <textarea
          rows={2}
          className="form-textarea"
          value={values.assumptions}
          onChange={(e) => setField("assumptions", e.target.value)}
        />
      </Field>
      {level === "activity" && (
        <Field label={t("pmWorkPlanActivity", "Work plan activity")}>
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
      )}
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

export default ProjectLogframe;

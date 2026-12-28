// frontend/src/components/Projects/ProjectIndicators.jsx - MEL indicators:
// baseline, target, latest measurement and achievement; measurements are
// recorded by users with mel_update.
import { ChevronDown, ChevronRight, Edit, Plus, Save, Trash2 } from "lucide-react";
import { Fragment, useState } from "react";
import { useLanguage } from "../../contexts/LanguageContext";
import {
  useAddMeasurement,
  useCreateIndicator,
  useDeleteMeasurement,
  useProjectIndicators,
  useProjectLogframe,
  useUpdateIndicator,
} from "../../hooks/useApi/projects";
import { InlinePanel, numOrNull, ProgressBar, SectionTitle, useFmtDate } from "../Grants/shared";
import { EmptyRow, Field, todayIso } from "../Treasury/shared";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";
import { useLevelLabel } from "./ProjectLogframe";

const ProjectIndicators = ({ project, can }) => {
  const { t } = useLanguage();
  const fmtDate = useFmtDate();
  const { data, isLoading, error, refetch } = useProjectIndicators(project.id);
  const { data: logframe } = useProjectLogframe(project.id);
  const [editing, setEditing] = useState(null);
  const [expanded, setExpanded] = useState(null); // indicator id

  if (isLoading) return <LoadingSpinner message={t("pmLoadingIndicators", "Loading indicators...")} />;
  if (error) return <ErrorMessage message={error.response?.data?.message || error.message} onRetry={refetch} />;

  const indicators = data?.indicators || [];
  const items = logframe?.items || [];
  const itemLabel = (id) => {
    const item = items.find((i) => i.id === id);
    return item ? item.code : "-";
  };
  const colSpan = can.update ? 8 : 7;

  return (
    <div className="space-y-3">
      <SectionTitle
        action={
          can.update &&
          !editing && (
            <button className="btn-primary btn-sm" onClick={() => setEditing({})}>
              <Plus className="h-4 w-4 mr-1" />
              {t("pmAddIndicator", "Add indicator")}
            </button>
          )
        }
      >
        {t("pmIndicators", "Indicators")} ({indicators.length})
      </SectionTitle>

      {editing && (
        <InlinePanel
          title={editing.id ? t("pmEditIndicator", "Edit indicator") : t("pmAddIndicator", "Add indicator")}
          onClose={() => setEditing(null)}
        >
          <IndicatorForm
            key={editing.id || "new"}
            projectId={project.id}
            indicator={editing.id ? editing : null}
            items={items}
            onDone={() => setEditing(null)}
          />
        </InlinePanel>
      )}

      <div className="overflow-x-auto">
        <table className="table">
          <thead className="bg-gray-50 dark:bg-gray-700">
            <tr>
              <th className="table-header">{t("pmIndicator", "Indicator")}</th>
              <th className="table-header">{t("pmLogframeRow", "Logframe")}</th>
              <th className="table-header text-right">{t("pmBaseline", "Baseline")}</th>
              <th className="table-header text-right">{t("pmTarget", "Target")}</th>
              <th className="table-header text-right">{t("pmLatest", "Latest")}</th>
              <th className="table-header">{t("pmAchievement", "Achievement")}</th>
              <th className="table-header">{t("pmMeasurements", "Measurements")}</th>
              {can.update && <th className="table-header">{t("pmActions", "Actions")}</th>}
            </tr>
          </thead>
          <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
            {indicators.length === 0 ? (
              <EmptyRow colSpan={colSpan}>{t("pmNoIndicators", "No indicators yet")}</EmptyRow>
            ) : (
              indicators.map((indicator) => (
                <Fragment key={indicator.id}>
                  <tr className={indicator.is_active ? "" : "opacity-60"}>
                    <td className="table-cell">
                      <div className="text-sm font-medium">
                        {indicator.code} - {indicator.name}
                      </div>
                      <div className="text-xs text-gray-500">
                        {[indicator.unit, indicator.frequency].filter(Boolean).join(" | ")}
                        {indicator.target_date ? ` | ${t("pmTargetDate", "Target date")} ${fmtDate(indicator.target_date)}` : ""}
                      </div>
                    </td>
                    <td className="table-cell text-sm">{itemLabel(indicator.logframe_item_id)}</td>
                    <td className="table-cell text-right text-sm">{indicator.baseline_value}</td>
                    <td className="table-cell text-right text-sm">{indicator.target_value}</td>
                    <td className="table-cell text-right text-sm">
                      {indicator.latest_value ?? "-"}
                      {indicator.latest_date && (
                        <div className="text-xs text-gray-500">{fmtDate(indicator.latest_date)}</div>
                      )}
                    </td>
                    <td className="table-cell">
                      <ProgressBar value={indicator.achievement_pct} color="bg-indigo-500" />
                    </td>
                    <td className="table-cell">
                      <button
                        className="text-indigo-600 hover:text-indigo-900 text-xs flex items-center"
                        onClick={() => setExpanded(expanded === indicator.id ? null : indicator.id)}
                      >
                        {expanded === indicator.id ? (
                          <ChevronDown className="h-3 w-3 mr-0.5" />
                        ) : (
                          <ChevronRight className="h-3 w-3 mr-0.5" />
                        )}
                        {(indicator.measurements || []).length}
                      </button>
                    </td>
                    {can.update && (
                      <td className="table-cell">
                        <button
                          className="text-indigo-600 hover:text-indigo-900"
                          title={t("edit", "Edit")}
                          onClick={() => setEditing(indicator)}
                        >
                          <Edit className="h-4 w-4" />
                        </button>
                      </td>
                    )}
                  </tr>
                  {expanded === indicator.id && (
                    <tr>
                      <td colSpan={colSpan} className="table-cell bg-gray-50 dark:bg-gray-900/30">
                        <Measurements indicator={indicator} canMeasure={can.measure} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
};

const Measurements = ({ indicator, canMeasure }) => {
  const { t } = useLanguage();
  const fmtDate = useFmtDate();
  const addMeasurement = useAddMeasurement();
  const deleteMeasurement = useDeleteMeasurement();
  const [values, setValues] = useState({ measured_on: todayIso(), value: "", notes: "" });
  const measurements = indicator.measurements || [];
  const valid = values.measured_on && values.value !== "";

  const handleAdd = async (e) => {
    e.preventDefault();
    if (!valid) return;
    try {
      await addMeasurement.mutateAsync({
        indicatorId: indicator.id,
        measured_on: values.measured_on,
        value: Number(values.value),
        notes: values.notes.trim() || null,
      });
      setValues({ measured_on: todayIso(), value: "", notes: "" });
    } catch {
      // Reported by the api.js interceptor
    }
  };

  const handleDelete = async (measurement) => {
    if (!window.confirm(t("pmDeleteMeasurementConfirm", "Delete this measurement?"))) return;
    try {
      await deleteMeasurement.mutateAsync(measurement.id);
    } catch {
      // Reported by the api.js interceptor
    }
  };

  return (
    <div className="space-y-3">
      {measurements.length === 0 ? (
        <p className="text-sm text-gray-500">{t("pmNoMeasurements", "No measurements recorded")}</p>
      ) : (
        <ul className="text-sm divide-y divide-gray-200 dark:divide-gray-700">
          {measurements.map((m) => (
            <li key={m.id} className="py-1 flex items-center justify-between gap-3">
              <span>
                {fmtDate(m.measured_on)}: <span className="font-medium">{m.value}</span>
                {indicator.unit ? ` ${indicator.unit}` : ""}
                {m.notes && <span className="text-gray-500"> - {m.notes}</span>}
              </span>
              {canMeasure && (
                <button
                  className="text-red-600 hover:text-red-800"
                  title={t("delete", "Delete")}
                  disabled={deleteMeasurement.isLoading}
                  onClick={() => handleDelete(m)}
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {canMeasure && (
        <form onSubmit={handleAdd} className="grid grid-cols-1 sm:grid-cols-12 gap-2 items-end">
          <Field label={t("pmMeasuredOn", "Measured on")} className="sm:col-span-3">
            <input
              type="date"
              className="form-input text-sm"
              max={todayIso()}
              value={values.measured_on}
              onChange={(e) => setValues((p) => ({ ...p, measured_on: e.target.value }))}
            />
          </Field>
          <Field label={t("gmValue", "Value")} className="sm:col-span-2">
            <input
              type="number"
              step="any"
              className="form-input text-sm"
              value={values.value}
              onChange={(e) => setValues((p) => ({ ...p, value: e.target.value }))}
            />
          </Field>
          <Field label={t("gmNotes", "Notes")} className="sm:col-span-5">
            <input
              type="text"
              className="form-input text-sm"
              value={values.notes}
              onChange={(e) => setValues((p) => ({ ...p, notes: e.target.value }))}
            />
          </Field>
          <button
            type="submit"
            className="btn-primary btn-sm sm:col-span-2"
            disabled={addMeasurement.isLoading || !valid}
          >
            <Plus className="h-4 w-4 mr-1" />
            {t("pmAddMeasurement", "Add measurement")}
          </button>
        </form>
      )}
    </div>
  );
};

const IndicatorForm = ({ projectId, indicator, items, onDone }) => {
  const { t } = useLanguage();
  const levelLabel = useLevelLabel();
  const createIndicator = useCreateIndicator();
  const updateIndicator = useUpdateIndicator();
  const [values, setValues] = useState({
    code: indicator?.code || "",
    name: indicator?.name || "",
    unit: indicator?.unit || "",
    baseline_value: indicator?.baseline_value ?? 0,
    target_value: indicator?.target_value ?? "",
    baseline_date: indicator?.baseline_date || "",
    target_date: indicator?.target_date || "",
    frequency: indicator?.frequency || "",
    means_of_verification: indicator?.means_of_verification || "",
    logframe_item_id: indicator?.logframe_item_id ? String(indicator.logframe_item_id) : "",
    is_active: indicator?.is_active ?? true,
  });
  const loading = createIndicator.isLoading || updateIndicator.isLoading;
  const setField = (name, value) => setValues((prev) => ({ ...prev, [name]: value }));
  const valid = values.code.trim() && values.name.trim() && values.target_value !== "";

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!valid) return;
    const data = {
      code: values.code.trim(),
      name: values.name.trim(),
      unit: values.unit.trim() || null,
      baseline_value: numOrNull(values.baseline_value) ?? 0,
      target_value: Number(values.target_value),
      baseline_date: values.baseline_date || null,
      target_date: values.target_date || null,
      frequency: values.frequency.trim() || null,
      means_of_verification: values.means_of_verification.trim() || null,
      logframe_item_id: values.logframe_item_id ? Number(values.logframe_item_id) : null,
      is_active: values.is_active,
    };
    try {
      if (indicator) await updateIndicator.mutateAsync({ indicatorId: indicator.id, data });
      else await createIndicator.mutateAsync({ projectId, data });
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
        <Field label={`${t("name", "Name")} *`} className="sm:col-span-3">
          <input
            type="text"
            maxLength={300}
            className="form-input"
            value={values.name}
            onChange={(e) => setField("name", e.target.value)}
          />
        </Field>
        <Field label={t("pmUnit", "Unit")}>
          <input
            type="text"
            maxLength={50}
            className="form-input"
            value={values.unit}
            onChange={(e) => setField("unit", e.target.value)}
          />
        </Field>
        <Field label={t("pmBaseline", "Baseline")}>
          <input
            type="number"
            step="any"
            className="form-input"
            value={values.baseline_value}
            onChange={(e) => setField("baseline_value", e.target.value)}
          />
        </Field>
        <Field label={`${t("pmTarget", "Target")} *`}>
          <input
            type="number"
            step="any"
            className="form-input"
            value={values.target_value}
            onChange={(e) => setField("target_value", e.target.value)}
          />
        </Field>
        <Field label={t("pmFrequency", "Frequency")}>
          <input
            type="text"
            maxLength={20}
            className="form-input"
            placeholder={t("pmFrequencyHint", "e.g. quarterly")}
            value={values.frequency}
            onChange={(e) => setField("frequency", e.target.value)}
          />
        </Field>
        <Field label={t("pmBaselineDate", "Baseline date")}>
          <input
            type="date"
            className="form-input"
            value={values.baseline_date}
            onChange={(e) => setField("baseline_date", e.target.value)}
          />
        </Field>
        <Field label={t("pmTargetDate", "Target date")}>
          <input
            type="date"
            className="form-input"
            value={values.target_date}
            onChange={(e) => setField("target_date", e.target.value)}
          />
        </Field>
        <Field label={t("pmLogframeRow", "Logframe")} className="sm:col-span-2">
          <select
            className="form-select"
            value={values.logframe_item_id}
            onChange={(e) => setField("logframe_item_id", e.target.value)}
          >
            <option value="">-</option>
            {items.map((item) => (
              <option key={item.id} value={item.id}>
                {levelLabel(item.level)} {item.code} - {item.statement}
              </option>
            ))}
          </select>
        </Field>
      </div>
      <Field label={t("pmMeansOfVerification", "Means of verification")}>
        <textarea
          rows={2}
          className="form-textarea"
          value={values.means_of_verification}
          onChange={(e) => setField("means_of_verification", e.target.value)}
        />
      </Field>
      {indicator && (
        <label className="flex items-center gap-x-2 text-sm">
          <input
            type="checkbox"
            className="rounded-sm border-gray-300 text-indigo-600"
            checked={values.is_active}
            onChange={(e) => setField("is_active", e.target.checked)}
          />
          {t("active", "Active")}
        </label>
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

export default ProjectIndicators;

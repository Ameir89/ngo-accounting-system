// frontend/src/components/Procurement/ThresholdsTab.jsx - procurement
// thresholds (G24): by base-currency amount (and optionally donor) the method
// (direct / RFQ / tender) and the minimum number of quotations.
import { Edit, Plus } from "lucide-react";
import { useState } from "react";
import { useAuth } from "../../contexts/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import { useDonors } from "../../hooks/useApi/other";
import { useProcurementThresholds, useSaveThreshold } from "../../hooks/useApi/procurement";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";
import Modal from "../UI/Modal";
import { EmptyRow, Field, METHOD_LABELS, TableShell, apiErrorMessage } from "./shared";

const METHODS = ["direct", "rfq", "tender"];

const ThresholdForm = ({ threshold, onDone }) => {
  const { t } = useLanguage();
  const { hasPermission } = useAuth();
  const save = useSaveThreshold();
  const { data: donorsData } = useDonors({ per_page: 100 }, { enabled: hasPermission("donor_read") });
  const donors = donorsData?.donors || [];
  const [form, setForm] = useState({
    donor_id: threshold?.donor_id ? String(threshold.donor_id) : "",
    min_amount: threshold ? String(threshold.min_amount) : "0",
    max_amount: threshold?.max_amount !== null && threshold?.max_amount !== undefined ? String(threshold.max_amount) : "",
    method: threshold?.method || "rfq",
    min_quotations: threshold ? String(threshold.min_quotations) : "3",
    description: threshold?.description || "",
    is_active: threshold ? threshold.is_active : true,
  });
  const [error, setError] = useState("");
  const set = (field) => (e) => setForm((prev) => ({ ...prev, [field]: e.target.value }));

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    const min = Number(form.min_amount);
    if (Number.isNaN(min) || min < 0) return setError(t("The minimum amount must be 0 or more."));
    if (form.max_amount !== "" && Number(form.max_amount) <= min) {
      return setError(t("The maximum amount must be above the minimum."));
    }
    if (!(Number(form.min_quotations) >= 1)) return setError(t("At least one quotation is required."));
    const data = {
      donor_id: form.donor_id ? Number(form.donor_id) : null,
      min_amount: min,
      max_amount: form.max_amount === "" ? null : Number(form.max_amount),
      method: form.method,
      min_quotations: Number(form.min_quotations),
      description: form.description.trim() || null,
      is_active: form.is_active,
    };
    try {
      await save.mutateAsync({ id: threshold?.id, data });
      onDone();
    } catch (err) {
      setError(apiErrorMessage(err));
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <Field label={t("Donor")} hint={t("Blank = applies to every purchase.")}>
          <select className="form-select" value={form.donor_id} onChange={set("donor_id")}>
            <option value="">{t("All donors")}</option>
            {donors.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label={`${t("Method")} *`}>
          <select className="form-select" value={form.method} onChange={set("method")}>
            {METHODS.map((m) => (
              <option key={m} value={m}>
                {t(METHOD_LABELS[m])}
              </option>
            ))}
          </select>
        </Field>
        <Field label={`${t("Minimum amount")} *`} hint={t("Base currency, inclusive.")}>
          <input type="number" min="0" step="0.01" className="form-input" value={form.min_amount} onChange={set("min_amount")} required />
        </Field>
        <Field label={t("Maximum amount")} hint={t("Exclusive; blank = no upper limit.")}>
          <input type="number" min="0" step="0.01" className="form-input" value={form.max_amount} onChange={set("max_amount")} />
        </Field>
        <Field label={`${t("Minimum quotations")} *`}>
          <input type="number" min="1" step="1" className="form-input" value={form.min_quotations} onChange={set("min_quotations")} required />
        </Field>
        <Field label={t("Description")}>
          <input className="form-input" value={form.description} onChange={set("description")} />
        </Field>
        <label className="flex items-center text-sm text-gray-700 dark:text-gray-300">
          <input
            type="checkbox"
            className="form-checkbox mr-2 rtl:ml-2 rtl:mr-0"
            checked={form.is_active}
            onChange={(e) => setForm((prev) => ({ ...prev, is_active: e.target.checked }))}
          />
          {t("Active")}
        </label>
      </div>
      {error && <p className="text-sm text-red-600">{error}</p>}
      <div className="flex justify-end space-x-3 rtl:space-x-reverse">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={save.isLoading}>
          {t("cancel")}
        </button>
        <button type="submit" className="btn-primary" disabled={save.isLoading}>
          {save.isLoading ? t("Saving...") : t("save")}
        </button>
      </div>
    </form>
  );
};

const ThresholdsTab = () => {
  const { t, formatCurrency } = useLanguage();
  const { hasPermission } = useAuth();
  const canManage = hasPermission("procurement_policy_manage");
  const { data, isLoading, error, refetch } = useProcurementThresholds();
  const [editing, setEditing] = useState(null); // { threshold } | null
  const thresholds = data?.thresholds || [];

  return (
    <div className="card card-body space-y-4">
      <div className="flex items-center justify-between">
        <p className="text-sm text-gray-500 dark:text-gray-400">
          {t("The strictest matching rule decides the method and the minimum quotations of a requisition.")}
        </p>
        {canManage && (
          <button className="btn-primary" onClick={() => setEditing({ threshold: null })}>
            <Plus className="h-4 w-4 mr-2" />
            {t("Add threshold")}
          </button>
        )}
      </div>
      {isLoading ? (
        <LoadingSpinner message={t("loading")} />
      ) : error ? (
        <ErrorMessage message={apiErrorMessage(error)} onRetry={refetch} />
      ) : (
        <TableShell
          headers={[
            t("Donor"),
            { label: t("Minimum amount"), right: true },
            { label: t("Maximum amount"), right: true },
            t("Method"),
            t("Minimum quotations"),
            t("Description"),
            t("status"),
            "",
          ]}
        >
          {thresholds.length === 0 ? (
            <EmptyRow colSpan={8}>{t("No thresholds: every purchase is a direct purchase with one quotation.")}</EmptyRow>
          ) : (
            thresholds.map((rule) => (
              <tr key={rule.id} className={rule.is_active ? "" : "opacity-60"}>
                <td className="table-cell">{rule.donor || t("All donors")}</td>
                <td className="table-cell text-right">{formatCurrency(rule.min_amount)}</td>
                <td className="table-cell text-right">{rule.max_amount !== null ? formatCurrency(rule.max_amount) : t("No limit")}</td>
                <td className="table-cell">{t(METHOD_LABELS[rule.method] || rule.method)}</td>
                <td className="table-cell">{rule.min_quotations}</td>
                <td className="table-cell text-gray-500">{rule.description || "-"}</td>
                <td className="table-cell">
                  <span className={`badge ${rule.is_active ? "badge-success" : "badge-gray"}`}>
                    {rule.is_active ? t("Active") : t("Inactive")}
                  </span>
                </td>
                <td className="table-cell">
                  {canManage && (
                    <button className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400" title={t("edit")} onClick={() => setEditing({ threshold: rule })}>
                      <Edit className="h-4 w-4" />
                    </button>
                  )}
                </td>
              </tr>
            ))
          )}
        </TableShell>
      )}
      <Modal
        isOpen={!!editing}
        onClose={() => setEditing(null)}
        title={editing?.threshold ? t("Edit threshold") : t("Add threshold")}
        size="lg"
      >
        {editing && <ThresholdForm threshold={editing.threshold} onDone={() => setEditing(null)} />}
      </Modal>
    </div>
  );
};

export default ThresholdsTab;

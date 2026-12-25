// frontend/src/components/Governance/ApprovalMatrixSettings.jsx - approval
// matrix (G25): per document type (and optionally unit), the amount band
// (base currency) and who may approve: a role or a named user.
import { Ban, Edit, Plus } from "lucide-react";
import { useState } from "react";
import { useAuth } from "../../contexts/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import { useRoles } from "../../hooks/useApi/admin";
import {
  DOCUMENT_TYPES,
  useApprovalRules,
  useDeactivateApprovalRule,
  useOrgUnits,
  useSaveApprovalRule,
} from "../../hooks/useApi/governance";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";
import Modal from "../UI/Modal";
import { DOCUMENT_TYPE_LABELS, useUserOptions } from "./shared";

const apiMessage = (error) => error?.response?.data?.message || error?.message || "";

const RuleForm = ({ rule, documentTypes, onDone }) => {
  const { t } = useLanguage();
  const { hasPermission } = useAuth();
  const save = useSaveApprovalRule();
  const { data: unitsData } = useOrgUnits({ enabled: hasPermission("org_unit_read") });
  const { data: rolesData } = useRoles({ enabled: hasPermission("user_read") });
  const users = useUserOptions();
  const units = unitsData?.org_units || [];
  const roles = rolesData?.roles || [];
  const [form, setForm] = useState({
    document_type: rule?.document_type || documentTypes[0],
    org_unit_id: rule?.org_unit_id ? String(rule.org_unit_id) : "",
    min_amount: rule ? String(rule.min_amount) : "0",
    max_amount: rule?.max_amount !== null && rule?.max_amount !== undefined ? String(rule.max_amount) : "",
    approver: rule?.approver_user_id ? "user" : "role",
    approver_role_id: rule?.approver_role_id ? String(rule.approver_role_id) : "",
    approver_user_id: rule?.approver_user_id ? String(rule.approver_user_id) : "",
    description: rule?.description || "",
    is_active: rule ? rule.is_active : true,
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
    const byUser = form.approver === "user";
    if (byUser ? !form.approver_user_id : !form.approver_role_id) {
      return setError(t("Choose the approver role or user."));
    }
    const data = {
      document_type: form.document_type,
      org_unit_id: form.org_unit_id ? Number(form.org_unit_id) : null,
      min_amount: min,
      max_amount: form.max_amount === "" ? null : Number(form.max_amount),
      approver_role_id: byUser ? null : Number(form.approver_role_id),
      approver_user_id: byUser ? Number(form.approver_user_id) : null,
      description: form.description.trim() || null,
      is_active: form.is_active,
    };
    try {
      await save.mutateAsync({ id: rule?.id, data });
      onDone();
    } catch (err) {
      setError(apiMessage(err));
    }
  };

  const label = (text, required) => (
    <span className="font-medium text-gray-700 dark:text-gray-300">
      {t(text)}
      {required ? " *" : ""}
    </span>
  );

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <label className="block text-sm">
          {label("Document type", true)}
          <select className="form-select mt-1" value={form.document_type} onChange={set("document_type")}>
            {documentTypes.map((type) => (
              <option key={type} value={type}>
                {t(DOCUMENT_TYPE_LABELS[type] || type)}
              </option>
            ))}
          </select>
        </label>
        <label className="block text-sm">
          {label("Unit")}
          <select className="form-select mt-1" value={form.org_unit_id} onChange={set("org_unit_id")}>
            <option value="">{t("All units")}</option>
            {units.map((u) => (
              <option key={u.id} value={u.id}>
                {u.code} - {u.name}
              </option>
            ))}
          </select>
        </label>
        <label className="block text-sm">
          {label("Minimum amount", true)}
          <input type="number" min="0" step="0.01" className="form-input mt-1" value={form.min_amount} onChange={set("min_amount")} required />
        </label>
        <label className="block text-sm">
          {label("Maximum amount")}
          <input type="number" min="0" step="0.01" className="form-input mt-1" value={form.max_amount} onChange={set("max_amount")} placeholder={t("No limit")} />
        </label>
        <div className="text-sm md:col-span-2">
          {label("Approver", true)}
          <div className="mt-1 flex gap-4">
            {["role", "user"].map((kind) => (
              <label key={kind} className="flex items-center">
                <input
                  type="radio"
                  className="mr-1 rtl:ml-1 rtl:mr-0"
                  checked={form.approver === kind}
                  onChange={() => setForm((prev) => ({ ...prev, approver: kind }))}
                />
                {kind === "role" ? t("Role") : t("User")}
              </label>
            ))}
          </div>
          {form.approver === "role" ? (
            <select className="form-select mt-2" value={form.approver_role_id} onChange={set("approver_role_id")}>
              <option value="">{t("Select role")}</option>
              {roles.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name}
                </option>
              ))}
            </select>
          ) : (
            <select className="form-select mt-2" value={form.approver_user_id} onChange={set("approver_user_id")}>
              <option value="">{t("Select user")}</option>
              {users.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.label}
                </option>
              ))}
            </select>
          )}
        </div>
        <label className="block text-sm md:col-span-2">
          {label("Description")}
          <input className="form-input mt-1" value={form.description} onChange={set("description")} maxLength={200} />
        </label>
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

const ApprovalMatrixSettings = () => {
  const { t, formatCurrency } = useLanguage();
  const { hasPermission } = useAuth();
  const canManage = hasPermission("approval_rule_manage");
  const [documentType, setDocumentType] = useState("");
  const { data, isLoading, error, refetch } = useApprovalRules({ document_type: documentType });
  const deactivate = useDeactivateApprovalRule();
  const [editing, setEditing] = useState(null); // { rule } | null
  const rules = data?.rules || [];
  const documentTypes = data?.document_types || DOCUMENT_TYPES;

  const handleDeactivate = async (rule) => {
    if (!window.confirm(t("Deactivate this approval rule?"))) return;
    try {
      await deactivate.mutateAsync(rule.id);
    } catch {
      // Reported by the api.js interceptor
    }
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-md font-medium text-gray-900 dark:text-white">{t("Approval matrix")}</h4>
        <div className="flex gap-2">
          <select className="form-select w-56" value={documentType} onChange={(e) => setDocumentType(e.target.value)}>
            <option value="">{t("All document types")}</option>
            {documentTypes.map((type) => (
              <option key={type} value={type}>
                {t(DOCUMENT_TYPE_LABELS[type] || type)}
              </option>
            ))}
          </select>
          {canManage && (
            <button className="btn-primary btn-sm" onClick={() => setEditing({ rule: null })}>
              <Plus className="h-4 w-4 mr-1" />
              {t("Add rule")}
            </button>
          )}
        </div>
      </div>
      <p className="text-xs text-gray-500 dark:text-gray-400">
        {t("When a document type has active rules, the approver must match a rule for the document amount (base currency) and unit. Without rules, the approve permission is enough.")}
      </p>
      {isLoading ? (
        <LoadingSpinner size="sm" message={t("loading")} />
      ) : error ? (
        <ErrorMessage message={apiMessage(error)} onRetry={refetch} />
      ) : (
        <div className="overflow-x-auto">
          <table className="table">
            <thead className="bg-gray-50 dark:bg-gray-700">
              <tr>
                <th className="table-header">{t("Document type")}</th>
                <th className="table-header">{t("Unit")}</th>
                <th className="table-header text-right">{t("Minimum amount")}</th>
                <th className="table-header text-right">{t("Maximum amount")}</th>
                <th className="table-header">{t("Approver")}</th>
                <th className="table-header">{t("Description")}</th>
                <th className="table-header">{t("status")}</th>
                <th className="table-header" />
              </tr>
            </thead>
            <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
              {rules.length === 0 ? (
                <tr>
                  <td colSpan={8} className="table-cell text-center text-gray-500 py-6">
                    {t("No approval rules")}
                  </td>
                </tr>
              ) : (
                rules.map((rule) => (
                  <tr key={rule.id} className={rule.is_active ? "" : "opacity-60"}>
                    <td className="table-cell">{t(DOCUMENT_TYPE_LABELS[rule.document_type] || rule.document_type)}</td>
                    <td className="table-cell">{rule.org_unit || t("All units")}</td>
                    <td className="table-cell text-right">{formatCurrency(rule.min_amount)}</td>
                    <td className="table-cell text-right">
                      {rule.max_amount !== null ? formatCurrency(rule.max_amount) : t("No limit")}
                    </td>
                    <td className="table-cell">
                      {rule.approver_user ? `@${rule.approver_user}` : rule.approver_role}
                    </td>
                    <td className="table-cell text-gray-500">{rule.description || "-"}</td>
                    <td className="table-cell">
                      <span className={`badge ${rule.is_active ? "badge-success" : "badge-gray"}`}>
                        {rule.is_active ? t("Active") : t("Inactive")}
                      </span>
                    </td>
                    <td className="table-cell whitespace-nowrap">
                      {canManage && (
                        <>
                          <button className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400 mr-2 rtl:ml-2 rtl:mr-0" title={t("edit")} onClick={() => setEditing({ rule })}>
                            <Edit className="h-4 w-4" />
                          </button>
                          {rule.is_active && (
                            <button className="text-red-600 hover:text-red-800" title={t("Deactivate")} disabled={deactivate.isLoading} onClick={() => handleDeactivate(rule)}>
                              <Ban className="h-4 w-4" />
                            </button>
                          )}
                        </>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      )}
      <Modal
        isOpen={!!editing}
        onClose={() => setEditing(null)}
        title={editing?.rule ? t("Edit approval rule") : t("Add approval rule")}
        size="lg"
      >
        {editing && <RuleForm rule={editing.rule} documentTypes={documentTypes} onDone={() => setEditing(null)} />}
      </Modal>
    </div>
  );
};

export default ApprovalMatrixSettings;

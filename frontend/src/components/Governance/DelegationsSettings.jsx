// frontend/src/components/Governance/DelegationsSettings.jsx - delegation of
// approval authority (G25) and "my approval authority" (own rules and
// rules delegated to me).
import { Plus, XCircle } from "lucide-react";
import { useState } from "react";
import { useAuth } from "../../contexts/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import {
  DOCUMENT_TYPES,
  useCreateDelegation,
  useDelegations,
  useMyAuthority,
  useRevokeDelegation,
} from "../../hooks/useApi/governance";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";
import Modal from "../UI/Modal";
import { DOCUMENT_TYPE_LABELS, useUserOptions } from "./shared";

const apiMessage = (error) => error?.response?.data?.message || error?.message || "";

const todayIso = () => {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
};

// ---------------------------------------------------------------- my authority
export const MyAuthority = () => {
  const { t, formatCurrency, formatDate } = useLanguage();
  const { data, isLoading, error, refetch } = useMyAuthority();
  if (isLoading) return <LoadingSpinner size="sm" message={t("loading")} />;
  if (error) return <ErrorMessage message={apiMessage(error)} onRetry={refetch} />;
  const band = (rule) =>
    `${formatCurrency(rule.min_amount)} - ${rule.max_amount !== null ? formatCurrency(rule.max_amount) : t("No limit")}`;
  const own = data?.own || [];
  const delegated = data?.delegated || [];
  return (
    <div className="space-y-2">
      <h4 className="text-md font-medium text-gray-900 dark:text-white">{t("My approval authority")}</h4>
      <p className="text-xs text-gray-500">
        {t("Data scope")}: {data?.data_scope === "unit" ? t("My unit only") : t("Whole organization")}
      </p>
      {own.length === 0 && delegated.length === 0 ? (
        <p className="text-sm text-gray-500">
          {t("No approval rule names you or your role. Where a document type has no rules, the approve permission is enough.")}
        </p>
      ) : (
        <ul className="text-sm divide-y divide-gray-200 dark:divide-gray-700">
          {own.map((rule) => (
            <li key={`own-${rule.id}`} className="py-1.5 flex flex-wrap gap-x-3">
              <span className="font-medium">{t(DOCUMENT_TYPE_LABELS[rule.document_type] || rule.document_type)}</span>
              <span>{band(rule)}</span>
              <span className="text-gray-500">{rule.org_unit || t("All units")}</span>
            </li>
          ))}
          {delegated.map((rule, index) => (
            <li key={`del-${rule.id}-${index}`} className="py-1.5 flex flex-wrap gap-x-3">
              <span className="font-medium">{t(DOCUMENT_TYPE_LABELS[rule.document_type] || rule.document_type)}</span>
              <span>{band(rule)}</span>
              <span className="text-gray-500">{rule.org_unit || t("All units")}</span>
              <span className="badge badge-info">
                {t("On behalf of")} @{rule.on_behalf_of} · {t("until")} {formatDate(rule.until)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
};

// ---------------------------------------------------------------- form
const DelegationForm = ({ onDone }) => {
  const { t } = useLanguage();
  const { user } = useAuth();
  const create = useCreateDelegation();
  const users = useUserOptions().filter((u) => u.id !== user?.id);
  const [form, setForm] = useState({
    delegate_id: "",
    start_date: todayIso(),
    end_date: "",
    document_types: [],
    reason: "",
  });
  const [error, setError] = useState("");
  const set = (field) => (e) => setForm((prev) => ({ ...prev, [field]: e.target.value }));

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    if (!form.delegate_id) return setError(t("Choose the delegate."));
    if (!form.end_date || form.end_date < form.start_date) {
      return setError(t("The end date must be on or after the start date."));
    }
    try {
      await create.mutateAsync({
        delegate_id: Number(form.delegate_id),
        start_date: form.start_date,
        end_date: form.end_date,
        document_types: form.document_types.length ? form.document_types : null,
        reason: form.reason.trim() || null,
      });
      onDone();
    } catch (err) {
      setError(apiMessage(err));
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <label className="block text-sm md:col-span-3">
          <span className="font-medium text-gray-700 dark:text-gray-300">{t("Delegate")} *</span>
          {users.length ? (
            <select className="form-select mt-1" value={form.delegate_id} onChange={set("delegate_id")}>
              <option value="">{t("Select user")}</option>
              {users.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.label}
                </option>
              ))}
            </select>
          ) : (
            <input
              type="number"
              min="1"
              className="form-input mt-1"
              placeholder={t("User id")}
              value={form.delegate_id}
              onChange={set("delegate_id")}
            />
          )}
        </label>
        <label className="block text-sm">
          <span className="font-medium text-gray-700 dark:text-gray-300">{t("Start date")} *</span>
          <input type="date" className="form-input mt-1" value={form.start_date} onChange={set("start_date")} required />
        </label>
        <label className="block text-sm">
          <span className="font-medium text-gray-700 dark:text-gray-300">{t("End date")} *</span>
          <input type="date" className="form-input mt-1" value={form.end_date} onChange={set("end_date")} required />
        </label>
        <div className="text-sm md:col-span-3">
          <span className="font-medium text-gray-700 dark:text-gray-300">{t("Document types")}</span>
          <p className="text-xs text-gray-500">{t("None selected = every document type.")}</p>
          <div className="mt-1 grid grid-cols-2 md:grid-cols-4 gap-1">
            {DOCUMENT_TYPES.map((type) => (
              <label key={type} className="flex items-center">
                <input
                  type="checkbox"
                  className="form-checkbox mr-2 rtl:ml-2 rtl:mr-0"
                  checked={form.document_types.includes(type)}
                  onChange={(e) =>
                    setForm((prev) => ({
                      ...prev,
                      document_types: e.target.checked
                        ? [...prev.document_types, type]
                        : prev.document_types.filter((x) => x !== type),
                    }))
                  }
                />
                {t(DOCUMENT_TYPE_LABELS[type])}
              </label>
            ))}
          </div>
        </div>
        <label className="block text-sm md:col-span-3">
          <span className="font-medium text-gray-700 dark:text-gray-300">{t("Reason")}</span>
          <input className="form-input mt-1" value={form.reason} onChange={set("reason")} maxLength={300} />
        </label>
      </div>
      {error && <p className="text-sm text-red-600">{error}</p>}
      <div className="flex justify-end space-x-3 rtl:space-x-reverse">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={create.isLoading}>
          {t("cancel")}
        </button>
        <button type="submit" className="btn-primary" disabled={create.isLoading}>
          {create.isLoading ? t("Saving...") : t("Delegate")}
        </button>
      </div>
    </form>
  );
};

// ---------------------------------------------------------------- list
const DelegationsSettings = () => {
  const { t, formatDate } = useLanguage();
  const { user, hasPermission } = useAuth();
  const canManage = hasPermission("delegation_manage");
  const isAdmin = hasPermission("approval_rule_manage");
  const { data, isLoading, error, refetch } = useDelegations({ enabled: canManage });
  const revoke = useRevokeDelegation();
  const [creating, setCreating] = useState(false);
  const delegations = data?.delegations || [];

  const handleRevoke = async (delegation) => {
    if (!window.confirm(t("Revoke this delegation?"))) return;
    try {
      await revoke.mutateAsync(delegation.id);
    } catch {
      // Reported by the api.js interceptor
    }
  };

  const direction = (d) => {
    if (d.delegator_id === user?.id) return t("Given");
    if (d.delegate_id === user?.id) return t("Received");
    return t("Other users");
  };

  return (
    <div className="space-y-6">
      <MyAuthority />
      {canManage && (
        <div className="space-y-3">
          <div className="flex items-center justify-between">
            <h4 className="text-md font-medium text-gray-900 dark:text-white">{t("Delegations")}</h4>
            <button className="btn-primary btn-sm" onClick={() => setCreating(true)}>
              <Plus className="h-4 w-4 mr-1" />
              {t("Delegate my authority")}
            </button>
          </div>
          {isLoading ? (
            <LoadingSpinner size="sm" message={t("loading")} />
          ) : error ? (
            <ErrorMessage message={apiMessage(error)} onRetry={refetch} />
          ) : (
            <div className="overflow-x-auto">
              <table className="table">
                <thead className="bg-gray-50 dark:bg-gray-700">
                  <tr>
                    <th className="table-header">{t("Direction")}</th>
                    <th className="table-header">{t("Delegator")}</th>
                    <th className="table-header">{t("Delegate")}</th>
                    <th className="table-header">{t("Period")}</th>
                    <th className="table-header">{t("Document types")}</th>
                    <th className="table-header">{t("Reason")}</th>
                    <th className="table-header">{t("status")}</th>
                    <th className="table-header" />
                  </tr>
                </thead>
                <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
                  {delegations.length === 0 ? (
                    <tr>
                      <td colSpan={8} className="table-cell text-center text-gray-500 py-6">
                        {t("No delegations")}
                      </td>
                    </tr>
                  ) : (
                    delegations.map((d) => (
                      <tr key={d.id} className={d.is_active ? "" : "opacity-60"}>
                        <td className="table-cell">{direction(d)}</td>
                        <td className="table-cell">@{d.delegator}</td>
                        <td className="table-cell">@{d.delegate}</td>
                        <td className="table-cell whitespace-nowrap">
                          {formatDate(d.start_date)} - {formatDate(d.end_date)}
                        </td>
                        <td className="table-cell text-xs">
                          {d.document_types
                            ? d.document_types.map((type) => t(DOCUMENT_TYPE_LABELS[type] || type)).join(", ")
                            : t("All document types")}
                        </td>
                        <td className="table-cell text-gray-500">{d.reason || "-"}</td>
                        <td className="table-cell">
                          {!d.is_active ? (
                            <span className="badge badge-gray">{t("Revoked")}</span>
                          ) : d.current ? (
                            <span className="badge badge-success">{t("Current")}</span>
                          ) : (
                            <span className="badge badge-info">{t("Scheduled / ended")}</span>
                          )}
                        </td>
                        <td className="table-cell">
                          {d.is_active && (d.delegator_id === user?.id || isAdmin) && (
                            <button className="text-red-600 hover:text-red-800" title={t("Revoke")} disabled={revoke.isLoading} onClick={() => handleRevoke(d)}>
                              <XCircle className="h-4 w-4" />
                            </button>
                          )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
      <Modal isOpen={creating} onClose={() => setCreating(false)} title={t("Delegate my authority")} size="lg">
        {creating && <DelegationForm onDone={() => setCreating(false)} />}
      </Modal>
    </div>
  );
};

export default DelegationsSettings;

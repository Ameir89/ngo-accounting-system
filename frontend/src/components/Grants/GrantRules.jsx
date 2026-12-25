// frontend/src/components/Grants/GrantRules.jsx - cost eligibility rules that
// apply to a grant: its own rules and the rules of its donor.
import { Ban, Plus, Save } from "lucide-react";
import { useState } from "react";
import { useLanguage } from "../../contexts/LanguageContext";
import { useAccounts } from "../../hooks/useApi/accounts";
import {
  useCreateDonorRule,
  useCreateGrantRule,
  useDeactivateGrantRule,
  useGrantRules,
} from "../../hooks/useApi/grants";
import { EmptyRow, Field } from "../Treasury/shared";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";
import { InlinePanel, numOrNull, SectionTitle } from "./shared";

export const useRuleTypeLabel = () => {
  const { t } = useLanguage();
  return (type) =>
    ({
      not_allowed: t("gmRuleNotAllowed", "Not allowed"),
      max_amount: t("gmRuleMaxAmount", "Maximum amount"),
      max_percent: t("gmRuleMaxPercent", "Maximum % of grant"),
    }[type] || type);
};

export const ruleValueText = (rule, formatCurrency, currency) => {
  if (rule.rule_type === "max_percent") return `${rule.value}%`;
  if (rule.rule_type === "max_amount") return formatCurrency(rule.value || 0, currency);
  return "-";
};

const GrantRules = ({ grant, can, currency }) => {
  const { t, formatCurrency } = useLanguage();
  const ruleTypeLabel = useRuleTypeLabel();
  const { data, isLoading, error, refetch } = useGrantRules(grant.id);
  const deactivate = useDeactivateGrantRule();
  const [adding, setAdding] = useState(false);

  if (isLoading) return <LoadingSpinner message={t("gmLoadingRules", "Loading rules...")} />;
  if (error) return <ErrorMessage message={error.response?.data?.message || error.message} onRetry={refetch} />;

  const rules = data?.rules || [];

  const handleDeactivate = async (rule) => {
    if (!window.confirm(t("gmDeactivateRuleConfirm", "Deactivate this rule?"))) return;
    try {
      await deactivate.mutateAsync(rule.id);
    } catch {
      // Reported by the api.js interceptor
    }
  };

  return (
    <div className="space-y-4">
      <p className="text-sm text-gray-600 dark:text-gray-400">
        {t(
          "gmRulesHelp",
          "Postings that break a rule are refused. Donor rules apply to every grant of the donor."
        )}
      </p>
      <SectionTitle
        action={
          can.update &&
          !adding && (
            <button className="btn-primary btn-sm" onClick={() => setAdding(true)}>
              <Plus className="h-4 w-4 mr-1" />
              {t("gmAddRule", "Add rule")}
            </button>
          )
        }
      >
        {t("gmRules", "Eligibility Rules")} ({rules.length})
      </SectionTitle>

      {adding && (
        <InlinePanel title={t("gmAddRule", "Add rule")} onClose={() => setAdding(false)}>
          <RuleForm grant={grant} currency={currency} onDone={() => setAdding(false)} />
        </InlinePanel>
      )}

      <div className="overflow-x-auto">
        <table className="table">
          <thead className="bg-gray-50 dark:bg-gray-700">
            <tr>
              <th className="table-header">{t("gmScope", "Applies to")}</th>
              <th className="table-header">{t("gmAccount", "Account")}</th>
              <th className="table-header">{t("gmRuleType", "Rule")}</th>
              <th className="table-header text-right">{t("gmValue", "Value")}</th>
              <th className="table-header">{t("gmDescription", "Description")}</th>
              <th className="table-header">{t("gmStatus", "Status")}</th>
              {can.update && <th className="table-header">{t("gmActions", "Actions")}</th>}
            </tr>
          </thead>
          <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
            {rules.length === 0 ? (
              <EmptyRow colSpan={can.update ? 7 : 6}>{t("gmNoRules", "No eligibility rules")}</EmptyRow>
            ) : (
              rules.map((rule) => (
                <tr key={rule.id}>
                  <td className="table-cell">
                    <span className={`badge ${rule.grant_id ? "badge-primary" : "badge-warning"}`}>
                      {rule.grant_id ? t("gmThisGrant", "This grant") : t("gmDonor", "Donor")}
                    </span>
                  </td>
                  <td className="table-cell text-sm">
                    {rule.account ? `${rule.account.code} - ${rule.account.name}` : rule.account_id}
                  </td>
                  <td className="table-cell text-sm">{ruleTypeLabel(rule.rule_type)}</td>
                  <td className="table-cell text-right text-sm">
                    {ruleValueText(rule, formatCurrency, currency)}
                  </td>
                  <td className="table-cell text-sm">{rule.description || "-"}</td>
                  <td className="table-cell">
                    <span className={`badge ${rule.is_active ? "badge-success" : "badge-gray"}`}>
                      {rule.is_active ? t("active", "Active") : t("inactive", "Inactive")}
                    </span>
                  </td>
                  {can.update && (
                    <td className="table-cell">
                      {rule.is_active && (
                        <button
                          className="text-red-600 hover:text-red-800"
                          title={t("gmDeactivate", "Deactivate")}
                          disabled={deactivate.isLoading}
                          onClick={() => handleDeactivate(rule)}
                        >
                          <Ban className="h-4 w-4" />
                        </button>
                      )}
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

const RuleForm = ({ grant, currency, onDone }) => {
  const { t } = useLanguage();
  const ruleTypeLabel = useRuleTypeLabel();
  const createGrantRule = useCreateGrantRule();
  const createDonorRule = useCreateDonorRule();
  const { data: accountsData, isLoading: accountsLoading } = useAccounts({ type: "expense", per_page: 1000 });
  const accounts = (accountsData?.accounts || []).filter((a) => a.is_active !== false);
  const donorId = grant.donor?.id;
  const [values, setValues] = useState({
    scope: "grant",
    account_id: "",
    rule_type: "not_allowed",
    value: "",
    description: "",
  });
  const loading = createGrantRule.isLoading || createDonorRule.isLoading;
  const setField = (name, value) => setValues((prev) => ({ ...prev, [name]: value }));
  const needsValue = values.rule_type !== "not_allowed";
  const valid = values.account_id && (!needsValue || values.value !== "");

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!valid) return;
    const data = {
      account_id: Number(values.account_id),
      rule_type: values.rule_type,
      value: needsValue ? numOrNull(values.value) : null,
      description: values.description.trim() || null,
    };
    try {
      if (values.scope === "donor") await createDonorRule.mutateAsync({ ...data, donor_id: donorId });
      else await createGrantRule.mutateAsync({ grantId: grant.id, data });
      onDone();
    } catch {
      // Reported by the api.js interceptor
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <Field label={t("gmScope", "Applies to")}>
          <select
            className="form-select"
            value={values.scope}
            onChange={(e) => setField("scope", e.target.value)}
          >
            <option value="grant">{t("gmThisGrant", "This grant")}</option>
            {donorId && (
              <option value="donor">
                {t("gmAllDonorGrants", "All grants of the donor")} ({grant.donor?.name})
              </option>
            )}
          </select>
        </Field>
        <Field label={`${t("gmAccount", "Account")} *`}>
          <select
            className="form-select"
            value={values.account_id}
            disabled={accountsLoading}
            onChange={(e) => setField("account_id", e.target.value)}
          >
            <option value="">{accountsLoading ? t("loading", "Loading...") : t("gmSelectAccount", "Select account")}</option>
            {accounts.map((account) => (
              <option key={account.id} value={account.id}>
                {account.code} - {account.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("gmRuleType", "Rule")}>
          <select
            className="form-select"
            value={values.rule_type}
            onChange={(e) => setField("rule_type", e.target.value)}
          >
            {["not_allowed", "max_amount", "max_percent"].map((type) => (
              <option key={type} value={type}>
                {ruleTypeLabel(type)}
              </option>
            ))}
          </select>
        </Field>
        {needsValue && (
          <Field
            label={`${t("gmValue", "Value")} ${
              values.rule_type === "max_percent" ? "(%)" : `(${currency || ""})`
            } *`}
          >
            <input
              type="number"
              min="0"
              max={values.rule_type === "max_percent" ? 100 : undefined}
              step="0.01"
              className="form-input"
              value={values.value}
              onChange={(e) => setField("value", e.target.value)}
            />
          </Field>
        )}
      </div>
      <Field label={t("gmDescription", "Description")}>
        <input
          type="text"
          maxLength={300}
          className="form-input"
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

export default GrantRules;

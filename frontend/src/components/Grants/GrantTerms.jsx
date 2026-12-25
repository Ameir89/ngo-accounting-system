// frontend/src/components/Grants/GrantTerms.jsx - revenue recognition, revenue
// account, cost share and budget flexibility of a grant; recognition of an
// on-award grant.
import { CheckCircle, Save } from "lucide-react";
import { useState } from "react";
import { useLanguage } from "../../contexts/LanguageContext";
import { useAccounts } from "../../hooks/useApi/accounts";
import { useRecognizeGrant, useUpdateGrantTerms } from "../../hooks/useApi/grants";
import { Field } from "../Treasury/shared";
import { numOrNull, ReadOnlyNotice, SectionTitle, StatCard } from "./shared";

const GrantTerms = ({ grant, terms, can, currency }) => {
  const { t, formatCurrency } = useLanguage();
  const updateTerms = useUpdateGrantTerms();
  const recognize = useRecognizeGrant();
  const { data: accountsData } = useAccounts({ type: "revenue", per_page: 500 });
  const revenueAccounts = (accountsData?.accounts || []).filter((a) => a.is_active !== false);

  const [values, setValues] = useState(() => ({
    revenue_recognition: terms.revenue_recognition || "on_receipt",
    revenue_account_id: terms.revenue_account_id ? String(terms.revenue_account_id) : "",
    cost_share_amount: terms.cost_share_amount ?? 0,
    flexibility_pct: terms.flexibility_pct ?? 0,
  }));
  const [recognition, setRecognition] = useState({
    date: grant.timeline?.start_date || "",
    exchange_rate: "",
  });

  // Recognition basis is locked once funds are recorded
  const recognitionLocked = terms.recognized || (terms.received_total || 0) > 0;
  const setField = (name, value) => setValues((prev) => ({ ...prev, [name]: value }));

  const handleSave = async (e) => {
    e.preventDefault();
    const data = {
      revenue_account_id: values.revenue_account_id ? Number(values.revenue_account_id) : null,
      cost_share_amount: numOrNull(values.cost_share_amount) ?? 0,
      flexibility_pct: numOrNull(values.flexibility_pct) ?? 0,
    };
    if (!recognitionLocked) data.revenue_recognition = values.revenue_recognition;
    try {
      await updateTerms.mutateAsync({ grantId: grant.id, data });
    } catch {
      // Reported by the api.js interceptor
    }
  };

  const handleRecognize = async () => {
    if (
      !window.confirm(
        t(
          "gmRecognizeConfirm",
          "Recognize the full grant amount as revenue and a grant receivable now?"
        )
      )
    )
      return;
    const data = { grantId: grant.id };
    if (recognition.date) data.date = recognition.date;
    if (recognition.exchange_rate) data.exchange_rate = Number(recognition.exchange_rate);
    try {
      await recognize.mutateAsync(data);
    } catch {
      // Reported by the api.js interceptor
    }
  };

  const showRecognize =
    terms.revenue_recognition === "on_award" && !terms.recognized && !terms.closed;

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <StatCard
          label={t("gmGrantAmount", "Grant amount")}
          value={formatCurrency(grant.financial?.amount || 0, currency)}
        />
        <StatCard
          label={t("gmReceived", "Received")}
          value={formatCurrency(terms.received_total || 0, currency)}
        />
        <StatCard
          label={t("gmRecognition", "Revenue recognition")}
          value={
            terms.revenue_recognition === "on_award"
              ? t("gmOnAward", "On award")
              : t("gmOnReceipt", "On receipt")
          }
          hint={terms.recognized ? t("gmRecognized", "Recognized") : null}
        />
      </div>

      {!can.update && !terms.closed && (
        <ReadOnlyNotice>{t("gmNoUpdatePerm", "You can view the terms but not change them.")}</ReadOnlyNotice>
      )}

      <form onSubmit={handleSave} className="space-y-4">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <Field
            label={t("gmRecognition", "Revenue recognition")}
            hint={
              recognitionLocked
                ? t("gmRecognitionLocked", "Locked: funds are already recorded for this grant.")
                : t(
                    "gmRecognitionHint",
                    "On receipt: revenue when each tranche arrives. On award: full amount when recognized."
                  )
            }
          >
            <select
              className="form-select"
              value={values.revenue_recognition}
              disabled={!can.update || recognitionLocked}
              onChange={(e) => setField("revenue_recognition", e.target.value)}
            >
              <option value="on_receipt">{t("gmOnReceipt", "On receipt")}</option>
              <option value="on_award">{t("gmOnAward", "On award")}</option>
            </select>
          </Field>
          <Field
            label={t("gmRevenueAccount", "Revenue account")}
            hint={t("gmRevenueAccountHint", "Empty: the organization default grant revenue account.")}
          >
            <select
              className="form-select"
              value={values.revenue_account_id}
              disabled={!can.update}
              onChange={(e) => setField("revenue_account_id", e.target.value)}
            >
              <option value="">{t("gmDefaultAccount", "Default account")}</option>
              {revenueAccounts.map((account) => (
                <option key={account.id} value={account.id}>
                  {account.code} - {account.name}
                </option>
              ))}
            </select>
          </Field>
          <Field
            label={`${t("gmCostShare", "Cost share required")} (${currency || ""})`}
            hint={t("gmCostShareHint", "Own funds the organization must contribute.")}
          >
            <input
              type="number"
              min="0"
              step="0.01"
              className="form-input"
              value={values.cost_share_amount}
              disabled={!can.update}
              onChange={(e) => setField("cost_share_amount", e.target.value)}
            />
          </Field>
          <Field
            label={t("gmFlexibility", "Budget flexibility %")}
            hint={t(
              "gmFlexibilityHint",
              "How far a donor budget category may be overspent before it is flagged."
            )}
          >
            <input
              type="number"
              min="0"
              step="0.01"
              className="form-input"
              value={values.flexibility_pct}
              disabled={!can.update}
              onChange={(e) => setField("flexibility_pct", e.target.value)}
            />
          </Field>
        </div>
        {can.update && (
          <div className="flex justify-end">
            <button type="submit" className="btn-primary" disabled={updateTerms.isLoading}>
              <Save className="h-4 w-4 mr-2" />
              {updateTerms.isLoading ? t("gmSaving", "Saving...") : t("gmSaveTerms", "Save terms")}
            </button>
          </div>
        )}
      </form>

      {showRecognize && (
        <div className="rounded-lg border border-indigo-200 dark:border-indigo-800 p-4">
          <SectionTitle>{t("gmRecognizeGrant", "Recognize grant")}</SectionTitle>
          <p className="text-sm text-gray-600 dark:text-gray-400 mb-3">
            {t(
              "gmRecognizeHelp",
              "This on-award grant is not recognized yet. Recognition posts the grant receivable and restricted revenue."
            )}
          </p>
          {can.receive ? (
            <div className="flex flex-wrap items-end gap-3">
              <Field label={t("gmDate", "Date")}>
                <input
                  type="date"
                  className="form-input"
                  value={recognition.date}
                  onChange={(e) => setRecognition((p) => ({ ...p, date: e.target.value }))}
                />
              </Field>
              <Field label={t("gmExchangeRateOptional", "Exchange rate (optional)")}>
                <input
                  type="number"
                  min="0"
                  step="0.000001"
                  className="form-input"
                  value={recognition.exchange_rate}
                  onChange={(e) => setRecognition((p) => ({ ...p, exchange_rate: e.target.value }))}
                />
              </Field>
              <button
                type="button"
                className="btn-success"
                onClick={handleRecognize}
                disabled={recognize.isLoading}
              >
                <CheckCircle className="h-4 w-4 mr-2" />
                {t("gmRecognizeGrant", "Recognize grant")}
              </button>
            </div>
          ) : (
            <p className="text-xs text-gray-500">
              {t("gmNoReceivePerm", "You do not have permission to record grant funds.")}
            </p>
          )}
        </div>
      )}
    </div>
  );
};

export default GrantTerms;

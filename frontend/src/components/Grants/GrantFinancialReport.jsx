// frontend/src/components/Grants/GrantFinancialReport.jsx - the donor
// financial report of a grant as of a date, with the check against the
// ledger and a CSV download.
import { CheckCircle, Download, Printer, XCircle } from "lucide-react";
import { useState } from "react";
import toast from "react-hot-toast";
import { useLanguage } from "../../contexts/LanguageContext";
import { downloadGrantReportCsv, useGrantFinancialReport } from "../../hooks/useApi/grants";
import { EmptyRow, Field, todayIso } from "../Treasury/shared";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";
import { ruleValueText, useRuleTypeLabel } from "./GrantRules";
import { ProgressBar, SectionTitle, StatCard } from "./shared";

const GrantFinancialReport = ({ grant }) => {
  const { t, formatCurrency } = useLanguage();
  const ruleTypeLabel = useRuleTypeLabel();
  const [asOf, setAsOf] = useState(todayIso());
  const [downloading, setDownloading] = useState(false);
  const { data: report, isLoading, isFetching, error, refetch } = useGrantFinancialReport(grant.id, asOf);

  const handleDownload = async () => {
    setDownloading(true);
    try {
      await downloadGrantReportCsv(grant.id, asOf, grant.grant_number);
    } catch (err) {
      // HTTP errors are toasted by the interceptor; a blob error body is not readable there
      if (!err?.response) toast.error(t("gmDownloadFailed", "Download failed"));
    } finally {
      setDownloading(false);
    }
  };

  const toolbar = (
    <div className="flex flex-wrap items-end justify-between gap-3">
      <Field label={t("gmAsOf", "As of")}>
        <input
          type="date"
          className="form-input"
          value={asOf}
          onChange={(e) => setAsOf(e.target.value)}
        />
      </Field>
      <div className="flex gap-x-2">
        <button type="button" className="btn-secondary" onClick={() => window.print()}>
          <Printer className="h-4 w-4 mr-2" />
          {t("gmPrint", "Print")}
        </button>
        <button type="button" className="btn-primary" onClick={handleDownload} disabled={downloading}>
          <Download className="h-4 w-4 mr-2" />
          {downloading ? t("gmDownloading", "Downloading...") : t("gmDownloadCsv", "Download CSV")}
        </button>
      </div>
    </div>
  );

  if (isLoading)
    return (
      <div className="space-y-4">
        {toolbar}
        <LoadingSpinner message={t("gmLoadingReport", "Loading report...")} />
      </div>
    );
  if (error)
    return (
      <div className="space-y-4">
        {toolbar}
        <ErrorMessage message={error.response?.data?.message || error.message} onRetry={refetch} />
      </div>
    );

  const info = report.grant || {};
  const currency = info.currency;
  const base = report.base_currency;
  const funds = report.funds || {};
  const check = report.ledger_check || {};
  const categories = report.categories || [];
  const unbudgeted = report.unbudgeted || { actual: 0, accounts: [] };
  const monthly = report.monthly || [];

  return (
    <div className={`space-y-6 ${isFetching ? "opacity-70" : ""}`}>
      {toolbar}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-sm text-gray-600 dark:text-gray-400">
          {info.grant_number} - {info.title} | {info.donor}
          {info.project ? ` | ${info.project}` : ""} | {info.start_date} - {info.end_date}
        </div>
        {check.matches ? (
          <span className="badge badge-success flex items-center">
            <CheckCircle className="h-3 w-3 mr-1" />
            {t("gmLedgerMatches", "Matches the ledger")}
          </span>
        ) : (
          <span className="badge badge-danger flex items-center">
            <XCircle className="h-3 w-3 mr-1" />
            {t("gmLedgerDifference", "Difference with the ledger")}: {formatCurrency(check.difference || 0, base)}
          </span>
        )}
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <StatCard label={t("gmReceived", "Received")} value={formatCurrency(funds.received || 0, currency)} />
        <StatCard label={t("gmSpent", "Spent")} value={formatCurrency(funds.spent || 0, currency)} />
        <StatCard
          label={t("gmBalance", "Balance")}
          value={formatCurrency(funds.balance || 0, currency)}
          tone={(funds.balance || 0) < 0 ? "text-red-600" : ""}
        />
        <StatCard
          label={t("gmRemainingToReceive", "Still to receive")}
          value={formatCurrency(funds.remaining_to_receive || 0, currency)}
        />
        <StatCard
          label={`${t("gmReleased", "Released from restriction")} (${base})`}
          value={
            funds.released_from_restriction_base === null || funds.released_from_restriction_base === undefined
              ? "-"
              : formatCurrency(funds.released_from_restriction_base, base)
          }
        />
        <StatCard
          label={`${t("gmRestrictedBalance", "Restricted balance")} (${base})`}
          value={
            funds.restricted_balance_base === null || funds.restricted_balance_base === undefined
              ? "-"
              : formatCurrency(funds.restricted_balance_base, base)
          }
        />
        <StatCard
          label={`${t("gmLedgerTotal", "Ledger total")} (${base})`}
          value={formatCurrency(check.ledger_total_base || 0, base)}
          hint={`${t("gmReportTotal", "Report total")}: ${formatCurrency(check.report_total_base || 0, base)}`}
        />
        <StatCard
          label={t("gmCostShare", "Cost share required")}
          value={formatCurrency(info.cost_share_required || 0, currency)}
        />
      </div>

      <div>
        <SectionTitle>{t("gmCategories", "Donor Budget")}</SectionTitle>
        <div className="overflow-x-auto">
          <table className="table">
            <thead className="bg-gray-50 dark:bg-gray-700">
              <tr>
                <th className="table-header">{t("gmCategory", "Category")}</th>
                <th className="table-header text-right">{t("gmBudget", "Budget")}</th>
                <th className="table-header text-right">{t("gmActual", "Actual")}</th>
                <th className="table-header text-right">{t("gmVariance", "Variance")}</th>
                <th className="table-header">{t("gmUtilization", "Utilization")}</th>
              </tr>
            </thead>
            <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
              {categories.length === 0 ? (
                <EmptyRow colSpan={5}>{t("gmNoCategories", "No donor budget categories yet")}</EmptyRow>
              ) : (
                categories.map((row) => (
                  <tr key={row.id} className={row.over_flexibility ? "bg-red-50 dark:bg-red-900/10" : ""}>
                    <td className="table-cell text-sm">
                      {row.code} - {row.name}
                      {row.over_flexibility && (
                        <span className="badge badge-danger ms-2">{t("gmOverFlexibility", "Over flexibility")}</span>
                      )}
                    </td>
                    <td className="table-cell text-right">{formatCurrency(row.budgeted, currency)}</td>
                    <td className="table-cell text-right">{formatCurrency(row.actual, currency)}</td>
                    <td className={`table-cell text-right ${row.variance < 0 ? "text-red-600" : ""}`}>
                      {formatCurrency(row.variance, currency)}
                    </td>
                    <td className="table-cell">
                      <ProgressBar value={row.utilization_pct} />
                    </td>
                  </tr>
                ))
              )}
              {(unbudgeted.actual || 0) !== 0 && (
                <tr className="bg-yellow-50 dark:bg-yellow-900/10">
                  <td className="table-cell text-sm">{t("gmUnbudgeted", "Spending outside the donor budget")}</td>
                  <td className="table-cell"></td>
                  <td className="table-cell text-right">{formatCurrency(unbudgeted.actual, currency)}</td>
                  <td className="table-cell" colSpan={2}></td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div>
          <SectionTitle>
            {t("gmMonthly", "Monthly spending")} ({base})
          </SectionTitle>
          <table className="table">
            <thead className="bg-gray-50 dark:bg-gray-700">
              <tr>
                <th className="table-header">{t("gmPeriod", "Period")}</th>
                <th className="table-header text-right">{t("gmAmount", "Amount")}</th>
              </tr>
            </thead>
            <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
              {monthly.length === 0 ? (
                <EmptyRow colSpan={2}>{t("gmNoSpending", "No spending yet")}</EmptyRow>
              ) : (
                monthly.map((row) => (
                  <tr key={row.period}>
                    <td className="table-cell text-sm">{row.period}</td>
                    <td className="table-cell text-right text-sm">{formatCurrency(row.amount_base, base)}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
        <div>
          <SectionTitle>{t("gmRules", "Eligibility Rules")}</SectionTitle>
          {(report.rules || []).length === 0 ? (
            <p className="text-sm text-gray-500">{t("gmNoRules", "No eligibility rules")}</p>
          ) : (
            <ul className="text-sm divide-y divide-gray-200 dark:divide-gray-700">
              {report.rules.map((rule) => (
                <li key={rule.id} className="py-1.5">
                  {rule.account ? `${rule.account.code} ${rule.account.name}` : rule.account_id}:{" "}
                  {ruleTypeLabel(rule.rule_type)}
                  {rule.rule_type !== "not_allowed" && ` ${ruleValueText(rule, formatCurrency, currency)}`}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
};

export default GrantFinancialReport;

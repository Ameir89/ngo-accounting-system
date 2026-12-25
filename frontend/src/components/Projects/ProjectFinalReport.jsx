// frontend/src/components/Projects/ProjectFinalReport.jsx - the final project
// report: closure, progress, funding, expenses by account and grants.
import { Printer } from "lucide-react";
import { useLanguage } from "../../contexts/LanguageContext";
import { useProjectFinalReport } from "../../hooks/useApi/projects";
import { SectionTitle, useFmtDate } from "../Grants/shared";
import { EmptyRow } from "../Treasury/shared";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";
import { FundingView } from "./ProjectFunding";
import { useLifecycleLabel } from "./ProjectLifecycle";
import { ActivityProgressTable, ProgressSummary } from "./ProjectProgress";

const ProjectFinalReport = ({ project }) => {
  const { t, formatCurrency } = useLanguage();
  const fmtDate = useFmtDate();
  const lifecycleLabel = useLifecycleLabel();
  const { data, isLoading, error, refetch } = useProjectFinalReport(project.id);

  if (isLoading) return <LoadingSpinner message={t("pmLoadingReport", "Loading final report...")} />;
  if (error) return <ErrorMessage message={error.response?.data?.message || error.message} onRetry={refetch} />;

  const closure = data.closure || {};
  const expenses = data.expenses_by_account || [];
  const total = expenses.reduce((sum, row) => sum + (row.amount || 0), 0);
  const base = data.funding?.base_currency;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
            {t("pmFinalReport", "Final report")}: {data.project?.code} - {data.project?.name}
          </h3>
          <p className="text-sm text-gray-500">
            {fmtDate(data.project?.start_date)} - {fmtDate(data.project?.end_date)} |{" "}
            {t("gmAsOf", "As of")} {data.as_of}
          </p>
        </div>
        <button type="button" className="btn-secondary" onClick={() => window.print()}>
          <Printer className="h-4 w-4 mr-2" />
          {t("gmPrint", "Print")}
        </button>
      </div>

      <div>
        <SectionTitle>{t("pmClosure", "Closure")}</SectionTitle>
        <dl className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-sm">
          <div>
            <dt className="text-xs text-gray-500">{t("pmStatus", "Status")}</dt>
            <dd>{lifecycleLabel(closure.status)}</dd>
          </div>
          <div>
            <dt className="text-xs text-gray-500">{t("pmClosedAt", "Closed on")}</dt>
            <dd>{fmtDate(closure.closed_at)}</dd>
          </div>
          <div>
            <dt className="text-xs text-gray-500">{t("gmNotes", "Notes")}</dt>
            <dd className="whitespace-pre-line">{closure.notes || "-"}</dd>
          </div>
        </dl>
        {(closure.blockers || []).length > 0 && (
          <ul className="mt-2 list-disc ps-5 text-sm text-yellow-800 dark:text-yellow-300">
            {closure.blockers.map((blocker, index) => (
              <li key={index}>{blocker}</li>
            ))}
          </ul>
        )}
      </div>

      <div>
        <SectionTitle>{t("pmProgress", "Progress")}</SectionTitle>
        <ProgressSummary summary={data.summary || {}} />
      </div>
      <ActivityProgressTable activities={data.activities || []} />

      <div>
        <SectionTitle>{t("pmFunding", "Funding")}</SectionTitle>
        <FundingView funding={data.funding || {}} />
      </div>

      <div>
        <SectionTitle>{t("pmExpensesByAccount", "Expenses by account")}</SectionTitle>
        <table className="table">
          <thead className="bg-gray-50 dark:bg-gray-700">
            <tr>
              <th className="table-header">{t("gmAccount", "Account")}</th>
              <th className="table-header text-right">{t("gmAmount", "Amount")}</th>
            </tr>
          </thead>
          <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
            {expenses.length === 0 ? (
              <EmptyRow colSpan={2}>{t("gmNoSpending", "No spending yet")}</EmptyRow>
            ) : (
              <>
                {expenses.map((row) => (
                  <tr key={row.account_id}>
                    <td className="table-cell text-sm">
                      {row.code} - {row.name}
                    </td>
                    <td className="table-cell text-right text-sm">{formatCurrency(row.amount, base)}</td>
                  </tr>
                ))}
                <tr className="font-medium bg-gray-50 dark:bg-gray-700">
                  <td className="table-cell">{t("gmTotal", "Total")}</td>
                  <td className="table-cell text-right">{formatCurrency(total, base)}</td>
                </tr>
              </>
            )}
          </tbody>
        </table>
      </div>

      {(data.grants || []).length > 0 && (
        <div>
          <SectionTitle>{t("pmGrantsCloseout", "Grants")}</SectionTitle>
          <ul className="text-sm divide-y divide-gray-200 dark:divide-gray-700">
            {data.grants.map((grant) => (
              <li key={grant.grant_number} className="py-1.5 flex justify-between gap-3">
                <span>
                  {grant.grant_number}{" "}
                  {grant.closed ? (
                    <span className="badge badge-gray">
                      {t("pmClosed", "Closed")}
                      {grant.treatment
                        ? ` - ${
                            grant.treatment === "refund"
                              ? t("gmTreatmentRefund", "Refund to donor")
                              : t("gmTreatmentRetain", "Retain")
                          }`
                        : ""}
                    </span>
                  ) : (
                    <span className="badge badge-success">{t("pmActive", "Active")}</span>
                  )}
                </span>
                <span>{formatCurrency(grant.spent_base, base)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
};

export default ProjectFinalReport;

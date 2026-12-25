// frontend/src/components/Projects/ProjectFunding.jsx - funding sources of a
// project: the grants funding it (co-funding shares) and own funds.
import { useLanguage } from "../../contexts/LanguageContext";
import { useProjectFunding } from "../../hooks/useApi/projects";
import { pctText, ProgressBar, StatCard } from "../Grants/shared";
import { EmptyRow } from "../Treasury/shared";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";

export const FundingView = ({ funding }) => {
  const { t, formatCurrency } = useLanguage();
  const base = funding.base_currency;
  const grants = funding.grants || [];
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <StatCard label={t("pmActualTotal", "Total spent")} value={formatCurrency(funding.total_spent_base || 0, base)} />
        <StatCard
          label={t("pmOwnFunds", "Own funds")}
          value={formatCurrency(funding.own_funds_spent_base || 0, base)}
          hint={pctText(funding.own_funds_share_pct)}
        />
        <StatCard
          label={t("gmCostShare", "Cost share required")}
          value={formatCurrency(funding.cost_share_required || 0, base)}
        />
      </div>
      <div className="overflow-x-auto">
        <table className="table">
          <thead className="bg-gray-50 dark:bg-gray-700">
            <tr>
              <th className="table-header">{t("pmGrant", "Grant")}</th>
              <th className="table-header">{t("gmDonor", "Donor")}</th>
              <th className="table-header text-right">{t("gmGrantAmount", "Grant amount")}</th>
              <th className="table-header text-right">{t("gmReceived", "Received")}</th>
              <th className="table-header text-right">
                {t("gmSpent", "Spent")} ({base})
              </th>
              <th className="table-header">{t("pmShare", "Share of spending")}</th>
              <th className="table-header text-right">{t("gmCostShare", "Cost share required")}</th>
            </tr>
          </thead>
          <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
            {grants.length === 0 ? (
              <EmptyRow colSpan={7}>{t("pmNoGrants", "No grants fund this project")}</EmptyRow>
            ) : (
              grants.map((grant) => (
                <tr key={grant.grant_id}>
                  <td className="table-cell text-sm font-medium">
                    {grant.grant_number}
                    {grant.closed && <span className="badge badge-gray ms-2">{t("pmClosed", "Closed")}</span>}
                  </td>
                  <td className="table-cell text-sm">{grant.donor}</td>
                  <td className="table-cell text-right text-sm">{formatCurrency(grant.amount, grant.currency)}</td>
                  <td className="table-cell text-right text-sm">{formatCurrency(grant.received, grant.currency)}</td>
                  <td className="table-cell text-right text-sm">{formatCurrency(grant.spent_base, base)}</td>
                  <td className="table-cell">
                    <ProgressBar value={grant.share_of_spending_pct} color="bg-indigo-500" />
                  </td>
                  <td className="table-cell text-right text-sm">
                    {formatCurrency(grant.cost_share_required || 0, grant.currency)}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
};

const ProjectFunding = ({ project }) => {
  const { t } = useLanguage();
  const { data, isLoading, error, refetch } = useProjectFunding(project.id);
  if (isLoading) return <LoadingSpinner message={t("pmLoadingFunding", "Loading funding...")} />;
  if (error) return <ErrorMessage message={error.response?.data?.message || error.message} onRetry={refetch} />;
  return <FundingView funding={data || {}} />;
};

export default ProjectFunding;

// frontend/src/components/Projects/ProjectProgress.jsx - financial vs physical
// progress of the project and its activities, with warning flags.
import { useLanguage } from "../../contexts/LanguageContext";
import { useProjectProgress } from "../../hooks/useApi/projects";
import { pctText, ProgressBar, SectionTitle, StatCard, useFmtDate } from "../Grants/shared";
import { EmptyRow } from "../Treasury/shared";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";
import { ActivityStatusBadge } from "./ProjectActivities";

export const useFlagLabel = () => {
  const { t } = useLanguage();
  return (flag) =>
    ({
      over_budget: t("pmFlagOverBudget", "Over budget"),
      behind_schedule: t("pmFlagBehind", "Behind schedule"),
      spending_ahead_of_progress: t("pmFlagSpendingAhead", "Spending ahead of progress"),
    }[flag] || flag);
};

export const ProgressSummary = ({ summary }) => {
  const { t, formatCurrency } = useLanguage();
  return (
    <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
      <StatCard
        label={t("pmFinancialProgress", "Financial progress")}
        value={pctText(summary.financial_progress_pct)}
        hint={
          <>
            {formatCurrency(summary.actual_on_activities || 0)} / {formatCurrency(summary.planned_budget || 0)}
            <ProgressBar value={summary.financial_progress_pct} showLabel={false} />
          </>
        }
      />
      <StatCard
        label={t("pmPhysicalProgress", "Physical progress")}
        value={pctText(summary.physical_progress_pct)}
        hint={<ProgressBar value={summary.physical_progress_pct} color="bg-indigo-500" showLabel={false} />}
      />
      <StatCard
        label={t("pmScheduleElapsed", "Schedule elapsed")}
        value={pctText(summary.schedule_elapsed_pct)}
        hint={<ProgressBar value={summary.schedule_elapsed_pct} color="bg-gray-500" showLabel={false} />}
      />
      <StatCard
        label={t("pmMilestones", "Milestones")}
        value={`${summary.milestones_achieved || 0} / ${summary.milestones_total || 0}`}
        hint={
          summary.milestones_overdue
            ? `${summary.milestones_overdue} ${t("pmOverdueCount", "overdue")}`
            : t("pmNoneOverdue", "none overdue")
        }
        tone={summary.milestones_overdue ? "text-red-600" : ""}
      />
      <StatCard label={t("pmActualTotal", "Total spent")} value={formatCurrency(summary.actual_total || 0)} />
      <StatCard
        label={t("pmNotOnActivities", "Spent outside activities")}
        value={formatCurrency(summary.actual_not_on_activities || 0)}
      />
    </div>
  );
};

export const ActivityProgressTable = ({ activities }) => {
  const { t, formatCurrency } = useLanguage();
  const fmtDate = useFmtDate();
  const flagLabel = useFlagLabel();
  return (
    <div className="overflow-x-auto">
      <table className="table">
        <thead className="bg-gray-50 dark:bg-gray-700">
          <tr>
            <th className="table-header">{t("pmActivity", "Activity")}</th>
            <th className="table-header">{t("pmSchedule", "Schedule")}</th>
            <th className="table-header text-right">{t("pmPlannedBudget", "Planned budget")}</th>
            <th className="table-header text-right">{t("gmActual", "Actual")}</th>
            <th className="table-header">{t("pmBudgetBurn", "Budget burn")}</th>
            <th className="table-header">{t("pmPhysicalProgress", "Physical progress")}</th>
            <th className="table-header">{t("pmScheduleElapsed", "Schedule elapsed")}</th>
            <th className="table-header">{t("pmFlags", "Flags")}</th>
          </tr>
        </thead>
        <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
          {activities.length === 0 ? (
            <EmptyRow colSpan={8}>{t("pmNoActivities", "No activities yet")}</EmptyRow>
          ) : (
            activities.map((row) => (
              <tr key={row.id}>
                <td className="table-cell">
                  <div className="text-sm font-medium">
                    {row.code} - {row.name}
                  </div>
                  <ActivityStatusBadge status={row.status} />
                </td>
                <td className="table-cell text-xs">
                  {fmtDate(row.start_date)} - {fmtDate(row.end_date)}
                </td>
                <td className="table-cell text-right text-sm">{formatCurrency(row.planned_budget || 0)}</td>
                <td className="table-cell text-right text-sm">{formatCurrency(row.actual || 0)}</td>
                <td className="table-cell">
                  <ProgressBar value={row.budget_burn_pct} />
                </td>
                <td className="table-cell">
                  <ProgressBar value={row.physical_progress_pct} color="bg-indigo-500" />
                </td>
                <td className="table-cell">
                  <ProgressBar value={row.schedule_elapsed_pct} color="bg-gray-500" />
                </td>
                <td className="table-cell">
                  <div className="flex flex-wrap gap-1">
                    {(row.flags || []).map((flag) => (
                      <span key={flag} className={`badge ${flag === "over_budget" ? "badge-danger" : "badge-warning"}`}>
                        {flagLabel(flag)}
                      </span>
                    ))}
                  </div>
                </td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
};

const ProjectProgress = ({ project }) => {
  const { t } = useLanguage();
  const { data, isLoading, error, refetch } = useProjectProgress(project.id);

  if (isLoading) return <LoadingSpinner message={t("pmLoadingProgress", "Loading progress...")} />;
  if (error) return <ErrorMessage message={error.response?.data?.message || error.message} onRetry={refetch} />;

  return (
    <div className="space-y-4">
      <p className="text-xs text-gray-500">
        {t("gmAsOf", "As of")} {data.as_of}
      </p>
      <ProgressSummary summary={data.summary || {}} />
      <SectionTitle>{t("pmActivityProgress", "Progress by activity")}</SectionTitle>
      <ActivityProgressTable activities={data.activities || []} />
    </div>
  );
};

export default ProjectProgress;

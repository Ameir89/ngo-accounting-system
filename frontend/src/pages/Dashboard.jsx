// frontend/src/pages/Dashboard.jsx - Enhanced with proper error handling and data management
import {
  AlertCircle,
  DollarSign,
  RefreshCw,
  TrendingDown,
  TrendingUp,
  Users,
  Wallet,
} from "lucide-react";
import { useCallback, useMemo, useState } from "react";
import { useNavigate } from "react-router";

// Components
import FinancialChart from "../components/Charts/FinancialChart";
import { OrgWideScopeNotice } from "../components/Governance/shared";
import ErrorMessage from "../components/UI/ErrorMessage";
import LoadingSpinner from "../components/UI/LoadingSpinner";

// Hooks and Services
import { useAuth } from "../contexts/AuthContext";
import { useLanguage } from "../contexts/LanguageContext";
import { useComprehensiveDashboard } from "../hooks/useApi/reportsAndDashboard";
import { dashboardService } from "../services/dashboardService";

// Dashboard Card Component
const DashboardCard = ({
  title,
  value,
  icon: Icon,
  trend,
  subtitle,
  color = "blue",
  loading = false,
  error = null,
}) => {
  const colorClasses = {
    blue: "bg-blue-500 text-white",
    green: "bg-green-500 text-white",
    red: "bg-red-500 text-white",
    yellow: "bg-yellow-500 text-white",
    purple: "bg-purple-500 text-white",
  };

  const getTrendIcon = () => {
    if (!trend) return null;
    return trend.direction === "up" ? TrendingUp : TrendingDown;
  };

  const getTrendColor = () => {
    if (!trend) return "";
    return trend.direction === "up" ? "text-green-600" : "text-red-600";
  };

  const TrendIcon = getTrendIcon();

  if (loading) {
    return (
      <div className="bg-white dark:bg-gray-800 rounded-lg shadow-sm p-6">
        <div className="animate-pulse">
          <div className="flex items-center">
            <div className="w-12 h-12 bg-gray-200 dark:bg-gray-700 rounded-lg"></div>
            <div className="ml-4 flex-1">
              <div className="h-4 bg-gray-200 dark:bg-gray-700 rounded-sm w-3/4 mb-2"></div>
              <div className="h-6 bg-gray-200 dark:bg-gray-700 rounded-sm w-1/2"></div>
            </div>
          </div>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="bg-white dark:bg-gray-800 rounded-lg shadow-sm p-6 border-l-4 border-red-500">
        <div className="flex items-center">
          <AlertCircle className="h-8 w-8 text-red-500" />
          <div className="ml-4">
            <h3 className="text-sm font-medium text-gray-900 dark:text-white">
              {title}
            </h3>
            <p className="text-sm text-red-600">Failed to load</p>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="bg-white dark:bg-gray-800 rounded-lg shadow-sm hover:shadow-md transition-shadow duration-200 p-6">
      <div className="flex items-center">
        <div className={`shrink-0 p-3 rounded-lg ${colorClasses[color]}`}>
          <Icon className="h-6 w-6" />
        </div>
        <div className="ml-4 flex-1">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-medium text-gray-500 dark:text-gray-400">
              {title}
            </h3>
            {trend && TrendIcon && (
              <div className={`flex items-center ${getTrendColor()}`}>
                <TrendIcon className="h-4 w-4 mr-1" />
                <span className="text-sm font-medium">{trend.percentage}%</span>
              </div>
            )}
          </div>
          <div className="mt-1">
            <p className="text-2xl font-semibold text-gray-900 dark:text-white">
              {value}
            </p>
            {subtitle && (
              <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">
                {subtitle}
              </p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

// Alert Component
const AlertCard = ({ alert, onDismiss }) => {
  const alertColors = {
    info: "border-blue-500 bg-blue-50 dark:bg-blue-900/20",
    warning: "border-yellow-500 bg-yellow-50 dark:bg-yellow-900/20",
    danger: "border-red-500 bg-red-50 dark:bg-red-900/20",
    success: "border-green-500 bg-green-50 dark:bg-green-900/20",
  };

  const iconColors = {
    info: "text-blue-600",
    warning: "text-yellow-600",
    danger: "text-red-600",
    success: "text-green-600",
  };

  return (
    <div className={`border-l-4 p-4 ${alertColors[alert.type]}`}>
      <div className="flex items-start">
        <AlertCircle className={`h-5 w-5 ${iconColors[alert.type]} mt-0.5`} />
        <div className="ml-3 flex-1">
          <h4 className="text-sm font-medium text-gray-900 dark:text-white">
            {alert.title}
          </h4>
          <p className="text-sm text-gray-700 dark:text-gray-300 mt-1">
            {alert.message}
          </p>
        </div>
        {onDismiss && (
          <button
            onClick={() => onDismiss(alert.id)}
            className="ml-4 text-gray-400 hover:text-gray-600"
          >
            ×
          </button>
        )}
      </div>
    </div>
  );
};

// Main Dashboard Component
const Dashboard = () => {
  const { t, formatCurrency } = useLanguage();
  const { hasPermission, user } = useAuth();
  const navigate = useNavigate();
  const [dismissedAlerts, setDismissedAlerts] = useState([]);
  // G25: the dashboard is organization-wide; unit-scoped users get 403.
  const unitScoped = user?.data_scope === "unit";
  const [refreshing, setRefreshing] = useState(false);

  // One bundle: overview, financial summary, revenue trend, expense breakdown.
  // A part is null when its endpoint failed (api.js already toasted the error).
  const {
    data: dashboardData,
    isLoading,
    error,
    refetch,
    dataUpdatedAt,
  } = useComprehensiveDashboard({}, { enabled: !unitScoped });

  const overview = dashboardData?.overview;
  const financialSummary = dashboardData?.financialSummary;
  const revenueChart = dashboardData?.revenueChart;
  const expenseChart = dashboardData?.expenseChart;
  const allFailed =
    !!dashboardData &&
    !overview &&
    !financialSummary &&
    !revenueChart &&
    !expenseChart;

  const handleRefresh = useCallback(async () => {
    setRefreshing(true);
    try {
      await refetch();
    } finally {
      setRefreshing(false);
    }
  }, [refetch]);

  const handleDismissAlert = useCallback((alertId) => {
    setDismissedAlerts((prev) => [...prev, alertId]);
  }, []);

  const alerts = useMemo(
    () =>
      dashboardService
        .buildAlerts(overview, financialSummary)
        .filter((alert) => !dismissedAlerts.includes(alert.id)),
    [overview, financialSummary, dismissedAlerts]
  );

  const kpis = useMemo(
    () => dashboardService.buildKpis(overview, financialSummary),
    [overview, financialSummary]
  );

  const revenueTrend = useMemo(
    () => dashboardService.buildRevenueTrend(revenueChart),
    [revenueChart]
  );

  const expenseBreakdown = useMemo(
    () => dashboardService.buildExpenseBreakdown(expenseChart),
    [expenseChart]
  );

  const summaryCards = useMemo(() => {
    const performance = financialSummary?.current_month_performance;
    return [
      {
        title: t("Total Revenue"),
        value: formatCurrency(performance?.revenue || 0),
        icon: DollarSign,
        color: "green",
        subtitle: "This month",
        error: !financialSummary,
      },
      {
        title: t("Total Expenses"),
        value: formatCurrency(performance?.expenses || 0),
        icon: TrendingDown,
        color: "red",
        subtitle: "This month",
        error: !financialSummary,
      },
      {
        title: t("Net Income"),
        value: formatCurrency(performance?.net_income || 0),
        icon: TrendingUp,
        color: "blue",
        subtitle: "This month",
        error: !financialSummary,
      },
      {
        title: "Cash Position",
        value: formatCurrency(overview?.cash_position?.total_cash || 0),
        icon: Wallet,
        color: "yellow",
        subtitle: "Cash and bank accounts",
        error: !overview,
      },
      {
        title: t("Active Projects"),
        value: overview?.quick_stats?.total_projects ?? 0,
        icon: Users,
        color: "purple",
        subtitle: `${overview?.quick_stats?.active_grants ?? 0} active grants`,
        error: !overview,
      },
    ];
  }, [financialSummary, overview, t, formatCurrency]);

  const formatKpi = (kpi) => {
    if (kpi.kind === "currency") return formatCurrency(kpi.value);
    if (kpi.kind === "percent") return `${kpi.value.toFixed(1)}%`;
    return kpi.value.toFixed(2);
  };

  // Organization-wide figures refused for a unit data scope (G25)
  if (unitScoped || dashboardData?.forbidden) {
    return (
      <div className="space-y-6">
        <h1 className="text-2xl font-bold text-gray-900 dark:text-white">{t("dashboard")}</h1>
        <OrgWideScopeNotice />
      </div>
    );
  }

  // Loading state
  if (isLoading) {
    return (
      <div className="space-y-6">
        <div className="flex items-center justify-between">
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">
            {t("dashboard")}
          </h1>
          <LoadingSpinner size="sm" />
        </div>

        {/* Loading skeleton */}
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-5 gap-6">
          {[...Array(5)].map((_, i) => (
            <DashboardCard key={i} loading />
          ))}
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <div className="bg-white dark:bg-gray-800 rounded-lg shadow-sm p-6 h-80">
            <LoadingSpinner size="md" message="Loading charts..." />
          </div>
          <div className="bg-white dark:bg-gray-800 rounded-lg shadow-sm p-6 h-80">
            <LoadingSpinner size="md" message="Loading data..." />
          </div>
        </div>
      </div>
    );
  }

  // Error state
  if (error || allFailed) {
    return (
      <div className="space-y-6">
        <div className="flex items-center justify-between">
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">
            {t("dashboard")}
          </h1>
          <button
            onClick={handleRefresh}
            disabled={refreshing}
            className="btn-secondary flex items-center"
          >
            <RefreshCw
              className={`h-4 w-4 mr-2 ${refreshing ? "animate-spin" : ""}`}
            />
            {t("refresh")}
          </button>
        </div>

        <ErrorMessage
          message={error?.message || "Failed to load dashboard data"}
          onRetry={handleRefresh}
          showRetry={true}
        />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">
            {t("dashboard")}
          </h1>
          {dataUpdatedAt > 0 && (
            <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">
              Last updated: {new Date(dataUpdatedAt).toLocaleTimeString()}
            </p>
          )}
        </div>
        <button
          onClick={handleRefresh}
          disabled={refreshing}
          className="btn-secondary flex items-center"
        >
          <RefreshCw
            className={`h-4 w-4 mr-2 ${refreshing ? "animate-spin" : ""}`}
          />
          {refreshing ? "Refreshing..." : t("refresh")}
        </button>
      </div>

      {/* Alerts */}
      {alerts.length > 0 && (
        <div className="space-y-4">
          <h2 className="text-lg font-semibold text-gray-900 dark:text-white">
            Alerts & Notifications
          </h2>
          <div className="space-y-3">
            {alerts.map((alert) => (
              <AlertCard
                key={alert.id}
                alert={alert}
                onDismiss={handleDismissAlert}
              />
            ))}
          </div>
        </div>
      )}

      {/* Summary Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-5 gap-6">
        {summaryCards.map((card) => (
          <DashboardCard
            key={card.title}
            title={card.title}
            value={card.value}
            icon={card.icon}
            color={card.color}
            subtitle={card.subtitle}
            error={card.error}
          />
        ))}
      </div>

      {/* Charts Section */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Revenue trend: GET /dashboard/charts/revenue-trend */}
        {revenueTrend.length > 0 ? (
          <FinancialChart
            title="Revenue Trend (last 12 months)"
            data={revenueTrend}
            height={350}
          />
        ) : (
          <div className="bg-white dark:bg-gray-800 rounded-lg shadow-sm p-6">
            <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-4">
              Revenue Trend (last 12 months)
            </h3>
            <p className="text-sm text-gray-500 dark:text-gray-400">
              {revenueChart
                ? "No posted revenue in the last 12 months."
                : "Revenue trend could not be loaded."}
            </p>
          </div>
        )}

        {/* Expense breakdown: GET /dashboard/charts/expense-breakdown */}
        <div className="bg-white dark:bg-gray-800 rounded-lg shadow-sm p-6">
          <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-1">
            Expenses by Function (year to date)
          </h3>
          {expenseChart ? (
            <>
              <p className="text-sm text-gray-500 dark:text-gray-400 mb-4">
                Total: {formatCurrency(expenseChart.total_expenses || 0)}
              </p>
              {expenseChart.total_expenses > 0 ? (
                <div className="space-y-4">
                  {expenseBreakdown.map((row) => (
                    <div key={row.key}>
                      <div className="flex justify-between text-sm mb-1">
                        <span className="text-gray-700 dark:text-gray-300">
                          {row.label}
                        </span>
                        <span className="font-medium text-gray-900 dark:text-white">
                          {formatCurrency(row.amount)} (
                          {row.percentage.toFixed(1)}%)
                        </span>
                      </div>
                      <div className="w-full bg-gray-200 dark:bg-gray-700 rounded-full h-2">
                        <div
                          className="bg-indigo-600 h-2 rounded-full"
                          style={{ width: `${Math.min(row.percentage, 100)}%` }}
                        />
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-sm text-gray-500 dark:text-gray-400">
                  No posted expenses this year.
                </p>
              )}
            </>
          ) : (
            <p className="text-sm text-gray-500 dark:text-gray-400">
              Expense breakdown could not be loaded.
            </p>
          )}
        </div>
      </div>

      {/* KPI Details */}
      {kpis.length > 0 && (
        <div className="bg-white dark:bg-gray-800 rounded-lg shadow-sm">
          <div className="px-6 py-4 border-b border-gray-200 dark:border-gray-700">
            <h3 className="text-lg font-medium text-gray-900 dark:text-white">
              Key Performance Indicators
            </h3>
          </div>
          <div className="p-6">
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
              {kpis.map((kpi) => (
                <div key={kpi.key} className="text-center">
                  <div className="text-2xl font-bold text-gray-900 dark:text-white">
                    {formatKpi(kpi)}
                  </div>
                  <div className="text-sm text-gray-500 dark:text-gray-400">
                    {kpi.label}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Quick Actions */}
      <div className="bg-white dark:bg-gray-800 rounded-lg shadow-sm">
        <div className="px-6 py-4 border-b border-gray-200 dark:border-gray-700">
          <h3 className="text-lg font-medium text-gray-900 dark:text-white">
            Quick Actions
          </h3>
        </div>
        <div className="p-6">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {hasPermission("journal_create") && (
              <button
                className="btn-primary w-full"
                onClick={() => navigate("/journal-entries")}
              >
                Create Journal Entry
              </button>
            )}
            {hasPermission("reports_read") && (
              <button
                className="btn-secondary w-full"
                onClick={() => navigate("/reports")}
              >
                Generate Report
              </button>
            )}
            <button
              className="btn-secondary w-full"
              onClick={() => dashboardService.exportDashboardJson(dashboardData)}
            >
              Export Dashboard (JSON)
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};

export default Dashboard;

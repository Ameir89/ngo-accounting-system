// frontend/src/services/dashboardService.js - Dashboard view-model helpers
//
// Data is fetched by useComprehensiveDashboard (hooks/useApi/reportsAndDashboard.js),
// which returns the raw backend payloads:
//   overview          GET /dashboard/overview
//     { period, cash_position{total_cash, cash_accounts, cash_flow_trend},
//       revenue_analysis, expense_analysis, grant_utilization, kpis, alerts[], quick_stats }
//   financialSummary  GET /dashboard/financial-summary
//     { as_of_date, account_balances, financial_position, current_month_performance }
//   revenueChart      GET /dashboard/charts/revenue-trend
//     { chart_data[{period, revenue}], total_periods, total_revenue }
//   expenseChart      GET /dashboard/charts/expense-breakdown
//     { expense_categories, expense_percentages, detailed_expenses, total_expenses, period }
// The helpers below only reshape that data; nothing here invents values.

const EXPENSE_RATIO_ALERT_THRESHOLD = 80; // % of monthly revenue

/**
 * Alerts: the backend's own alerts plus a high-expense-ratio warning derived
 * from the current month performance.
 */
const buildAlerts = (overview, financialSummary) => {
  const alerts = (overview?.alerts || []).map((alert, index) => ({
    id: `${alert.category || "alert"}_${index}`,
    type: alert.type || "info",
    title: alert.category
      ? alert.category.charAt(0).toUpperCase() + alert.category.slice(1)
      : "Notice",
    message: alert.message,
  }));

  const performance = financialSummary?.current_month_performance;
  if (performance?.revenue > 0 && performance.expense_ratio > EXPENSE_RATIO_ALERT_THRESHOLD) {
    alerts.push({
      id: "high_expense_ratio",
      type: "danger",
      title: "High Expense Ratio",
      message: `Expenses this month are ${performance.expense_ratio.toFixed(
        1
      )}% of revenue (threshold ${EXPENSE_RATIO_ALERT_THRESHOLD}%).`,
    });
  }

  return alerts;
};

/**
 * KPI tiles from overview.kpis (period-to-date) and the financial position.
 * `kind` tells the page how to format the value.
 */
const buildKpis = (overview, financialSummary) => {
  const kpis = overview?.kpis;
  const position = financialSummary?.financial_position;
  if (!kpis && !position) return [];

  const items = [];
  if (kpis) {
    items.push(
      { key: "net_income", label: "Net Income (period)", value: kpis.net_income, kind: "currency" },
      { key: "net_margin", label: "Net Margin", value: kpis.net_margin, kind: "percent" },
      { key: "revenue_growth", label: "Revenue Growth", value: kpis.revenue_growth, kind: "percent" },
      { key: "expense_growth", label: "Expense Growth", value: kpis.expense_growth, kind: "percent" }
    );
  }
  if (position) {
    items.push(
      { key: "total_assets", label: "Total Assets", value: position.total_assets, kind: "currency" },
      { key: "total_liabilities", label: "Total Liabilities", value: position.total_liabilities, kind: "currency" },
      { key: "total_equity", label: "Total Equity", value: position.total_equity, kind: "currency" },
      { key: "debt_to_equity", label: "Debt to Equity", value: position.debt_to_equity_ratio, kind: "ratio" }
    );
  }
  return items.filter((item) => typeof item.value === "number");
};

/** Revenue trend rows for FinancialChart ({ month, revenue }). */
const buildRevenueTrend = (revenueChart) =>
  (revenueChart?.chart_data || []).map((row) => ({
    month: row.period,
    revenue: row.revenue,
  }));

const EXPENSE_CATEGORY_LABELS = {
  program_services: "Program Services",
  administrative: "Administrative",
  fundraising: "Fundraising",
  other: "Other",
};

/** Expense breakdown rows: [{ key, label, amount, percentage }]. */
const buildExpenseBreakdown = (expenseChart) => {
  const categories = expenseChart?.expense_categories || {};
  const percentages = expenseChart?.expense_percentages || {};
  return Object.entries(categories).map(([key, amount]) => ({
    key,
    label: EXPENSE_CATEGORY_LABELS[key] || key,
    amount,
    percentage: percentages[key] || 0,
  }));
};

/** Download the dashboard payload as JSON (client-side; no extra request). */
const exportDashboardJson = (data) => {
  const blob = new Blob([JSON.stringify(data, null, 2)], {
    type: "application/json",
  });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `dashboard_${new Date().toISOString().split("T")[0]}.json`;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
};

export const dashboardService = {
  buildAlerts,
  buildKpis,
  buildRevenueTrend,
  buildExpenseBreakdown,
  exportDashboardJson,
};

export default dashboardService;

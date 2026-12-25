// frontend/src/pages/BudgetManagement.jsx
import {
  BarChart3,
  CheckCircle,
  Edit,
  Eye,
  Plus,
  Send,
  Target,
  Trash2,
  TrendingUp,
  XCircle,
} from "lucide-react";
import { useState } from "react";
import BudgetControl from "../components/Budgets/BudgetControl";
import BudgetChart from "../components/Charts/BudgetChart";
import ErrorMessage from "../components/UI/ErrorMessage";
import LoadingSpinner from "../components/UI/LoadingSpinner";
import Modal from "../components/UI/Modal";
import { useAuth } from "../contexts/AuthContext";
import { useLanguage } from "../contexts/LanguageContext";
import { useAccounts } from "../hooks/useApi/accounts";
import {
  useApproveBudget,
  useBudget,
  useBudgetLines,
  useBudgets,
  useBudgetVarianceAnalysis,
  useCreateBudget,
  useDeleteBudget,
  useRejectBudget,
  useSubmitBudget,
  useUpdateBudget,
} from "../hooks/useApi/budgets";
import { useCostCenters } from "../hooks/useApi/other";
import { useProjects } from "../hooks/useApi/projects";
import { apiService } from "../services/api";

// The backend workflow: draft -> submitted -> approved (reject returns to draft)
const STATUS_OPTIONS = [
  { value: "", label: "All Statuses" },
  { value: "draft", label: "Draft" },
  { value: "submitted", label: "Submitted" },
  { value: "approved", label: "Approved" },
];

const STATUS_BADGES = {
  draft: "badge-warning",
  submitted: "badge-info",
  approved: "badge-success",
};

const MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];

const PER_PAGE = 20;

const useDateFormatter = () => {
  const { formatDate } = useLanguage();
  return (value) => (value ? formatDate(value) : "-");
};

const StatusBadge = ({ status }) => (
  <span className={`badge ${STATUS_BADGES[status] || "badge-gray"} capitalize`}>
    {status}
  </span>
);

const utilizationColor = (percent) =>
  percent >= 90 ? "bg-red-500" : percent >= 75 ? "bg-yellow-500" : "bg-green-500";

const BudgetManagement = () => {
  const [statusFilter, setStatusFilter] = useState("");
  const [yearFilter, setYearFilter] = useState("");
  const [projectFilter, setProjectFilter] = useState("");
  const [currentPage, setCurrentPage] = useState(1);
  const [showForm, setShowForm] = useState(false);
  const [editingBudgetId, setEditingBudgetId] = useState(null);
  const [detailsBudgetId, setDetailsBudgetId] = useState(null);
  const [review, setReview] = useState(null); // { budget, action: "approve" | "reject" }
  const [activeTab, setActiveTab] = useState("overview");

  const { t } = useLanguage();
  const { hasPermission, user } = useAuth();

  const listParams = { page: currentPage, per_page: PER_PAGE };
  if (statusFilter) listParams.status = statusFilter;
  if (yearFilter) listParams.budget_year = yearFilter;
  if (projectFilter) listParams.project_id = projectFilter;

  const {
    data: budgetsData,
    isLoading,
    error,
    refetch,
  } = useBudgets(listParams);

  const deleteBudgetMutation = useDeleteBudget();
  const submitBudgetMutation = useSubmitBudget();

  const budgets = budgetsData?.budgets || [];

  const can = {
    create: hasPermission("budget_create"),
    update: hasPermission("budget_update"),
    delete: hasPermission("budget_delete"),
    approve: hasPermission("budget_approve"),
    // Segregation of duties (enforced by the backend too): whoever created or
    // submitted a budget cannot approve or reject it.
    review: (budget) =>
      hasPermission("budget_approve") &&
      user?.id !== budget.created_by_id &&
      user?.id !== budget.submitted_by_id,
  };

  const closeForm = () => {
    setShowForm(false);
    setEditingBudgetId(null);
  };

  const handleEdit = (budget) => {
    setDetailsBudgetId(null);
    setEditingBudgetId(budget.id);
    setShowForm(true);
  };

  const handleDelete = async (budget) => {
    if (!window.confirm(`Delete the draft budget "${budget.name}"?`)) return;
    try {
      await deleteBudgetMutation.mutateAsync(budget.id);
      if (detailsBudgetId === budget.id) setDetailsBudgetId(null);
    } catch {
      // reported by the API layer
    }
  };

  const handleSubmitForApproval = async (budget) => {
    if (!window.confirm(`Submit "${budget.name}" for approval? It can no longer be edited.`))
      return;
    try {
      await submitBudgetMutation.mutateAsync(budget.id);
    } catch {
      // reported by the API layer
    }
  };

  const actions = {
    can,
    onView: (budget) => setDetailsBudgetId(budget.id),
    onEdit: handleEdit,
    onDelete: handleDelete,
    onSubmit: handleSubmitForApproval,
    onApprove: (budget) => {
      setDetailsBudgetId(null);
      setReview({ budget, action: "approve" });
    },
    onReject: (budget) => {
      setDetailsBudgetId(null);
      setReview({ budget, action: "reject" });
    },
  };

  if (isLoading) return <LoadingSpinner message="Loading budgets..." />;
  if (error) return <ErrorMessage message={error.message} onRetry={refetch} />;

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="md:flex md:items-center md:justify-between">
        <div className="flex-1 min-w-0">
          <h2 className="text-2xl font-bold leading-7 text-gray-900 dark:text-white sm:text-3xl sm:truncate">
            {t("budgetManagement", "Budget Management")}
          </h2>
          <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
            Create budgets, send them for approval and monitor budget vs actual
          </p>
        </div>
        {can.create && (
          <div className="mt-4 flex space-x-3 md:mt-0 md:ml-4">
            <button
              onClick={() => {
                setEditingBudgetId(null);
                setShowForm(true);
              }}
              className="btn-primary"
            >
              <Plus className="h-4 w-4 mr-2" />
              New Budget
            </button>
          </div>
        )}
      </div>

      {/* Tab Navigation */}
      <div className="border-b border-gray-200 dark:border-gray-700">
        <nav className="-mb-px flex space-x-8">
          {[
            { id: "overview", name: "Overview", icon: BarChart3 },
            { id: "budgets", name: "All Budgets", icon: Target },
            { id: "analysis", name: "Variance Analysis", icon: TrendingUp },
            { id: "approval", name: "Approvals", icon: CheckCircle },
          ].map((tab) => {
            const Icon = tab.icon;
            return (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={`
                  py-2 px-1 border-b-2 font-medium text-sm flex items-center space-x-2
                  ${
                    activeTab === tab.id
                      ? "border-indigo-500 text-indigo-600 dark:text-indigo-400"
                      : "border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300 dark:text-gray-400 dark:hover:text-gray-300"
                  }
                `}
              >
                <Icon className="h-4 w-4" />
                <span>{tab.name}</span>
              </button>
            );
          })}
        </nav>
      </div>

      {/* Tab Content */}
      {activeTab === "overview" && <BudgetOverview />}
      {activeTab === "budgets" && (
        <div className="space-y-6">
          <BudgetFilters
            statusFilter={statusFilter}
            yearFilter={yearFilter}
            projectFilter={projectFilter}
            onChange={(next) => {
              if ("status" in next) setStatusFilter(next.status);
              if ("year" in next) setYearFilter(next.year);
              if ("project" in next) setProjectFilter(next.project);
              setCurrentPage(1);
            }}
          />
          <BudgetsTable budgets={budgets} actions={actions} />
          {budgetsData?.pages > 1 && (
            <Pagination
              currentPage={currentPage}
              totalPages={budgetsData.pages}
              totalItems={budgetsData.total}
              onPageChange={setCurrentPage}
            />
          )}
        </div>
      )}
      {activeTab === "analysis" && <BudgetAnalysis />}
      {activeTab === "approval" && <BudgetApproval actions={actions} />}

      {/* Form Modal */}
      <Modal
        isOpen={showForm}
        onClose={closeForm}
        title={editingBudgetId ? "Edit Draft Budget" : "Create New Budget"}
        size="xl"
      >
        {showForm && (
          <BudgetFormLoader
            key={editingBudgetId || "new"}
            budgetId={editingBudgetId}
            onDone={closeForm}
          />
        )}
      </Modal>

      {/* Details Modal */}
      <Modal
        isOpen={!!detailsBudgetId}
        onClose={() => setDetailsBudgetId(null)}
        title="Budget Details"
        size="xl"
      >
        {detailsBudgetId && (
          <BudgetDetails
            budgetId={detailsBudgetId}
            actions={actions}
            onClose={() => setDetailsBudgetId(null)}
          />
        )}
      </Modal>

      {/* Approve / Reject Modal */}
      <Modal
        isOpen={!!review}
        onClose={() => setReview(null)}
        title={review?.action === "reject" ? "Reject Budget" : "Approve Budget"}
        size="md"
      >
        {review && (
          <ReviewForm
            budget={review.budget}
            action={review.action}
            onDone={() => setReview(null)}
          />
        )}
      </Modal>
    </div>
  );
};

// Budget Overview Component (figures from the budgets the API returns)
const BudgetOverview = () => {
  const { formatCurrency } = useLanguage();
  const { data, isLoading, error, refetch } = useBudgets({ per_page: 100 });

  if (isLoading) return <LoadingSpinner message="Loading overview..." />;
  if (error) return <ErrorMessage message={error.message} onRetry={refetch} />;

  const budgets = data?.budgets || [];
  const totalBudget = budgets.reduce((sum, b) => sum + (b.total_budget || 0), 0);
  const totalActual = budgets.reduce((sum, b) => sum + (b.actual_expenses || 0), 0);
  const utilization = totalBudget > 0 ? Math.round((totalActual / totalBudget) * 100) : 0;
  const approvedCount = budgets.filter((b) => b.status === "approved").length;

  const chartData = budgets
    .filter((b) => b.status === "approved")
    .slice(0, 10)
    .map((b) => ({
      category: b.name,
      budgeted: b.total_budget,
      actual: b.actual_expenses,
      variance: b.actual_expenses - b.total_budget,
    }));

  const statusData = [
    { name: "Draft", status: "draft", color: "bg-yellow-500" },
    { name: "Submitted", status: "submitted", color: "bg-blue-500" },
    { name: "Approved", status: "approved", color: "bg-green-500" },
  ].map((item) => ({
    ...item,
    value: budgets.filter((b) => b.status === item.status).length,
  }));

  return (
    <div className="space-y-6">
      {/* Summary Cards */}
      <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-4">
        <SummaryCard
          title="Total Budgets"
          value={data?.total ?? budgets.length}
          icon={Target}
          color="bg-blue-500"
        />
        <SummaryCard
          title="Approved Budgets"
          value={approvedCount}
          icon={CheckCircle}
          color="bg-green-500"
        />
        <SummaryCard
          title="Total Budget Amount"
          value={formatCurrency(totalBudget)}
          icon={BarChart3}
          color="bg-purple-500"
        />
        <SummaryCard
          title="Budget Utilization"
          value={`${utilization}%`}
          icon={TrendingUp}
          color="bg-orange-500"
        />
      </div>
      {data?.total > budgets.length && (
        <p className="text-xs text-gray-500">
          Figures are based on the first {budgets.length} of {data.total} budgets.
        </p>
      )}

      {/* Charts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {chartData.length > 0 ? (
          <BudgetChart
            title="Budget vs Actual - Approved Budgets"
            data={chartData}
            height={350}
          />
        ) : (
          <div className="card">
            <div className="card-body text-center text-gray-500 py-12">
              No approved budgets to compare against actuals yet
            </div>
          </div>
        )}
        <div className="card">
          <div className="card-header">
            <h3 className="text-lg font-medium text-gray-900 dark:text-white">
              Budget Status Distribution
            </h3>
          </div>
          <div className="card-body space-y-4">
            {statusData.map((item) => {
              const percentage =
                budgets.length > 0 ? Math.round((item.value / budgets.length) * 100) : 0;
              return (
                <div key={item.status} className="flex items-center justify-between">
                  <div className="flex items-center space-x-3">
                    <div className={`w-4 h-4 rounded-full ${item.color}`}></div>
                    <span className="text-sm font-medium text-gray-900 dark:text-white">
                      {item.name}
                    </span>
                  </div>
                  <div className="flex items-center space-x-2">
                    <span className="text-sm text-gray-600">{item.value}</span>
                    <span className="text-sm text-gray-500">({percentage}%)</span>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
};

// Filters for the budgets list (only filters the API supports)
const BudgetFilters = ({ statusFilter, yearFilter, projectFilter, onChange }) => {
  const { data: projectsData } = useProjects({ per_page: 100 });
  const projects = projectsData?.projects || [];
  const thisYear = new Date().getFullYear();
  const years = [thisYear + 1, thisYear, thisYear - 1, thisYear - 2, thisYear - 3];

  return (
    <div className="card">
      <div className="card-body">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
              Status
            </label>
            <select
              className="form-select mt-1"
              value={statusFilter}
              onChange={(e) => onChange({ status: e.target.value })}
            >
              {STATUS_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
              Budget Year
            </label>
            <select
              className="form-select mt-1"
              value={yearFilter}
              onChange={(e) => onChange({ year: e.target.value })}
            >
              <option value="">All Years</option>
              {years.map((year) => (
                <option key={year} value={year}>
                  {year}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
              Project
            </label>
            <select
              className="form-select mt-1"
              value={projectFilter}
              onChange={(e) => onChange({ project: e.target.value })}
            >
              <option value="">All Projects</option>
              {projects.map((project) => (
                <option key={project.id} value={project.id}>
                  {project.code} - {project.name}
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-end">
            <button
              onClick={() => onChange({ status: "", year: "", project: "" })}
              className="btn-secondary"
            >
              Clear Filters
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};

// Row action buttons, shown according to status and permissions
const BudgetActions = ({ budget, actions, showView = true }) => {
  const { can } = actions;
  const isDraft = budget.status === "draft";
  const isSubmitted = budget.status === "submitted";

  return (
    <div className="flex items-center space-x-2">
      {showView && (
        <button
          onClick={() => actions.onView(budget)}
          className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400"
          title="View Details"
        >
          <Eye className="h-4 w-4" />
        </button>
      )}
      {isDraft && can.update && (
        <button
          onClick={() => actions.onEdit(budget)}
          className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400"
          title="Edit Budget"
        >
          <Edit className="h-4 w-4" />
        </button>
      )}
      {isDraft && can.update && (
        <button
          onClick={() => actions.onSubmit(budget)}
          className="text-blue-600 hover:text-blue-900 dark:text-blue-400"
          title="Submit for Approval"
        >
          <Send className="h-4 w-4" />
        </button>
      )}
      {isDraft && can.delete && (
        <button
          onClick={() => actions.onDelete(budget)}
          className="text-red-600 hover:text-red-900 dark:text-red-400"
          title="Delete Budget"
        >
          <Trash2 className="h-4 w-4" />
        </button>
      )}
      {isSubmitted && can.review(budget) && (
        <>
          <button
            onClick={() => actions.onApprove(budget)}
            className="text-green-600 hover:text-green-900 dark:text-green-400"
            title="Approve Budget"
          >
            <CheckCircle className="h-4 w-4" />
          </button>
          <button
            onClick={() => actions.onReject(budget)}
            className="text-red-600 hover:text-red-900 dark:text-red-400"
            title="Reject Budget"
          >
            <XCircle className="h-4 w-4" />
          </button>
        </>
      )}
    </div>
  );
};

// Budgets Table Component
const BudgetsTable = ({ budgets, actions }) => {
  const { formatCurrency } = useLanguage();
  const fmtDate = useDateFormatter();

  return (
    <div className="card">
      <div className="overflow-x-auto">
        <table className="table">
          <thead className="bg-gray-50 dark:bg-gray-700">
            <tr>
              <th className="table-header">Budget Name</th>
              <th className="table-header">Year / Period</th>
              <th className="table-header">Total Budget</th>
              <th className="table-header">Actual</th>
              <th className="table-header">Variance</th>
              <th className="table-header">Status</th>
              <th className="table-header">Actions</th>
            </tr>
          </thead>
          <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
            {budgets.length > 0 ? (
              budgets.map((budget) => {
                const utilizationPercent = Math.round(budget.utilization_percentage || 0);
                return (
                  <tr key={budget.id} className="hover:bg-gray-50 dark:hover:bg-gray-700">
                    <td className="table-cell">
                      <div className="text-sm font-medium text-gray-900 dark:text-white">
                        {budget.name}
                      </div>
                      <div className="text-sm text-gray-500 dark:text-gray-400">
                        {budget.project_name || "No project"} ·{" "}
                        {budget.budget_lines_count} line
                        {budget.budget_lines_count === 1 ? "" : "s"}
                      </div>
                    </td>
                    <td className="table-cell">
                      <div className="text-sm text-gray-900 dark:text-white">
                        {budget.budget_year}
                      </div>
                      <div className="text-sm text-gray-500 dark:text-gray-400">
                        {fmtDate(budget.start_date)} - {fmtDate(budget.end_date)}
                      </div>
                    </td>
                    <td className="table-cell font-medium text-gray-900 dark:text-white">
                      {formatCurrency(budget.total_budget || 0)}
                    </td>
                    <td className="table-cell">
                      <div className="text-sm text-gray-900 dark:text-white">
                        {formatCurrency(budget.actual_expenses || 0)}
                      </div>
                      <div className="text-sm text-gray-500 dark:text-gray-400">
                        {utilizationPercent}% utilized
                      </div>
                      <div className="w-full bg-gray-200 rounded-full h-1.5 mt-1">
                        <div
                          className={`h-1.5 rounded-full ${utilizationColor(utilizationPercent)}`}
                          style={{ width: `${Math.min(utilizationPercent, 100)}%` }}
                        ></div>
                      </div>
                    </td>
                    <td className="table-cell">
                      <div
                        className={`text-sm font-medium ${
                          budget.variance >= 0 ? "text-green-600" : "text-red-600"
                        }`}
                      >
                        {budget.variance >= 0 ? "+" : ""}
                        {formatCurrency(budget.variance || 0)}
                      </div>
                    </td>
                    <td className="table-cell">
                      <StatusBadge status={budget.status} />
                      {budget.status === "draft" && budget.review_notes && (
                        <div
                          className="text-xs text-red-600 mt-1 max-w-xs truncate"
                          title={budget.review_notes}
                        >
                          Returned: {budget.review_notes}
                        </div>
                      )}
                    </td>
                    <td className="table-cell">
                      <BudgetActions budget={budget} actions={actions} />
                    </td>
                  </tr>
                );
              })
            ) : (
              <tr>
                <td
                  colSpan="7"
                  className="table-cell text-center text-gray-500 dark:text-gray-400 py-8"
                >
                  No budgets found
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
};

// Variance analysis for one budget (GET /budgets/<id>/variance-analysis)
const BudgetAnalysis = () => {
  const { formatCurrency } = useLanguage();
  const [budgetId, setBudgetId] = useState("");
  const { data: budgetsData, isLoading: budgetsLoading } = useBudgets({ per_page: 100 });
  const { data: analysis, isLoading, error, refetch } = useBudgetVarianceAnalysis(budgetId);

  const budgets = budgetsData?.budgets || [];
  const lines = analysis?.line_item_analysis || [];
  const overall = analysis?.overall_performance;

  const chartData = lines.map((line) => ({
    category: `${line.account_code}${line.period_month ? ` (${MONTHS[line.period_month - 1].slice(0, 3)})` : ""}`,
    budgeted: line.budgeted_amount,
    actual: line.actual_amount,
    variance: line.variance_amount,
  }));

  return (
    <div className="space-y-6">
      <div className="card">
        <div className="card-body">
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
            Budget
          </label>
          <select
            className="form-select mt-1 max-w-lg"
            value={budgetId}
            onChange={(e) => setBudgetId(e.target.value)}
            disabled={budgetsLoading}
          >
            <option value="">Select a budget to analyse</option>
            {budgets.map((budget) => (
              <option key={budget.id} value={budget.id}>
                {budget.name} ({budget.budget_year}) - {budget.status}
              </option>
            ))}
          </select>
        </div>
      </div>

      {!budgetId ? (
        <div className="card">
          <div className="card-body text-center text-gray-500 py-12">
            Select a budget to see its budget vs actual variance by line
          </div>
        </div>
      ) : isLoading ? (
        <LoadingSpinner message="Loading variance analysis..." />
      ) : error ? (
        <ErrorMessage message={error.message} onRetry={refetch} />
      ) : (
        <>
          <div className="grid grid-cols-1 gap-5 sm:grid-cols-4">
            <MetricCard
              label="Budgeted"
              value={formatCurrency(overall?.budgeted_amount || 0)}
            />
            <MetricCard label="Actual" value={formatCurrency(overall?.actual_amount || 0)} />
            <MetricCard
              label={`Variance (${(overall?.variance_percentage || 0).toFixed(1)}%)`}
              value={formatCurrency(overall?.variance_amount || 0)}
              className={
                overall?.variance_type === "favorable" ? "text-green-600" : "text-red-600"
              }
            />
            <MetricCard
              label="Favorable / Unfavorable lines"
              value={`${analysis?.summary?.favorable_variances || 0} / ${
                analysis?.summary?.unfavorable_variances || 0
              }`}
            />
          </div>

          {chartData.length > 0 && (
            <BudgetChart title="Budget vs Actual by Line" data={chartData} height={400} />
          )}

          <div className="card">
            <div className="card-header">
              <h3 className="text-lg font-medium text-gray-900 dark:text-white">
                Line Item Analysis - {analysis?.budget?.period}
              </h3>
            </div>
            <div className="overflow-x-auto">
              <table className="table">
                <thead className="bg-gray-50 dark:bg-gray-700">
                  <tr>
                    <th className="table-header">Account</th>
                    <th className="table-header">Cost Center</th>
                    <th className="table-header">Month</th>
                    <th className="table-header">Budgeted</th>
                    <th className="table-header">Actual</th>
                    <th className="table-header">Variance</th>
                  </tr>
                </thead>
                <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
                  {lines.length > 0 ? (
                    lines.map((line, index) => (
                      <tr key={`${line.account_id}-${line.period_month}-${index}`}>
                        <td className="table-cell">
                          {line.account_code} - {line.account_name}
                        </td>
                        <td className="table-cell">{line.cost_center_name || "-"}</td>
                        <td className="table-cell">
                          {line.period_month ? MONTHS[line.period_month - 1] : "Whole period"}
                        </td>
                        <td className="table-cell">{formatCurrency(line.budgeted_amount)}</td>
                        <td className="table-cell">{formatCurrency(line.actual_amount)}</td>
                        <td
                          className={`table-cell font-medium ${
                            line.variance_type === "favorable"
                              ? "text-green-600"
                              : "text-red-600"
                          }`}
                        >
                          {formatCurrency(line.variance_amount)} (
                          {line.variance_percentage.toFixed(1)}%)
                        </td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td colSpan="6" className="table-cell text-center text-gray-500 py-8">
                        This budget has no lines to analyse
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
};

const MetricCard = ({ label, value, className = "text-gray-900 dark:text-white" }) => (
  <div className="card">
    <div className="card-body text-center">
      <div className={`text-2xl font-bold ${className}`}>{value}</div>
      <div className="text-sm text-gray-500">{label}</div>
    </div>
  </div>
);

// Budgets waiting for review
const BudgetApproval = ({ actions }) => {
  const { formatCurrency } = useLanguage();
  const fmtDate = useDateFormatter();
  const { data, isLoading, error, refetch } = useBudgets({
    status: "submitted",
    per_page: 100,
  });

  if (isLoading) return <LoadingSpinner message="Loading pending budgets..." />;
  if (error) return <ErrorMessage message={error.message} onRetry={refetch} />;

  const pendingBudgets = data?.budgets || [];

  return (
    <div className="card">
      <div className="card-header">
        <h3 className="text-lg font-medium text-gray-900 dark:text-white">
          Pending Approvals ({data?.total ?? pendingBudgets.length})
        </h3>
        <p className="text-sm text-gray-500 mt-1">
          A budget cannot be reviewed by the person who created or submitted it.
        </p>
      </div>
      <div className="card-body">
        {pendingBudgets.length > 0 ? (
          <div className="space-y-4">
            {pendingBudgets.map((budget) => (
              <div
                key={budget.id}
                className="border border-gray-200 dark:border-gray-700 rounded-lg p-4"
              >
                <div className="flex items-start justify-between">
                  <div className="flex-1">
                    <h4 className="text-lg font-medium text-gray-900 dark:text-white">
                      {budget.name}
                    </h4>
                    <p className="text-sm text-gray-500 mt-1">
                      {budget.description || "No description provided"}
                    </p>
                    <div className="mt-3 grid grid-cols-2 gap-4 text-sm">
                      <div>
                        <span className="text-gray-500">Period:</span>
                        <span className="ml-2 text-gray-900 dark:text-white">
                          {fmtDate(budget.start_date)} - {fmtDate(budget.end_date)}
                        </span>
                      </div>
                      <div>
                        <span className="text-gray-500">Amount:</span>
                        <span className="ml-2 font-medium text-gray-900 dark:text-white">
                          {formatCurrency(budget.total_budget || 0)}
                        </span>
                      </div>
                      <div>
                        <span className="text-gray-500">Submitted:</span>
                        <span className="ml-2 text-gray-900 dark:text-white">
                          {fmtDate(budget.submitted_at)}
                        </span>
                      </div>
                      <div>
                        <span className="text-gray-500">By:</span>
                        <span className="ml-2 text-gray-900 dark:text-white">
                          {budget.submitted_by || "Unknown"}
                        </span>
                      </div>
                    </div>
                  </div>
                  <div className="flex space-x-2 ml-4">
                    <button
                      onClick={() => actions.onView(budget)}
                      className="btn-secondary text-sm"
                    >
                      <Eye className="h-4 w-4 mr-1" />
                      View
                    </button>
                    {actions.can.review(budget) && (
                      <>
                        <button
                          onClick={() => actions.onReject(budget)}
                          className="btn-secondary text-sm"
                        >
                          <XCircle className="h-4 w-4 mr-1" />
                          Reject
                        </button>
                        <button
                          onClick={() => actions.onApprove(budget)}
                          className="btn-success text-sm"
                        >
                          <CheckCircle className="h-4 w-4 mr-1" />
                          Approve
                        </button>
                      </>
                    )}
                  </div>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="text-center py-8">
            <CheckCircle className="h-12 w-12 text-gray-400 mx-auto mb-4" />
            <p className="text-gray-500">No budgets pending approval</p>
          </div>
        )}
      </div>
    </div>
  );
};

// Approve (optional notes) or reject (reason required)
const ReviewForm = ({ budget, action, onDone }) => {
  const { formatCurrency } = useLanguage();
  const [notes, setNotes] = useState("");
  const [formError, setFormError] = useState("");
  const approveMutation = useApproveBudget();
  const rejectMutation = useRejectBudget();
  const isReject = action === "reject";
  const loading = approveMutation.isLoading || rejectMutation.isLoading;

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (isReject && !notes.trim()) {
      setFormError("A reason is required to reject a budget");
      return;
    }
    try {
      if (isReject) {
        await rejectMutation.mutateAsync({ id: budget.id, reason: notes.trim() });
      } else {
        await approveMutation.mutateAsync({ id: budget.id, notes: notes.trim() });
      }
      onDone();
    } catch {
      // reported by the API layer (e.g. 403 when reviewing your own budget)
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <p className="text-sm text-gray-700 dark:text-gray-300">
        {isReject ? "Return" : "Approve"} <strong>{budget.name}</strong> (
        {formatCurrency(budget.total_budget || 0)}){isReject ? " to draft" : ""}.
      </p>
      <div>
        <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
          {isReject ? "Reason *" : "Notes (optional)"}
        </label>
        <textarea
          value={notes}
          onChange={(e) => {
            setNotes(e.target.value);
            setFormError("");
          }}
          rows={4}
          className={`form-textarea mt-1 ${formError ? "border-red-500" : ""}`}
          placeholder={isReject ? "Explain what needs to change..." : ""}
        />
        {formError && <p className="mt-1 text-sm text-red-600">{formError}</p>}
      </div>
      <div className="flex justify-end space-x-3">
        <button type="button" onClick={onDone} className="btn-secondary" disabled={loading}>
          Cancel
        </button>
        <button
          type="submit"
          disabled={loading}
          className={isReject ? "btn-danger" : "btn-success"}
        >
          {loading ? "Saving..." : isReject ? "Reject Budget" : "Approve Budget"}
        </button>
      </div>
    </form>
  );
};

// Summary Card Component
const SummaryCard = ({ title, value, icon: Icon, color }) => (
  <div className="card">
    <div className="card-body">
      <div className="flex items-center">
        <div className="flex-shrink-0">
          <div className={`${color} rounded-md p-3`}>
            <Icon className="h-6 w-6 text-white" />
          </div>
        </div>
        <div className="ml-5 w-0 flex-1">
          <dl>
            <dt className="text-sm font-medium text-gray-500 dark:text-gray-400 truncate">
              {title}
            </dt>
            <dd className="text-xl font-semibold text-gray-900 dark:text-white break-words">
              {value}
            </dd>
          </dl>
        </div>
      </div>
    </div>
  </div>
);

// Loads the budget (with its lines) before showing the edit form
const BudgetFormLoader = ({ budgetId, onDone }) => {
  const { data: budget, isLoading, error, refetch } = useBudget(budgetId);
  if (!budgetId) return <BudgetForm onDone={onDone} />;
  if (isLoading) return <LoadingSpinner message="Loading budget..." />;
  if (error) return <ErrorMessage message={error.message} onRetry={refetch} />;
  if (budget.status !== "draft") {
    return (
      <p className="text-sm text-gray-700">
        Only draft budgets can be edited (this one is {budget.status}).
      </p>
    );
  }
  return <BudgetForm editData={budget} onDone={onDone} />;
};

const emptyLine = () => ({
  account_id: "",
  cost_center_id: "",
  budgeted_amount: "",
  period_month: "",
  notes: "",
});

// Budget Form Component: header fields plus budget lines
const BudgetForm = ({ editData, onDone }) => {
  const { formatCurrency } = useLanguage();
  const createMutation = useCreateBudget();
  const updateMutation = useUpdateBudget();
  const [savingLinesReset, setSavingLinesReset] = useState(false);
  const loading = createMutation.isLoading || updateMutation.isLoading || savingLinesReset;

  const originalLines = editData?.budget_lines || [];
  const [formData, setFormData] = useState({
    name: editData?.name || "",
    name_ar: editData?.name_ar || "",
    description: editData?.description || "",
    budget_year: editData?.budget_year || new Date().getFullYear(),
    start_date: editData?.start_date || "",
    end_date: editData?.end_date || "",
    project_id: editData?.project_id || "",
    total_budget: originalLines.length === 0 && editData ? editData.total_budget : "",
  });
  const [lines, setLines] = useState(
    originalLines.map((line) => ({
      account_id: line.account_id,
      cost_center_id: line.cost_center_id || "",
      budgeted_amount: line.budgeted_amount,
      period_month: line.period_month || "",
      notes: line.notes || "",
    }))
  );
  const [errors, setErrors] = useState({});

  const { data: accountsData } = useAccounts({ type: "expense", per_page: 500 });
  const { data: costCentersData } = useCostCenters({ per_page: 100 });
  const { data: projectsData } = useProjects({ per_page: 100 });
  const accounts = (accountsData?.accounts || []).filter(
    (account) => account.is_active || lines.some((l) => Number(l.account_id) === account.id)
  );
  const costCenters = costCentersData?.cost_centers || [];
  const projects = projectsData?.projects || [];

  const setField = (field, value) => setFormData((prev) => ({ ...prev, [field]: value }));
  const setLine = (index, field, value) =>
    setLines((prev) => prev.map((line, i) => (i === index ? { ...line, [field]: value } : line)));

  const linesTotal = lines.reduce((sum, line) => sum + (parseFloat(line.budgeted_amount) || 0), 0);

  const validateForm = () => {
    const newErrors = {};
    if (!formData.name.trim()) newErrors.name = "Budget name is required";
    if (!formData.budget_year) newErrors.budget_year = "Budget year is required";
    if (!formData.start_date) newErrors.start_date = "Start date is required";
    if (!formData.end_date) newErrors.end_date = "End date is required";
    if (
      formData.start_date &&
      formData.end_date &&
      formData.end_date <= formData.start_date
    ) {
      newErrors.end_date = "End date must be after start date";
    }
    lines.forEach((line, index) => {
      if (!line.account_id) newErrors[`line_${index}`] = "Select an account";
      else if (line.budgeted_amount === "" || !(parseFloat(line.budgeted_amount) >= 0))
        newErrors[`line_${index}`] = "Enter an amount of 0 or more";
    });
    if (
      lines.length === 0 &&
      formData.total_budget !== "" &&
      !(parseFloat(formData.total_budget) >= 0)
    ) {
      newErrors.total_budget = "Total budget must be 0 or more";
    }
    setErrors(newErrors);
    return Object.keys(newErrors).length === 0;
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!validateForm()) return;

    const payload = {
      name: formData.name.trim(),
      name_ar: formData.name_ar || null,
      description: formData.description || null,
      budget_year: Number(formData.budget_year),
      start_date: formData.start_date,
      end_date: formData.end_date,
      project_id: formData.project_id ? Number(formData.project_id) : null,
    };
    if (lines.length > 0) {
      // total_budget is computed by the server from the lines
      payload.budget_lines = lines.map((line) => ({
        account_id: Number(line.account_id),
        cost_center_id: line.cost_center_id ? Number(line.cost_center_id) : null,
        budgeted_amount: parseFloat(line.budgeted_amount),
        period_month: line.period_month ? Number(line.period_month) : null,
        notes: line.notes || null,
      }));
    } else if (formData.total_budget !== "") {
      payload.total_budget = parseFloat(formData.total_budget);
    }

    try {
      if (editData) {
        if (lines.length === 0 && originalLines.length > 0) {
          // The server only accepts a direct total on a budget without lines,
          // so clear the old lines first.
          setSavingLinesReset(true);
          try {
            await apiService.budgets.update(editData.id, { budget_lines: [] });
          } finally {
            setSavingLinesReset(false);
          }
        }
        await updateMutation.mutateAsync({ id: editData.id, data: payload });
      } else {
        await createMutation.mutateAsync(payload);
      }
      onDone();
    } catch {
      // reported by the API layer (400 validation, 409 not a draft, ...)
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-6">
      <div>
        <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-4">
          Budget Information
        </h3>

        {editData?.review_notes && (
          <div className="mb-4 rounded-md bg-red-50 p-3 text-sm text-red-700">
            Reviewer notes: {editData.review_notes}
          </div>
        )}

        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
              Budget Name *
            </label>
            <input
              type="text"
              value={formData.name}
              onChange={(e) => setField("name", e.target.value)}
              className={`form-input mt-1 ${errors.name ? "border-red-500" : ""}`}
              placeholder="e.g., Annual Operations Budget"
            />
            {errors.name && <p className="mt-1 text-sm text-red-600">{errors.name}</p>}
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
              Arabic Name
            </label>
            <input
              type="text"
              dir="rtl"
              value={formData.name_ar}
              onChange={(e) => setField("name_ar", e.target.value)}
              className="form-input mt-1"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
              Budget Year *
            </label>
            <input
              type="number"
              value={formData.budget_year}
              onChange={(e) => setField("budget_year", e.target.value)}
              className={`form-input mt-1 ${errors.budget_year ? "border-red-500" : ""}`}
            />
            {errors.budget_year && (
              <p className="mt-1 text-sm text-red-600">{errors.budget_year}</p>
            )}
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
              Project
            </label>
            <select
              value={formData.project_id}
              onChange={(e) => setField("project_id", e.target.value)}
              className="form-select mt-1"
            >
              <option value="">No project (organisation-wide)</option>
              {projects.map((project) => (
                <option key={project.id} value={project.id}>
                  {project.code} - {project.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
              Start Date *
            </label>
            <input
              type="date"
              value={formData.start_date}
              onChange={(e) => setField("start_date", e.target.value)}
              className={`form-input mt-1 ${errors.start_date ? "border-red-500" : ""}`}
            />
            {errors.start_date && (
              <p className="mt-1 text-sm text-red-600">{errors.start_date}</p>
            )}
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
              End Date *
            </label>
            <input
              type="date"
              value={formData.end_date}
              onChange={(e) => setField("end_date", e.target.value)}
              className={`form-input mt-1 ${errors.end_date ? "border-red-500" : ""}`}
            />
            {errors.end_date && <p className="mt-1 text-sm text-red-600">{errors.end_date}</p>}
          </div>
        </div>

        <div className="mt-6">
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
            Description
          </label>
          <textarea
            value={formData.description}
            onChange={(e) => setField("description", e.target.value)}
            rows={3}
            className="form-textarea mt-1"
            placeholder="Describe the budget purpose and scope..."
          />
        </div>
      </div>

      {/* Budget lines */}
      <div>
        <div className="flex items-center justify-between mb-3">
          <h3 className="text-lg font-medium text-gray-900 dark:text-white">Budget Lines</h3>
          <button
            type="button"
            onClick={() => setLines((prev) => [...prev, emptyLine()])}
            className="btn-secondary text-sm"
          >
            <Plus className="h-4 w-4 mr-1" />
            Add Line
          </button>
        </div>

        {lines.length > 0 ? (
          <div className="space-y-3">
            {lines.map((line, index) => (
              <div
                key={index}
                className="grid grid-cols-1 md:grid-cols-12 gap-2 items-start border border-gray-200 dark:border-gray-700 rounded-md p-3"
              >
                <div className="md:col-span-4">
                  <select
                    value={line.account_id}
                    onChange={(e) => setLine(index, "account_id", e.target.value)}
                    className="form-select"
                  >
                    <option value="">Account *</option>
                    {accounts.map((account) => (
                      <option key={account.id} value={account.id}>
                        {account.code} - {account.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="md:col-span-3">
                  <select
                    value={line.cost_center_id}
                    onChange={(e) => setLine(index, "cost_center_id", e.target.value)}
                    className="form-select"
                  >
                    <option value="">Any cost center</option>
                    {costCenters.map((center) => (
                      <option key={center.id} value={center.id}>
                        {center.code} - {center.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="md:col-span-2">
                  <select
                    value={line.period_month}
                    onChange={(e) => setLine(index, "period_month", e.target.value)}
                    className="form-select"
                  >
                    <option value="">Whole period</option>
                    {MONTHS.map((month, i) => (
                      <option key={month} value={i + 1}>
                        {month}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="md:col-span-2">
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={line.budgeted_amount}
                    onChange={(e) => setLine(index, "budgeted_amount", e.target.value)}
                    className="form-input"
                    placeholder="Amount *"
                  />
                </div>
                <div className="md:col-span-1 flex justify-end">
                  <button
                    type="button"
                    onClick={() => setLines((prev) => prev.filter((_, i) => i !== index))}
                    className="text-red-600 hover:text-red-900 p-2"
                    title="Remove line"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
                <div className="md:col-span-12">
                  <input
                    type="text"
                    value={line.notes}
                    onChange={(e) => setLine(index, "notes", e.target.value)}
                    className="form-input"
                    placeholder="Notes (optional)"
                  />
                  {errors[`line_${index}`] && (
                    <p className="mt-1 text-sm text-red-600">{errors[`line_${index}`]}</p>
                  )}
                </div>
              </div>
            ))}
            <div className="text-right text-sm font-medium text-gray-900 dark:text-white">
              Total budget: {formatCurrency(linesTotal)}
            </div>
          </div>
        ) : (
          <div>
            <p className="text-sm text-gray-500 mb-2">
              No lines yet. Add lines by account, or enter a total for a budget without lines.
            </p>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
              Total Budget
            </label>
            <input
              type="number"
              step="0.01"
              min="0"
              value={formData.total_budget}
              onChange={(e) => setField("total_budget", e.target.value)}
              className={`form-input mt-1 max-w-xs ${errors.total_budget ? "border-red-500" : ""}`}
              placeholder="0.00"
            />
            {errors.total_budget && (
              <p className="mt-1 text-sm text-red-600">{errors.total_budget}</p>
            )}
          </div>
        )}
      </div>

      {/* Form Actions */}
      <div className="flex items-center justify-end space-x-3 pt-6 border-t border-gray-200 dark:border-gray-700">
        <button type="button" onClick={onDone} className="btn-secondary" disabled={loading}>
          Cancel
        </button>
        <button type="submit" disabled={loading} className="btn-primary">
          {loading ? "Saving..." : editData ? "Update Budget" : "Create Budget"}
        </button>
      </div>
    </form>
  );
};

// Budget Details Component (budget + lines with actuals)
const BudgetDetails = ({ budgetId, actions, onClose }) => {
  const { formatCurrency } = useLanguage();
  const fmtDate = useDateFormatter();
  const { data: budget, isLoading, error, refetch } = useBudget(budgetId);
  const { data: linesData, isLoading: linesLoading } = useBudgetLines(budgetId);

  if (isLoading) return <LoadingSpinner message="Loading budget..." />;
  if (error) return <ErrorMessage message={error.message} onRetry={refetch} />;

  const lines = linesData?.budget_lines || [];
  const utilizationPercent = Math.round(budget.utilization_percentage || 0);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="border-b border-gray-200 pb-4">
        <div className="flex items-start justify-between">
          <div>
            <h3 className="text-xl font-semibold text-gray-900 dark:text-white">
              {budget.name}
            </h3>
            {budget.name_ar && (
              <p className="text-gray-600 mt-1" dir="rtl">
                {budget.name_ar}
              </p>
            )}
            <p className="text-gray-600 mt-1">{budget.description || "No description"}</p>
            <div className="flex items-center space-x-3 mt-3">
              <StatusBadge status={budget.status} />
              <span className="text-sm text-gray-500">
                {budget.budget_year} · {fmtDate(budget.start_date)} -{" "}
                {fmtDate(budget.end_date)}
              </span>
            </div>
          </div>
          <div className="text-right">
            <div className="text-2xl font-bold text-gray-900 dark:text-white">
              {utilizationPercent}%
            </div>
            <div className="text-sm text-gray-500">Utilized</div>
          </div>
        </div>
      </div>

      {budget.review_notes && (
        <div
          className={`rounded-md p-3 text-sm ${
            budget.status === "draft" ? "bg-red-50 text-red-700" : "bg-gray-50 text-gray-700"
          }`}
        >
          <span className="font-medium">
            {budget.status === "draft" ? "Returned by reviewer: " : "Review notes: "}
          </span>
          {budget.review_notes}
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <div>
          <h4 className="text-sm font-medium text-gray-900 dark:text-white mb-3">Workflow</h4>
          <dl className="space-y-2 text-sm">
            <DetailRow label="Project" value={budget.project_name || "No project"} />
            <DetailRow label="Version" value={budget.version ?? 1} />
            <DetailRow label="Created by" value={budget.created_by || "-"} />
            <DetailRow
              label="Submitted"
              value={
                budget.submitted_at
                  ? `${fmtDate(budget.submitted_at)} by ${budget.submitted_by || "-"}`
                  : "-"
              }
            />
            <DetailRow
              label="Approved"
              value={
                budget.approved_at
                  ? `${fmtDate(budget.approved_at)} by ${budget.approved_by || "-"}`
                  : "-"
              }
            />
          </dl>
        </div>

        <div>
          <h4 className="text-sm font-medium text-gray-900 dark:text-white mb-3">
            Financial Summary
          </h4>
          <dl className="space-y-2 text-sm">
            <DetailRow label="Total Budget" value={formatCurrency(budget.total_budget || 0)} />
            <DetailRow label="Actual Expenses" value={formatCurrency(budget.actual_expenses || 0)} />
            <DetailRow
              label="Variance (remaining)"
              value={`${formatCurrency(budget.variance || 0)} (${(
                budget.variance_percentage || 0
              ).toFixed(1)}%)`}
            />
          </dl>
          <div className="w-full bg-gray-200 rounded-full h-3 mt-3">
            <div
              className={`h-3 rounded-full ${utilizationColor(utilizationPercent)}`}
              style={{ width: `${Math.min(utilizationPercent, 100)}%` }}
            ></div>
          </div>
        </div>
      </div>

      {/* Budget Lines */}
      <div>
        <h4 className="text-sm font-medium text-gray-900 dark:text-white mb-3">
          Budget Lines ({budget.budget_lines_count})
        </h4>
        {linesLoading ? (
          <LoadingSpinner message="Loading lines..." />
        ) : lines.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="table">
              <thead className="bg-gray-50 dark:bg-gray-700">
                <tr>
                  <th className="table-header">Account</th>
                  <th className="table-header">Cost Center</th>
                  <th className="table-header">Month</th>
                  <th className="table-header">Budgeted</th>
                  <th className="table-header">Actual</th>
                  <th className="table-header">Variance</th>
                </tr>
              </thead>
              <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
                {lines.map((line) => (
                  <tr key={line.id}>
                    <td className="table-cell">
                      {line.account_code} - {line.account_name}
                      {line.notes && <div className="text-xs text-gray-500">{line.notes}</div>}
                    </td>
                    <td className="table-cell">{line.cost_center_name || "-"}</td>
                    <td className="table-cell">
                      {line.period_month ? MONTHS[line.period_month - 1] : "Whole period"}
                    </td>
                    <td className="table-cell">{formatCurrency(line.budgeted_amount)}</td>
                    <td className="table-cell">{formatCurrency(line.actual_expenses)}</td>
                    <td
                      className={`table-cell font-medium ${
                        line.variance >= 0 ? "text-green-600" : "text-red-600"
                      }`}
                    >
                      {formatCurrency(line.variance)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="bg-gray-50 rounded-lg p-4 text-center text-gray-500 text-sm">
            This budget has no lines; its total was entered directly.
          </div>
        )}
      </div>

      {/* Availability, transfers and revisions of an approved budget */}
      {budget.status === "approved" && (
        <div className="pt-4 border-t border-gray-200">
          <BudgetControl budget={budget} />
        </div>
      )}

      {/* Action Buttons */}
      <div className="flex items-center justify-between pt-4 border-t border-gray-200">
        <BudgetActions budget={budget} actions={actions} showView={false} />
        <button onClick={onClose} className="btn-secondary">
          Close
        </button>
      </div>
    </div>
  );
};

const DetailRow = ({ label, value }) => (
  <div className="flex justify-between">
    <dt className="font-medium text-gray-500">{label}</dt>
    <dd className="text-gray-900 dark:text-white text-right">{value}</dd>
  </div>
);

// Pagination Component
const Pagination = ({ currentPage, totalPages, totalItems, onPageChange }) => (
  <div className="flex items-center justify-between">
    <p className="text-sm text-gray-700 dark:text-gray-300">
      Page {currentPage} of {totalPages} ({totalItems} budgets)
    </p>
    <div className="flex space-x-2">
      <button
        onClick={() => onPageChange(currentPage - 1)}
        disabled={currentPage <= 1}
        className="btn-secondary"
      >
        Previous
      </button>
      <button
        onClick={() => onPageChange(currentPage + 1)}
        disabled={currentPage >= totalPages}
        className="btn-secondary"
      >
        Next
      </button>
    </div>
  </div>
);

export default BudgetManagement;

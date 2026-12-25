// frontend/src/pages/Grants.jsx
import {
  BarChart3,
  DollarSign,
  Edit,
  Eye,
  FileText,
  Plus,
  Save,
  Search,
  Settings2,
  Trash2,
  TrendingUp,
  X,
} from "lucide-react";
import { useState } from "react";
import GrantManagement from "../components/Grants/GrantManagement";
import Modal from "../components/UI/Modal";
import { useAuth } from "../contexts/AuthContext";
import { useLanguage } from "../contexts/LanguageContext";
import {
  useCreateGrant,
  useCurrencies,
  useDeleteGrant,
  useDonors,
  useGrant,
  useGrants,
  useGrantsSummary,
  useUpdateGrant,
} from "../hooks/useApi/other";
import { useProjects } from "../hooks/useApi/projects";
import LoadingSpinner from "../components/UI/LoadingSpinner";

// Drop empty filters so the backend validators don't see e.g. status=""
const cleanParams = (params) =>
  Object.fromEntries(
    Object.entries(params).filter(([, v]) => v !== "" && v !== null && v !== undefined)
  );

// Matches GrantStatus in backend/models.py
const GRANT_STATUSES = ["active", "expired", "completed"];

const getStatusColor = (status) => {
  const colors = {
    active: "badge-success",
    expired: "badge-warning",
    completed: "badge-info",
  };
  return colors[status] || "badge-info";
};

const calculateUtilization = (grant) => {
  const financial = grant?.financial;
  if (!financial?.amount) return 0;
  if (typeof financial.utilization_percentage === "number") {
    return Math.round(financial.utilization_percentage);
  }
  return Math.round(((financial.utilized_amount || 0) / financial.amount) * 100);
};

const Grants = () => {
  const [searchTerm, setSearchTerm] = useState("");
  const [statusFilter, setStatusFilter] = useState("active");
  const [currentPage, setCurrentPage] = useState(1);
  const [selectedGrant, setSelectedGrant] = useState(null);
  const [showDetails, setShowDetails] = useState(false);
  const [showForm, setShowForm] = useState(false);
  const [editingGrant, setEditingGrant] = useState(null);
  const [managedGrant, setManagedGrant] = useState(null);

  const { t, formatCurrency, formatDate } = useLanguage();
  const { hasPermission } = useAuth();
  const canCreate = hasPermission("grant_create");
  const canUpdate = hasPermission("grant_update");
  const canDelete = hasPermission("grant_delete");

  const {
    data: grantsData,
    isLoading,
    error,
  } = useGrants(
    cleanParams({
      search: searchTerm,
      status: statusFilter,
      page: currentPage,
      per_page: 20,
    })
  );
  const { data: summary } = useGrantsSummary();

  const createGrantMutation = useCreateGrant();
  const updateGrantMutation = useUpdateGrant();
  const deleteGrantMutation = useDeleteGrant();

  const grants = grantsData?.grants || [];
  const pagination = grantsData?.pagination || {};

  const statusOptions = [
    { value: "", label: "All Statuses" },
    { value: "active", label: "Active" },
    { value: "expired", label: "Expired" },
    { value: "completed", label: "Completed" },
  ];

  const handleViewDetails = (grant) => {
    setSelectedGrant(grant);
    setShowDetails(true);
  };

  const openCreateForm = () => {
    setEditingGrant(null);
    setShowForm(true);
  };

  const openEditForm = (grant) => {
    setEditingGrant(grant);
    setShowDetails(false);
    setShowForm(true);
  };

  const closeForm = () => {
    setShowForm(false);
    setEditingGrant(null);
  };

  const handleSubmitGrant = async (payload) => {
    try {
      if (editingGrant) {
        await updateGrantMutation.mutateAsync({
          id: editingGrant.id,
          data: payload,
        });
      } else {
        await createGrantMutation.mutateAsync(payload);
      }
      closeForm();
    } catch (err) {
      // The API layer already shows the error toast
    }
  };

  const handleDeleteGrant = async (grant) => {
    if (
      !window.confirm(
        `Delete grant "${grant.title}"? Grants with posted transactions cannot be deleted; otherwise the grant is closed (marked completed).`
      )
    )
      return;
    try {
      await deleteGrantMutation.mutateAsync(grant.id);
    } catch (err) {
      // The API layer already shows the error toast
    }
  };

  const clearFilters = () => {
    setSearchTerm("");
    setStatusFilter("");
    setCurrentPage(1);
  };

  if (isLoading) {
    return <LoadingSpinner />;
  }

  if (error) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="text-center">
          <p className="text-red-600 mb-4">
            Error loading grants: {error.message}
          </p>
          <button
            onClick={() => window.location.reload()}
            className="btn-primary"
          >
            Try Again
          </button>
        </div>
      </div>
    );
  }

  const financialSummary = summary?.financial_summary;
  const portfolio = summary?.portfolio_overview;

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="md:flex md:items-center md:justify-between">
        <div className="flex-1 min-w-0">
          <h2 className="text-2xl font-bold leading-7 text-gray-900 dark:text-white sm:text-3xl sm:truncate">
            {t("grants")}
          </h2>
          <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
            Manage grants and funding for your organization's projects
          </p>
        </div>
        {canCreate && (
          <div className="mt-4 flex md:mt-0 md:ml-4">
            <button onClick={openCreateForm} className="btn-primary">
              <Plus className="h-4 w-4 mr-2" />
              Add Grant
            </button>
          </div>
        )}
      </div>

      {/* Summary Cards (GET /grants/summary) */}
      <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-4">
        <SummaryCard
          icon={DollarSign}
          color="bg-blue-500"
          label="Total Grants"
          value={
            financialSummary
              ? formatCurrency(financialSummary.total_grant_amount || 0)
              : "-"
          }
        />
        <SummaryCard
          icon={TrendingUp}
          color="bg-green-500"
          label="Utilized (Active)"
          value={
            financialSummary
              ? formatCurrency(financialSummary.total_utilized || 0)
              : "-"
          }
        />
        <SummaryCard
          icon={FileText}
          color="bg-yellow-500"
          label="Active Grants"
          value={portfolio ? portfolio.active_grants : "-"}
        />
        <SummaryCard
          icon={BarChart3}
          color="bg-purple-500"
          label="Utilization Rate"
          value={
            financialSummary
              ? `${Math.round(financialSummary.overall_utilization_rate || 0)}%`
              : "-"
          }
        />
      </div>

      {/* Filters */}
      <div className="card">
        <div className="card-body">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
                {t("search")}
              </label>
              <div className="mt-1 relative">
                <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none">
                  <Search className="h-5 w-5 text-gray-400" />
                </div>
                <input
                  type="text"
                  className="form-input pl-10"
                  placeholder="Search grants..."
                  value={searchTerm}
                  onChange={(e) => {
                    setSearchTerm(e.target.value);
                    setCurrentPage(1);
                  }}
                />
              </div>
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
                {t("status")}
              </label>
              <select
                className="form-select mt-1"
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value);
                  setCurrentPage(1);
                }}
              >
                {statusOptions.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="flex items-end">
              <button onClick={clearFilters} className="btn-secondary">
                Clear Filters
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Grants Table */}
      <div className="card">
        <div className="overflow-x-auto">
          <table className="table">
            <thead className="bg-gray-50 dark:bg-gray-700">
              <tr>
                <th className="table-header">Grant Details</th>
                <th className="table-header">Donor/Funder</th>
                <th className="table-header">Amount</th>
                <th className="table-header">Period</th>
                <th className="table-header">Utilization</th>
                <th className="table-header">{t("status")}</th>
                <th className="table-header">{t("actions")}</th>
              </tr>
            </thead>
            <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
              {grants.length > 0 ? (
                grants.map((grant) => {
                  const utilization = calculateUtilization(grant);
                  const currency = grant?.financial?.currency_code;
                  return (
                    <tr
                      key={grant.id}
                      className="hover:bg-gray-50 dark:hover:bg-gray-700"
                    >
                      <td className="table-cell">
                        <div>
                          <div className="text-sm font-medium text-gray-900 dark:text-white">
                            {grant.title}
                          </div>
                          <div className="text-sm text-gray-500 dark:text-gray-400">
                            {grant.grant_number}
                          </div>
                          {grant.project && (
                            <div className="text-xs text-gray-400">
                              {grant.project.code} - {grant.project.name}
                            </div>
                          )}
                          {grant.description && (
                            <div className="text-xs text-gray-400 mt-1 max-w-xs truncate">
                              {grant.description}
                            </div>
                          )}
                        </div>
                      </td>
                      <td className="table-cell">
                        <div className="text-sm text-gray-900 dark:text-white">
                          {grant?.donor?.name || "Unknown Donor"}
                        </div>
                        {grant?.donor?.name_ar && (
                          <div
                            className="text-sm text-gray-500 dark:text-gray-400"
                            dir="rtl"
                          >
                            {grant.donor.name_ar}
                          </div>
                        )}
                      </td>
                      <td className="table-cell">
                        <div className="text-sm font-medium text-gray-900 dark:text-white">
                          {formatCurrency(grant?.financial?.amount || 0, currency)}
                        </div>
                        <div className="text-xs text-gray-500 dark:text-gray-400">
                          Used:{" "}
                          {formatCurrency(
                            grant?.financial?.utilized_amount || 0,
                            currency
                          )}
                        </div>
                      </td>
                      <td className="table-cell">
                        <div className="text-sm text-gray-900 dark:text-white">
                          {formatDate(grant?.timeline?.start_date)}
                        </div>
                        <div className="text-sm text-gray-500 dark:text-gray-400">
                          to {formatDate(grant?.timeline?.end_date)}
                        </div>
                      </td>
                      <td className="table-cell">
                        <UtilizationBar utilization={utilization} />
                      </td>
                      <td className="table-cell">
                        <span
                          className={`badge ${getStatusColor(grant.status)}`}
                        >
                          {grant.status}
                        </span>
                      </td>
                      <td className="table-cell">
                        <div className="flex items-center space-x-2">
                          <button
                            onClick={() => handleViewDetails(grant)}
                            className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400"
                            title="View Details"
                          >
                            <Eye className="h-4 w-4" />
                          </button>
                          <button
                            onClick={() => setManagedGrant(grant)}
                            className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400"
                            title={t("gmManage", "Manage")}
                          >
                            <Settings2 className="h-4 w-4" />
                          </button>
                          {canUpdate && (
                            <button
                              onClick={() => openEditForm(grant)}
                              className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400"
                              title="Edit Grant"
                            >
                              <Edit className="h-4 w-4" />
                            </button>
                          )}
                          {canDelete && grant.status !== "completed" && (
                            <button
                              onClick={() => handleDeleteGrant(grant)}
                              disabled={deleteGrantMutation.isLoading}
                              className="text-red-600 hover:text-red-900 dark:text-red-400"
                              title="Delete Grant"
                            >
                              <Trash2 className="h-4 w-4" />
                            </button>
                          )}
                        </div>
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
                    {t("No grants found")}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        {pagination.pages > 1 && (
          <div className="bg-white dark:bg-gray-800 px-4 py-3 flex items-center justify-between border-t border-gray-200 dark:border-gray-700 sm:px-6">
            <div className="flex-1 flex justify-between sm:hidden">
              <button
                onClick={() => setCurrentPage(Math.max(1, currentPage - 1))}
                disabled={currentPage === 1}
                className="btn-secondary"
              >
                Previous
              </button>
              <button
                onClick={() =>
                  setCurrentPage(Math.min(pagination.pages, currentPage + 1))
                }
                disabled={currentPage === pagination.pages}
                className="btn-secondary"
              >
                Next
              </button>
            </div>
            <div className="hidden sm:flex-1 sm:flex sm:items-center sm:justify-between">
              <div>
                <p className="text-sm text-gray-700 dark:text-gray-300">
                  Showing{" "}
                  <span className="font-medium">
                    {(currentPage - 1) * 20 + 1}
                  </span>{" "}
                  to{" "}
                  <span className="font-medium">
                    {Math.min(currentPage * 20, pagination.total)}
                  </span>{" "}
                  of <span className="font-medium">{pagination.total}</span>{" "}
                  results
                </p>
              </div>
              <div className="flex items-center space-x-2">
                {[...Array(Math.min(5, pagination.pages))].map((_, index) => {
                  const page = index + 1;
                  return (
                    <button
                      key={page}
                      onClick={() => setCurrentPage(page)}
                      className={`px-3 py-2 text-sm rounded-md ${
                        currentPage === page
                          ? "bg-indigo-600 text-white"
                          : "text-gray-500 hover:text-gray-700 dark:text-gray-400 dark:hover:text-gray-200"
                      }`}
                    >
                      {page}
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Grant Details Modal */}
      <Modal
        isOpen={showDetails}
        onClose={() => setShowDetails(false)}
        title={`Grant Details - ${selectedGrant?.title || ""}`}
        size="xl"
      >
        {selectedGrant && (
          <GrantDetailsView
            grant={selectedGrant}
            onClose={() => setShowDetails(false)}
            onEdit={canUpdate ? () => openEditForm(selectedGrant) : null}
            onManage={() => {
              setShowDetails(false);
              setManagedGrant(selectedGrant);
            }}
          />
        )}
      </Modal>

      {/* Grant management (G22): terms, tranches, donor budget, rules, report, closeout */}
      <Modal
        isOpen={!!managedGrant}
        onClose={() => setManagedGrant(null)}
        title={`${t("gmManageGrant", "Manage Grant")} - ${managedGrant?.title || ""}`}
        size="3xl"
      >
        {managedGrant && <GrantManagement key={managedGrant.id} grant={managedGrant} />}
      </Modal>

      {/* Grant Form Modal */}
      <Modal
        isOpen={showForm}
        onClose={closeForm}
        title={editingGrant ? `Edit Grant - ${editingGrant.title}` : "Add New Grant"}
        size="lg"
      >
        <GrantForm
          key={editingGrant?.id || "new"}
          grant={editingGrant}
          onSubmit={handleSubmitGrant}
          onCancel={closeForm}
          loading={
            createGrantMutation.isLoading || updateGrantMutation.isLoading
          }
        />
      </Modal>
    </div>
  );
};

const SummaryCard = ({ icon: Icon, color, label, value }) => (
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
              {label}
            </dt>
            <dd className="text-2xl font-semibold text-gray-900 dark:text-white">
              {value}
            </dd>
          </dl>
        </div>
      </div>
    </div>
  </div>
);

const UtilizationBar = ({ utilization, height = "h-2" }) => (
  <div className="flex items-center">
    <div className="flex-1">
      <div className="flex items-center justify-between text-sm">
        <span className="text-gray-900 dark:text-white">{utilization}%</span>
      </div>
      <div className={`w-full bg-gray-200 rounded-full ${height} mt-1`}>
        <div
          className={`${height} rounded-full ${
            utilization >= 90
              ? "bg-red-500"
              : utilization >= 75
              ? "bg-yellow-500"
              : "bg-green-500"
          }`}
          style={{ width: `${Math.min(utilization, 100)}%` }}
        ></div>
      </div>
    </div>
  </div>
);

// Grant create/edit form. POST /grants requires title, donor_id, amount,
// currency_id, start_date, end_date. PUT /grants/<id> only accepts title,
// title_ar, end_date, status, conditions and description, so the funding
// fields are read-only when editing.
const GrantForm = ({ grant, onSubmit, onCancel, loading }) => {
  const isEdit = !!grant;
  const [values, setValues] = useState(() => ({
    title: grant?.title || "",
    title_ar: grant?.title_ar || "",
    donor_id: grant?.donor?.id ? String(grant.donor.id) : "",
    project_id: grant?.project?.id ? String(grant.project.id) : "",
    currency_id: "",
    amount: grant?.financial?.amount ?? "",
    start_date: grant?.timeline?.start_date || "",
    end_date: grant?.timeline?.end_date || "",
    status: grant?.status || "active",
    conditions: grant?.conditions || "",
    description: grant?.description || "",
  }));
  const [errors, setErrors] = useState({});

  const { data: donorsData, isLoading: donorsLoading } = useDonors(
    { is_active: "true", per_page: 100 },
    { enabled: !isEdit }
  );
  const { data: currenciesData, isLoading: currenciesLoading } = useCurrencies(
    { is_active: "true", per_page: 100 },
    { enabled: !isEdit }
  );
  const { data: projectsData } = useProjects({ per_page: 100 });

  const donors = donorsData?.donors || [];
  const currencies = currenciesData?.currencies || [];
  const projects = (projectsData?.projects || []).filter((p) => p.is_active);

  // Default the currency to the base currency once currencies are loaded
  const baseCurrency = currencies.find((c) => c.is_base_currency) || currencies[0];
  const currencyId = values.currency_id || (baseCurrency ? String(baseCurrency.id) : "");

  const setField = (name, value) => {
    setValues((prev) => ({ ...prev, [name]: value }));
    if (errors[name]) setErrors((prev) => ({ ...prev, [name]: null }));
  };

  const validate = () => {
    const next = {};
    if (!values.title.trim()) next.title = "Title is required";
    if (!values.end_date) next.end_date = "End date is required";
    if (!isEdit) {
      if (!values.donor_id) next.donor_id = "Donor is required";
      if (!currencyId) next.currency_id = "Currency is required";
      if (!values.start_date) next.start_date = "Start date is required";
      const amount = parseFloat(values.amount);
      if (!(amount > 0)) next.amount = "Amount must be greater than 0";
    }
    if (values.start_date && values.end_date && values.end_date <= values.start_date) {
      next.end_date = "End date must be after start date";
    }
    setErrors(next);
    return Object.keys(next).length === 0;
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!validate()) return;

    const common = {
      title: values.title.trim(),
      title_ar: values.title_ar.trim() || null,
      end_date: values.end_date,
      conditions: values.conditions.trim() || null,
      description: values.description.trim() || null,
    };

    if (isEdit) {
      onSubmit({ ...common, status: values.status });
    } else {
      onSubmit({
        ...common,
        donor_id: parseInt(values.donor_id, 10),
        project_id: values.project_id ? parseInt(values.project_id, 10) : null,
        currency_id: parseInt(currencyId, 10),
        amount: parseFloat(values.amount),
        start_date: values.start_date,
      });
    }
  };

  const fieldError = (name) =>
    errors[name] ? <p className="mt-1 text-sm text-red-600">{errors[name]}</p> : null;
  const inputClass = (base, name) => `${base} ${errors[name] ? "border-red-500" : ""}`;
  const labelClass =
    "block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1";

  return (
    <form onSubmit={handleSubmit} className="space-y-6">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div>
          <label className={labelClass}>
            Title <span className="text-red-500">*</span>
          </label>
          <input
            type="text"
            className={inputClass("form-input", "title")}
            value={values.title}
            onChange={(e) => setField("title", e.target.value)}
            maxLength={200}
          />
          {fieldError("title")}
        </div>
        <div>
          <label className={labelClass}>Title (Arabic)</label>
          <input
            type="text"
            className="form-input"
            dir="rtl"
            value={values.title_ar}
            onChange={(e) => setField("title_ar", e.target.value)}
            maxLength={200}
          />
        </div>

        <div>
          <label className={labelClass}>
            Donor <span className="text-red-500">*</span>
          </label>
          {isEdit ? (
            <input
              type="text"
              className="form-input"
              value={grant?.donor?.name || ""}
              disabled
            />
          ) : (
            <select
              className={inputClass("form-select", "donor_id")}
              value={values.donor_id}
              onChange={(e) => setField("donor_id", e.target.value)}
              disabled={donorsLoading}
            >
              <option value="">
                {donorsLoading ? "Loading donors..." : "Select donor"}
              </option>
              {donors.map((donor) => (
                <option key={donor.id} value={donor.id}>
                  {donor.name}
                </option>
              ))}
            </select>
          )}
          {fieldError("donor_id")}
        </div>
        <div>
          <label className={labelClass}>Project</label>
          {isEdit ? (
            <input
              type="text"
              className="form-input"
              value={
                grant?.project
                  ? `${grant.project.code} - ${grant.project.name}`
                  : "None"
              }
              disabled
            />
          ) : (
            <select
              className="form-select"
              value={values.project_id}
              onChange={(e) => setField("project_id", e.target.value)}
            >
              <option value="">No project</option>
              {projects.map((project) => (
                <option key={project.id} value={project.id}>
                  {project.code} - {project.name}
                </option>
              ))}
            </select>
          )}
        </div>

        <div>
          <label className={labelClass}>
            Amount <span className="text-red-500">*</span>
          </label>
          <input
            type="number"
            min="0.01"
            step="0.01"
            className={inputClass("form-input", "amount")}
            value={values.amount}
            onChange={(e) => setField("amount", e.target.value)}
            disabled={isEdit}
          />
          {fieldError("amount")}
        </div>
        <div>
          <label className={labelClass}>
            Currency <span className="text-red-500">*</span>
          </label>
          {isEdit ? (
            <input
              type="text"
              className="form-input"
              value={grant?.financial?.currency_code || ""}
              disabled
            />
          ) : (
            <select
              className={inputClass("form-select", "currency_id")}
              value={currencyId}
              onChange={(e) => setField("currency_id", e.target.value)}
              disabled={currenciesLoading}
            >
              <option value="">
                {currenciesLoading ? "Loading currencies..." : "Select currency"}
              </option>
              {currencies.map((currency) => (
                <option key={currency.id} value={currency.id}>
                  {currency.code} - {currency.name}
                </option>
              ))}
            </select>
          )}
          {fieldError("currency_id")}
        </div>

        <div>
          <label className={labelClass}>
            Start Date <span className="text-red-500">*</span>
          </label>
          <input
            type="date"
            className={inputClass("form-input", "start_date")}
            value={values.start_date}
            onChange={(e) => setField("start_date", e.target.value)}
            disabled={isEdit}
          />
          {fieldError("start_date")}
        </div>
        <div>
          <label className={labelClass}>
            End Date <span className="text-red-500">*</span>
          </label>
          <input
            type="date"
            className={inputClass("form-input", "end_date")}
            value={values.end_date}
            min={values.start_date || undefined}
            onChange={(e) => setField("end_date", e.target.value)}
          />
          {fieldError("end_date")}
        </div>

        {isEdit && (
          <div>
            <label className={labelClass}>Status</label>
            <select
              className="form-select"
              value={values.status}
              onChange={(e) => setField("status", e.target.value)}
            >
              {GRANT_STATUSES.map((status) => (
                <option key={status} value={status}>
                  {status.charAt(0).toUpperCase() + status.slice(1)}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      {isEdit && (
        <p className="text-xs text-gray-500 dark:text-gray-400">
          Donor, project, amount, currency and start date cannot be changed
          after a grant is created.
        </p>
      )}

      <div>
        <label className={labelClass}>Conditions</label>
        <textarea
          className="form-textarea"
          rows={3}
          value={values.conditions}
          onChange={(e) => setField("conditions", e.target.value)}
        />
      </div>
      <div>
        <label className={labelClass}>Description</label>
        <textarea
          className="form-textarea"
          rows={3}
          value={values.description}
          onChange={(e) => setField("description", e.target.value)}
        />
      </div>

      <div className="flex items-center justify-end space-x-3 pt-6 border-t border-gray-200 dark:border-gray-700">
        <button
          type="button"
          onClick={onCancel}
          disabled={loading}
          className="btn-secondary"
        >
          <X className="h-4 w-4 mr-2" />
          Cancel
        </button>
        <button type="submit" disabled={loading} className="btn-primary">
          <Save className="h-4 w-4 mr-2" />
          {loading ? "Saving..." : isEdit ? "Save Changes" : "Create Grant"}
        </button>
      </div>
    </form>
  );
};

// Grant Details Component. Amounts come from the list item (financial.*);
// donor contact and the expense breakdown come from GET /grants/<id>.
const GrantDetailsView = ({ grant, onClose, onEdit, onManage }) => {
  const { t, formatCurrency, formatDate } = useLanguage();
  const { data: detail, isLoading: detailLoading } = useGrant(grant.id);

  const financial = grant.financial || {};
  const currency = financial.currency_code;
  const totalAmount = financial.amount || 0;
  const utilizedAmount = financial.utilized_amount || 0;
  const remainingAmount = financial.remaining_amount ?? totalAmount - utilizedAmount;
  const utilization = calculateUtilization(grant);
  const donor = detail?.grant?.donor || grant.donor || {};
  const expenseBreakdown = detail?.expense_breakdown || [];

  return (
    <div className="space-y-6">
      {/* Grant Header */}
      <div className="border-b border-gray-200 pb-4">
        <div className="flex items-start justify-between">
          <div>
            <h3 className="text-lg font-semibold text-gray-900">
              {grant.title}
            </h3>
            {grant.title_ar && (
              <p className="text-gray-600" dir="rtl">
                {grant.title_ar}
              </p>
            )}
            <p className="text-gray-600">{grant.grant_number}</p>
            <span className={`badge ${getStatusColor(grant.status)} mt-2`}>
              {grant.status}
            </span>
          </div>
          <div className="text-right">
            <div className="text-2xl font-bold text-gray-900">
              {formatCurrency(totalAmount, currency)}
            </div>
            <div className="text-sm text-gray-500">Total Amount</div>
          </div>
        </div>
      </div>

      {/* Grant Information */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <div>
          <h4 className="text-sm font-medium text-gray-900 mb-3">
            Grant Information
          </h4>
          <dl className="space-y-2">
            <div>
              <dt className="text-sm font-medium text-gray-500">
                Donor/Funder
              </dt>
              <dd className="text-sm text-gray-900">
                {donor.name || "Not specified"}
              </dd>
            </div>
            {(donor.contact_person || donor.email) && (
              <div>
                <dt className="text-sm font-medium text-gray-500">
                  Donor Contact
                </dt>
                <dd className="text-sm text-gray-900">
                  {[donor.contact_person, donor.email].filter(Boolean).join(" - ")}
                </dd>
              </div>
            )}
            <div>
              <dt className="text-sm font-medium text-gray-500">Project</dt>
              <dd className="text-sm text-gray-900">
                {grant.project
                  ? `${grant.project.code} - ${grant.project.name}`
                  : "Not linked to a project"}
              </dd>
            </div>
            <div>
              <dt className="text-sm font-medium text-gray-500">Period</dt>
              <dd className="text-sm text-gray-900">
                {formatDate(grant.timeline?.start_date)} -{" "}
                {formatDate(grant.timeline?.end_date)}
                {typeof grant.timeline?.days_remaining === "number" &&
                  grant.timeline.days_remaining >= 0 && (
                    <span className="text-gray-500">
                      {" "}
                      ({grant.timeline.days_remaining} days remaining)
                    </span>
                  )}
              </dd>
            </div>
          </dl>
        </div>

        <div>
          <h4 className="text-sm font-medium text-gray-900 mb-3">
            Financial Details
          </h4>
          <dl className="space-y-2">
            <div>
              <dt className="text-sm font-medium text-gray-500">
                Total Grant Amount
              </dt>
              <dd className="text-sm text-gray-900">
                {formatCurrency(totalAmount, currency)}
              </dd>
            </div>
            <div>
              <dt className="text-sm font-medium text-gray-500">
                Utilized Amount
              </dt>
              <dd className="text-sm text-gray-900">
                {formatCurrency(utilizedAmount, currency)}
              </dd>
            </div>
            <div>
              <dt className="text-sm font-medium text-gray-500">
                Remaining Amount
              </dt>
              <dd className="text-sm text-gray-900">
                {formatCurrency(remainingAmount, currency)}
              </dd>
            </div>
            <div>
              <dt className="text-sm font-medium text-gray-500">
                Utilization Rate
              </dt>
              <dd className="text-sm text-gray-900">{utilization}%</dd>
            </div>
          </dl>
        </div>
      </div>

      {grant.conditions && (
        <div>
          <h4 className="text-sm font-medium text-gray-900 mb-2">Conditions</h4>
          <div className="bg-gray-50 rounded-lg p-3">
            <p className="text-sm text-gray-700 whitespace-pre-line">
              {grant.conditions}
            </p>
          </div>
        </div>
      )}

      {grant.description && (
        <div>
          <h4 className="text-sm font-medium text-gray-900 mb-2">
            Description
          </h4>
          <div className="bg-gray-50 rounded-lg p-3">
            <p className="text-sm text-gray-700 whitespace-pre-line">
              {grant.description}
            </p>
          </div>
        </div>
      )}

      {/* Utilization Progress */}
      <div>
        <h4 className="text-sm font-medium text-gray-900 mb-3">
          Grant Utilization
        </h4>
        <div className="bg-gray-50 rounded-lg p-4">
          <UtilizationBar utilization={utilization} height="h-3" />
          <div className="flex justify-between text-xs text-gray-500 mt-1">
            <span>{formatCurrency(0, currency)}</span>
            <span>{formatCurrency(totalAmount, currency)}</span>
          </div>
        </div>
      </div>

      {/* Expense breakdown by account (GET /grants/<id>) */}
      <div>
        <h4 className="text-sm font-medium text-gray-900 mb-3">
          Expenses by Account
        </h4>
        {detailLoading ? (
          <LoadingSpinner />
        ) : expenseBreakdown.length > 0 ? (
          <table className="table">
            <thead className="bg-gray-50">
              <tr>
                <th className="table-header">Account</th>
                <th className="table-header text-right">Amount</th>
                <th className="table-header text-right">% of Grant</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-200">
              {expenseBreakdown.map((row) => (
                <tr key={row.account.id}>
                  <td className="table-cell">
                    {row.account.code} - {row.account.name}
                  </td>
                  <td className="table-cell text-right">
                    {formatCurrency(row.amount, currency)}
                  </td>
                  <td className="table-cell text-right">{row.percentage}%</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <div className="bg-gray-50 rounded-lg p-4 text-center text-gray-500">
            <p>No posted expenses recorded against this grant yet</p>
          </div>
        )}
      </div>

      {/* Action Buttons */}
      <div className="flex justify-end space-x-3 pt-4 border-t border-gray-200">
        <button onClick={onClose} className="btn-secondary">
          Close
        </button>
        {onManage && (
          <button onClick={onManage} className="btn-secondary">
            <Settings2 className="h-4 w-4 mr-2" />
            {t("gmManage", "Manage")}
          </button>
        )}
        {onEdit && (
          <button onClick={onEdit} className="btn-primary">
            Edit Grant
          </button>
        )}
      </div>
    </div>
  );
};

export default Grants;

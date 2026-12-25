// frontend/src/pages/FixedAssets.jsx
import {
  CalendarClock,
  Edit,
  Eye,
  Filter,
  Monitor,
  Plus,
  Save,
  Search,
  Trash2,
  TrendingDown,
  X,
} from "lucide-react";
import { useMemo, useState } from "react";
import DepreciationRun from "../components/FixedAssets/DepreciationRun";
import Modal from "../components/UI/Modal";
import { useAuth } from "../contexts/AuthContext";
import { useLanguage } from "../contexts/LanguageContext";
import {
  useCreateFixedAsset,
  useDeleteFixedAsset,
  useFixedAssetDepreciation,
  useFixedAssets,
  useFixedAssetsSummary,
  useUpdateFixedAsset,
  useCostCenters,
} from "../hooks/useApi/other";
import { useAccounts } from "../hooks/useApi/accounts";
import { useProjects } from "../hooks/useApi/projects";
import LoadingSpinner from "../components/UI/LoadingSpinner";

const PER_PAGE = 20;

// Matches AssetDepreciationMethod in backend/models.py
const DEPRECIATION_METHODS = [
  { value: "straight_line", label: "Straight Line" },
  { value: "declining_balance", label: "Declining Balance" },
];

const methodLabel = (value) =>
  DEPRECIATION_METHODS.find((m) => m.value === value)?.label || value;

const depreciationPercent = (asset) =>
  asset.purchase_cost
    ? Math.round(((asset.accumulated_depreciation || 0) / asset.purchase_cost) * 100)
    : 0;

const FixedAssets = () => {
  const [searchTerm, setSearchTerm] = useState("");
  const [currentPage, setCurrentPage] = useState(1);
  const [selectedAsset, setSelectedAsset] = useState(null);
  const [showDetails, setShowDetails] = useState(false);
  const [showForm, setShowForm] = useState(false);
  const [editingAsset, setEditingAsset] = useState(null);
  const [showDepreciationRun, setShowDepreciationRun] = useState(false);

  const { t, formatCurrency, formatDate } = useLanguage();
  const { hasPermission } = useAuth();
  const canCreate = hasPermission("asset_create");
  const canUpdate = hasPermission("asset_update");
  const canDelete = hasPermission("asset_delete");
  const canRead = hasPermission("asset_read");

  const params = { page: currentPage, per_page: PER_PAGE };
  if (searchTerm) params.search = searchTerm;

  const { data: assetsData, isLoading, error } = useFixedAssets(params);
  const { data: summary } = useFixedAssetsSummary();

  const createAssetMutation = useCreateFixedAsset();
  const updateAssetMutation = useUpdateFixedAsset();
  const deleteAssetMutation = useDeleteFixedAsset();

  // GET /assets returns { assets, total, pages, current_page }
  const assets = assetsData?.assets || [];
  const totalAssets = assetsData?.total || 0;
  const totalPages = assetsData?.pages || 0;

  const handleViewDetails = (asset) => {
    setSelectedAsset(asset);
    setShowDetails(true);
  };

  const openCreateForm = () => {
    setEditingAsset(null);
    setShowForm(true);
  };

  const openEditForm = (asset) => {
    setEditingAsset(asset);
    setShowDetails(false);
    setShowForm(true);
  };

  const closeForm = () => {
    setShowForm(false);
    setEditingAsset(null);
  };

  // Returns field errors ({field: message}) from a 400 'Validation failed'
  // response so the form can show them inline.
  const handleSubmitAsset = async (payload) => {
    try {
      if (editingAsset) {
        await updateAssetMutation.mutateAsync({
          id: editingAsset.id,
          data: payload,
        });
      } else {
        await createAssetMutation.mutateAsync(payload);
      }
      closeForm();
      return null;
    } catch (err) {
      // The API layer already shows the error toast
      const fieldErrors = err?.response?.data?.errors;
      if (fieldErrors && typeof fieldErrors === "object") {
        return Object.fromEntries(
          Object.entries(fieldErrors).map(([field, messages]) => [
            field,
            Array.isArray(messages) ? messages.join(" ") : String(messages),
          ])
        );
      }
      return null;
    }
  };

  const handleDeleteAsset = async (asset) => {
    if (
      !window.confirm(
        `Deactivate asset "${asset.name}"? Assets with depreciation entries cannot be deleted.`
      )
    )
      return;
    try {
      await deleteAssetMutation.mutateAsync(asset.id);
    } catch (err) {
      // The API layer already shows the error toast
    }
  };

  const clearFilters = () => {
    setSearchTerm("");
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
            Error loading fixed assets: {error.message}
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

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="md:flex md:items-center md:justify-between">
        <div className="flex-1 min-w-0">
          <h2 className="text-2xl font-bold leading-7 text-gray-900 dark:text-white sm:text-3xl sm:truncate">
            {t("fixedAssets")}
          </h2>
          <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
            Manage your organization's fixed assets and depreciation
          </p>
        </div>
        {(canCreate || canRead) && (
          <div className="mt-4 flex gap-3 md:mt-0 md:ms-4">
            {canRead && (
              <button onClick={() => setShowDepreciationRun(true)} className="btn-secondary">
                <CalendarClock className="h-4 w-4 me-2" />
                {t("Monthly depreciation")}
              </button>
            )}
            {canCreate && (
              <button onClick={openCreateForm} className="btn-primary">
                <Plus className="h-4 w-4 mr-2" />
                Add Asset
              </button>
            )}
          </div>
        )}
      </div>

      {/* Summary Cards (GET /assets/summary, active assets only) */}
      <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-4">
        <SummaryCard
          color="bg-blue-500"
          label="Active Assets"
          value={summary ? summary.total_assets : "-"}
        />
        <SummaryCard
          color="bg-indigo-500"
          label="Purchase Cost"
          value={summary ? formatCurrency(summary.total_purchase_cost || 0) : "-"}
        />
        <SummaryCard
          color="bg-green-500"
          label="Net Book Value"
          value={summary ? formatCurrency(summary.total_net_book_value || 0) : "-"}
        />
        <SummaryCard
          color="bg-purple-500"
          icon={TrendingDown}
          label="Accumulated Depreciation"
          value={
            summary
              ? `${formatCurrency(summary.total_accumulated_depreciation || 0)} (${Math.round(
                  summary.depreciation_rate || 0
                )}%)`
              : "-"
          }
        />
      </div>

      {/* Filters */}
      <div className="card">
        <div className="card-body">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="sm:col-span-2">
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
                  placeholder="Search by name, asset number or description..."
                  value={searchTerm}
                  onChange={(e) => {
                    setSearchTerm(e.target.value);
                    setCurrentPage(1);
                  }}
                />
              </div>
            </div>

            <div className="flex items-end">
              <button onClick={clearFilters} className="btn-secondary">
                <Filter className="h-4 w-4 mr-2" />
                Clear Filters
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Assets Table */}
      <div className="card">
        <div className="overflow-x-auto">
          <table className="table">
            <thead className="bg-gray-50 dark:bg-gray-700">
              <tr>
                <th className="table-header">Asset Details</th>
                <th className="table-header">Purchase Info</th>
                <th className="table-header">Book Value</th>
                <th className="table-header">Depreciation</th>
                <th className="table-header">{t("status")}</th>
                <th className="table-header">{t("actions")}</th>
              </tr>
            </thead>
            <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
              {assets.length > 0 ? (
                assets.map((asset) => (
                  <tr
                    key={asset.id}
                    className="hover:bg-gray-50 dark:hover:bg-gray-700"
                  >
                    <td className="table-cell">
                      <div className="flex items-center">
                        <div className="flex-shrink-0 h-10 w-10">
                          <div className="h-10 w-10 rounded-full bg-indigo-500 flex items-center justify-center">
                            <Monitor className="h-6 w-6 text-white" />
                          </div>
                        </div>
                        <div className="ml-4">
                          <div className="text-sm font-medium text-gray-900 dark:text-white">
                            {asset.name}
                          </div>
                          <div className="text-sm text-gray-500 dark:text-gray-400">
                            {asset.asset_number}
                          </div>
                          {asset.name_ar && (
                            <div className="text-xs text-gray-400" dir="rtl">
                              {asset.name_ar}
                            </div>
                          )}
                        </div>
                      </div>
                    </td>
                    <td className="table-cell">
                      <div className="text-sm text-gray-900 dark:text-white">
                        {formatCurrency(asset.purchase_cost || 0)}
                      </div>
                      <div className="text-sm text-gray-500 dark:text-gray-400">
                        {formatDate(asset.purchase_date)}
                      </div>
                    </td>
                    <td className="table-cell">
                      <div className="text-sm font-medium text-gray-900 dark:text-white">
                        {formatCurrency(asset.net_book_value || 0)}
                      </div>
                      <div className="text-xs text-gray-500 dark:text-gray-400">
                        Salvage: {formatCurrency(asset.salvage_value || 0)}
                      </div>
                    </td>
                    <td className="table-cell">
                      <div className="text-sm text-gray-900 dark:text-white">
                        {formatCurrency(asset.accumulated_depreciation || 0)}
                      </div>
                      <div className="text-xs text-gray-500 dark:text-gray-400">
                        {methodLabel(asset.depreciation_method)},{" "}
                        {asset.useful_life_years}yr life
                      </div>
                      <div className="text-xs text-gray-400">
                        {depreciationPercent(asset)}% depreciated
                      </div>
                    </td>
                    <td className="table-cell">
                      <span
                        className={`badge ${
                          asset.is_active ? "badge-success" : "badge-warning"
                        }`}
                      >
                        {asset.is_active ? t("active") : t("inactive")}
                      </span>
                    </td>
                    <td className="table-cell">
                      <div className="flex items-center space-x-2">
                        <button
                          onClick={() => handleViewDetails(asset)}
                          className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400"
                          title="View Details"
                        >
                          <Eye className="h-4 w-4" />
                        </button>
                        {canUpdate && (
                          <button
                            onClick={() => openEditForm(asset)}
                            className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400"
                            title="Edit Asset"
                          >
                            <Edit className="h-4 w-4" />
                          </button>
                        )}
                        {canDelete && asset.is_active && (
                          <button
                            onClick={() => handleDeleteAsset(asset)}
                            disabled={deleteAssetMutation.isLoading}
                            className="text-red-600 hover:text-red-900 dark:text-red-400"
                            title="Delete Asset"
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td
                    colSpan="6"
                    className="table-cell text-center text-gray-500 dark:text-gray-400 py-8"
                  >
                    {t("No fixed assets found")}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        {totalPages > 1 && (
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
                  setCurrentPage(Math.min(totalPages, currentPage + 1))
                }
                disabled={currentPage === totalPages}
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
                    {(currentPage - 1) * PER_PAGE + 1}
                  </span>{" "}
                  to{" "}
                  <span className="font-medium">
                    {Math.min(currentPage * PER_PAGE, totalAssets)}
                  </span>{" "}
                  of <span className="font-medium">{totalAssets}</span> results
                </p>
              </div>
              <div className="flex items-center space-x-2">
                {[...Array(Math.min(5, totalPages))].map((_, index) => {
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

      {/* Asset Details Modal */}
      <Modal
        isOpen={showDetails}
        onClose={() => setShowDetails(false)}
        title={`Asset Details - ${selectedAsset?.name || ""}`}
        size="xl"
      >
        {selectedAsset && (
          <AssetDetailsView
            asset={selectedAsset}
            onClose={() => setShowDetails(false)}
            onEdit={canUpdate ? () => openEditForm(selectedAsset) : null}
          />
        )}
      </Modal>

      {/* Monthly depreciation (preview / run / discard) */}
      <Modal
        isOpen={showDepreciationRun}
        onClose={() => setShowDepreciationRun(false)}
        title={t("Monthly depreciation")}
        size="xl"
      >
        {showDepreciationRun && (
          <DepreciationRun onClose={() => setShowDepreciationRun(false)} />
        )}
      </Modal>

      {/* Asset Form Modal */}
      <Modal
        isOpen={showForm}
        onClose={closeForm}
        title={editingAsset ? `Edit Asset - ${editingAsset.name}` : "Add New Fixed Asset"}
        size="lg"
      >
        <AssetForm
          key={editingAsset?.id || "new"}
          asset={editingAsset}
          onSubmit={handleSubmitAsset}
          onCancel={closeForm}
          loading={createAssetMutation.isLoading || updateAssetMutation.isLoading}
        />
      </Modal>
    </div>
  );
};

const SummaryCard = ({ color, label, value, icon: Icon = Monitor }) => (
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
            <dd className="text-xl font-semibold text-gray-900 dark:text-white">
              {value}
            </dd>
          </dl>
        </div>
      </div>
    </div>
  </div>
);

// Optional ledger links (G21). Empty = null: the accumulated depreciation and
// expense accounts then fall back to the organization defaults (Settings).
const LEDGER_FIELDS = [
  "asset_account_id",
  "accumulated_depreciation_account_id",
  "depreciation_expense_account_id",
  "cost_center_id",
  "project_id",
];

const accountLabel = (account) => `${account.code} - ${account.name}`;

// Postable, active accounts of one type for the ledger selects.
const useLedgerOptions = () => {
  const { hasPermission } = useAuth();
  const { data: accountsData } = useAccounts({ per_page: 1000 });
  const { data: costCentersData } = useCostCenters(
    { per_page: 100 },
    { enabled: hasPermission("cost_center_read") }
  );
  const { data: projectsData } = useProjects(
    { per_page: 100 },
    { enabled: hasPermission("project_read") }
  );
  return useMemo(() => {
    const accounts = (accountsData?.accounts || []).filter(
      (a) => a.is_active !== false && a.is_postable !== false && !a.is_header
    );
    const ofType = (type) =>
      accounts.filter((a) => String(a.account_type).toLowerCase() === type);
    return {
      assetAccounts: ofType("asset"),
      expenseAccounts: ofType("expense"),
      costCenters: (costCentersData?.cost_centers || []).filter((c) => c.is_active !== false),
      projects: (projectsData?.projects || []).filter((p) => p.is_active !== false),
    };
  }, [accountsData, costCentersData, projectsData]);
};

// Asset create/edit form. POST /assets requires name, purchase_date,
// purchase_cost, useful_life_years. PUT /assets/<id> accepts name, name_ar,
// description, useful_life_years, salvage_value, is_active and the ledger
// links, so the purchase fields and depreciation method are read-only when
// editing.
const AssetForm = ({ asset, onSubmit, onCancel, loading }) => {
  const { t } = useLanguage();
  const isEdit = !!asset;
  const options = useLedgerOptions();
  const [values, setValues] = useState(() => ({
    name: asset?.name || "",
    name_ar: asset?.name_ar || "",
    description: asset?.description || "",
    purchase_date: asset?.purchase_date || new Date().toISOString().slice(0, 10),
    purchase_cost: asset?.purchase_cost ?? "",
    useful_life_years: asset?.useful_life_years ?? "",
    depreciation_method: asset?.depreciation_method || "straight_line",
    salvage_value: asset?.salvage_value ?? 0,
    is_active: asset ? !!asset.is_active : true,
    ...Object.fromEntries(
      LEDGER_FIELDS.map((field) => [field, asset?.[field] ? String(asset[field]) : ""])
    ),
  }));
  const [errors, setErrors] = useState({});

  const setField = (name, value) => {
    setValues((prev) => ({ ...prev, [name]: value }));
    if (errors[name]) setErrors((prev) => ({ ...prev, [name]: null }));
  };

  const validate = () => {
    const next = {};
    if (!values.name.trim()) next.name = "Name is required";
    const life = parseInt(values.useful_life_years, 10);
    if (!(life > 0)) next.useful_life_years = "Useful life must be at least 1 year";
    const salvage = parseFloat(values.salvage_value || 0);
    if (isNaN(salvage) || salvage < 0) next.salvage_value = "Invalid salvage value";
    if (!isEdit) {
      if (!values.purchase_date) next.purchase_date = "Purchase date is required";
      const cost = parseFloat(values.purchase_cost);
      if (!(cost > 0)) next.purchase_cost = "Purchase cost must be greater than 0";
      else if (salvage > cost) next.salvage_value = "Salvage value cannot exceed cost";
    } else if (salvage > (asset.purchase_cost || 0)) {
      next.salvage_value = "Salvage value cannot exceed cost";
    }
    setErrors(next);
    return Object.keys(next).length === 0;
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!validate()) return;

    const common = {
      name: values.name.trim(),
      name_ar: values.name_ar.trim() || null,
      description: values.description.trim() || null,
      useful_life_years: parseInt(values.useful_life_years, 10),
      salvage_value: parseFloat(values.salvage_value || 0),
      // On edit only the links the user changed are sent, so a link to an
      // account that is no longer listed (inactive, header) is kept as it is.
      ...Object.fromEntries(
        LEDGER_FIELDS.filter(
          (field) => !isEdit || values[field] !== (asset?.[field] ? String(asset[field]) : "")
        ).map((field) => [field, values[field] ? Number(values[field]) : null])
      ),
    };

    const serverErrors = isEdit
      ? await onSubmit({ ...common, is_active: values.is_active })
      : await onSubmit({
          ...common,
          purchase_date: values.purchase_date,
          purchase_cost: parseFloat(values.purchase_cost),
          depreciation_method: values.depreciation_method,
        });
    if (serverErrors) setErrors(serverErrors);
  };

  const ledgerSelect = (field, label, items, renderLabel, emptyLabel, hint) => (
    <div>
      <label className={labelClass}>{label}</label>
      <select
        className={`form-select ${errors[field] ? "border-red-500" : ""}`}
        value={values[field]}
        onChange={(e) => setField(field, e.target.value)}
      >
        <option value="">{emptyLabel}</option>
        {items.map((item) => (
          <option key={item.id} value={String(item.id)}>
            {renderLabel(item)}
          </option>
        ))}
      </select>
      {hint && !errors[field] && (
        <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">{hint}</p>
      )}
      {fieldError(field)}
    </div>
  );

  const fieldError = (name) =>
    errors[name] ? <p className="mt-1 text-sm text-red-600">{errors[name]}</p> : null;
  const inputClass = (name) => `form-input ${errors[name] ? "border-red-500" : ""}`;
  const labelClass =
    "block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1";

  return (
    <form onSubmit={handleSubmit} className="space-y-6">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div>
          <label className={labelClass}>
            Name <span className="text-red-500">*</span>
          </label>
          <input
            type="text"
            className={inputClass("name")}
            value={values.name}
            onChange={(e) => setField("name", e.target.value)}
            maxLength={200}
          />
          {fieldError("name")}
        </div>
        <div>
          <label className={labelClass}>Name (Arabic)</label>
          <input
            type="text"
            className="form-input"
            dir="rtl"
            value={values.name_ar}
            onChange={(e) => setField("name_ar", e.target.value)}
            maxLength={200}
          />
        </div>

        <div>
          <label className={labelClass}>
            Purchase Date <span className="text-red-500">*</span>
          </label>
          <input
            type="date"
            className={inputClass("purchase_date")}
            value={values.purchase_date}
            onChange={(e) => setField("purchase_date", e.target.value)}
            disabled={isEdit}
          />
          {fieldError("purchase_date")}
        </div>
        <div>
          <label className={labelClass}>
            Purchase Cost <span className="text-red-500">*</span>
          </label>
          <input
            type="number"
            min="0.01"
            step="0.01"
            className={inputClass("purchase_cost")}
            value={values.purchase_cost}
            onChange={(e) => setField("purchase_cost", e.target.value)}
            disabled={isEdit}
          />
          {fieldError("purchase_cost")}
        </div>

        <div>
          <label className={labelClass}>
            Useful Life (years) <span className="text-red-500">*</span>
          </label>
          <input
            type="number"
            min="1"
            step="1"
            className={inputClass("useful_life_years")}
            value={values.useful_life_years}
            onChange={(e) => setField("useful_life_years", e.target.value)}
          />
          {fieldError("useful_life_years")}
        </div>
        <div>
          <label className={labelClass}>Salvage Value</label>
          <input
            type="number"
            min="0"
            step="0.01"
            className={inputClass("salvage_value")}
            value={values.salvage_value}
            onChange={(e) => setField("salvage_value", e.target.value)}
          />
          {fieldError("salvage_value")}
        </div>

        <div>
          <label className={labelClass}>Depreciation Method</label>
          <select
            className="form-select"
            value={values.depreciation_method}
            onChange={(e) => setField("depreciation_method", e.target.value)}
            disabled={isEdit}
          >
            {DEPRECIATION_METHODS.map((method) => (
              <option key={method.value} value={method.value}>
                {method.label}
              </option>
            ))}
          </select>
        </div>

        {isEdit && (
          <div className="flex items-end">
            <label className="inline-flex items-center text-sm text-gray-700 dark:text-gray-300">
              <input
                type="checkbox"
                className="form-checkbox mr-2"
                checked={values.is_active}
                onChange={(e) => setField("is_active", e.target.checked)}
              />
              Active
            </label>
          </div>
        )}
      </div>

      {isEdit && (
        <p className="text-xs text-gray-500 dark:text-gray-400">
          Purchase date, purchase cost and depreciation method cannot be
          changed after an asset is created.
        </p>
      )}

      <div>
        <h4 className="text-sm font-medium text-gray-900 dark:text-white mb-1">
          {t("Ledger accounts")}
        </h4>
        <p className="text-xs text-gray-500 dark:text-gray-400 mb-3">
          {t("Optional. Monthly depreciation debits the expense account and credits the accumulated depreciation account; empty uses the organization defaults from Settings.")}
        </p>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {ledgerSelect(
            "asset_account_id",
            t("Asset account"),
            options.assetAccounts,
            accountLabel,
            t("None")
          )}
          {ledgerSelect(
            "accumulated_depreciation_account_id",
            t("Accumulated depreciation account"),
            options.assetAccounts,
            accountLabel,
            t("Organization default"),
            t("An asset (contra) account, usually 1220.")
          )}
          {ledgerSelect(
            "depreciation_expense_account_id",
            t("Depreciation expense account"),
            options.expenseAccounts,
            accountLabel,
            t("Organization default"),
            t("An expense account, usually 5500.")
          )}
          {ledgerSelect(
            "cost_center_id",
            t("Cost center"),
            options.costCenters,
            (c) => (c.code ? `${c.code} - ${c.name}` : c.name),
            t("None")
          )}
          {ledgerSelect(
            "project_id",
            t("Project"),
            options.projects,
            (p) => (p.code ? `${p.code} - ${p.name}` : p.name),
            t("None")
          )}
        </div>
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
          {loading ? "Saving..." : isEdit ? "Save Changes" : "Create Asset"}
        </button>
      </div>
    </form>
  );
};

// Asset Details Component (values from GET /assets; history from
// GET /assets/<id>/depreciation)
const AssetDetailsView = ({ asset, onClose, onEdit }) => {
  const { formatCurrency, formatDate } = useLanguage();
  const { data: depreciationData, isLoading: historyLoading } =
    useFixedAssetDepreciation(asset.id);
  const entries = depreciationData?.depreciation_entries || [];
  const percent = depreciationPercent(asset);

  return (
    <div className="space-y-6">
      {/* Asset Header */}
      <div className="border-b border-gray-200 pb-4">
        <div className="flex items-start justify-between">
          <div className="flex items-center">
            <div className="h-16 w-16 rounded-full bg-indigo-500 flex items-center justify-center">
              <Monitor className="h-8 w-8 text-white" />
            </div>
            <div className="ml-4">
              <h3 className="text-lg font-semibold text-gray-900">
                {asset.name}
              </h3>
              {asset.name_ar && (
                <p className="text-gray-600" dir="rtl">
                  {asset.name_ar}
                </p>
              )}
              <p className="text-gray-600">{asset.asset_number}</p>
              <span
                className={`badge ${
                  asset.is_active ? "badge-success" : "badge-warning"
                } mt-2`}
              >
                {asset.is_active ? "Active" : "Inactive"}
              </span>
            </div>
          </div>
          <div className="text-right">
            <div className="text-2xl font-bold text-gray-900">
              {formatCurrency(asset.net_book_value || 0)}
            </div>
            <div className="text-sm text-gray-500">Current Book Value</div>
          </div>
        </div>
      </div>

      {/* Asset Information */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <div>
          <h4 className="text-sm font-medium text-gray-900 mb-3">
            Purchase Information
          </h4>
          <dl className="space-y-2">
            <div>
              <dt className="text-sm font-medium text-gray-500">
                Purchase Cost
              </dt>
              <dd className="text-sm text-gray-900">
                {formatCurrency(asset.purchase_cost || 0)}
              </dd>
            </div>
            <div>
              <dt className="text-sm font-medium text-gray-500">
                Purchase Date
              </dt>
              <dd className="text-sm text-gray-900">
                {formatDate(asset.purchase_date)}
              </dd>
            </div>
            <div>
              <dt className="text-sm font-medium text-gray-500">Age</dt>
              <dd className="text-sm text-gray-900">
                {asset.years_owned} years
              </dd>
            </div>
          </dl>
        </div>

        <div>
          <h4 className="text-sm font-medium text-gray-900 mb-3">
            Depreciation
          </h4>
          <dl className="space-y-2">
            <div>
              <dt className="text-sm font-medium text-gray-500">Method</dt>
              <dd className="text-sm text-gray-900">
                {methodLabel(asset.depreciation_method)}
              </dd>
            </div>
            <div>
              <dt className="text-sm font-medium text-gray-500">Useful Life</dt>
              <dd className="text-sm text-gray-900">
                {asset.useful_life_years} years
              </dd>
            </div>
            <div>
              <dt className="text-sm font-medium text-gray-500">
                Salvage Value
              </dt>
              <dd className="text-sm text-gray-900">
                {formatCurrency(asset.salvage_value || 0)}
              </dd>
            </div>
            <div>
              <dt className="text-sm font-medium text-gray-500">
                Annual Depreciation
              </dt>
              <dd className="text-sm text-gray-900">
                {formatCurrency(asset.annual_depreciation || 0)}
              </dd>
            </div>
            <div>
              <dt className="text-sm font-medium text-gray-500">
                Accumulated Depreciation
              </dt>
              <dd className="text-sm text-gray-900">
                {formatCurrency(asset.accumulated_depreciation || 0)}
              </dd>
            </div>
          </dl>
        </div>
      </div>

      {asset.description && (
        <div>
          <h4 className="text-sm font-medium text-gray-900 mb-2">
            Description
          </h4>
          <div className="bg-gray-50 rounded-lg p-3">
            <p className="text-sm text-gray-700 whitespace-pre-line">
              {asset.description}
            </p>
          </div>
        </div>
      )}

      {/* Depreciation progress */}
      <div>
        <h4 className="text-sm font-medium text-gray-900 mb-3">
          Depreciation Progress
        </h4>
        <div className="bg-gray-50 rounded-lg p-4">
          <div className="flex items-center justify-between mb-2">
            <span className="text-sm font-medium text-gray-700">
              Accumulated / Cost
            </span>
            <span className="text-sm font-medium text-gray-900">
              {percent}%
            </span>
          </div>
          <div className="w-full bg-gray-200 rounded-full h-3">
            <div
              className="h-3 rounded-full bg-blue-500"
              style={{ width: `${Math.min(percent, 100)}%` }}
            ></div>
          </div>
          <div className="flex justify-between text-xs text-gray-500 mt-1">
            <span>{formatCurrency(0)}</span>
            <span>{formatCurrency(asset.purchase_cost || 0)}</span>
          </div>
        </div>
      </div>

      {/* Depreciation history */}
      <div>
        <h4 className="text-sm font-medium text-gray-900 mb-3">
          Depreciation History
        </h4>
        {historyLoading ? (
          <LoadingSpinner />
        ) : entries.length > 0 ? (
          <table className="table">
            <thead className="bg-gray-50">
              <tr>
                <th className="table-header">Date</th>
                <th className="table-header text-right">Amount</th>
                <th className="table-header">Notes</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-200">
              {entries.map((entry) => (
                <tr key={entry.id}>
                  <td className="table-cell">{formatDate(entry.entry_date)}</td>
                  <td className="table-cell text-right">
                    {formatCurrency(entry.depreciation_amount || 0)}
                  </td>
                  <td className="table-cell">{entry.notes || "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <div className="bg-gray-50 rounded-lg p-4 text-center text-gray-500">
            <p>No depreciation entries recorded yet</p>
          </div>
        )}
      </div>

      {/* Action Buttons */}
      <div className="flex justify-end space-x-3 pt-4 border-t border-gray-200">
        <button onClick={onClose} className="btn-secondary">
          Close
        </button>
        {onEdit && (
          <button onClick={onEdit} className="btn-primary">
            Edit Asset
          </button>
        )}
      </div>
    </div>
  );
};

export default FixedAssets;

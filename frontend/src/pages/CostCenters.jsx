// frontend/src/pages/CostCenters.jsx
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Edit, Eye, FolderOpen, Plus, Search, Target, Trash2, XCircle } from "lucide-react";
import { useState } from "react";
import toast from "react-hot-toast";
import ErrorMessage from "../components/UI/ErrorMessage";
import LoadingSpinner from "../components/UI/LoadingSpinner";
import Modal from "../components/UI/Modal";
import { useAuth } from "../contexts/AuthContext";
import { useLanguage } from "../contexts/LanguageContext";
import { useCostCenters } from "../hooks/useApi/other";
import { useProjects } from "../hooks/useApi/projects";
import { apiService } from "../services/api";

const PER_PAGE = 20;

// Cost center mutations. HTTP errors are already reported by the api.js
// interceptor, so errors are only logged here (no second toast).
const useCostCenterMutation = (mutationFn, successMessage) => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: (response) => {
      queryClient.invalidateQueries({ queryKey: ["cost-centers"] });
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      toast.success(response?.data?.message || successMessage);
      return response.data;
    },
    onError: (error) => console.error("Cost center request failed:", error),
  });
};

const CostCenters = () => {
  const [searchTerm, setSearchTerm] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [currentPage, setCurrentPage] = useState(1);
  const [showForm, setShowForm] = useState(false);
  const [editingCenter, setEditingCenter] = useState(null);
  const [selectedCenter, setSelectedCenter] = useState(null);

  const { t } = useLanguage();
  const { hasPermission } = useAuth();
  const can = {
    create: hasPermission("cost_center_create"),
    update: hasPermission("cost_center_update"),
    delete: hasPermission("cost_center_delete"),
  };

  const listParams = { page: currentPage, per_page: PER_PAGE };
  if (searchTerm) listParams.search = searchTerm;
  if (statusFilter) listParams.is_active = statusFilter === "active";

  const { data: centersData, isLoading, error, refetch } = useCostCenters(listParams);
  const { data: summaryData } = useCostCenters({ per_page: 100 });

  const createMutation = useCostCenterMutation(
    (data) => apiService.costCenters.create(data),
    "Cost center created successfully"
  );
  const updateMutation = useCostCenterMutation(
    ({ id, data }) => apiService.costCenters.update(id, data),
    "Cost center updated successfully"
  );
  const deleteMutation = useCostCenterMutation(
    (id) => apiService.costCenters.delete(id),
    "Cost center deactivated"
  );

  const costCenters = centersData?.cost_centers || [];
  const summaryCenters = summaryData?.cost_centers || [];
  const summary = {
    total: summaryData?.total ?? summaryCenters.length,
    active: summaryCenters.filter((c) => c.is_active).length,
    inactive: summaryCenters.filter((c) => !c.is_active).length,
    projects: summaryCenters.reduce((sum, c) => sum + (c.active_projects_count || 0), 0),
  };

  const closeForm = () => {
    setShowForm(false);
    setEditingCenter(null);
  };

  const handleSubmit = async (centerData) => {
    try {
      if (editingCenter) {
        await updateMutation.mutateAsync({ id: editingCenter.id, data: centerData });
      } else {
        await createMutation.mutateAsync(centerData);
      }
      closeForm();
    } catch {
      // reported by the API layer
    }
  };

  // The backend "delete" is a soft delete: it deactivates the cost center,
  // and refuses while the center still has active projects.
  const handleDelete = async (center) => {
    if (
      !window.confirm(
        `Deactivate cost center "${center.name}"? It must have no active projects.`
      )
    )
      return;
    try {
      await deleteMutation.mutateAsync(center.id);
      setSelectedCenter(null);
    } catch {
      // reported by the API layer (e.g. center still has active projects)
    }
  };

  const openEdit = (center) => {
    setSelectedCenter(null);
    setEditingCenter(center);
    setShowForm(true);
  };

  if (isLoading) return <LoadingSpinner message="Loading cost centers..." />;
  if (error) return <ErrorMessage message={error.message} onRetry={refetch} />;

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="md:flex md:items-center md:justify-between">
        <div className="flex-1 min-w-0">
          <h2 className="text-2xl font-bold leading-7 text-gray-900 dark:text-white sm:text-3xl sm:truncate">
            {t("costCenters", "Cost Centers")}
          </h2>
          <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
            Manage departments and cost centers for expense allocation
          </p>
        </div>
        {can.create && (
          <div className="mt-4 flex md:mt-0 md:ml-4">
            <button
              onClick={() => {
                setEditingCenter(null);
                setShowForm(true);
              }}
              className="btn-primary"
            >
              <Plus className="h-4 w-4 mr-2" />
              Add Cost Center
            </button>
          </div>
        )}
      </div>

      {/* Summary Cards */}
      <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-4">
        <SummaryCard title="Total Cost Centers" value={summary.total} icon={Target} color="bg-blue-500" />
        <SummaryCard title="Active Centers" value={summary.active} icon={Target} color="bg-green-500" />
        <SummaryCard title="Inactive Centers" value={summary.inactive} icon={XCircle} color="bg-gray-500" />
        <SummaryCard title="Active Projects" value={summary.projects} icon={FolderOpen} color="bg-purple-500" />
      </div>

      {/* Filters */}
      <div className="card">
        <div className="card-body">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
                Search
              </label>
              <div className="mt-1 relative">
                <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none">
                  <Search className="h-5 w-5 text-gray-400" />
                </div>
                <input
                  type="text"
                  className="form-input pl-10"
                  placeholder="Search by name, code or description..."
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
                Status
              </label>
              <select
                className="form-select mt-1"
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value);
                  setCurrentPage(1);
                }}
              >
                <option value="">All Statuses</option>
                <option value="active">{t("active", "Active")}</option>
                <option value="inactive">{t("inactive", "Inactive")}</option>
              </select>
            </div>

            <div className="flex items-end">
              <button
                onClick={() => {
                  setSearchTerm("");
                  setStatusFilter("");
                  setCurrentPage(1);
                }}
                className="btn-secondary"
              >
                Clear Filters
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Cost Centers Table */}
      <div className="card">
        <div className="overflow-x-auto">
          <table className="table">
            <thead className="bg-gray-50 dark:bg-gray-700">
              <tr>
                <th className="table-header">Cost Center</th>
                <th className="table-header">Description</th>
                <th className="table-header">Active Projects</th>
                <th className="table-header">Status</th>
                <th className="table-header">Actions</th>
              </tr>
            </thead>
            <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
              {costCenters.length > 0 ? (
                costCenters.map((center) => (
                  <tr key={center.id} className="hover:bg-gray-50 dark:hover:bg-gray-700">
                    <td className="table-cell">
                      <div className="flex items-center">
                        <div className="flex-shrink-0 h-10 w-10 rounded-full bg-indigo-500 flex items-center justify-center">
                          <Target className="h-6 w-6 text-white" />
                        </div>
                        <div className="ml-4">
                          <div className="text-sm font-medium text-gray-900 dark:text-white">
                            {center.name}
                          </div>
                          <div className="text-sm text-gray-500 dark:text-gray-400">
                            {center.code}
                            {center.name_ar && <span dir="rtl"> · {center.name_ar}</span>}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="table-cell text-gray-500 dark:text-gray-400 max-w-xs truncate">
                      {center.description || "-"}
                    </td>
                    <td className="table-cell text-gray-900 dark:text-white">
                      {center.active_projects_count}
                    </td>
                    <td className="table-cell">
                      <StatusBadge isActive={center.is_active} />
                    </td>
                    <td className="table-cell">
                      <div className="flex items-center space-x-2">
                        <button
                          onClick={() => setSelectedCenter(center)}
                          className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400"
                          title="View Details"
                        >
                          <Eye className="h-4 w-4" />
                        </button>
                        {can.update && (
                          <button
                            onClick={() => openEdit(center)}
                            className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400"
                            title="Edit Cost Center"
                          >
                            <Edit className="h-4 w-4" />
                          </button>
                        )}
                        {can.delete && center.is_active && (
                          <button
                            onClick={() => handleDelete(center)}
                            className="text-red-600 hover:text-red-900 dark:text-red-400"
                            title="Deactivate Cost Center"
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
                  <td colSpan="5" className="table-cell text-center text-gray-500 dark:text-gray-400 py-8">
                    No cost centers found
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Pagination */}
      {centersData?.pages > 1 && (
        <div className="flex items-center justify-between">
          <p className="text-sm text-gray-700 dark:text-gray-300">
            Page {currentPage} of {centersData.pages} ({centersData.total} cost centers)
          </p>
          <div className="flex space-x-2">
            <button
              onClick={() => setCurrentPage(currentPage - 1)}
              disabled={currentPage <= 1}
              className="btn-secondary"
            >
              Previous
            </button>
            <button
              onClick={() => setCurrentPage(currentPage + 1)}
              disabled={currentPage >= centersData.pages}
              className="btn-secondary"
            >
              Next
            </button>
          </div>
        </div>
      )}

      {/* Form Modal */}
      <Modal
        isOpen={showForm}
        onClose={closeForm}
        title={editingCenter ? "Edit Cost Center" : "Add New Cost Center"}
        size="lg"
      >
        {showForm && (
          <CostCenterForm
            key={editingCenter?.id || "new"}
            onSubmit={handleSubmit}
            onCancel={closeForm}
            loading={createMutation.isLoading || updateMutation.isLoading}
            editData={editingCenter}
          />
        )}
      </Modal>

      {/* Details Modal */}
      <Modal
        isOpen={!!selectedCenter}
        onClose={() => setSelectedCenter(null)}
        title="Cost Center Details"
        size="xl"
      >
        {selectedCenter && (
          <CostCenterDetails
            costCenter={selectedCenter}
            can={can}
            onClose={() => setSelectedCenter(null)}
            onEdit={() => openEdit(selectedCenter)}
            onDelete={() => handleDelete(selectedCenter)}
          />
        )}
      </Modal>
    </div>
  );
};

const StatusBadge = ({ isActive }) => (
  <span className={`badge ${isActive ? "badge-success" : "badge-gray"}`}>
    {isActive ? "Active" : "Inactive"}
  </span>
);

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
            <dd className="text-2xl font-semibold text-gray-900 dark:text-white">{value}</dd>
          </dl>
        </div>
      </div>
    </div>
  </div>
);

// Cost Center Form Component (code is generated by the backend)
const CostCenterForm = ({ onSubmit, onCancel, loading, editData }) => {
  const [formData, setFormData] = useState({
    name: editData?.name || "",
    name_ar: editData?.name_ar || "",
    description: editData?.description || "",
    is_active: editData?.is_active ?? true,
  });
  const [errors, setErrors] = useState({});

  const setField = (field, value) => setFormData((prev) => ({ ...prev, [field]: value }));

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!formData.name.trim()) {
      setErrors({ name: "Name is required" });
      return;
    }
    setErrors({});
    const payload = {
      name: formData.name.trim(),
      name_ar: formData.name_ar || null,
      description: formData.description || null,
    };
    // is_active can only be changed on an existing cost center
    if (editData) payload.is_active = formData.is_active;
    onSubmit(payload);
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-6">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
            Cost Center Code
          </label>
          <input
            type="text"
            value={editData?.code || "Assigned automatically"}
            className="form-input mt-1 bg-gray-50 text-gray-500"
            disabled
          />
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
            Cost Center Name *
          </label>
          <input
            type="text"
            value={formData.name}
            onChange={(e) => setField("name", e.target.value)}
            className={`form-input mt-1 ${errors.name ? "border-red-500" : ""}`}
            placeholder="e.g., Administration"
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

        {editData && (
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
              Status
            </label>
            <select
              value={formData.is_active ? "true" : "false"}
              onChange={(e) => setField("is_active", e.target.value === "true")}
              className="form-select mt-1"
            >
              <option value="true">Active</option>
              <option value="false">Inactive</option>
            </select>
          </div>
        )}

        <div className="md:col-span-2">
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
            Description
          </label>
          <textarea
            value={formData.description}
            onChange={(e) => setField("description", e.target.value)}
            rows={3}
            className="form-textarea mt-1"
            placeholder="Optional description..."
          />
        </div>
      </div>

      <div className="flex items-center justify-end space-x-3">
        <button type="button" onClick={onCancel} className="btn-secondary" disabled={loading}>
          Cancel
        </button>
        <button type="submit" disabled={loading} className="btn-primary">
          {loading ? "Saving..." : "Save Cost Center"}
        </button>
      </div>
    </form>
  );
};

// Cost Center Details Component, with the projects assigned to it
const CostCenterDetails = ({ costCenter, can, onClose, onEdit, onDelete }) => {
  const { formatCurrency, formatDate } = useLanguage();
  const { data: projectsData, isLoading } = useProjects({
    cost_center_id: costCenter.id,
    per_page: 100,
  });
  const projects = projectsData?.projects || [];
  const totalBudget = projects.reduce((sum, p) => sum + (p.budget_amount || 0), 0);
  const totalExpenses = projects.reduce((sum, p) => sum + (p.total_expenses || 0), 0);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="border-b border-gray-200 pb-4">
        <div className="flex items-center">
          <div className="h-16 w-16 rounded-full bg-indigo-500 flex items-center justify-center">
            <Target className="h-8 w-8 text-white" />
          </div>
          <div className="ml-4">
            <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
              {costCenter.name}
            </h3>
            {costCenter.name_ar && (
              <p className="text-gray-600" dir="rtl">
                {costCenter.name_ar}
              </p>
            )}
            <p className="text-gray-600">{costCenter.code}</p>
            <div className="mt-2">
              <StatusBadge isActive={costCenter.is_active} />
            </div>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <dl className="space-y-2 text-sm">
          <DetailRow label="Code" value={costCenter.code} />
          <DetailRow
            label="Created"
            value={costCenter.created_at ? formatDate(costCenter.created_at) : "-"}
          />
          <DetailRow label="Active projects" value={costCenter.active_projects_count} />
        </dl>
        <dl className="space-y-2 text-sm">
          <DetailRow label="Project budgets" value={formatCurrency(totalBudget)} />
          <DetailRow label="Project expenses" value={formatCurrency(totalExpenses)} />
        </dl>
      </div>

      {costCenter.description && (
        <div>
          <h4 className="text-sm font-medium text-gray-900 dark:text-white mb-2">Description</h4>
          <div className="bg-gray-50 rounded-lg p-3">
            <p className="text-sm text-gray-700 whitespace-pre-line">{costCenter.description}</p>
          </div>
        </div>
      )}

      {/* Projects */}
      <div>
        <h4 className="text-sm font-medium text-gray-900 dark:text-white mb-3">
          Projects ({projectsData?.total ?? projects.length})
        </h4>
        {isLoading ? (
          <LoadingSpinner message="Loading projects..." />
        ) : projects.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="table">
              <thead className="bg-gray-50 dark:bg-gray-700">
                <tr>
                  <th className="table-header">Project</th>
                  <th className="table-header">Budget</th>
                  <th className="table-header">Expenses</th>
                  <th className="table-header">Status</th>
                </tr>
              </thead>
              <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
                {projects.map((project) => (
                  <tr key={project.id}>
                    <td className="table-cell">
                      {project.code} - {project.name}
                    </td>
                    <td className="table-cell">{formatCurrency(project.budget_amount || 0)}</td>
                    <td className="table-cell">{formatCurrency(project.total_expenses || 0)}</td>
                    <td className="table-cell capitalize">{project.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="text-sm text-gray-500">No projects use this cost center</p>
        )}
      </div>

      {/* Action Buttons */}
      <div className="flex justify-end space-x-3 pt-4 border-t border-gray-200">
        <button onClick={onClose} className="btn-secondary">
          Close
        </button>
        {can.delete && costCenter.is_active && (
          <button onClick={onDelete} className="btn-danger">
            Deactivate
          </button>
        )}
        {can.update && (
          <button onClick={onEdit} className="btn-primary">
            Edit Cost Center
          </button>
        )}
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

export default CostCenters;

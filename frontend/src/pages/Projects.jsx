// frontend/src/pages/Projects.jsx
import {
  BarChart3,
  CheckCircle,
  ClipboardList,
  Edit,
  Eye,
  FileText,
  Flag,
  FolderOpen,
  GitBranch,
  Gauge,
  Lock,
  PauseCircle,
  PiggyBank,
  Plus,
  Search,
  Settings2,
  Target,
  Trash2,
  TrendingDown,
  TrendingUp,
  XCircle,
} from "lucide-react";
import { useState } from "react";
import { SubTabs } from "../components/Grants/shared";
import ProjectUnitSelect from "../components/Governance/ProjectUnitSelect";
import ProjectActivities from "../components/Projects/ProjectActivities";
import ProjectFinalReport from "../components/Projects/ProjectFinalReport";
import ProjectFunding from "../components/Projects/ProjectFunding";
import ProjectIndicators from "../components/Projects/ProjectIndicators";
import ProjectLifecycle, { useLifecycleLabel } from "../components/Projects/ProjectLifecycle";
import ProjectLogframe from "../components/Projects/ProjectLogframe";
import ProjectMilestones from "../components/Projects/ProjectMilestones";
import ProjectProgress from "../components/Projects/ProjectProgress";
import ErrorMessage from "../components/UI/ErrorMessage";
import LoadingSpinner from "../components/UI/LoadingSpinner";
import Modal from "../components/UI/Modal";
import { useAuth } from "../contexts/AuthContext";
import { useLanguage } from "../contexts/LanguageContext";
import { useCostCenters } from "../hooks/useApi/other";
import {
  useCreateProject,
  useDeleteProject,
  useProject,
  useProjectExpenses,
  useProjects,
  useUpdateProject,
} from "../hooks/useApi/projects";

const PER_PAGE = 20;

// Status is computed by the backend: the lifecycle status (planning,
// on_hold, closed) or inactive, completed (past end date) or active
const STATUS_BADGES = {
  active: "badge-success",
  completed: "badge-info",
  inactive: "badge-gray",
  planning: "badge-primary",
  on_hold: "badge-warning",
  closed: "badge-gray",
};
const STATUS_ICONS = {
  active: Target,
  completed: CheckCircle,
  inactive: XCircle,
  planning: ClipboardList,
  on_hold: PauseCircle,
  closed: Lock,
};

const useDateFormatter = () => {
  const { formatDate } = useLanguage();
  return (value) => (value ? formatDate(value) : "-");
};

const utilizationColor = (percent) =>
  percent >= 90 ? "bg-red-500" : percent >= 75 ? "bg-yellow-500" : "bg-green-500";

const Projects = () => {
  const [searchTerm, setSearchTerm] = useState("");
  const [costCenterFilter, setCostCenterFilter] = useState("");
  const [currentPage, setCurrentPage] = useState(1);
  const [showForm, setShowForm] = useState(false);
  const [editingProject, setEditingProject] = useState(null);
  const [detailsProjectId, setDetailsProjectId] = useState(null);
  const [deleteConflict, setDeleteConflict] = useState(null); // { project, references, message }

  const { t, formatCurrency } = useLanguage();
  const { hasPermission } = useAuth();
  const can = {
    create: hasPermission("project_create"),
    update: hasPermission("project_update"),
    delete: hasPermission("project_delete"),
    close: hasPermission("project_close"),
    measure: hasPermission("mel_update"),
  };

  const listParams = { page: currentPage, per_page: PER_PAGE };
  if (searchTerm) listParams.search = searchTerm;
  if (costCenterFilter) listParams.cost_center_id = costCenterFilter;

  const { data: projectsData, isLoading, error, refetch } = useProjects(listParams);
  // Summary figures across projects (first 100)
  const { data: summaryData } = useProjects({ per_page: 100 });
  const { data: costCentersData } = useCostCenters({ per_page: 100 });

  const deleteProjectMutation = useDeleteProject();
  const updateProjectMutation = useUpdateProject();

  const projects = projectsData?.projects || [];
  const costCenters = costCentersData?.cost_centers || [];
  const summaryProjects = summaryData?.projects || [];
  const summary = {
    total: summaryData?.total ?? summaryProjects.length,
    active: summaryProjects.filter((p) => p.status === "active").length,
    budget: summaryProjects.reduce((sum, p) => sum + (p.budget_amount || 0), 0),
    expenses: summaryProjects.reduce((sum, p) => sum + (p.total_expenses || 0), 0),
  };

  const handleDelete = async (project) => {
    if (!window.confirm(`Delete project "${project.name}"?`)) return;
    try {
      await deleteProjectMutation.mutateAsync(project.id);
      if (detailsProjectId === project.id) setDetailsProjectId(null);
    } catch (err) {
      // The API layer already shows the message; for a project in use
      // offer to deactivate it instead.
      if (err?.response?.status === 409) {
        setDetailsProjectId(null);
        setDeleteConflict({
          project,
          message: err.response.data?.message,
          references: err.response.data?.references || {},
        });
      }
    }
  };

  const handleDeactivate = async () => {
    try {
      await updateProjectMutation.mutateAsync({
        id: deleteConflict.project.id,
        data: { is_active: false },
      });
      setDeleteConflict(null);
    } catch {
      // reported by the API layer
    }
  };

  const openEdit = (project) => {
    setDetailsProjectId(null);
    setEditingProject(project);
    setShowForm(true);
  };

  const closeForm = () => {
    setShowForm(false);
    setEditingProject(null);
  };

  if (isLoading) return <LoadingSpinner message="Loading projects..." />;
  if (error) return <ErrorMessage message={error.message} onRetry={refetch} />;

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="md:flex md:items-center md:justify-between">
        <div className="flex-1 min-w-0">
          <h2 className="text-2xl font-bold leading-7 text-gray-900 dark:text-white sm:text-3xl sm:truncate">
            {t("projects", "Projects")}
          </h2>
          <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
            Manage projects, track budgets and monitor spending
          </p>
        </div>
        {can.create && (
          <div className="mt-4 flex md:mt-0 md:ml-4">
            <button
              onClick={() => {
                setEditingProject(null);
                setShowForm(true);
              }}
              className="btn-primary"
            >
              <Plus className="h-4 w-4 mr-2" />
              New Project
            </button>
          </div>
        )}
      </div>

      {/* Summary Cards */}
      <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-4">
        <SummaryCard
          title="Total Projects"
          value={summary.total}
          icon={FolderOpen}
          color="bg-blue-500"
        />
        <SummaryCard
          title="Active Projects"
          value={summary.active}
          icon={Target}
          color="bg-green-500"
        />
        <SummaryCard
          title="Total Budget"
          value={formatCurrency(summary.budget)}
          icon={BarChart3}
          color="bg-purple-500"
        />
        <SummaryCard
          title="Total Expenses"
          value={formatCurrency(summary.expenses)}
          icon={TrendingDown}
          color="bg-orange-500"
        />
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
                  className="form-input pl-10!"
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
                Cost Center
              </label>
              <select
                className="form-select mt-1"
                value={costCenterFilter}
                onChange={(e) => {
                  setCostCenterFilter(e.target.value);
                  setCurrentPage(1);
                }}
              >
                <option value="">All Cost Centers</option>
                {costCenters.map((center) => (
                  <option key={center.id} value={center.id}>
                    {center.code} - {center.name}
                  </option>
                ))}
              </select>
            </div>

            <div className="flex items-end">
              <button
                onClick={() => {
                  setSearchTerm("");
                  setCostCenterFilter("");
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

      {/* Projects Grid */}
      {projects.length === 0 ? (
        <div className="card">
          <div className="card-body text-center py-12">
            <FolderOpen className="h-12 w-12 text-gray-400 mx-auto mb-4" />
            <p className="text-gray-500 dark:text-gray-400">No projects found</p>
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {projects.map((project) => (
            <ProjectCard
              key={project.id}
              project={project}
              can={can}
              onView={() => setDetailsProjectId(project.id)}
              onEdit={() => openEdit(project)}
              onDelete={() => handleDelete(project)}
            />
          ))}
        </div>
      )}

      {projectsData?.pages > 1 && (
        <div className="flex items-center justify-between">
          <p className="text-sm text-gray-700 dark:text-gray-300">
            Page {currentPage} of {projectsData.pages} ({projectsData.total} projects)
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
              disabled={currentPage >= projectsData.pages}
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
        title={editingProject ? "Edit Project" : "Create New Project"}
        size="xl"
      >
        {showForm && (
          <ProjectForm
            key={editingProject?.id || "new"}
            editData={editingProject}
            costCenters={costCenters}
            onDone={closeForm}
          />
        )}
      </Modal>

      {/* Details Modal */}
      <Modal
        isOpen={!!detailsProjectId}
        onClose={() => setDetailsProjectId(null)}
        title={t("pmProjectDetails", "Project Details")}
        size="2xl"
      >
        {detailsProjectId && (
          <ProjectDetails
            projectId={detailsProjectId}
            can={can}
            onClose={() => setDetailsProjectId(null)}
            onEdit={openEdit}
            onDelete={handleDelete}
          />
        )}
      </Modal>

      {/* Delete conflict: project is referenced */}
      <Modal
        isOpen={!!deleteConflict}
        onClose={() => setDeleteConflict(null)}
        title="Project cannot be deleted"
        size="md"
      >
        {deleteConflict && (
          <div className="space-y-4">
            <p className="text-sm text-gray-700 dark:text-gray-300">
              {deleteConflict.message ||
                "Project is in use and cannot be deleted; deactivate it instead"}
            </p>
            <ul className="text-sm text-gray-600 dark:text-gray-400 list-disc pl-5">
              {Object.entries(deleteConflict.references)
                .filter(([, count]) => count > 0)
                .map(([name, count]) => (
                  <li key={name}>
                    {count} {name.replace(/_/g, " ")}
                  </li>
                ))}
            </ul>
            <div className="flex justify-end space-x-3">
              <button onClick={() => setDeleteConflict(null)} className="btn-secondary">
                Close
              </button>
              {can.update && deleteConflict.project.is_active && (
                <button
                  onClick={handleDeactivate}
                  disabled={updateProjectMutation.isLoading}
                  className="btn-primary"
                >
                  {updateProjectMutation.isLoading ? "Saving..." : "Deactivate Project"}
                </button>
              )}
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
};

// Summary Card Component
const SummaryCard = ({ title, value, icon: Icon, color }) => (
  <div className="card">
    <div className="card-body">
      <div className="flex items-center">
        <div className="shrink-0">
          <div className={`${color} rounded-md p-3`}>
            <Icon className="h-6 w-6 text-white" />
          </div>
        </div>
        <div className="ml-5 w-0 flex-1">
          <dl>
            <dt className="text-sm font-medium text-gray-500 dark:text-gray-400 truncate">
              {title}
            </dt>
            <dd className="text-2xl font-semibold text-gray-900 dark:text-white wrap-break-word">
              {value}
            </dd>
          </dl>
        </div>
      </div>
    </div>
  </div>
);

const StatusBadge = ({ status }) => {
  const StatusIcon = STATUS_ICONS[status] || Target;
  const lifecycleLabel = useLifecycleLabel();
  return (
    <span className={`badge ${STATUS_BADGES[status] || "badge-info"} flex items-center capitalize`}>
      <StatusIcon className="h-3 w-3 mr-1" />
      {["planning", "on_hold", "closed"].includes(status) ? lifecycleLabel(status) : status}
    </span>
  );
};

// Project Card Component
const ProjectCard = ({ project, can, onView, onEdit, onDelete }) => {
  const { formatCurrency } = useLanguage();
  const fmtDate = useDateFormatter();
  const budgetUsed = project.budget_utilization || 0;

  return (
    <div className="card hover:shadow-md transition-shadow duration-200">
      <div className="card-body">
        {/* Header */}
        <div className="flex items-start justify-between mb-4">
          <div className="flex-1">
            <h3 className="text-lg font-semibold text-gray-900 dark:text-white line-clamp-1">
              {project.name}
            </h3>
            <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">{project.code}</p>
          </div>
          <StatusBadge status={project.status} />
        </div>

        {/* Description */}
        <p className="text-sm text-gray-600 dark:text-gray-400 mb-4 line-clamp-2">
          {project.description || "No description available"}
        </p>

        {/* Budget */}
        <div className="mb-4">
          <div className="flex items-center justify-between text-sm mb-1">
            <span className="text-gray-700 dark:text-gray-300">Budget Used</span>
            <span className="font-medium">
              {project.budget_amount > 0 ? `${budgetUsed.toFixed(1)}%` : "No budget"}
            </span>
          </div>
          <div className="w-full bg-gray-200 rounded-full h-2">
            <div
              className={`h-2 rounded-full ${utilizationColor(budgetUsed)}`}
              style={{ width: `${Math.min(budgetUsed, 100)}%` }}
            ></div>
          </div>
          <div className="flex justify-between text-xs text-gray-500 mt-1">
            <span>{formatCurrency(project.total_expenses || 0)}</span>
            <span>{formatCurrency(project.budget_amount || 0)}</span>
          </div>
        </div>

        {/* Metadata */}
        <div className="space-y-2 mb-4">
          <div className="flex items-center justify-between text-sm">
            <span className="text-gray-500">Cost Center</span>
            <span className="text-gray-900 dark:text-white">
              {project.cost_center_name || "-"}
            </span>
          </div>
          <div className="flex items-center justify-between text-sm">
            <span className="text-gray-500">Start Date</span>
            <span className="text-gray-900 dark:text-white">{fmtDate(project.start_date)}</span>
          </div>
          <div className="flex items-center justify-between text-sm">
            <span className="text-gray-500">End Date</span>
            <span className="text-gray-900 dark:text-white">{fmtDate(project.end_date)}</span>
          </div>
        </div>

        {/* Actions */}
        <div className="flex justify-end space-x-2 pt-4 border-t border-gray-200 dark:border-gray-700">
          <button onClick={onView} className="btn-secondary text-sm">
            <Eye className="h-4 w-4 mr-1" />
            View
          </button>
          {can.update && project.status !== "closed" && (
            <button onClick={onEdit} className="btn-primary text-sm">
              <Edit className="h-4 w-4 mr-1" />
              Edit
            </button>
          )}
          {can.delete && (
            <button onClick={onDelete} className="btn-danger text-sm" title="Delete Project">
              <Trash2 className="h-4 w-4" />
            </button>
          )}
        </div>
      </div>
    </div>
  );
};

// Project Form Component
const ProjectForm = ({ editData, costCenters, onDone }) => {
  const createMutation = useCreateProject();
  const updateMutation = useUpdateProject();
  const loading = createMutation.isLoading || updateMutation.isLoading;

  const [formData, setFormData] = useState({
    name: editData?.name || "",
    name_ar: editData?.name_ar || "",
    description: editData?.description || "",
    start_date: editData?.start_date || "",
    end_date: editData?.end_date || "",
    budget_amount: editData?.budget_amount ?? "",
    cost_center_id: editData?.cost_center_id || "",
    is_active: editData?.is_active ?? true,
  });
  const [errors, setErrors] = useState({});

  const setField = (field, value) => setFormData((prev) => ({ ...prev, [field]: value }));

  const validateForm = () => {
    const newErrors = {};
    if (!formData.name.trim()) newErrors.name = "Project name is required";
    if (!formData.cost_center_id) newErrors.cost_center_id = "Cost center is required";
    if (formData.start_date && formData.end_date && formData.end_date < formData.start_date) {
      newErrors.end_date = "End date cannot be before start date";
    }
    if (formData.budget_amount !== "" && !(parseFloat(formData.budget_amount) >= 0)) {
      newErrors.budget_amount = "Budget must be a number of 0 or more";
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
      start_date: formData.start_date || null,
      end_date: formData.end_date || null,
      budget_amount: formData.budget_amount === "" ? null : parseFloat(formData.budget_amount),
      cost_center_id: Number(formData.cost_center_id),
    };

    try {
      if (editData) {
        await updateMutation.mutateAsync({
          id: editData.id,
          data: { ...payload, is_active: formData.is_active },
        });
      } else {
        await createMutation.mutateAsync(payload);
      }
      onDone();
    } catch {
      // reported by the API layer
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-6">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
            Project Code
          </label>
          <input
            type="text"
            value={editData?.code || "Assigned automatically from the cost center"}
            className="form-input mt-1 bg-gray-50 text-gray-500"
            disabled
          />
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
            Cost Center *
          </label>
          <select
            value={formData.cost_center_id}
            onChange={(e) => setField("cost_center_id", e.target.value)}
            className={`form-select mt-1 ${errors.cost_center_id ? "border-red-500" : ""}`}
          >
            <option value="">Select a cost center</option>
            {costCenters.map((center) => (
              <option key={center.id} value={center.id}>
                {center.code} - {center.name}
              </option>
            ))}
          </select>
          {errors.cost_center_id && (
            <p className="mt-1 text-sm text-red-600">{errors.cost_center_id}</p>
          )}
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
            Project Name *
          </label>
          <input
            type="text"
            value={formData.name}
            onChange={(e) => setField("name", e.target.value)}
            className={`form-input mt-1 ${errors.name ? "border-red-500" : ""}`}
            placeholder="e.g., Education Initiative"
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
            Start Date
          </label>
          <input
            type="date"
            value={formData.start_date}
            onChange={(e) => setField("start_date", e.target.value)}
            className="form-input mt-1"
          />
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
            End Date
          </label>
          <input
            type="date"
            value={formData.end_date}
            onChange={(e) => setField("end_date", e.target.value)}
            className={`form-input mt-1 ${errors.end_date ? "border-red-500" : ""}`}
          />
          {errors.end_date && <p className="mt-1 text-sm text-red-600">{errors.end_date}</p>}
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
            Budget Amount
          </label>
          <input
            type="number"
            step="0.01"
            min="0"
            value={formData.budget_amount}
            onChange={(e) => setField("budget_amount", e.target.value)}
            className={`form-input mt-1 ${errors.budget_amount ? "border-red-500" : ""}`}
            placeholder="0.00"
          />
          {errors.budget_amount && (
            <p className="mt-1 text-sm text-red-600">{errors.budget_amount}</p>
          )}
        </div>

        {editData && (
          <div>
            <label className="flex items-center mt-6">
              <input
                type="checkbox"
                checked={formData.is_active}
                onChange={(e) => setField("is_active", e.target.checked)}
                className="rounded-sm border-gray-300 text-indigo-600 focus:ring-indigo-500"
              />
              <span className="ml-2 text-sm text-gray-700 dark:text-gray-300">Active</span>
            </label>
          </div>
        )}
      </div>

      <div>
        <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
          Description
        </label>
        <textarea
          value={formData.description}
          onChange={(e) => setField("description", e.target.value)}
          rows={4}
          className="form-textarea mt-1"
          placeholder="Describe the project objectives and scope..."
        />
      </div>

      {/* Form Actions */}
      <div className="flex items-center justify-end space-x-3 pt-6 border-t border-gray-200 dark:border-gray-700">
        <button type="button" onClick={onDone} className="btn-secondary" disabled={loading}>
          Cancel
        </button>
        <button type="submit" disabled={loading} className="btn-primary">
          {loading ? "Saving..." : editData ? "Update Project" : "Create Project"}
        </button>
      </div>
    </form>
  );
};

// Project Details Component (GET /projects/<id> + /projects/<id>/expenses)
const ProjectDetails = ({ projectId, can: pagePerms, onClose, onEdit, onDelete }) => {
  const { t, formatCurrency } = useLanguage();
  const fmtDate = useDateFormatter();
  const [period, setPeriod] = useState({ start_date: "", end_date: "" });
  const [tab, setTab] = useState("overview");
  const { data: project, isLoading, error, refetch } = useProject(projectId);

  const expenseParams = {};
  if (period.start_date) expenseParams.start_date = period.start_date;
  if (period.end_date) expenseParams.end_date = period.end_date;
  const { data: expenses, isLoading: expensesLoading } = useProjectExpenses(
    projectId,
    expenseParams
  );

  if (isLoading) return <LoadingSpinner message="Loading project..." />;
  if (error) return <ErrorMessage message={error.message} onRetry={refetch} />;

  const budgetUsed = project.budget_utilization || 0;
  const expenseLines = expenses?.expenses_by_account || [];
  // A closed project is read-only (only reopen remains)
  const closed = (project.lifecycle_status || project.status) === "closed";
  const can = {
    ...pagePerms,
    update: pagePerms.update && !closed,
    measure: pagePerms.measure && !closed,
  };
  const tabs = [
    { id: "overview", label: t("pmOverview", "Overview"), icon: Eye },
    { id: "activities", label: t("pmActivities", "Activities"), icon: ClipboardList },
    { id: "lifecycle", label: t("pmLifecycle", "Lifecycle"), icon: Settings2 },
    { id: "milestones", label: t("pmMilestones", "Milestones"), icon: Flag },
    { id: "logframe", label: t("pmLogframe", "Logframe"), icon: GitBranch },
    { id: "indicators", label: t("pmIndicators", "Indicators"), icon: Gauge },
    { id: "progress", label: t("pmProgress", "Progress"), icon: TrendingUp },
    { id: "funding", label: t("pmFunding", "Funding"), icon: PiggyBank },
    { id: "final", label: t("pmFinalReport", "Final report"), icon: FileText },
  ];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="border-b border-gray-200 pb-4">
        <div className="flex items-start justify-between">
          <div>
            <h3 className="text-xl font-semibold text-gray-900 dark:text-white">
              {project.name}
            </h3>
            {project.name_ar && (
              <p className="text-gray-600 mt-1" dir="rtl">
                {project.name_ar}
              </p>
            )}
            <p className="text-gray-600 mt-1">{project.code}</p>
            <div className="flex items-center space-x-3 mt-3">
              <StatusBadge status={project.status} />
              <span className="text-sm text-gray-500">
                Cost center: {project.cost_center_name || "-"}
              </span>
            </div>
          </div>
          <div className="text-right">
            <div className="text-2xl font-bold text-gray-900 dark:text-white">
              {budgetUsed.toFixed(1)}%
            </div>
            <div className="text-sm text-gray-500">Budget used</div>
          </div>
        </div>
      </div>

      <SubTabs tabs={tabs} active={tab} onChange={setTab} />

      {tab === "activities" && <ProjectActivities projectId={project.id} canUpdate={can.update} />}
      {tab === "lifecycle" && (
        <div className="space-y-4">
          <ProjectUnitSelect project={project} />
          <ProjectLifecycle project={project} can={can} />
        </div>
      )}
      {tab === "milestones" && <ProjectMilestones project={project} can={can} />}
      {tab === "logframe" && <ProjectLogframe project={project} can={can} />}
      {tab === "indicators" && <ProjectIndicators project={project} can={can} />}
      {tab === "progress" && <ProjectProgress project={project} />}
      {tab === "funding" && <ProjectFunding project={project} />}
      {tab === "final" && <ProjectFinalReport project={project} />}

      {tab === "overview" && (
      <>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <div>
          <h4 className="text-sm font-medium text-gray-900 dark:text-white mb-3">
            Project Details
          </h4>
          <dl className="space-y-2 text-sm">
            <DetailRow label="Start Date" value={fmtDate(project.start_date)} />
            <DetailRow label="End Date" value={fmtDate(project.end_date)} />
            <DetailRow label="Created" value={fmtDate(project.created_at)} />
          </dl>
        </div>
        <div>
          <h4 className="text-sm font-medium text-gray-900 dark:text-white mb-3">
            Budget Information
          </h4>
          <dl className="space-y-2 text-sm">
            <DetailRow label="Budget" value={formatCurrency(project.budget_amount || 0)} />
            <DetailRow label="Expenses" value={formatCurrency(project.total_expenses || 0)} />
            <DetailRow label="Remaining" value={formatCurrency(project.remaining_budget || 0)} />
          </dl>
          <div className="w-full bg-gray-200 rounded-full h-3 mt-3">
            <div
              className={`h-3 rounded-full ${utilizationColor(budgetUsed)}`}
              style={{ width: `${Math.min(budgetUsed, 100)}%` }}
            ></div>
          </div>
        </div>
      </div>

      {project.description && (
        <div>
          <h4 className="text-sm font-medium text-gray-900 dark:text-white mb-2">Description</h4>
          <div className="bg-gray-50 rounded-lg p-3">
            <p className="text-sm text-gray-700 whitespace-pre-line">{project.description}</p>
          </div>
        </div>
      )}

      {/* Grants and budgets linked to the project */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <div>
          <h4 className="text-sm font-medium text-gray-900 dark:text-white mb-2">
            Grants ({project.grants?.length || 0})
          </h4>
          {project.grants?.length > 0 ? (
            <ul className="divide-y divide-gray-200 text-sm">
              {project.grants.map((grant) => (
                <li key={grant.id} className="py-2 flex justify-between">
                  <span>
                    {grant.grant_number} - {grant.title}
                    {grant.status && (
                      <span className="ml-2 text-xs text-gray-500">({grant.status})</span>
                    )}
                  </span>
                  <span className="font-medium">{formatCurrency(grant.amount)}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-gray-500">No grants linked to this project</p>
          )}
        </div>
        <div>
          <h4 className="text-sm font-medium text-gray-900 dark:text-white mb-2">
            Budgets ({project.budgets?.length || 0})
          </h4>
          {project.budgets?.length > 0 ? (
            <ul className="divide-y divide-gray-200 text-sm">
              {project.budgets.map((budget) => (
                <li key={budget.id} className="py-2 flex justify-between">
                  <span>
                    {budget.name} ({budget.budget_year})
                  </span>
                  <span className="font-medium">{formatCurrency(budget.total_budget)}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-gray-500">No budgets for this project</p>
          )}
        </div>
      </div>

      {/* Expenses by account */}
      <div>
        <div className="flex flex-wrap items-end justify-between gap-3 mb-3">
          <h4 className="text-sm font-medium text-gray-900 dark:text-white">
            Expenses by Account
          </h4>
          <div className="flex items-end space-x-2">
            <div>
              <label className="block text-xs text-gray-500">From</label>
              <input
                type="date"
                value={period.start_date}
                onChange={(e) => setPeriod((p) => ({ ...p, start_date: e.target.value }))}
                className="form-input text-sm"
              />
            </div>
            <div>
              <label className="block text-xs text-gray-500">To</label>
              <input
                type="date"
                value={period.end_date}
                onChange={(e) => setPeriod((p) => ({ ...p, end_date: e.target.value }))}
                className="form-input text-sm"
              />
            </div>
          </div>
        </div>
        {expensesLoading ? (
          <LoadingSpinner message="Loading expenses..." />
        ) : expenseLines.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="table">
              <thead className="bg-gray-50 dark:bg-gray-700">
                <tr>
                  <th className="table-header">Account</th>
                  <th className="table-header">Transactions</th>
                  <th className="table-header">Amount</th>
                  <th className="table-header">% of Total</th>
                </tr>
              </thead>
              <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
                {expenseLines.map((line) => (
                  <tr key={line.account_id}>
                    <td className="table-cell">
                      {line.account_code} - {line.account_name}
                    </td>
                    <td className="table-cell">{line.transaction_count}</td>
                    <td className="table-cell">{formatCurrency(line.amount)}</td>
                    <td className="table-cell">{line.percentage_of_total.toFixed(1)}%</td>
                  </tr>
                ))}
                <tr className="font-medium">
                  <td className="table-cell" colSpan="2">
                    Total
                  </td>
                  <td className="table-cell">{formatCurrency(expenses.total_expenses)}</td>
                  <td className="table-cell"></td>
                </tr>
              </tbody>
            </table>
          </div>
        ) : (
          <div className="bg-gray-50 rounded-lg p-4 text-center text-gray-500 text-sm">
            No posted expenses for this project in the selected period
          </div>
        )}
      </div>
      </>
      )}

      {/* Action Buttons */}
      <div className="flex justify-end space-x-3 pt-4 border-t border-gray-200">
        <button onClick={onClose} className="btn-secondary">
          Close
        </button>
        {can.delete && (
          <button onClick={() => onDelete(project)} className="btn-danger">
            Delete
          </button>
        )}
        {can.update && (
          <button onClick={() => onEdit(project)} className="btn-primary">
            Edit Project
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

export default Projects;

// frontend/src/pages/AuditTrail.jsx - audit log via GET /audit/logs
import { Calendar, Download, Eye, Filter, Shield, User } from "lucide-react";
import { useCallback, useMemo, useState } from "react";
import toast from "react-hot-toast";
import DataTable from "../components/Tables/DataTable";
import ErrorMessage from "../components/UI/ErrorMessage";
import LoadingSpinner from "../components/UI/LoadingSpinner";
import Modal from "../components/UI/Modal";
import { useAuth } from "../contexts/AuthContext";
import { useLanguage } from "../contexts/LanguageContext";
import {
  downloadBlobResponse,
  useAuditAnalytics,
  useAuditLog,
  useAuditLogs,
  useUsers,
} from "../hooks/useApi/admin";
import { apiService } from "../services/api";

const PER_PAGE = 50;

// Actions written by the backend (services/audit_service and the auth/users
// APIs). The server filters with a case-insensitive "contains" match.
const ACTION_TYPES = [
  { value: "", label: "All Actions" },
  { value: "INSERT", label: "Create (INSERT)" },
  { value: "UPDATE", label: "Update" },
  { value: "DELETE", label: "Delete" },
  { value: "LOGIN_SUCCESS", label: "Login" },
  { value: "LOGIN_FAILED", label: "Failed login" },
  { value: "LOGOUT", label: "Logout" },
  { value: "PASSWORD", label: "Password events" },
  { value: "FAILED", label: "Any failure" },
];

const EMPTY_FILTERS = {
  user_id: "",
  action: "",
  table_name: "",
  ip_address: "",
  start_date: "",
  end_date: "",
};

const toIsoDate = (date) => {
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 10);
};

const getActionColor = (action = "") => {
  if (action === "INSERT") return "badge-success";
  if (action === "UPDATE") return "badge-info";
  if (action === "DELETE") return "badge-danger";
  if (action.includes("FAILED")) return "badge-danger";
  if (action.startsWith("LOGIN") || action === "LOGOUT") return "badge-secondary";
  return "badge-warning";
};

const RISK_STYLES = {
  high: "bg-red-100 text-red-800 dark:bg-red-900/20 dark:text-red-400",
  medium: "bg-yellow-100 text-yellow-800 dark:bg-yellow-900/20 dark:text-yellow-400",
  low: "bg-green-100 text-green-800 dark:bg-green-900/20 dark:text-green-400",
};

const VALUE_TONES = {
  old: ["text-red-600 dark:text-red-400", "bg-red-50 dark:bg-red-900/20"],
  new: ["text-green-600 dark:text-green-400", "bg-green-50 dark:bg-green-900/20"],
};

const ValuesBlock = ({ label, values, tone }) => {
  if (values === null || values === undefined || values === "") return null;
  const [labelClass, boxClass] = VALUE_TONES[tone];
  return (
    <div>
      <label className={`block text-sm font-medium mb-2 ${labelClass}`}>{label}</label>
      <pre className={`text-xs p-3 rounded-lg overflow-auto max-h-64 ${boxClass}`}>
        {typeof values === "string" ? values : JSON.stringify(values, null, 2)}
      </pre>
    </div>
  );
};

const AuditTrail = () => {
  const { t, formatDate } = useLanguage();
  const { hasPermission } = useAuth();
  const canRead = hasPermission("audit_read");
  const canListUsers = hasPermission("user_read");

  const [draftFilters, setDraftFilters] = useState(EMPTY_FILTERS);
  const [filters, setFilters] = useState(EMPTY_FILTERS);
  const [page, setPage] = useState(1);
  const [selectedId, setSelectedId] = useState(null);
  const [exporting, setExporting] = useState(null);

  const logsQuery = useAuditLogs(
    { ...filters, page, per_page: PER_PAGE },
    { enabled: canRead }
  );
  const analyticsQuery = useAuditAnalytics({ days: 30 }, { enabled: canRead });
  const usersQuery = useUsers(
    { per_page: 100 },
    { enabled: canRead && canListUsers }
  );
  const detailQuery = useAuditLog(selectedId);

  const formatDateTime = useCallback(
    (value) => {
      if (!value) return "";
      const date = new Date(value);
      if (Number.isNaN(date.getTime())) return value;
      return `${formatDate(date)} ${date.toLocaleTimeString()}`;
    },
    [formatDate]
  );

  const rows = useMemo(
    () =>
      (logsQuery.data?.audit_logs || []).map((log) => ({
        id: log.id,
        timestamp: log.timestamp,
        user_name: log.user?.full_name || log.user?.username || "System",
        username: log.user?.username,
        ip_address: log.session_info?.ip_address,
        action: log.action_info?.action,
        category: log.action_info?.category,
        risk_level: log.action_info?.risk_level || "low",
        table_name: log.target?.table_name,
        record_id: log.target?.record_id,
      })),
    [logsQuery.data]
  );

  const userOptions = useMemo(
    () =>
      (usersQuery.data?.users || []).map((u) => ({
        id: u.id,
        label: `${u.personal_info?.full_name || u.username} (@${u.username})`,
      })),
    [usersQuery.data]
  );

  const pagination = logsQuery.data?.pagination;
  const overview = analyticsQuery.data?.overview;

  const handleFilterChange = (key, value) => {
    setDraftFilters((prev) => ({ ...prev, [key]: value }));
  };

  const applyFilters = (e) => {
    e?.preventDefault();
    if (
      draftFilters.start_date &&
      draftFilters.end_date &&
      draftFilters.start_date > draftFilters.end_date
    ) {
      toast.error(t("From date must be on or before To date"));
      return;
    }
    setFilters({ ...draftFilters });
    setPage(1);
  };

  const clearFilters = () => {
    setDraftFilters(EMPTY_FILTERS);
    setFilters(EMPTY_FILTERS);
    setPage(1);
  };

  // GET /audit/export needs a date range; without one, export the last 30 days.
  const exportRange = useMemo(() => {
    if (filters.start_date && filters.end_date) {
      return { start_date: filters.start_date, end_date: filters.end_date };
    }
    const end = new Date();
    const start = new Date();
    start.setDate(end.getDate() - 30);
    return {
      start_date: filters.start_date || toIsoDate(start),
      end_date: filters.end_date || toIsoDate(end),
    };
  }, [filters.start_date, filters.end_date]);

  const handleExport = async (format) => {
    setExporting(format);
    try {
      const response = await apiService.audit.export({ format, ...exportRange });
      downloadBlobResponse(
        response,
        `audit_logs_${exportRange.start_date}_${exportRange.end_date}.${format}`
      );
      toast.success(t(`Audit trail exported as ${format.toUpperCase()}`));
    } catch {
      // The API layer already reported the error.
    } finally {
      setExporting(null);
    }
  };

  const columns = [
    {
      key: "timestamp",
      title: t("Date & Time"),
      render: (value) => (
        <div className="text-sm">
          <div className="font-medium text-gray-900 dark:text-white">{formatDate(value)}</div>
          <div className="text-gray-500 dark:text-gray-400">
            {new Date(value).toLocaleTimeString()}
          </div>
        </div>
      ),
    },
    {
      key: "user_name",
      title: t("User"),
      render: (value, entry) => (
        <div className="flex items-center space-x-2">
          <div className="w-8 h-8 bg-indigo-100 dark:bg-indigo-900/20 rounded-full flex items-center justify-center">
            <User className="h-4 w-4 text-indigo-600 dark:text-indigo-400" />
          </div>
          <div>
            <div className="text-sm font-medium text-gray-900 dark:text-white">{value}</div>
            <div className="text-xs text-gray-500 dark:text-gray-400">
              {entry.ip_address || "-"}
            </div>
          </div>
        </div>
      ),
    },
    {
      key: "action",
      title: t("Action"),
      render: (value, entry) => (
        <div className="space-y-1">
          <span className={`badge ${getActionColor(value)}`}>{value}</span>
          <div
            className={`text-xs px-2 py-1 rounded-full inline-block capitalize ${
              RISK_STYLES[entry.risk_level] || RISK_STYLES.low
            }`}
          >
            {entry.risk_level} {t("risk")}
          </div>
        </div>
      ),
    },
    {
      key: "table_name",
      title: t("Resource"),
      render: (value, entry) => (
        <div className="text-sm text-gray-600 dark:text-gray-400">
          <span className="capitalize">{value?.replace(/_/g, " ") || "N/A"}</span>
          {entry.record_id ? <span className="text-gray-400"> #{entry.record_id}</span> : null}
        </div>
      ),
    },
    {
      key: "category",
      title: t("Category"),
      render: (value) => (
        <span className="text-sm text-gray-600 dark:text-gray-400 capitalize">
          {value?.replace(/_/g, " ") || "-"}
        </span>
      ),
    },
  ];

  const actions = [
    {
      key: "view",
      title: t("View Details"),
      icon: <Eye className="h-4 w-4" />,
      className: "text-indigo-600 hover:text-indigo-900 dark:text-indigo-400",
    },
  ];

  if (!canRead) {
    return (
      <ErrorMessage
        message={t("You do not have permission to view the audit trail")}
        showRetry={false}
      />
    );
  }

  if (logsQuery.isError && !logsQuery.data) {
    return (
      <ErrorMessage
        message={logsQuery.error?.response?.data?.message || t("Failed to load audit data")}
        onRetry={() => logsQuery.refetch()}
      />
    );
  }

  const detail = detailQuery.data?.audit_log;
  const changeAnalysis = detailQuery.data?.change_analysis;
  const relatedEntries = detailQuery.data?.related_entries || [];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center space-x-3">
          <div className="p-2 bg-indigo-100 dark:bg-indigo-900/20 rounded-lg">
            <Shield className="h-6 w-6 text-indigo-600 dark:text-indigo-400" />
          </div>
          <div>
            <h1 className="text-2xl font-bold text-gray-900 dark:text-white">
              {t("Audit Trail")}
            </h1>
            <p className="text-sm text-gray-500 dark:text-gray-400">
              {t("Monitor system activities and user actions")}
            </p>
          </div>
        </div>

        <div className="flex items-center space-x-3">
          <div className="flex items-center space-x-2">
            <span className="text-sm text-gray-500 dark:text-gray-400">
              {t("Matching Entries")}:
            </span>
            <span className="font-medium text-gray-900 dark:text-white">
              {pagination?.total ?? "-"}
            </span>
          </div>
          <div className="relative group">
            <button className="btn-secondary" disabled={!!exporting}>
              <Download className="h-4 w-4 mr-2" />
              {exporting ? t("Exporting...") : t("Export")}
            </button>
            <div className="absolute right-0 mt-2 w-64 bg-white dark:bg-gray-800 rounded-md shadow-lg border border-gray-200 dark:border-gray-700 opacity-0 invisible group-hover:opacity-100 group-hover:visible transition-all duration-200 z-10">
              <div className="py-1">
                <p className="px-4 py-2 text-xs text-gray-500 dark:text-gray-400">
                  {exportRange.start_date} to {exportRange.end_date}
                </p>
                <button
                  onClick={() => handleExport("csv")}
                  disabled={!!exporting}
                  className="w-full px-4 py-2 text-left text-sm text-gray-700 dark:text-gray-200 hover:bg-gray-100 dark:hover:bg-gray-700"
                >
                  {t("Export as CSV")}
                </button>
                <button
                  onClick={() => handleExport("json")}
                  disabled={!!exporting}
                  className="w-full px-4 py-2 text-left text-sm text-gray-700 dark:text-gray-200 hover:bg-gray-100 dark:hover:bg-gray-700"
                >
                  {t("Export as JSON")}
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Stats Cards (GET /audit/analytics, last 30 days) */}
      <div className="grid grid-cols-1 md:grid-cols-4 gap-6">
        {[
          { icon: Shield, bg: "bg-blue-100 dark:bg-blue-900/20", fg: "text-blue-600 dark:text-blue-400", label: t("Events (30 days)"), value: overview?.total_actions },
          { icon: User, bg: "bg-green-100 dark:bg-green-900/20", fg: "text-green-600 dark:text-green-400", label: t("Active Users (30 days)"), value: overview?.unique_users },
          { icon: Filter, bg: "bg-red-100 dark:bg-red-900/20", fg: "text-red-600 dark:text-red-400", label: t("Security Events (30 days)"), value: overview?.security_events },
          { icon: Calendar, bg: "bg-yellow-100 dark:bg-yellow-900/20", fg: "text-yellow-600 dark:text-yellow-400", label: t("Average per Day"), value: overview?.average_daily_activity },
        ].map(({ icon: Icon, bg, fg, label, value }) => (
          <div key={label} className="bg-white dark:bg-gray-800 rounded-lg shadow-sm p-6">
            <div className="flex items-center">
              <div className={`p-2 rounded-lg ${bg}`}>
                <Icon className={`h-5 w-5 ${fg}`} />
              </div>
              <div className="ml-3">
                <p className="text-sm font-medium text-gray-500 dark:text-gray-400">{label}</p>
                <p className="text-2xl font-semibold text-gray-900 dark:text-white">
                  {value ?? "-"}
                </p>
              </div>
            </div>
          </div>
        ))}
      </div>

      {/* Filters */}
      <form onSubmit={applyFilters} className="bg-white dark:bg-gray-800 rounded-lg shadow-sm p-6">
        <div className="grid grid-cols-1 md:grid-cols-3 lg:grid-cols-6 gap-4">
          {canListUsers && (
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                {t("User")}
              </label>
              <select
                value={draftFilters.user_id}
                onChange={(e) => handleFilterChange("user_id", e.target.value)}
                className="form-select"
              >
                <option value="">{t("All Users")}</option>
                {userOptions.map((u) => (
                  <option key={u.id} value={String(u.id)}>
                    {u.label}
                  </option>
                ))}
              </select>
            </div>
          )}

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
              {t("Action")}
            </label>
            <select
              value={draftFilters.action}
              onChange={(e) => handleFilterChange("action", e.target.value)}
              className="form-select"
            >
              {ACTION_TYPES.map((type) => (
                <option key={type.value} value={type.value}>
                  {t(type.label)}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
              {t("Table")}
            </label>
            <input
              type="text"
              value={draftFilters.table_name}
              onChange={(e) => handleFilterChange("table_name", e.target.value)}
              className="form-input"
              placeholder="e.g. journal_entries"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
              {t("IP Address")}
            </label>
            <input
              type="text"
              value={draftFilters.ip_address}
              onChange={(e) => handleFilterChange("ip_address", e.target.value)}
              className="form-input"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
              {t("From Date")}
            </label>
            <input
              type="date"
              value={draftFilters.start_date}
              onChange={(e) => handleFilterChange("start_date", e.target.value)}
              className="form-input"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
              {t("To Date")}
            </label>
            <input
              type="date"
              value={draftFilters.end_date}
              onChange={(e) => handleFilterChange("end_date", e.target.value)}
              className="form-input"
            />
          </div>
        </div>

        <div className="mt-4 flex items-center justify-between">
          <button type="button" onClick={clearFilters} className="btn-secondary">
            {t("Clear Filters")}
          </button>
          <div className="flex items-center space-x-3">
            <button
              type="button"
              onClick={() => {
                logsQuery.refetch();
                analyticsQuery.refetch();
              }}
              disabled={logsQuery.isFetching}
              className="btn-secondary"
            >
              {logsQuery.isFetching ? t("Loading...") : t("Refresh")}
            </button>
            <button type="submit" className="btn-primary">
              {t("Apply Filters")}
            </button>
          </div>
        </div>
      </form>

      {/* Audit Trail Table */}
      <DataTable
        data={rows}
        columns={columns}
        actions={actions}
        onRowAction={(action, entry) => {
          if (action === "view") setSelectedId(entry.id);
        }}
        loading={logsQuery.isLoading}
        pagination={pagination}
        onPageChange={setPage}
        rowsPerPage={PER_PAGE}
        emptyMessage={t("No audit entries found")}
        searchable={false}
        exportable={false}
      />

      {/* Details Modal (GET /audit/logs/:id) */}
      <Modal
        isOpen={!!selectedId}
        onClose={() => setSelectedId(null)}
        title={t("Audit Entry Details")}
        size="lg"
      >
        {detailQuery.isLoading && (
          <div className="py-8 flex justify-center">
            <LoadingSpinner size="md" message={t("loading")} />
          </div>
        )}
        {detailQuery.isError && (
          <ErrorMessage
            message={t("Failed to load audit entry")}
            onRetry={() => detailQuery.refetch()}
          />
        )}
        {detail && (
          <div className="space-y-6">
            <div>
              <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-4">
                {t("Basic Information")}
              </h3>
              <div className="grid grid-cols-2 gap-4">
                {[
                  [t("Timestamp"), formatDateTime(detail.timestamp)],
                  [
                    t("User"),
                    `${detail.user?.full_name || "System"}${
                      detail.user?.username ? ` (@${detail.user.username})` : ""
                    }`,
                  ],
                  [t("User Role"), detail.user?.role_name || "-"],
                  [t("Table"), detail.table_name || "-"],
                  [t("Record ID"), detail.record_id ?? "-"],
                  [t("IP Address"), detail.ip_address || "-"],
                ].map(([label, value]) => (
                  <div key={label}>
                    <label className="block text-sm font-medium text-gray-500 dark:text-gray-400">
                      {label}
                    </label>
                    <p className="text-sm text-gray-900 dark:text-white break-all">{value}</p>
                  </div>
                ))}
                <div>
                  <label className="block text-sm font-medium text-gray-500 dark:text-gray-400">
                    {t("Action")}
                  </label>
                  <span className={`badge ${getActionColor(detail.action)}`}>{detail.action}</span>
                </div>
              </div>
            </div>

            {changeAnalysis && changeAnalysis.fields_changed > 0 && (
              <div>
                <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-2">
                  {t("Fields Changed")} ({changeAnalysis.fields_changed})
                </h3>
                <div className="overflow-x-auto">
                  <table className="min-w-full text-sm">
                    <thead>
                      <tr className="text-left text-gray-500 dark:text-gray-400">
                        <th className="py-1 pr-4">{t("Field")}</th>
                        <th className="py-1 pr-4">{t("Before")}</th>
                        <th className="py-1">{t("After")}</th>
                      </tr>
                    </thead>
                    <tbody className="text-gray-900 dark:text-white">
                      {Object.entries(changeAnalysis.changes || {}).map(([field, change]) => (
                        <tr key={field} className="border-t border-gray-200 dark:border-gray-700">
                          <td className="py-1 pr-4 font-mono text-xs">{field}</td>
                          <td className="py-1 pr-4 text-red-600 dark:text-red-400 break-all">
                            {JSON.stringify(change.old)}
                          </td>
                          <td className="py-1 text-green-600 dark:text-green-400 break-all">
                            {JSON.stringify(change.new)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {(detail.old_values || detail.new_values) && (
              <div>
                <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-4">
                  {t("Recorded Values")}
                </h3>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <ValuesBlock label={t("Before")} values={detail.old_values} tone="old" />
                  <ValuesBlock label={t("After")} values={detail.new_values} tone="new" />
                </div>
              </div>
            )}

            {detail.user_agent && (
              <div>
                <label className="block text-sm font-medium text-gray-500 dark:text-gray-400 mb-2">
                  {t("User Agent")}
                </label>
                <p className="text-xs text-gray-600 dark:text-gray-400 bg-gray-50 dark:bg-gray-700 p-3 rounded-lg break-all">
                  {detail.user_agent}
                </p>
              </div>
            )}

            {relatedEntries.length > 0 && (
              <div>
                <h3 className="text-sm font-medium text-gray-500 dark:text-gray-400 mb-2">
                  {t("Related activity (same user, within 10 minutes)")}
                </h3>
                <ul className="divide-y divide-gray-200 dark:divide-gray-700">
                  {relatedEntries.map((entry) => (
                    <li key={entry.id}>
                      <button
                        type="button"
                        onClick={() => setSelectedId(entry.id)}
                        className="w-full text-left py-2 text-sm flex items-center justify-between hover:bg-gray-50 dark:hover:bg-gray-700/50"
                      >
                        <span>
                          <span className={`badge ${getActionColor(entry.action)} mr-2`}>
                            {entry.action}
                          </span>
                          <span className="text-gray-700 dark:text-gray-300">
                            {entry.table_name}
                            {entry.record_id ? ` #${entry.record_id}` : ""}
                          </span>
                        </span>
                        <span className="text-xs text-gray-500 dark:text-gray-400">
                          {formatDateTime(entry.timestamp)}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </Modal>
    </div>
  );
};

export default AuditTrail;

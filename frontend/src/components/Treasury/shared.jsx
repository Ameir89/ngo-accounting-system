// frontend/src/components/Treasury/shared.jsx - small pieces shared by the
// treasury tabs and the supplier invoice screens.
import { AlertTriangle } from "lucide-react";
import { budgetWarningsOf } from "../../utils/budgetWarnings";

export const todayIso = () => {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 10);
};

export const Field = ({ label, children, hint, className = "" }) => (
  <div className={className}>
    <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
      {label}
    </label>
    {children}
    {hint && <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">{hint}</p>}
  </div>
);

const BADGES = {
  draft: "badge-gray",
  pending: "badge-warning",
  partial: "badge-info",
  paid: "badge-success",
  posted: "badge-success",
  issued: "badge-info",
  partially_settled: "badge-warning",
  settled: "badge-success",
  cancelled: "badge-danger",
  approved: "badge-success",
  ordered: "badge-info",
  received: "badge-success",
  submitted: "badge-warning",
  rejected: "badge-danger",
};

export const statusLabel = (status) =>
  String(status || "-")
    .replace(/_/g, " ")
    .replace(/^\w/, (c) => c.toUpperCase());

export const DocStatusBadge = ({ status }) => (
  <span className={`badge ${BADGES[status] || "badge-gray"}`}>{statusLabel(status)}</span>
);

/** Inline notice of budget warnings returned by the last action. */
export const BudgetWarningsNotice = ({ data }) => {
  const warnings = budgetWarningsOf(data);
  if (!warnings.length) return null;
  return (
    <div className="rounded-md border border-yellow-300 bg-yellow-50 p-3 text-sm text-yellow-800 dark:border-yellow-700 dark:bg-yellow-900/20 dark:text-yellow-300">
      <p className="font-medium flex items-center">
        <AlertTriangle className="h-4 w-4 mr-1" />
        Budget warning
      </p>
      <ul className="mt-1 list-disc pl-5">
        {warnings.map((warning, index) => (
          <li key={index}>{warning.message}</li>
        ))}
      </ul>
    </div>
  );
};

export const DetailItem = ({ label, children }) => (
  <div>
    <dt className="text-xs font-medium text-gray-500 dark:text-gray-400">{label}</dt>
    <dd className="text-sm text-gray-900 dark:text-white">{children || "-"}</dd>
  </div>
);

export const EmptyRow = ({ colSpan, children }) => (
  <tr>
    <td colSpan={colSpan} className="table-cell text-center text-gray-500 dark:text-gray-400 py-8">
      {children}
    </td>
  </tr>
);

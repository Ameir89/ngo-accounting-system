// frontend/src/components/Tables/JournalEntriesTable.jsx
import {
  CheckCircle,
  Edit,
  Eye,
  RotateCcw,
  Send,
  ShieldCheck,
  Trash2,
  Undo2,
} from "lucide-react";
import LoadingSpinner from "../UI/LoadingSpinner";
import { useLanguage } from "../../contexts/LanguageContext";
import {
  STATUS_BADGES,
  STATUS_LABELS,
  entryStatus,
} from "../../utils/journalWorkflow";

export const JournalStatusBadge = ({ entry }) => {
  const { t } = useLanguage();
  const status = entryStatus(entry);
  return (
    <span className={`badge ${STATUS_BADGES[status] || "badge-gray"} w-fit`}>
      {t(status, STATUS_LABELS[status] || status)}
    </span>
  );
};

// Icon buttons per workflow action, in display order.
const ACTION_BUTTONS = [
  { key: "edit", title: "Edit Draft", icon: Edit, color: "text-indigo-600 hover:text-indigo-900 dark:text-indigo-400" },
  { key: "submit", title: "Submit for Approval", icon: Send, color: "text-blue-600 hover:text-blue-900 dark:text-blue-400" },
  { key: "approve", title: "Approve", icon: ShieldCheck, color: "text-teal-600 hover:text-teal-900 dark:text-teal-400" },
  { key: "post", title: "Post Entry", icon: CheckCircle, color: "text-green-600 hover:text-green-900 dark:text-green-400" },
  { key: "reject", title: "Reject (back to draft)", icon: Undo2, color: "text-yellow-600 hover:text-yellow-900 dark:text-yellow-400" },
  { key: "delete", title: "Delete Draft", icon: Trash2, color: "text-red-600 hover:text-red-900 dark:text-red-400" },
  { key: "reverse", title: "Reverse Entry", icon: RotateCcw, color: "text-orange-600 hover:text-orange-900 dark:text-orange-400" },
];

/**
 * Journal entries list.
 * getActions(entry) returns the workflow actions the user may perform
 * ({ edit, delete, submit, approve, reject, post, reverse } booleans);
 * onAction(actionKey, entry) runs one.
 */
const JournalEntriesTable = ({
  entries = [],
  onView,
  getActions = () => ({}),
  onAction,
  busy = false,
  loading = false,
}) => {
  const { t, formatCurrency, formatDate } = useLanguage();

  if (loading) {
    return <LoadingSpinner size="md" message={t("loading")} />;
  }

  return (
    <div className="overflow-x-auto">
      <table className="table">
        <thead className="bg-gray-50 dark:bg-gray-700">
          <tr>
            <th className="table-header">Entry #</th>
            <th className="table-header">{t("date")}</th>
            <th className="table-header">{t("description")}</th>
            <th className="table-header">Reference</th>
            <th className="table-header">Total Amount</th>
            <th className="table-header">{t("status")}</th>
            <th className="table-header">Created By</th>
            <th className="table-header">{t("actions")}</th>
          </tr>
        </thead>
        <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
          {entries.length > 0 ? (
            entries.map((entry) => {
              const actions = onAction ? getActions(entry) : {};
              return (
                <tr
                  key={entry.id}
                  className="hover:bg-gray-50 dark:hover:bg-gray-700"
                >
                  <td className="table-cell font-medium text-gray-900 dark:text-white">
                    {entry.entry_number}
                  </td>
                  <td className="table-cell text-gray-500 dark:text-gray-400">
                    {formatDate(entry.entry_date)}
                  </td>
                  <td className="table-cell">
                    <div className="max-w-xs truncate">
                      <span className="text-sm font-medium text-gray-900 dark:text-white">
                        {entry.description}
                      </span>
                    </div>
                    {entryStatus(entry) === "draft" && entry.review_notes && (
                      <div
                        className="max-w-xs truncate text-xs text-red-600 dark:text-red-400"
                        title={entry.review_notes}
                      >
                        Returned: {entry.review_notes}
                      </div>
                    )}
                  </td>
                  <td className="table-cell text-gray-500 dark:text-gray-400">
                    {entry.reference_number || "-"}
                  </td>
                  <td className="table-cell font-medium text-gray-900 dark:text-white">
                    {formatCurrency(entry.total_debit, entry.currency_code || undefined)}
                  </td>
                  <td className="table-cell">
                    <JournalStatusBadge entry={entry} />
                  </td>
                  <td className="table-cell text-gray-500 dark:text-gray-400">
                    {entry.created_by_name || "System"}
                  </td>
                  <td className="table-cell">
                    <div className="flex items-center space-x-2">
                      {onView && (
                        <button
                          onClick={() => onView(entry)}
                          className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400"
                          title="View Details"
                        >
                          <Eye className="h-4 w-4" />
                        </button>
                      )}
                      {ACTION_BUTTONS.filter(({ key }) => actions[key]).map(
                        ({ key, title, icon: Icon, color }) => (
                          <button
                            key={key}
                            onClick={() => onAction(key, entry)}
                            className={color}
                            title={title}
                            disabled={busy}
                          >
                            <Icon className="h-4 w-4" />
                          </button>
                        )
                      )}
                    </div>
                  </td>
                </tr>
              );
            })
          ) : (
            <tr>
              <td
                colSpan="8"
                className="table-cell text-center text-gray-500 dark:text-gray-400 py-8"
              >
                {t("No journal entries found")}
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
};

export default JournalEntriesTable;

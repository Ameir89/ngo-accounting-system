// frontend/src/components/Tables/JournalEntriesTable.jsx
import { CheckCircle, Edit, Eye, RotateCcw, Trash2, XCircle } from "lucide-react";
import LoadingSpinner from "../UI/LoadingSpinner";
import { useLanguage } from "../../contexts/LanguageContext";

/**
 * Journal entries list. Action callbacks are optional: pass only those the
 * user is allowed to perform. Drafts can be edited, posted and deleted;
 * posted entries can only be reversed (and not if they are a reversal).
 */
const JournalEntriesTable = ({
  entries = [],
  onView,
  onEdit,
  onDelete,
  onPost,
  onReverse,
  busy = false,
  loading = false,
}) => {
  const { t, formatCurrency, formatDate } = useLanguage();

  if (loading) {
    return <LoadingSpinner size="md" message={t("loading")} />;
  }

  const isReversal = (entry) =>
    entry.is_reversal ?? String(entry.reference_number || "").startsWith("REV:");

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
              const StatusIcon = entry.is_posted ? CheckCircle : XCircle;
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
                  </td>
                  <td className="table-cell text-gray-500 dark:text-gray-400">
                    {entry.reference_number || "-"}
                  </td>
                  <td className="table-cell font-medium text-gray-900 dark:text-white">
                    {formatCurrency(entry.total_debit)}
                  </td>
                  <td className="table-cell">
                    <span
                      className={`badge ${
                        entry.is_posted ? "badge-success" : "badge-warning"
                      } flex items-center w-fit`}
                    >
                      <StatusIcon className="h-3 w-3 mr-1" />
                      {entry.is_posted ? t("posted") : t("draft")}
                    </span>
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

                      {!entry.is_posted && (
                        <>
                          {onEdit && entry.entry_type === "manual" && (
                            <button
                              onClick={() => onEdit(entry)}
                              className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400"
                              title="Edit Entry"
                              disabled={busy}
                            >
                              <Edit className="h-4 w-4" />
                            </button>
                          )}

                          {onPost && (
                            <button
                              onClick={() => onPost(entry)}
                              className="text-green-600 hover:text-green-900 dark:text-green-400"
                              title="Post Entry"
                              disabled={busy}
                            >
                              <CheckCircle className="h-4 w-4" />
                            </button>
                          )}

                          {onDelete && (
                            <button
                              onClick={() => onDelete(entry)}
                              className="text-red-600 hover:text-red-900 dark:text-red-400"
                              title="Delete Entry"
                              disabled={busy}
                            >
                              <Trash2 className="h-4 w-4" />
                            </button>
                          )}
                        </>
                      )}

                      {entry.is_posted && onReverse && !isReversal(entry) && (
                        <button
                          onClick={() => onReverse(entry)}
                          className="text-orange-600 hover:text-orange-900 dark:text-orange-400"
                          title="Reverse Entry"
                          disabled={busy}
                        >
                          <RotateCcw className="h-4 w-4" />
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

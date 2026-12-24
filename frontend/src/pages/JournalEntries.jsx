// frontend/src/pages/JournalEntries.jsx
import { Calendar, Filter, Plus, Search } from "lucide-react";
import { useMemo, useState } from "react";
import JournalEntryForm from "../components/Forms/JournalEntryForm";
import JournalEntriesTable from "../components/Tables/JournalEntriesTable";
import LoadingSpinner from "../components/UI/LoadingSpinner";
import Modal from "../components/UI/Modal";
import { useAuth } from "../contexts/AuthContext";
import { useLanguage } from "../contexts/LanguageContext";
import {
  useCreateJournalEntry,
  useDeleteJournalEntry,
  useJournalEntries,
  useJournalEntry,
  usePostJournalEntry,
  useReverseJournalEntry,
  useUpdateJournalEntry,
} from "../hooks/useApi/journalEntries";

const PER_PAGE = 20;

const JournalEntries = () => {
  const [searchTerm, setSearchTerm] = useState("");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [currentPage, setCurrentPage] = useState(1);
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [detailsId, setDetailsId] = useState(null);
  const [reversing, setReversing] = useState(null);

  const { t } = useLanguage();
  const { hasPermission } = useAuth();
  const canCreate = hasPermission("journal_create");
  const canUpdate = hasPermission("journal_update");
  const canDelete = hasPermission("journal_delete");
  const canPost = hasPermission("journal_post");

  // Backend filters: start_date, end_date, is_posted (+ page, per_page)
  const queryParams = {
    page: currentPage,
    per_page: PER_PAGE,
    ...(startDate ? { start_date: startDate } : {}),
    ...(endDate ? { end_date: endDate } : {}),
    ...(statusFilter ? { is_posted: statusFilter === "posted" } : {}),
  };
  const { data: entriesData, isLoading, error, refetch } =
    useJournalEntries(queryParams);

  // Full entry (with currency_id) for editing
  const { data: editingEntry, isLoading: isEditingLoading } =
    useJournalEntry(editingId);

  const createEntryMutation = useCreateJournalEntry();
  const updateEntryMutation = useUpdateJournalEntry();
  const postEntryMutation = usePostJournalEntry();
  const deleteEntryMutation = useDeleteJournalEntry();
  const reverseEntryMutation = useReverseJournalEntry();

  const busy =
    postEntryMutation.isLoading ||
    deleteEntryMutation.isLoading ||
    reverseEntryMutation.isLoading;

  // The backend has no text search: filter the loaded page client-side.
  const entries = useMemo(() => {
    const list = entriesData?.entries || [];
    const term = searchTerm.trim().toLowerCase();
    if (!term) return list;
    return list.filter((entry) =>
      [entry.entry_number, entry.description, entry.reference_number]
        .filter(Boolean)
        .some((value) => value.toLowerCase().includes(term))
    );
  }, [entriesData, searchTerm]);
  const totalPages = entriesData?.pages || 0;
  const totalEntries = entriesData?.total || 0;

  const statusOptions = [
    { value: "", label: "All Statuses" },
    { value: "draft", label: t("draft") },
    { value: "posted", label: t("posted") },
  ];

  const closeForm = () => {
    setShowForm(false);
    setEditingId(null);
  };

  const handleSubmitEntry = async (payload) => {
    try {
      if (editingId) {
        await updateEntryMutation.mutateAsync({ id: editingId, data: payload });
      } else {
        await createEntryMutation.mutateAsync(payload);
      }
      closeForm();
    } catch {
      // The api.js interceptor already reported the error; keep the form open
    }
  };

  const handleEdit = (entry) => {
    setEditingId(entry.id);
    setShowForm(true);
  };

  const handlePostEntry = async (entry) => {
    if (
      !window.confirm(
        `Post journal entry ${entry.entry_number}? Posted entries cannot be edited or deleted; they can only be reversed.`
      )
    ) {
      return;
    }
    try {
      await postEntryMutation.mutateAsync(entry.id);
    } catch {
      // Reported by the api.js interceptor
    }
  };

  const handleDeleteEntry = async (entry) => {
    if (!window.confirm(`Delete draft journal entry ${entry.entry_number}?`)) {
      return;
    }
    try {
      await deleteEntryMutation.mutateAsync(entry.id);
      if (detailsId === entry.id) setDetailsId(null);
    } catch {
      // Reported by the api.js interceptor
    }
  };

  const handleReverseEntry = async ({ reason, reversal_date }) => {
    try {
      await reverseEntryMutation.mutateAsync({
        id: reversing.id,
        reason,
        reversal_date,
      });
      setReversing(null);
      setDetailsId(null);
    } catch {
      // Reported by the api.js interceptor; keep the dialog open
    }
  };

  const clearFilters = () => {
    setSearchTerm("");
    setStartDate("");
    setEndDate("");
    setStatusFilter("");
    setCurrentPage(1);
  };

  const withPageReset = (setter) => (e) => {
    setter(e.target.value);
    setCurrentPage(1);
  };

  if (isLoading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <LoadingSpinner size="lg" message="Loading journal entries..." />
      </div>
    );
  }

  if (error) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="text-center">
          <p className="text-red-600 mb-4">
            Error loading journal entries: {error.message}
          </p>
          <button onClick={() => refetch()} className="btn-primary">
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
            {t("journalEntries")}
          </h2>
          <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
            Manage your organization's journal entries and transactions
          </p>
        </div>
        {canCreate && (
          <div className="mt-4 flex md:mt-0 md:ml-4">
            <button onClick={() => setShowForm(true)} className="btn-primary">
              <Plus className="h-4 w-4 mr-2" />
              {t("New Journal Entry")}
            </button>
          </div>
        )}
      </div>

      {/* Filters */}
      <div className="card">
        <div className="card-body">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-5">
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
                  placeholder="Search this page..."
                  value={searchTerm}
                  onChange={(e) => setSearchTerm(e.target.value)}
                />
              </div>
            </div>

            {[
              ["From", startDate, setStartDate],
              ["To", endDate, setEndDate],
            ].map(([label, value, setter]) => (
              <div key={label}>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
                  {label}
                </label>
                <div className="mt-1 relative">
                  <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none">
                    <Calendar className="h-5 w-5 text-gray-400" />
                  </div>
                  <input
                    type="date"
                    className="form-input pl-10"
                    value={value}
                    onChange={withPageReset(setter)}
                  />
                </div>
              </div>
            ))}

            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
                {t("status")}
              </label>
              <select
                className="form-select mt-1"
                value={statusFilter}
                onChange={withPageReset(setStatusFilter)}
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
                <Filter className="h-4 w-4 mr-2" />
                Clear Filters
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Journal Entries Table */}
      <div className="card">
        <JournalEntriesTable
          entries={entries}
          onView={(entry) => setDetailsId(entry.id)}
          onEdit={canUpdate ? handleEdit : undefined}
          onPost={canPost ? handlePostEntry : undefined}
          onDelete={canDelete ? handleDeleteEntry : undefined}
          onReverse={canPost ? setReversing : undefined}
          busy={busy}
        />

        {/* Pagination */}
        {totalPages > 1 && (
          <div className="bg-white dark:bg-gray-800 px-4 py-3 flex items-center justify-between border-t border-gray-200 dark:border-gray-700 sm:px-6">
            <p className="text-sm text-gray-700 dark:text-gray-300">
              Showing{" "}
              <span className="font-medium">
                {(currentPage - 1) * PER_PAGE + 1}
              </span>{" "}
              to{" "}
              <span className="font-medium">
                {Math.min(currentPage * PER_PAGE, totalEntries)}
              </span>{" "}
              of <span className="font-medium">{totalEntries}</span> results
            </p>
            <div className="flex items-center space-x-2">
              <button
                onClick={() => setCurrentPage(Math.max(1, currentPage - 1))}
                disabled={currentPage === 1}
                className="btn-secondary"
              >
                Previous
              </button>
              <span className="text-sm text-gray-700 dark:text-gray-300">
                Page {currentPage} of {totalPages}
              </span>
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
          </div>
        )}
      </div>

      {/* Journal Entry Form Modal (create or edit draft) */}
      <Modal
        isOpen={showForm}
        onClose={closeForm}
        title={editingId ? "Edit Draft Journal Entry" : "Create New Journal Entry"}
        size="xl"
      >
        {editingId && (isEditingLoading || !editingEntry) ? (
          <LoadingSpinner size="md" message="Loading entry..." />
        ) : (
          <JournalEntryForm
            key={editingId || "new"}
            editData={editingId ? editingEntry : null}
            onSubmit={handleSubmitEntry}
            onCancel={closeForm}
            loading={createEntryMutation.isLoading || updateEntryMutation.isLoading}
          />
        )}
      </Modal>

      {/* Entry Details Modal */}
      <Modal
        isOpen={!!detailsId}
        onClose={() => setDetailsId(null)}
        title="Journal Entry Details"
        size="lg"
      >
        {detailsId && (
          <EntryDetailsView
            entryId={detailsId}
            onClose={() => setDetailsId(null)}
            onEdit={
              canUpdate
                ? (entry) => {
                    setDetailsId(null);
                    handleEdit(entry);
                  }
                : undefined
            }
            onReverse={canPost ? setReversing : undefined}
          />
        )}
      </Modal>

      {/* Reverse Entry Modal */}
      <Modal
        isOpen={!!reversing}
        onClose={() => setReversing(null)}
        title={`Reverse Journal Entry ${reversing?.entry_number || ""}`}
      >
        {reversing && (
          <ReverseEntryForm
            entry={reversing}
            loading={reverseEntryMutation.isLoading}
            onSubmit={handleReverseEntry}
            onCancel={() => setReversing(null)}
          />
        )}
      </Modal>
    </div>
  );
};

// Reverse dialog: a posted entry is corrected by a new posted entry with
// debits and credits swapped (POST /journal-entries/<id>/reverse).
const ReverseEntryForm = ({ entry, loading, onSubmit, onCancel }) => {
  const [reason, setReason] = useState("");
  const [reversalDate, setReversalDate] = useState(
    new Date().toISOString().split("T")[0]
  );
  const dateTooEarly = reversalDate && reversalDate < entry.entry_date;

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (!reason.trim() || dateTooEarly) return;
        onSubmit({ reason: reason.trim(), reversal_date: reversalDate });
      }}
    >
      <p className="text-sm text-gray-600 dark:text-gray-400">
        A new posted entry will be created with the debits and credits of{" "}
        <strong>{entry.entry_number}</strong> swapped. The original entry stays
        unchanged in the books.
      </p>
      <div>
        <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
          Reason *
        </label>
        <textarea
          className="form-textarea"
          rows={2}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          placeholder="Why is this entry being reversed?"
          required
        />
      </div>
      <div>
        <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
          Reversal Date
        </label>
        <input
          type="date"
          className="form-input"
          value={reversalDate}
          min={entry.entry_date}
          onChange={(e) => setReversalDate(e.target.value)}
        />
        {dateTooEarly && (
          <p className="mt-1 text-sm text-red-600">
            The reversal date cannot be before the original entry date.
          </p>
        )}
      </div>
      <div className="flex justify-end space-x-3 pt-4 border-t border-gray-200 dark:border-gray-700">
        <button type="button" onClick={onCancel} className="btn-secondary" disabled={loading}>
          Cancel
        </button>
        <button
          type="submit"
          className="btn-primary"
          disabled={loading || !reason.trim() || dateTooEarly}
        >
          {loading ? "Reversing..." : "Reverse Entry"}
        </button>
      </div>
    </form>
  );
};

// Entry Details Component (GET /journal-entries/<id>)
const EntryDetailsView = ({ entryId, onClose, onEdit, onReverse }) => {
  const { formatCurrency, formatDate } = useLanguage();
  const { data: entry, isLoading } = useJournalEntry(entryId);

  if (isLoading || !entry) {
    return <LoadingSpinner size="md" message="Loading entry..." />;
  }

  const canReverse =
    onReverse && entry.is_posted && !entry.is_reversal && !entry.reversed_by;

  return (
    <div className="space-y-6">
      {/* Entry Header */}
      <div className="border-b border-gray-200 pb-4">
        <div className="grid grid-cols-2 gap-4">
          <div>
            <h3 className="text-sm font-medium text-gray-500">Entry Number</h3>
            <p className="text-lg font-semibold text-gray-900 dark:text-white">
              {entry.entry_number}
            </p>
          </div>
          <div>
            <h3 className="text-sm font-medium text-gray-500">Status</h3>
            <span
              className={`badge ${
                entry.is_posted ? "badge-success" : "badge-warning"
              }`}
            >
              {entry.is_posted ? "Posted" : "Draft"}
            </span>
            {entry.is_reversal && (
              <span className="badge badge-info ml-2">Reversal</span>
            )}
            {entry.reversed_by && (
              <p className="text-xs text-gray-500 mt-1">
                Reversed by {entry.reversed_by.entry_number}
              </p>
            )}
          </div>
          <div>
            <h3 className="text-sm font-medium text-gray-500">Entry Date</h3>
            <p className="text-sm text-gray-900 dark:text-white">
              {formatDate(entry.entry_date)}
            </p>
          </div>
          <div>
            <h3 className="text-sm font-medium text-gray-500">Reference</h3>
            <p className="text-sm text-gray-900 dark:text-white">
              {entry.reference_number || "-"}
            </p>
          </div>
          <div>
            <h3 className="text-sm font-medium text-gray-500">Currency</h3>
            <p className="text-sm text-gray-900 dark:text-white">
              {entry.currency_code}
              {entry.exchange_rate !== 1 ? ` @ ${entry.exchange_rate}` : ""}
            </p>
          </div>
          <div>
            <h3 className="text-sm font-medium text-gray-500">Created By</h3>
            <p className="text-sm text-gray-900 dark:text-white">
              {entry.created_by_name}
            </p>
          </div>
        </div>
        <div className="mt-4">
          <h3 className="text-sm font-medium text-gray-500">Description</h3>
          <p className="text-sm text-gray-900 dark:text-white">{entry.description}</p>
        </div>
      </div>

      {/* Entry Lines */}
      <div>
        <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-4">
          Journal Entry Lines
        </h3>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200">
            <thead className="bg-gray-50 dark:bg-gray-700">
              <tr>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase">
                  Account
                </th>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase">
                  Description
                </th>
                <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase">
                  Project / Cost Center
                </th>
                <th className="px-4 py-3 text-right text-xs font-medium text-gray-500 uppercase">
                  Debit
                </th>
                <th className="px-4 py-3 text-right text-xs font-medium text-gray-500 uppercase">
                  Credit
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-200">
              {entry.lines?.map((line) => (
                <tr key={line.id}>
                  <td className="px-4 py-3 text-sm font-medium text-gray-900 dark:text-white">
                    {line.account_name}
                  </td>
                  <td className="px-4 py-3 text-sm text-gray-500">
                    {line.description || "-"}
                  </td>
                  <td className="px-4 py-3 text-sm text-gray-500">
                    {[line.project_name, line.cost_center_name]
                      .filter(Boolean)
                      .join(" / ") || "-"}
                  </td>
                  <td className="px-4 py-3 text-sm text-right font-medium text-gray-900 dark:text-white">
                    {line.debit_amount > 0
                      ? formatCurrency(line.debit_amount)
                      : "-"}
                  </td>
                  <td className="px-4 py-3 text-sm text-right font-medium text-gray-900 dark:text-white">
                    {line.credit_amount > 0
                      ? formatCurrency(line.credit_amount)
                      : "-"}
                  </td>
                </tr>
              ))}
            </tbody>
            <tfoot className="bg-gray-50 dark:bg-gray-700">
              <tr>
                <td
                  colSpan="3"
                  className="px-4 py-3 text-sm font-medium text-right"
                >
                  Totals:
                </td>
                <td className="px-4 py-3 text-sm font-bold text-right">
                  {formatCurrency(entry.total_debit)}
                </td>
                <td className="px-4 py-3 text-sm font-bold text-right">
                  {formatCurrency(entry.total_credit)}
                </td>
              </tr>
            </tfoot>
          </table>
        </div>
      </div>

      {/* Action Buttons */}
      <div className="flex justify-end space-x-3 pt-4 border-t border-gray-200">
        <button onClick={onClose} className="btn-secondary">
          Close
        </button>
        {!entry.is_posted && onEdit && entry.entry_type === "manual" && (
          <button className="btn-primary" onClick={() => onEdit(entry)}>
            Edit Entry
          </button>
        )}
        {canReverse && (
          <button className="btn-primary" onClick={() => onReverse(entry)}>
            Reverse Entry
          </button>
        )}
      </div>
    </div>
  );
};

export default JournalEntries;

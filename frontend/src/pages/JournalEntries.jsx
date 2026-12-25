// frontend/src/pages/JournalEntries.jsx
// Journal entries with the approval workflow:
// draft -> submitted -> approved -> posted (reject returns an entry to draft).
import { AlertTriangle, Calendar, Filter, Plus, Search } from "lucide-react";
import { useMemo, useState } from "react";
import AttachmentsPanel from "../components/Attachments/AttachmentsPanel";
import JournalEntryForm from "../components/Forms/JournalEntryForm";
import { DimensionTags, useDimensionOptions } from "../components/Forms/LineDimensions";
import JournalEntriesTable, {
  JournalStatusBadge,
} from "../components/Tables/JournalEntriesTable";
import LoadingSpinner from "../components/UI/LoadingSpinner";
import Modal from "../components/UI/Modal";
import { useAuth } from "../contexts/AuthContext";
import { useLanguage } from "../contexts/LanguageContext";
import { useOrganizationSettings } from "../hooks/useApi/admin";
import {
  useApproveJournalEntry,
  useCreateJournalEntry,
  useDeleteJournalEntry,
  useJournalEntries,
  useJournalEntry,
  usePostJournalEntry,
  useRejectJournalEntry,
  useReverseJournalEntry,
  useSubmitJournalEntry,
  useUpdateJournalEntry,
} from "../hooks/useApi/journalEntries";
import {
  JOURNAL_STATUSES,
  STATUS_LABELS,
  entryActions,
  entryStatus,
} from "../utils/journalWorkflow";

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
  // { mode: 'approve' | 'reject', entry }
  const [reviewing, setReviewing] = useState(null);

  const { t } = useLanguage();
  const { user, hasPermission } = useAuth();
  const can = {
    create: hasPermission("journal_create"),
    update: hasPermission("journal_update"),
    delete: hasPermission("journal_delete"),
    approve: hasPermission("journal_approve"),
    post: hasPermission("journal_post"),
  };

  // Segregation of duties: the preparer may not approve or post their own
  // entry. Only when the policy is known to be off are those actions offered.
  const canReadSettings = hasPermission("organization_read");
  const { data: orgSettings } = useOrganizationSettings({
    enabled: canReadSettings,
  });
  const segregationOff =
    orgSettings?.accounting_policies?.enforce_segregation_of_duties === false;

  const getActions = (entry) =>
    entryActions(
      entry,
      can,
      !segregationOff && user?.id != null && entry.created_by === user.id
    );

  // Backend filters: start_date, end_date, status (+ page, per_page)
  const queryParams = {
    page: currentPage,
    per_page: PER_PAGE,
    ...(startDate ? { start_date: startDate } : {}),
    ...(endDate ? { end_date: endDate } : {}),
    ...(statusFilter ? { status: statusFilter } : {}),
  };
  const { data: entriesData, isLoading, error, refetch } =
    useJournalEntries(queryParams);

  // Full entry (with currency_id) for editing
  const { data: editingEntry, isLoading: isEditingLoading } =
    useJournalEntry(editingId);

  const createEntryMutation = useCreateJournalEntry();
  const updateEntryMutation = useUpdateJournalEntry();
  const submitEntryMutation = useSubmitJournalEntry();
  const approveEntryMutation = useApproveJournalEntry();
  const rejectEntryMutation = useRejectJournalEntry();
  const postEntryMutation = usePostJournalEntry();
  const deleteEntryMutation = useDeleteJournalEntry();
  const reverseEntryMutation = useReverseJournalEntry();

  const busy =
    submitEntryMutation.isLoading ||
    approveEntryMutation.isLoading ||
    rejectEntryMutation.isLoading ||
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
    ...JOURNAL_STATUSES.map((status) => ({
      value: status,
      label: t(status, STATUS_LABELS[status]),
    })),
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
    setDetailsId(null);
    setEditingId(entry.id);
    setShowForm(true);
  };

  // Errors (e.g. 409 for a closed period, 403 for own entries) are toasted by
  // the api.js interceptor.
  const runConfirmed = async (message, mutation, variables) => {
    if (!window.confirm(message)) return false;
    try {
      await mutation.mutateAsync(variables);
      return true;
    } catch {
      return false;
    }
  };

  const handleAction = async (action, entry) => {
    switch (action) {
      case "edit":
        handleEdit(entry);
        break;
      case "submit":
        await runConfirmed(
          `Submit journal entry ${entry.entry_number} for approval? It can no longer be edited unless it is rejected.`,
          submitEntryMutation,
          entry.id
        );
        break;
      case "approve":
      case "reject":
        setReviewing({ mode: action, entry });
        break;
      case "post":
        await runConfirmed(
          `Post journal entry ${entry.entry_number}? Posted entries cannot be edited or deleted; they can only be reversed.`,
          postEntryMutation,
          entry.id
        );
        break;
      case "delete":
        if (
          await runConfirmed(
            `Delete draft journal entry ${entry.entry_number}?`,
            deleteEntryMutation,
            entry.id
          ) &&
          detailsId === entry.id
        ) {
          setDetailsId(null);
        }
        break;
      case "reverse":
        setReversing(entry);
        break;
      default:
        break;
    }
  };

  const handleReview = async (text) => {
    const { mode, entry } = reviewing;
    try {
      if (mode === "approve") {
        await approveEntryMutation.mutateAsync({ id: entry.id, notes: text });
      } else {
        await rejectEntryMutation.mutateAsync({ id: entry.id, reason: text });
      }
      setReviewing(null);
    } catch {
      // Reported by the api.js interceptor; keep the dialog open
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
            Prepare, submit, approve and post your organization's journal entries
          </p>
        </div>
        {can.create && (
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
          getActions={getActions}
          onAction={handleAction}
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
          <>
            {editingId && editingEntry?.review_notes && (
              <ReviewNotesNotice notes={editingEntry.review_notes} />
            )}
            <JournalEntryForm
              key={editingId || "new"}
              editData={editingId ? editingEntry : null}
              onSubmit={handleSubmitEntry}
              onCancel={closeForm}
              loading={createEntryMutation.isLoading || updateEntryMutation.isLoading}
            />
          </>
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
            getActions={getActions}
            onAction={handleAction}
            busy={busy}
          />
        )}
      </Modal>

      {/* Approve / Reject Modal */}
      <Modal
        isOpen={!!reviewing}
        onClose={() => setReviewing(null)}
        title={`${reviewing?.mode === "approve" ? "Approve" : "Reject"} Journal Entry ${
          reviewing?.entry?.entry_number || ""
        }`}
      >
        {reviewing && (
          <ReviewEntryForm
            key={`${reviewing.mode}-${reviewing.entry.id}`}
            mode={reviewing.mode}
            entry={reviewing.entry}
            loading={approveEntryMutation.isLoading || rejectEntryMutation.isLoading}
            onSubmit={handleReview}
            onCancel={() => setReviewing(null)}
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

// A draft that was rejected carries the reviewer's reason in review_notes.
const ReviewNotesNotice = ({ notes }) => (
  <div className="mb-4 rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-700 dark:border-red-800 dark:bg-red-900/20 dark:text-red-300 flex">
    <AlertTriangle className="h-4 w-4 mr-2 mt-0.5 flex-shrink-0" />
    <div>
      <p className="font-medium">Returned to draft by the reviewer</p>
      <p className="whitespace-pre-wrap">{notes}</p>
    </div>
  </div>
);

// Approve (optional notes) or reject (reason required) a submitted entry.
const ReviewEntryForm = ({ mode, entry, loading, onSubmit, onCancel }) => {
  const [text, setText] = useState("");
  const isReject = mode === "reject";
  const missingReason = isReject && !text.trim();

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (missingReason) return;
        onSubmit(text.trim());
      }}
    >
      <p className="text-sm text-gray-600 dark:text-gray-400">
        {isReject ? (
          <>
            <strong>{entry.entry_number}</strong> goes back to draft so the
            preparer can correct it. Your reason is shown to them.
          </>
        ) : (
          <>
            Approve <strong>{entry.entry_number}</strong> for posting. You
            cannot approve an entry you prepared.
          </>
        )}
      </p>
      <div>
        <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
          {isReject ? "Reason *" : "Notes (optional)"}
        </label>
        <textarea
          className="form-textarea"
          rows={3}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={isReject ? "What needs to be corrected?" : "Optional approval notes"}
          required={isReject}
        />
      </div>
      <div className="flex justify-end space-x-3 pt-4 border-t border-gray-200 dark:border-gray-700">
        <button type="button" onClick={onCancel} className="btn-secondary" disabled={loading}>
          Cancel
        </button>
        <button
          type="submit"
          className={isReject ? "btn-danger" : "btn-primary"}
          disabled={loading || missingReason}
        >
          {loading
            ? isReject
              ? "Rejecting..."
              : "Approving..."
            : isReject
              ? "Reject Entry"
              : "Approve Entry"}
        </button>
      </div>
    </form>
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
        unchanged in the books. The reversal date must fall in an open
        accounting period.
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

const DETAIL_ACTIONS = [
  { key: "edit", label: "Edit Draft", className: "btn-secondary" },
  { key: "delete", label: "Delete Draft", className: "btn-danger" },
  { key: "reject", label: "Reject", className: "btn-secondary" },
  { key: "submit", label: "Submit for Approval", className: "btn-primary" },
  { key: "approve", label: "Approve", className: "btn-primary" },
  { key: "post", label: "Post Entry", className: "btn-primary" },
  { key: "reverse", label: "Reverse Entry", className: "btn-primary" },
];

const SOURCE_LABELS = {
  manual: "Manual",
  import: "Import",
  reversal: "Reversal",
  closing: "Year-end closing",
  revaluation: "FX revaluation",
  depreciation: "Depreciation",
};

// Entry Details Component (GET /journal-entries/<id>)
const EntryDetailsView = ({ entryId, onClose, getActions, onAction, busy }) => {
  const { formatCurrency, formatDate } = useLanguage();
  const { data: entry, isLoading } = useJournalEntry(entryId);
  const dimensionOptions = useDimensionOptions();

  if (isLoading || !entry) {
    return <LoadingSpinner size="md" message="Loading entry..." />;
  }

  const status = entryStatus(entry);
  const actions = getActions(entry);
  const currency = entry.currency_code || undefined;
  const baseCurrency = entry.base_currency_code;
  const showBase = !!baseCurrency && !!entry.currency_code && entry.currency_code !== baseCurrency;
  const money = (amount) => formatCurrency(amount, currency);
  const baseMoney = (amount) => formatCurrency(amount, baseCurrency);
  const baseCredit = (entry.lines || []).reduce((sum, line) => sum + (line.base_credit || 0), 0);
  const formatWhen = (value) =>
    value ? `${formatDate(value)} ${new Date(value).toLocaleTimeString()}` : "";

  const trail = [
    ["Prepared", entry.created_by_name, entry.created_at],
    ["Submitted", entry.submitted_by_name, entry.submitted_at],
    ["Approved", entry.approved_by_name, entry.approved_at],
    ["Posted", entry.posted_by_name, entry.posted_at],
  ];

  return (
    <div className="space-y-6">
      {status === "draft" && entry.review_notes && (
        <ReviewNotesNotice notes={entry.review_notes} />
      )}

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
            <div className="flex items-center flex-wrap gap-2">
              <JournalStatusBadge entry={entry} />
              {entry.is_reversal && <span className="badge badge-info">Reversal</span>}
              {status !== "posted" && entry.requires_approval === false && (
                <span className="text-xs text-gray-500">No approval needed (below threshold)</span>
              )}
            </div>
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
              {showBase ? ` (base ${baseCurrency})` : ""}
            </p>
          </div>
          <div>
            <h3 className="text-sm font-medium text-gray-500">Source</h3>
            <p className="text-sm text-gray-900 dark:text-white">
              {SOURCE_LABELS[entry.source] || entry.source || "-"}
            </p>
          </div>
        </div>
        <div className="mt-4">
          <h3 className="text-sm font-medium text-gray-500">Description</h3>
          <p className="text-sm text-gray-900 dark:text-white">{entry.description}</p>
        </div>
        {status !== "draft" && entry.review_notes && (
          <div className="mt-4">
            <h3 className="text-sm font-medium text-gray-500">Review Notes</h3>
            <p className="text-sm text-gray-900 dark:text-white whitespace-pre-wrap">
              {entry.review_notes}
            </p>
          </div>
        )}
      </div>

      {/* Workflow trail */}
      <div>
        <h3 className="text-sm font-medium text-gray-500 mb-2">Workflow</h3>
        <dl className="grid grid-cols-2 md:grid-cols-4 gap-4 text-sm">
          {trail.map(([label, name, when]) => (
            <div key={label}>
              <dt className="font-medium text-gray-700 dark:text-gray-300">{label}</dt>
              <dd className="text-gray-900 dark:text-white">{name || "-"}</dd>
              {name && when && <dd className="text-xs text-gray-500">{formatWhen(when)}</dd>}
            </div>
          ))}
        </dl>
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
                {showBase && (
                  <>
                    <th className="px-4 py-3 text-right text-xs font-medium text-gray-500 uppercase">
                      Debit ({baseCurrency})
                    </th>
                    <th className="px-4 py-3 text-right text-xs font-medium text-gray-500 uppercase">
                      Credit ({baseCurrency})
                    </th>
                  </>
                )}
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-200">
              {entry.lines?.map((line) => (
                <tr key={line.id}>
                  <td className="px-4 py-3 text-sm font-medium text-gray-900 dark:text-white">
                    {line.account_code ? `${line.account_code} - ` : ""}
                    {line.account_name}
                  </td>
                  <td className="px-4 py-3 text-sm text-gray-500">
                    {line.description || "-"}
                    <DimensionTags line={line} options={dimensionOptions} />
                  </td>
                  <td className="px-4 py-3 text-sm text-gray-500">
                    {[line.project_name, line.cost_center_name]
                      .filter(Boolean)
                      .join(" / ") || "-"}
                  </td>
                  <td className="px-4 py-3 text-sm text-right font-medium text-gray-900 dark:text-white">
                    {line.debit_amount > 0 ? money(line.debit_amount) : "-"}
                  </td>
                  <td className="px-4 py-3 text-sm text-right font-medium text-gray-900 dark:text-white">
                    {line.credit_amount > 0 ? money(line.credit_amount) : "-"}
                  </td>
                  {showBase && (
                    <>
                      <td className="px-4 py-3 text-sm text-right text-gray-500">
                        {line.base_debit > 0 ? baseMoney(line.base_debit) : "-"}
                      </td>
                      <td className="px-4 py-3 text-sm text-right text-gray-500">
                        {line.base_credit > 0 ? baseMoney(line.base_credit) : "-"}
                      </td>
                    </>
                  )}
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
                  {money(entry.total_debit)}
                </td>
                <td className="px-4 py-3 text-sm font-bold text-right">
                  {money(entry.total_credit)}
                </td>
                {showBase && (
                  <>
                    <td className="px-4 py-3 text-sm font-bold text-right">
                      {baseMoney(entry.base_total || 0)}
                    </td>
                    <td className="px-4 py-3 text-sm font-bold text-right">
                      {baseMoney(baseCredit)}
                    </td>
                  </>
                )}
              </tr>
            </tfoot>
          </table>
        </div>
      </div>

      {/* Supporting documents (required before posting when the policy says so) */}
      <AttachmentsPanel
        entityType="journal_entry"
        entityId={entry.id}
        locked={status === "posted"}
      />

      {/* Action Buttons */}
      <div className="flex justify-end flex-wrap gap-3 pt-4 border-t border-gray-200">
        <button onClick={onClose} className="btn-secondary">
          Close
        </button>
        {DETAIL_ACTIONS.filter(({ key }) => actions[key]).map(({ key, label, className }) => (
          <button
            key={key}
            className={className}
            disabled={busy}
            onClick={() => onAction(key, entry)}
          >
            {label}
          </button>
        ))}
      </div>
    </div>
  );
};

export default JournalEntries;

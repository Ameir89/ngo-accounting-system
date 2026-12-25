// frontend/src/components/Treasury/AdvancesTab.jsx
// Staff advances: draft --approve--> issued (Dr advances / Cr bank)
//   --settle--> expenses (Dr expense / Cr advances)
//   --refund--> unspent cash back (Dr bank / Cr advances)
//   settled once expenses + refunds = amount.
import { Eye, Plus } from "lucide-react";
import { useState } from "react";
import { useAuth } from "../../contexts/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import { useProjects } from "../../hooks/useApi/projects";
import {
  useAdvance,
  useAdvances,
  useApproveAdvance,
  useBankAccounts,
  useCreateAdvance,
  useRefundAdvance,
  useSettleAdvance,
} from "../../hooks/useApi/treasury";
import { useSegregationOfDuties } from "../../hooks/useSegregationOfDuties";
import AttachmentsPanel from "../Attachments/AttachmentsPanel";
import DocumentLinesEditor, {
  documentLinesPayload,
  documentLinesTotal,
  emptyDocumentLine,
} from "../Forms/DocumentLinesEditor";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";
import Modal from "../UI/Modal";
import {
  BudgetWarningsNotice,
  DetailItem,
  DocStatusBadge,
  EmptyRow,
  Field,
  todayIso,
} from "./shared";

const STATUSES = ["draft", "issued", "partially_settled", "settled"];

// ---------------------------------------------------------------- request form
const AdvanceForm = ({ banks, onDone }) => {
  const { hasPermission } = useAuth();
  const createAdvance = useCreateAdvance();
  const { data: projectsData } = useProjects(
    { per_page: 100 },
    { enabled: hasPermission("project_read") }
  );
  const projects = (projectsData?.projects || []).filter((p) => p.is_active !== false);
  const activeBanks = banks.filter((b) => b.is_active);
  const [form, setForm] = useState({
    employee_name: "",
    purpose: "",
    amount: "",
    request_date: todayIso(),
    bank_account_id: activeBanks[0] ? String(activeBanks[0].id) : "",
    project_id: "",
  });
  const set = (field) => (e) => setForm((prev) => ({ ...prev, [field]: e.target.value }));
  const bank = activeBanks.find((b) => String(b.id) === String(form.bank_account_id));

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!form.employee_name.trim() || !form.purpose.trim() || !(Number(form.amount) > 0)) return;
    try {
      await createAdvance.mutateAsync({
        employee_name: form.employee_name.trim(),
        purpose: form.purpose.trim(),
        amount: Number(form.amount),
        request_date: form.request_date,
        bank_account_id: Number(form.bank_account_id),
        project_id: form.project_id ? Number(form.project_id) : null,
      });
      onDone();
    } catch {
      // Reported by the api.js interceptor
    }
  };

  if (!activeBanks.length) {
    return <p className="text-sm text-gray-500">Create an active bank account first (Bank Accounts tab).</p>;
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <Field label="Employee *">
          <input className="form-input" value={form.employee_name} onChange={set("employee_name")} required />
        </Field>
        <Field label="Request date *">
          <input type="date" className="form-input" value={form.request_date} onChange={set("request_date")} required />
        </Field>
        <Field label="Paid from *">
          <select className="form-select" value={form.bank_account_id} onChange={set("bank_account_id")} required>
            {activeBanks.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name} ({b.currency_code})
              </option>
            ))}
          </select>
        </Field>
        <Field label={`Amount${bank ? ` (${bank.currency_code})` : ""} *`}>
          <input type="number" min="0.01" step="0.01" className="form-input" value={form.amount} onChange={set("amount")} required />
        </Field>
        <Field label="Project">
          <select className="form-select" value={form.project_id} onChange={set("project_id")}>
            <option value="">No project</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.code ? `${p.code} - ` : ""}
                {p.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Purpose *" className="md:col-span-2">
          <textarea className="form-textarea" rows={2} value={form.purpose} onChange={set("purpose")} required />
        </Field>
      </div>
      <div className="flex justify-end space-x-3 pt-4 border-t border-gray-200 dark:border-gray-700">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={createAdvance.isLoading}>
          Cancel
        </button>
        <button type="submit" className="btn-primary" disabled={createAdvance.isLoading}>
          {createAdvance.isLoading ? "Saving..." : "Save Advance Request"}
        </button>
      </div>
    </form>
  );
};

// ---------------------------------------------------------------- settle / refund
const SettleForm = ({ advance, onDone, onResult }) => {
  const settle = useSettleAdvance();
  const [date, setDate] = useState(todayIso());
  const [lines, setLines] = useState(() => [
    { ...emptyDocumentLine(), project_id: advance.project_id ? String(advance.project_id) : "" },
  ]);
  const [formError, setFormError] = useState("");
  const total = documentLinesTotal(lines);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setFormError("");
    const { lines: payloadLines, error } = documentLinesPayload(lines);
    if (error) return setFormError(error);
    if (total > advance.open_amount + 0.001) {
      return setFormError("The expenses exceed the open amount of the advance.");
    }
    try {
      const response = await settle.mutateAsync({ id: advance.id, date, lines: payloadLines });
      onResult(response?.data);
      onDone();
    } catch {
      // Reported by the api.js interceptor
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <Field label="Settlement date *">
          <input type="date" className="form-input" value={date} onChange={(e) => setDate(e.target.value)} required />
        </Field>
      </div>
      <DocumentLinesEditor
        lines={lines}
        onChange={setLines}
        currency={advance.currency_code}
        accountFilter={(account) => account.account_type === "expense" || account.account_type === "asset"}
        accountHint="The expenses are debited; the advance is credited."
      />
      {formError && <p className="text-sm text-red-600">{formError}</p>}
      <div className="flex justify-end space-x-3">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={settle.isLoading}>
          Cancel
        </button>
        <button type="submit" className="btn-primary" disabled={settle.isLoading || total <= 0}>
          {settle.isLoading ? "Posting..." : "Post Settlement"}
        </button>
      </div>
    </form>
  );
};

const RefundForm = ({ advance, onDone }) => {
  const refund = useRefundAdvance();
  const [date, setDate] = useState(todayIso());
  const [amount, setAmount] = useState(String(advance.open_amount || ""));
  const tooMuch = Number(amount) > advance.open_amount + 0.001;

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!(Number(amount) > 0) || tooMuch) return;
    try {
      await refund.mutateAsync({ id: advance.id, date, amount: Number(amount) });
      onDone();
    } catch {
      // Reported by the api.js interceptor
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <Field label="Refund date *">
          <input type="date" className="form-input" value={date} onChange={(e) => setDate(e.target.value)} required />
        </Field>
        <Field label={`Amount returned (${advance.currency_code}) *`}>
          <input
            type="number"
            min="0.01"
            step="0.01"
            className="form-input"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            required
          />
        </Field>
      </div>
      {tooMuch && <p className="text-sm text-red-600">The refund cannot exceed the open amount.</p>}
      <div className="flex justify-end space-x-3">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={refund.isLoading}>
          Cancel
        </button>
        <button type="submit" className="btn-primary" disabled={refund.isLoading || tooMuch}>
          {refund.isLoading ? "Posting..." : "Post Refund"}
        </button>
      </div>
    </form>
  );
};

// ---------------------------------------------------------------- details
const AdvanceDetails = ({ advanceId, onClose }) => {
  const { formatCurrency, formatDate } = useLanguage();
  const { hasPermission } = useAuth();
  const { isOwn } = useSegregationOfDuties();
  const { data: advance, isLoading, error, refetch } = useAdvance(advanceId);
  const approve = useApproveAdvance();
  const [mode, setMode] = useState(null); // null | "approve" | "settle" | "refund"
  const [issueDate, setIssueDate] = useState("");
  const [lastResult, setLastResult] = useState(null);

  if (isLoading) return <LoadingSpinner message="Loading advance..." />;
  if (error) return <ErrorMessage message={error.message} onRetry={refetch} />;

  const money = (amount) => formatCurrency(amount || 0, advance.currency_code);
  const isDraft = advance.status === "draft";
  const isOpen = ["issued", "partially_settled"].includes(advance.status);
  const canApprove = isDraft && hasPermission("advance_approve") && !isOwn(advance.created_by);
  const canMove = isOpen && hasPermission("advance_create");

  const handleApprove = async (e) => {
    e.preventDefault();
    try {
      await approve.mutateAsync({ id: advance.id, issue_date: issueDate || undefined });
      setMode(null);
    } catch {
      // Reported by the api.js interceptor (403 own advance, 409 attachment/period)
    }
  };

  return (
    <div className="space-y-6">
      <BudgetWarningsNotice data={lastResult} />
      <dl className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <DetailItem label="Number">{advance.advance_number}</DetailItem>
        <DetailItem label="Status">
          <DocStatusBadge status={advance.status} />
        </DetailItem>
        <DetailItem label="Employee">{advance.employee_name}</DetailItem>
        <DetailItem label="Requested">{formatDate(advance.request_date)}</DetailItem>
        <DetailItem label="Amount">{money(advance.amount)}</DetailItem>
        <DetailItem label="Settled (expenses)">{money(advance.settled_amount)}</DetailItem>
        <DetailItem label="Refunded">{money(advance.refunded_amount)}</DetailItem>
        <DetailItem label="Open">{money(advance.open_amount)}</DetailItem>
        <DetailItem label="Paid from">{advance.bank_account_name}</DetailItem>
        <div className="col-span-2 md:col-span-3">
          <DetailItem label="Purpose">{advance.purpose}</DetailItem>
        </div>
      </dl>

      <div>
        <h4 className="text-sm font-medium text-gray-900 dark:text-white mb-2">Journal entries</h4>
        {advance.entries?.length ? (
          <ul className="divide-y divide-gray-200 dark:divide-gray-700 text-sm">
            {advance.entries.map((entry) => (
              <li key={entry.id || entry.entry_number} className="py-2 flex justify-between">
                <span className="font-medium">{entry.entry_number}</span>
                <span className="text-gray-500">{entry.description}</span>
                <span>{formatDate(entry.entry_date)}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-gray-500">Nothing posted yet.</p>
        )}
      </div>

      <AttachmentsPanel entityType="advance" entityId={advance.id} locked={!isDraft} />

      {isDraft && hasPermission("advance_approve") && !canApprove && (
        <p className="text-xs text-gray-500">
          You requested this advance; another user must approve it (segregation of duties).
        </p>
      )}

      {mode === "approve" && (
        <form onSubmit={handleApprove} className="rounded-lg border border-gray-200 dark:border-gray-700 p-4 space-y-3">
          <h4 className="text-sm font-medium">Approve and issue the advance</h4>
          <Field label="Issue date" hint="Blank = the request date. Must be in an open period.">
            <input type="date" className="form-input" value={issueDate} onChange={(e) => setIssueDate(e.target.value)} />
          </Field>
          <div className="flex justify-end space-x-3">
            <button type="button" className="btn-secondary" onClick={() => setMode(null)} disabled={approve.isLoading}>
              Cancel
            </button>
            <button type="submit" className="btn-primary" disabled={approve.isLoading}>
              {approve.isLoading ? "Issuing..." : "Approve & Issue"}
            </button>
          </div>
        </form>
      )}
      {mode === "settle" && (
        <div className="rounded-lg border border-gray-200 dark:border-gray-700 p-4">
          <h4 className="text-sm font-medium mb-3">Settle with expenses</h4>
          <SettleForm advance={advance} onDone={() => setMode(null)} onResult={setLastResult} />
        </div>
      )}
      {mode === "refund" && (
        <div className="rounded-lg border border-gray-200 dark:border-gray-700 p-4">
          <h4 className="text-sm font-medium mb-3">Refund of unspent cash</h4>
          <RefundForm advance={advance} onDone={() => setMode(null)} />
        </div>
      )}

      <div className="flex justify-end flex-wrap gap-3 pt-4 border-t border-gray-200 dark:border-gray-700">
        <button className="btn-secondary" onClick={onClose}>
          Close
        </button>
        {canApprove && !mode && (
          <button className="btn-primary" onClick={() => setMode("approve")}>
            Approve & Issue
          </button>
        )}
        {canMove && !mode && (
          <>
            <button className="btn-secondary" onClick={() => setMode("refund")}>
              Record Refund
            </button>
            <button className="btn-primary" onClick={() => setMode("settle")}>
              Settle Expenses
            </button>
          </>
        )}
      </div>
    </div>
  );
};

// ---------------------------------------------------------------- tab
const AdvancesTab = () => {
  const { formatCurrency, formatDate } = useLanguage();
  const { hasPermission } = useAuth();
  const canCreate = hasPermission("advance_create");
  const [status, setStatus] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [detailsId, setDetailsId] = useState(null);
  const { data: banksData } = useBankAccounts({ enabled: hasPermission("bank_account_read") });
  const banks = banksData?.bank_accounts || [];
  const { data, isLoading, error, refetch } = useAdvances({ status });
  const advances = data?.advances || [];

  return (
    <div className="space-y-4">
      <div className="card">
        <div className="card-body grid grid-cols-1 sm:grid-cols-4 gap-4 items-end">
          <Field label="Status">
            <select className="form-select" value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">All statuses</option>
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {s.replace(/_/g, " ")}
                </option>
              ))}
            </select>
          </Field>
          <div className="sm:col-span-3 flex justify-end">
            {canCreate && (
              <button className="btn-primary" onClick={() => setShowForm(true)}>
                <Plus className="h-4 w-4 mr-2" />
                New Advance
              </button>
            )}
          </div>
        </div>
      </div>

      {isLoading ? (
        <LoadingSpinner message="Loading advances..." />
      ) : error ? (
        <ErrorMessage message={error.message} onRetry={refetch} />
      ) : (
        <div className="card overflow-x-auto">
          <table className="table">
            <thead className="bg-gray-50 dark:bg-gray-700">
              <tr>
                <th className="table-header">Number</th>
                <th className="table-header">Employee</th>
                <th className="table-header">Purpose</th>
                <th className="table-header">Requested</th>
                <th className="table-header text-right">Amount</th>
                <th className="table-header text-right">Open</th>
                <th className="table-header">Status</th>
                <th className="table-header"></th>
              </tr>
            </thead>
            <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
              {advances.length === 0 ? (
                <EmptyRow colSpan={8}>No advances found</EmptyRow>
              ) : (
                advances.map((advance) => (
                  <tr key={advance.id} className="hover:bg-gray-50 dark:hover:bg-gray-700">
                    <td className="table-cell font-medium">{advance.advance_number}</td>
                    <td className="table-cell">{advance.employee_name}</td>
                    <td className="table-cell text-gray-500">{advance.purpose}</td>
                    <td className="table-cell">{formatDate(advance.request_date)}</td>
                    <td className="table-cell text-right">{formatCurrency(advance.amount, advance.currency_code)}</td>
                    <td className="table-cell text-right">
                      {formatCurrency(advance.open_amount, advance.currency_code)}
                    </td>
                    <td className="table-cell">
                      <DocStatusBadge status={advance.status} />
                    </td>
                    <td className="table-cell">
                      <button
                        className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400"
                        title="View"
                        onClick={() => setDetailsId(advance.id)}
                      >
                        <Eye className="h-4 w-4" />
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      )}

      <Modal isOpen={showForm} onClose={() => setShowForm(false)} title="New Staff Advance" size="lg">
        {showForm && <AdvanceForm banks={banks} onDone={() => setShowForm(false)} />}
      </Modal>
      <Modal isOpen={!!detailsId} onClose={() => setDetailsId(null)} title="Staff Advance" size="2xl">
        {detailsId && <AdvanceDetails advanceId={detailsId} onClose={() => setDetailsId(null)} />}
      </Modal>
    </div>
  );
};

export default AdvancesTab;

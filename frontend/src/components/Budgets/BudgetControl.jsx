// frontend/src/components/Budgets/BudgetControl.jsx
// Budget control on an APPROVED budget (G19): availability per line
// (budgeted, actual, committed by open purchase orders, available), transfers
// between lines, and revisions (proposed by one user, reviewed by another).
import { ArrowRightLeft, History, Plus, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { useAuth } from "../../contexts/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import { useAccounts } from "../../hooks/useApi/accounts";
import {
  useApproveBudgetRevision,
  useBudgetAvailability,
  useBudgetRevisions,
  useBudgetTransfer,
  useProposeBudgetRevision,
  useRejectBudgetRevision,
} from "../../hooks/useApi/budgets";
import { useCostCenters } from "../../hooks/useApi/other";
import { DocStatusBadge, EmptyRow, Field } from "../Treasury/shared";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";

const CONTROL_MODES = {
  off: "Budget control is off: spending is not checked.",
  warn: "Warn mode: spending beyond a budget line is allowed with a warning.",
  block: "Block mode: spending beyond a budget line is refused.",
};

const lineIdOf = (line) => line.budget_line_id ?? line.id;
const lineLabel = (line) =>
  line ? `${line.account_code} - ${line.account_name}${line.cost_center_name ? ` / ${line.cost_center_name}` : ""}` : "";

// ---------------------------------------------------------------- transfer
const TransferForm = ({ budgetId, lines, onDone }) => {
  const { formatCurrency } = useLanguage();
  const transfer = useBudgetTransfer();
  const [form, setForm] = useState({ from_line_id: "", to_line_id: "", amount: "", reason: "" });
  const set = (field) => (e) => setForm((prev) => ({ ...prev, [field]: e.target.value }));
  const source = lines.find((l) => String(lineIdOf(l)) === form.from_line_id);
  const tooMuch = source && Number(form.amount) > (source.available || 0) + 0.001;

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!form.from_line_id || !form.to_line_id || form.from_line_id === form.to_line_id) return;
    if (!(Number(form.amount) > 0) || !form.reason.trim()) return;
    try {
      await transfer.mutateAsync({
        id: budgetId,
        from_line_id: Number(form.from_line_id),
        to_line_id: Number(form.to_line_id),
        amount: Number(form.amount),
        reason: form.reason.trim(),
      });
      onDone();
    } catch {
      // 409 when the source line has no free budget; reported by the interceptor
    }
  };

  return (
    <form onSubmit={handleSubmit} className="rounded-lg border border-gray-200 dark:border-gray-700 p-4 space-y-3">
      <h5 className="text-sm font-medium">Transfer between lines</h5>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <Field label="From line *">
          <select className="form-select" value={form.from_line_id} onChange={set("from_line_id")} required>
            <option value="">Select line</option>
            {lines.map((l) => (
              <option key={lineIdOf(l)} value={lineIdOf(l)}>
                {lineLabel(l)} (free {formatCurrency(l.available || 0)})
              </option>
            ))}
          </select>
        </Field>
        <Field label="To line *">
          <select className="form-select" value={form.to_line_id} onChange={set("to_line_id")} required>
            <option value="">Select line</option>
            {lines
              .filter((l) => String(lineIdOf(l)) !== form.from_line_id)
              .map((l) => (
                <option key={lineIdOf(l)} value={lineIdOf(l)}>
                  {lineLabel(l)}
                </option>
              ))}
          </select>
        </Field>
        <Field label="Amount *">
          <input type="number" min="0.01" step="0.01" className="form-input" value={form.amount} onChange={set("amount")} required />
        </Field>
        <Field label="Reason *">
          <input className="form-input" value={form.reason} onChange={set("reason")} required />
        </Field>
      </div>
      {tooMuch && <p className="text-sm text-red-600">The source line has only {formatCurrency(source.available || 0)} free.</p>}
      <div className="flex justify-end space-x-3">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={transfer.isLoading}>
          Cancel
        </button>
        <button type="submit" className="btn-primary" disabled={transfer.isLoading || tooMuch}>
          {transfer.isLoading ? "Transferring..." : "Transfer"}
        </button>
      </div>
    </form>
  );
};

// ---------------------------------------------------------------- revision
const RevisionForm = ({ budgetId, lines, onDone }) => {
  const { hasPermission } = useAuth();
  const propose = useProposeBudgetRevision();
  const { data: accountsData } = useAccounts({ per_page: 1000 });
  const { data: costCentersData } = useCostCenters(
    { per_page: 100 },
    { enabled: hasPermission("cost_center_read") }
  );
  const accounts = (accountsData?.accounts || []).filter((a) => a.is_active && a.is_postable !== false);
  const costCenters = costCentersData?.cost_centers || [];
  const [amounts, setAmounts] = useState(() =>
    Object.fromEntries(lines.map((l) => [lineIdOf(l), String(l.budgeted ?? l.budgeted_amount ?? 0)]))
  );
  const [newLines, setNewLines] = useState([]);
  const [reason, setReason] = useState("");
  const [formError, setFormError] = useState("");

  const handleSubmit = async (e) => {
    e.preventDefault();
    setFormError("");
    if (!reason.trim()) return setFormError("A reason is required.");
    const changes = [];
    for (const line of lines) {
      const id = lineIdOf(line);
      const value = Number(amounts[id]);
      if (Number.isNaN(value) || value < 0) return setFormError(`Invalid amount for ${lineLabel(line)}.`);
      if (Math.round(value * 100) !== Math.round((line.budgeted ?? line.budgeted_amount ?? 0) * 100)) {
        changes.push({ line_id: id, budgeted_amount: value });
      }
    }
    for (const [index, line] of newLines.entries()) {
      if (!line.account_id || !(Number(line.budgeted_amount) > 0)) {
        return setFormError(`New line ${index + 1}: choose an account and a positive amount.`);
      }
      changes.push({
        account_id: Number(line.account_id),
        cost_center_id: line.cost_center_id ? Number(line.cost_center_id) : null,
        budgeted_amount: Number(line.budgeted_amount),
      });
    }
    if (!changes.length) return setFormError("Change at least one amount or add a line.");
    try {
      await propose.mutateAsync({ id: budgetId, reason: reason.trim(), lines: changes });
      onDone();
    } catch {
      // Reported by the api.js interceptor
    }
  };

  const setNew = (index, field, value) =>
    setNewLines((prev) => prev.map((l, i) => (i === index ? { ...l, [field]: value } : l)));

  return (
    <form onSubmit={handleSubmit} className="rounded-lg border border-gray-200 dark:border-gray-700 p-4 space-y-3">
      <h5 className="text-sm font-medium">Propose a revision</h5>
      <p className="text-xs text-gray-500">
        Another user with budget approval rights reviews it. A line cannot go below what is already spent or committed.
      </p>
      <div className="space-y-2">
        {lines.map((line) => (
          <div key={lineIdOf(line)} className="grid grid-cols-12 gap-2 items-center">
            <span className="col-span-8 text-sm">{lineLabel(line)}</span>
            <input
              type="number"
              min="0"
              step="0.01"
              className="form-input text-sm text-right col-span-4"
              value={amounts[lineIdOf(line)] ?? ""}
              onChange={(e) => setAmounts((prev) => ({ ...prev, [lineIdOf(line)]: e.target.value }))}
            />
          </div>
        ))}
        {newLines.map((line, index) => (
          <div key={index} className="grid grid-cols-12 gap-2 items-center">
            <select
              className="form-select text-sm col-span-5"
              value={line.account_id}
              onChange={(e) => setNew(index, "account_id", e.target.value)}
            >
              <option value="">Account</option>
              {accounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.code} - {a.name}
                </option>
              ))}
            </select>
            <select
              className="form-select text-sm col-span-3"
              value={line.cost_center_id}
              onChange={(e) => setNew(index, "cost_center_id", e.target.value)}
            >
              <option value="">No cost center</option>
              {costCenters.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
            <input
              type="number"
              min="0"
              step="0.01"
              className="form-input text-sm text-right col-span-3"
              value={line.budgeted_amount}
              onChange={(e) => setNew(index, "budgeted_amount", e.target.value)}
            />
            <button
              type="button"
              className="text-red-600 col-span-1"
              title="Remove"
              onClick={() => setNewLines((prev) => prev.filter((_, i) => i !== index))}
            >
              <Trash2 className="h-4 w-4" />
            </button>
          </div>
        ))}
        <button
          type="button"
          className="btn-secondary btn-sm"
          onClick={() => setNewLines((prev) => [...prev, { account_id: "", cost_center_id: "", budgeted_amount: "" }])}
        >
          <Plus className="h-4 w-4 mr-1" />
          New line
        </button>
      </div>
      <Field label="Reason *">
        <textarea className="form-textarea" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} required />
      </Field>
      {formError && <p className="text-sm text-red-600">{formError}</p>}
      <div className="flex justify-end space-x-3">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={propose.isLoading}>
          Cancel
        </button>
        <button type="submit" className="btn-primary" disabled={propose.isLoading}>
          {propose.isLoading ? "Submitting..." : "Submit Revision"}
        </button>
      </div>
    </form>
  );
};

const RevisionReview = ({ revision, onDone }) => {
  const approve = useApproveBudgetRevision();
  const reject = useRejectBudgetRevision();
  const [text, setText] = useState("");
  const busy = approve.isLoading || reject.isLoading;

  const act = async (kind) => {
    try {
      if (kind === "approve") {
        await approve.mutateAsync({ revisionId: revision.id, notes: text.trim() || undefined });
      } else {
        if (!text.trim()) return;
        await reject.mutateAsync({ revisionId: revision.id, reason: text.trim() });
      }
      onDone();
    } catch {
      // 403 for the proposer, 409 below spent/committed; reported by the interceptor
    }
  };

  return (
    <div className="mt-2 space-y-2">
      <textarea
        className="form-textarea text-sm"
        rows={2}
        placeholder="Notes (required to reject)"
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      <div className="flex justify-end gap-2">
        <button className="btn-secondary btn-sm" onClick={onDone} disabled={busy}>
          Cancel
        </button>
        <button className="btn-danger btn-sm" onClick={() => act("reject")} disabled={busy || !text.trim()}>
          Reject
        </button>
        <button className="btn-primary btn-sm" onClick={() => act("approve")} disabled={busy}>
          Approve &amp; Apply
        </button>
      </div>
    </div>
  );
};

// ---------------------------------------------------------------- section
const BudgetControl = ({ budget }) => {
  const { formatCurrency, formatDate } = useLanguage();
  const { user, hasPermission } = useAuth();
  const canApprove = hasPermission("budget_approve");
  const canUpdate = hasPermission("budget_update");
  const { data: availability, isLoading, error, refetch } = useBudgetAvailability(budget.id);
  const { data: history } = useBudgetRevisions(budget.id);
  const [panel, setPanel] = useState(null); // null | "transfer" | "revision"
  const [reviewing, setReviewing] = useState(null);

  const lines = useMemo(() => availability?.lines || [], [availability]);
  const byId = useMemo(() => Object.fromEntries(lines.map((l) => [lineIdOf(l), l])), [lines]);
  const revisions = history?.revisions || [];
  const transfers = history?.transfers || [];
  const pending = revisions.find((r) => r.status === "submitted");

  if (isLoading) return <LoadingSpinner message="Loading budget availability..." />;
  if (error) return <ErrorMessage message={error.message} onRetry={refetch} />;

  const totals = availability.totals || {};

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h4 className="text-sm font-medium text-gray-900 dark:text-white">
            Budget control (version {availability.version ?? budget.version ?? 1})
          </h4>
          <p className="text-xs text-gray-500">{CONTROL_MODES[availability.control_mode] || ""}</p>
        </div>
        <div className="flex gap-2">
          {canApprove && lines.length > 1 && (
            <button className="btn-secondary btn-sm" onClick={() => setPanel(panel === "transfer" ? null : "transfer")}>
              <ArrowRightLeft className="h-4 w-4 mr-1" />
              Transfer
            </button>
          )}
          {canUpdate && !pending && (
            <button className="btn-secondary btn-sm" onClick={() => setPanel(panel === "revision" ? null : "revision")}>
              <History className="h-4 w-4 mr-1" />
              Propose Revision
            </button>
          )}
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="table">
          <thead className="bg-gray-50 dark:bg-gray-700">
            <tr>
              <th className="table-header">Line</th>
              <th className="table-header text-right">Budgeted</th>
              <th className="table-header text-right">Actual</th>
              <th className="table-header text-right">Committed</th>
              <th className="table-header text-right">Available</th>
            </tr>
          </thead>
          <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
            {lines.length === 0 ? (
              <EmptyRow colSpan={5}>This budget has no lines to control</EmptyRow>
            ) : (
              lines.map((line) => (
                <tr key={lineIdOf(line)}>
                  <td className="table-cell">{lineLabel(line)}</td>
                  <td className="table-cell text-right">{formatCurrency(line.budgeted || 0)}</td>
                  <td className="table-cell text-right">{formatCurrency(line.actual || 0)}</td>
                  <td className="table-cell text-right">{formatCurrency(line.committed || 0)}</td>
                  <td className={`table-cell text-right font-medium ${line.available < 0 ? "text-red-600" : "text-green-700"}`}>
                    {formatCurrency(line.available || 0)}
                  </td>
                </tr>
              ))
            )}
          </tbody>
          {lines.length > 0 && (
            <tfoot className="bg-gray-50 dark:bg-gray-700 font-medium">
              <tr>
                <td className="table-cell">Total</td>
                <td className="table-cell text-right">{formatCurrency(totals.budgeted || 0)}</td>
                <td className="table-cell text-right">{formatCurrency(totals.actual || 0)}</td>
                <td className="table-cell text-right">{formatCurrency(totals.committed || 0)}</td>
                <td className="table-cell text-right">{formatCurrency(totals.available || 0)}</td>
              </tr>
            </tfoot>
          )}
        </table>
      </div>

      {panel === "transfer" && <TransferForm budgetId={budget.id} lines={lines} onDone={() => setPanel(null)} />}
      {panel === "revision" && <RevisionForm budgetId={budget.id} lines={lines} onDone={() => setPanel(null)} />}

      <div>
        <h5 className="text-sm font-medium text-gray-900 dark:text-white mb-2">Revisions</h5>
        {revisions.length === 0 ? (
          <p className="text-sm text-gray-500">No revisions yet.</p>
        ) : (
          <ul className="divide-y divide-gray-200 dark:divide-gray-700">
            {revisions.map((revision) => {
              const ownRevision = user?.id != null && revision.created_by === user.id;
              return (
                <li key={revision.id} className="py-3 text-sm">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="flex items-center gap-2">
                      <span className="font-medium">Version {revision.version}</span>
                      <DocStatusBadge status={revision.status} />
                      <span className="text-xs text-gray-500">{formatDate(revision.created_at)}</span>
                    </span>
                    {revision.status === "submitted" && canApprove && !ownRevision && reviewing !== revision.id && (
                      <button className="btn-secondary btn-sm" onClick={() => setReviewing(revision.id)}>
                        Review
                      </button>
                    )}
                    {revision.status === "submitted" && ownRevision && (
                      <span className="text-xs text-gray-500">Waiting for another reviewer</span>
                    )}
                  </div>
                  <p className="text-gray-600 dark:text-gray-400 mt-1">{revision.reason}</p>
                  <ul className="mt-1 text-xs text-gray-500 list-disc pl-5">
                    {(revision.changes || []).map((change, index) => (
                      <li key={index}>
                        {change.line_id
                          ? lineLabel(byId[change.line_id]) || `Line ${change.line_id}`
                          : `New line (account ${change.account_id})`}
                        : {formatCurrency(Number(change.budgeted_amount) || 0)}
                      </li>
                    ))}
                  </ul>
                  {revision.review_notes && (
                    <p className="text-xs text-gray-500 mt-1">Review notes: {revision.review_notes}</p>
                  )}
                  {reviewing === revision.id && (
                    <RevisionReview revision={revision} onDone={() => setReviewing(null)} />
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>

      {transfers.length > 0 && (
        <div>
          <h5 className="text-sm font-medium text-gray-900 dark:text-white mb-2">Transfers</h5>
          <ul className="divide-y divide-gray-200 dark:divide-gray-700 text-sm">
            {transfers.map((transfer) => (
              <li key={transfer.id} className="py-2">
                <span className="font-medium">{formatCurrency(transfer.amount || 0)}</span>{" "}
                from {lineLabel(byId[transfer.from_line_id]) || `line ${transfer.from_line_id}`} to{" "}
                {lineLabel(byId[transfer.to_line_id]) || `line ${transfer.to_line_id}`}
                <span className="text-xs text-gray-500"> · {formatDate(transfer.created_at)} · {transfer.reason}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
};

export default BudgetControl;

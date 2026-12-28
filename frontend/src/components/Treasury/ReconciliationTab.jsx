// frontend/src/components/Treasury/ReconciliationTab.jsx
// Bank statement import (CSV), automatic and manual matching of statement
// lines with ledger lines of the bank's account, and the reconciliation as
// of a date:
//   adjusted statement = statement balance + ledger items not on the statement
//   adjusted ledger    = ledger balance + statement items not in the ledger
import { CheckCircle, Link2, Unlink, Upload, Wand2, XCircle } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useAuth } from "../../contexts/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import {
  useAutoMatchStatement,
  useBankAccounts,
  useBankReconciliation,
  useBankStatement,
  useBankStatements,
  useImportStatement,
  useMatchStatementLine,
  useUnmatchStatementLine,
} from "../../hooks/useApi/treasury";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";
import Modal from "../UI/Modal";
import { EmptyRow, Field, todayIso } from "./shared";

const cents = (value) => Math.round(Number(value || 0) * 100);

// ---------------------------------------------------------------- import
const ImportStatementForm = ({ bank, onDone }) => {
  const importStatement = useImportStatement();
  const fileInput = useRef(null);
  const [form, setForm] = useState({
    statement_date: todayIso(),
    opening_balance: "",
    closing_balance: "",
  });
  const [file, setFile] = useState(null);
  const [formError, setFormError] = useState("");
  const set = (field) => (e) => setForm((prev) => ({ ...prev, [field]: e.target.value }));

  const handleSubmit = async (e) => {
    e.preventDefault();
    setFormError("");
    if (!file) return setFormError("Choose the CSV file of the statement.");
    if (form.closing_balance === "") return setFormError("Enter the closing balance of the statement.");
    const data = new FormData();
    data.append("file", file);
    data.append("statement_date", form.statement_date);
    data.append("opening_balance", form.opening_balance || "0");
    data.append("closing_balance", form.closing_balance);
    try {
      await importStatement.mutateAsync({ bankId: bank.id, data });
      onDone();
    } catch {
      // Reported by the api.js interceptor (e.g. balances do not add up)
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <p className="text-sm text-gray-600 dark:text-gray-400">
        UTF-8 CSV with a header row and the columns <code>date</code> (YYYY-MM-DD),{" "}
        <code>description</code>, <code>reference</code> and either <code>amount</code> (money
        in positive) or <code>debit</code>/<code>credit</code>. The opening balance plus the lines
        must equal the closing balance.
      </p>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <Field label="Statement date *">
          <input type="date" className="form-input" value={form.statement_date} onChange={set("statement_date")} required />
        </Field>
        <Field label={`Opening balance (${bank.currency_code})`}>
          <input type="number" step="0.01" className="form-input" value={form.opening_balance} onChange={set("opening_balance")} placeholder="0.00" />
        </Field>
        <Field label={`Closing balance (${bank.currency_code}) *`}>
          <input type="number" step="0.01" className="form-input" value={form.closing_balance} onChange={set("closing_balance")} required />
        </Field>
        <Field label="CSV file *" className="md:col-span-3">
          <input
            ref={fileInput}
            type="file"
            accept=".csv,text/csv"
            onChange={(e) => setFile(e.target.files?.[0] || null)}
            className="block w-full text-sm text-gray-700 dark:text-gray-300"
          />
        </Field>
      </div>
      {formError && <p className="text-sm text-red-600">{formError}</p>}
      <div className="flex justify-end space-x-3 pt-4 border-t border-gray-200 dark:border-gray-700">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={importStatement.isLoading}>
          Cancel
        </button>
        <button type="submit" className="btn-primary" disabled={importStatement.isLoading}>
          <Upload className="h-4 w-4 mr-2" />
          {importStatement.isLoading ? "Importing..." : "Import Statement"}
        </button>
      </div>
    </form>
  );
};

// ---------------------------------------------------------------- statement lines
const StatementDetails = ({ statementId, currency, canReconcile }) => {
  const { formatCurrency, formatDate } = useLanguage();
  const { data: statement, isLoading, error, refetch } = useBankStatement(statementId);
  const unmatch = useUnmatchStatementLine();

  if (isLoading) return <LoadingSpinner message="Loading statement..." />;
  if (error) return <ErrorMessage message={error.message} onRetry={refetch} />;

  const lines = statement.lines || [];
  return (
    <div className="space-y-3">
      <p className="text-sm text-gray-600 dark:text-gray-400">
        {formatDate(statement.statement_date)} · opening {formatCurrency(statement.opening_balance, currency)} ·
        closing {formatCurrency(statement.closing_balance, currency)} · {statement.matched_count} of{" "}
        {statement.line_count} lines matched
        {statement.filename ? ` · ${statement.filename}` : ""}
      </p>
      <div className="overflow-x-auto">
        <table className="table">
          <thead className="bg-gray-50 dark:bg-gray-700">
            <tr>
              <th className="table-header">Date</th>
              <th className="table-header">Description</th>
              <th className="table-header">Reference</th>
              <th className="table-header text-right">Amount</th>
              <th className="table-header">Matched</th>
            </tr>
          </thead>
          <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
            {lines.length === 0 ? (
              <EmptyRow colSpan={5}>The statement has no lines</EmptyRow>
            ) : (
              lines.map((line) => (
                <tr key={line.id}>
                  <td className="table-cell">{formatDate(line.transaction_date)}</td>
                  <td className="table-cell">{line.description || "-"}</td>
                  <td className="table-cell text-gray-500">{line.reference || "-"}</td>
                  <td className={`table-cell text-right ${line.amount < 0 ? "text-red-600" : "text-green-700"}`}>
                    {formatCurrency(line.amount, currency)}
                  </td>
                  <td className="table-cell">
                    {line.matched_line_id ? (
                      <span className="inline-flex items-center gap-2">
                        <span className="badge badge-success">Matched</span>
                        {canReconcile && (
                          <button
                            className="text-gray-500 hover:text-red-600"
                            title="Remove match"
                            disabled={unmatch.isLoading}
                            onClick={() => unmatch.mutate(line.id)}
                          >
                            <Unlink className="h-4 w-4" />
                          </button>
                        )}
                      </span>
                    ) : (
                      <span className="badge badge-warning">Unmatched</span>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
};

// ---------------------------------------------------------------- reconciliation
const UnmatchedLineRow = ({ line, candidates, currency, canReconcile }) => {
  const { formatCurrency, formatDate } = useLanguage();
  const match = useMatchStatementLine();
  const sameAmount = candidates.filter((item) => cents(item.amount) === cents(line.amount));
  const [choice, setChoice] = useState("");

  useEffect(() => {
    if (sameAmount.length === 1) setChoice(String(sameAmount[0].journal_entry_line_id));
    // Only when the number of candidates changes: depending on sameAmount (a new array every
    // render) would overwrite the user's own choice on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sameAmount.length]);

  return (
    <tr>
      <td className="table-cell">{formatDate(line.transaction_date)}</td>
      <td className="table-cell">
        {line.description || "-"}
        {line.reference && <div className="text-xs text-gray-500">{line.reference}</div>}
      </td>
      <td className="table-cell text-right">{formatCurrency(line.amount, currency)}</td>
      <td className="table-cell">
        {!canReconcile ? (
          <span className="text-xs text-gray-500">-</span>
        ) : sameAmount.length === 0 ? (
          <span className="text-xs text-gray-500">
            No ledger item with this amount; record it with a voucher (fees, interest)
          </span>
        ) : (
          <div className="flex items-center gap-2">
            <select className="form-select text-sm" value={choice} onChange={(e) => setChoice(e.target.value)}>
              <option value="">Choose ledger item</option>
              {sameAmount.map((item) => (
                <option key={item.journal_entry_line_id} value={item.journal_entry_line_id}>
                  {item.entry_number} · {formatDate(item.entry_date)} · {item.description || ""}
                </option>
              ))}
            </select>
            <button
              className="btn-secondary btn-sm"
              disabled={!choice || match.isLoading}
              onClick={() =>
                match.mutate({ lineId: line.id, journalEntryLineId: Number(choice) })
              }
            >
              <Link2 className="h-4 w-4 mr-1" />
              Match
            </button>
          </div>
        )}
      </td>
    </tr>
  );
};

const ReconciliationSummary = ({ bank, asOfDate, canReconcile }) => {
  const { formatCurrency, formatDate } = useLanguage();
  const { data, isLoading, error, refetch } = useBankReconciliation(bank.id, { as_of_date: asOfDate });
  const currency = bank.currency_code;
  const money = (value) => (value === null || value === undefined ? "-" : formatCurrency(value, currency));

  if (isLoading) return <LoadingSpinner message="Reconciling..." />;
  if (error) return <ErrorMessage message={error.message} onRetry={refetch} />;

  const outstanding = data.outstanding_ledger_items || [];
  const unmatched = data.unmatched_statement_lines || [];

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4">
        {[
          ["Ledger balance", money(data.ledger_balance)],
          ["Statement balance", data.statement ? money(data.statement_balance) : "No statement"],
          ["Adjusted statement", money(data.adjusted_statement_balance)],
          ["Adjusted ledger", money(data.adjusted_ledger_balance)],
          ["Difference", money(data.difference)],
        ].map(([label, value]) => (
          <div key={label} className="rounded-lg bg-gray-50 dark:bg-gray-700/50 p-3">
            <div className="text-xs text-gray-500">{label}</div>
            <div className="text-sm font-semibold text-gray-900 dark:text-white">{value}</div>
          </div>
        ))}
        <div className="rounded-lg bg-gray-50 dark:bg-gray-700/50 p-3 flex items-center">
          {data.reconciled ? (
            <span className="text-green-700 dark:text-green-400 flex items-center text-sm font-medium">
              <CheckCircle className="h-5 w-5 mr-1" /> Reconciled
            </span>
          ) : (
            <span className="text-red-700 dark:text-red-400 flex items-center text-sm font-medium">
              <XCircle className="h-5 w-5 mr-1" /> {data.statement ? "Not reconciled" : "No statement yet"}
            </span>
          )}
        </div>
      </div>
      {data.statement && (
        <p className="text-xs text-gray-500">
          Latest statement on or before {formatDate(data.as_of_date)}: {formatDate(data.statement.statement_date)}
        </p>
      )}

      <div>
        <h4 className="text-sm font-medium text-gray-900 dark:text-white mb-2">
          Statement lines not in the ledger ({unmatched.length})
        </h4>
        <div className="overflow-x-auto">
          <table className="table">
            <thead className="bg-gray-50 dark:bg-gray-700">
              <tr>
                <th className="table-header">Date</th>
                <th className="table-header">Description</th>
                <th className="table-header text-right">Amount</th>
                <th className="table-header">Match with a ledger item</th>
              </tr>
            </thead>
            <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
              {unmatched.length === 0 ? (
                <EmptyRow colSpan={4}>Every statement line is matched</EmptyRow>
              ) : (
                unmatched.map((line) => (
                  <UnmatchedLineRow
                    key={line.id}
                    line={line}
                    candidates={outstanding}
                    currency={currency}
                    canReconcile={canReconcile}
                  />
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      <div>
        <h4 className="text-sm font-medium text-gray-900 dark:text-white mb-2">
          Ledger items not on a statement ({outstanding.length})
        </h4>
        <div className="overflow-x-auto">
          <table className="table">
            <thead className="bg-gray-50 dark:bg-gray-700">
              <tr>
                <th className="table-header">Entry</th>
                <th className="table-header">Date</th>
                <th className="table-header">Description</th>
                <th className="table-header text-right">Amount</th>
              </tr>
            </thead>
            <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
              {outstanding.length === 0 ? (
                <EmptyRow colSpan={4}>No outstanding ledger items</EmptyRow>
              ) : (
                outstanding.map((item) => (
                  <tr key={item.journal_entry_line_id}>
                    <td className="table-cell font-medium">{item.entry_number}</td>
                    <td className="table-cell">{formatDate(item.entry_date)}</td>
                    <td className="table-cell">{item.description || "-"}</td>
                    <td className="table-cell text-right">{formatCurrency(item.amount, currency)}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};

// ---------------------------------------------------------------- tab
const ReconciliationTab = () => {
  const { formatCurrency, formatDate } = useLanguage();
  const { hasPermission } = useAuth();
  const canReconcile = hasPermission("bank_reconcile");
  const { data: banksData, isLoading, error, refetch } = useBankAccounts();
  const banks = useMemo(() => banksData?.bank_accounts || [], [banksData]);
  const [bankId, setBankId] = useState("");
  const [asOfDate, setAsOfDate] = useState(todayIso());
  const [statementId, setStatementId] = useState(null);
  const [showImport, setShowImport] = useState(false);
  const autoMatch = useAutoMatchStatement();

  useEffect(() => {
    if (!bankId && banks.length) setBankId(String(banks[0].id));
  }, [bankId, banks]);

  const bank = banks.find((b) => String(b.id) === String(bankId));
  const { data: statementsData, isLoading: statementsLoading } = useBankStatements(bank?.id);
  const statements = statementsData?.statements || [];

  if (isLoading) return <LoadingSpinner message="Loading bank accounts..." />;
  if (error) return <ErrorMessage message={error.message} onRetry={refetch} />;
  if (!banks.length) {
    return (
      <div className="card card-body text-center text-sm text-gray-500">
        No bank accounts yet. Create one in the Bank Accounts tab to import statements.
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="card">
        <div className="card-body grid grid-cols-1 sm:grid-cols-4 gap-4 items-end">
          <Field label="Bank account">
            <select
              className="form-select"
              value={bankId}
              onChange={(e) => {
                setBankId(e.target.value);
                setStatementId(null);
              }}
            >
              {banks.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name} ({b.currency_code})
                </option>
              ))}
            </select>
          </Field>
          <Field label="Reconcile as of">
            <input type="date" className="form-input" value={asOfDate} onChange={(e) => setAsOfDate(e.target.value)} />
          </Field>
          <div className="sm:col-span-2 flex justify-end">
            {canReconcile && bank && (
              <button className="btn-primary" onClick={() => setShowImport(true)}>
                <Upload className="h-4 w-4 mr-2" />
                Import Statement (CSV)
              </button>
            )}
          </div>
        </div>
      </div>

      {bank && (
        <>
          <div className="card">
            <div className="card-header">
              <h3 className="text-base font-medium text-gray-900 dark:text-white">Statements</h3>
            </div>
            {statementsLoading ? (
              <LoadingSpinner message="Loading statements..." />
            ) : (
              <div className="overflow-x-auto">
                <table className="table">
                  <thead className="bg-gray-50 dark:bg-gray-700">
                    <tr>
                      <th className="table-header">Date</th>
                      <th className="table-header text-right">Opening</th>
                      <th className="table-header text-right">Closing</th>
                      <th className="table-header">Matched</th>
                      <th className="table-header">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
                    {statements.length === 0 ? (
                      <EmptyRow colSpan={5}>No statements imported for this account</EmptyRow>
                    ) : (
                      statements.map((statement) => (
                        <tr key={statement.id}>
                          <td className="table-cell">{formatDate(statement.statement_date)}</td>
                          <td className="table-cell text-right">
                            {formatCurrency(statement.opening_balance, bank.currency_code)}
                          </td>
                          <td className="table-cell text-right">
                            {formatCurrency(statement.closing_balance, bank.currency_code)}
                          </td>
                          <td className="table-cell">
                            {statement.matched_count} / {statement.line_count}
                          </td>
                          <td className="table-cell">
                            <div className="flex items-center gap-2">
                              <button className="btn-secondary btn-sm" onClick={() => setStatementId(statement.id)}>
                                Lines
                              </button>
                              {canReconcile && statement.matched_count < statement.line_count && (
                                <button
                                  className="btn-secondary btn-sm"
                                  disabled={autoMatch.isLoading}
                                  onClick={() => autoMatch.mutate(statement.id)}
                                  title="Match lines with ledger items of the same amount within 5 days"
                                >
                                  <Wand2 className="h-4 w-4 mr-1" />
                                  Auto-match
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="card">
            <div className="card-header">
              <h3 className="text-base font-medium text-gray-900 dark:text-white">
                Reconciliation of {bank.name}
              </h3>
            </div>
            <div className="card-body">
              <ReconciliationSummary bank={bank} asOfDate={asOfDate} canReconcile={canReconcile} />
            </div>
          </div>
        </>
      )}

      <Modal isOpen={showImport} onClose={() => setShowImport(false)} title={`Import statement - ${bank?.name || ""}`} size="lg">
        {showImport && bank && <ImportStatementForm bank={bank} onDone={() => setShowImport(false)} />}
      </Modal>
      <Modal isOpen={!!statementId} onClose={() => setStatementId(null)} title="Statement lines" size="xl">
        {statementId && bank && (
          <StatementDetails statementId={statementId} currency={bank.currency_code} canReconcile={canReconcile} />
        )}
      </Modal>
    </div>
  );
};

export default ReconciliationTab;

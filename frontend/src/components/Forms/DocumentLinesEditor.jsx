// frontend/src/components/Forms/DocumentLinesEditor.jsx
// Single-amount lines of a supplier invoice, voucher or advance settlement:
// [{ account_id, amount, description, ...dimensions }] (controlled).
import { ChevronDown, ChevronRight, Plus, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { useLanguage } from "../../contexts/LanguageContext";
import { useAccounts } from "../../hooks/useApi/accounts";
import LineDimensions, {
  dimensionPayload,
  emptyDimensions,
  hasDimensions,
  useDimensionOptions,
} from "./LineDimensions";

export const emptyDocumentLine = () => ({
  account_id: "",
  amount: "",
  description: "",
  ...emptyDimensions(),
});

export const documentLinesTotal = (lines) =>
  Math.round(
    lines.reduce((sum, line) => sum + (Number(line.amount) || 0), 0) * 100
  ) / 100;

/**
 * Validate and convert the editor lines to the API payload.
 * Returns { lines } or { error }. Completely empty lines are skipped.
 */
export const documentLinesPayload = (lines) => {
  const result = [];
  for (const [index, line] of lines.entries()) {
    const amount = Math.round((Number(line.amount) || 0) * 100) / 100;
    if (!line.account_id && !amount && !line.description) continue;
    if (!line.account_id || amount <= 0) {
      return { error: `Line ${index + 1}: select an account and enter a positive amount.` };
    }
    result.push({
      account_id: Number(line.account_id),
      amount,
      description: line.description?.trim() || null,
      ...dimensionPayload(line),
    });
  }
  if (!result.length) return { error: "Add at least one line with an account and an amount." };
  return { lines: result };
};

/**
 * onChange must be a React state setter (it receives updater functions).
 * accountFilter(account) limits the selectable accounts (e.g. expense/asset
 * for invoices). currency: code used to show the total.
 */
const DocumentLinesEditor = ({
  lines,
  onChange,
  accountFilter,
  disabled = false,
  currency,
  accountHint,
}) => {
  const { formatCurrency } = useLanguage();
  const { data: accountsData } = useAccounts({ per_page: 1000 });
  const options = useDimensionOptions();
  const [open, setOpen] = useState(() => new Set());

  const accounts = useMemo(
    () =>
      (accountsData?.accounts || []).filter(
        (account) =>
          account.is_active &&
          account.is_postable !== false &&
          (!accountFilter || accountFilter(account))
      ),
    [accountsData, accountFilter]
  );

  const update = (index, field, value) =>
    onChange((prev) => prev.map((line, i) => (i === index ? { ...line, [field]: value } : line)));

  const toggle = (index) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(index)) next.delete(index);
      else next.add(index);
      return next;
    });

  const total = documentLinesTotal(lines);

  return (
    <div className="rounded-lg border border-gray-200 dark:border-gray-700">
      <div className="flex items-center justify-between px-4 py-2 bg-gray-50 dark:bg-gray-700/50 border-b border-gray-200 dark:border-gray-700">
        <h4 className="text-sm font-medium text-gray-900 dark:text-white">Lines</h4>
        <button
          type="button"
          className="btn-secondary btn-sm"
          disabled={disabled}
          onClick={() => onChange((prev) => [...prev, emptyDocumentLine()])}
        >
          <Plus className="h-4 w-4 mr-1" />
          Add Line
        </button>
      </div>
      <div className="divide-y divide-gray-200 dark:divide-gray-700">
        {lines.map((line, index) => {
          const expanded = open.has(index) || hasDimensions(line);
          return (
            <div key={index} className="p-3 space-y-2">
              <div className="grid grid-cols-12 gap-2 items-start">
                <div className="col-span-12 md:col-span-5">
                  <select
                    className="form-select text-sm"
                    value={line.account_id}
                    disabled={disabled}
                    onChange={(e) => update(index, "account_id", e.target.value)}
                  >
                    <option value="">Select account</option>
                    {accounts.map((account) => (
                      <option key={account.id} value={account.id}>
                        {account.code} - {account.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="col-span-12 md:col-span-4">
                  <input
                    type="text"
                    className="form-input text-sm"
                    placeholder="Line description"
                    value={line.description}
                    disabled={disabled}
                    onChange={(e) => update(index, "description", e.target.value)}
                  />
                </div>
                <div className="col-span-9 md:col-span-2">
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    className="form-input text-sm text-right"
                    placeholder="0.00"
                    value={line.amount}
                    disabled={disabled}
                    onChange={(e) => update(index, "amount", e.target.value)}
                  />
                </div>
                <div className="col-span-3 md:col-span-1 flex justify-end">
                  {lines.length > 1 && (
                    <button
                      type="button"
                      className="text-red-600 hover:text-red-800 p-2"
                      title="Remove line"
                      disabled={disabled}
                      onClick={() => onChange((prev) => prev.filter((_, i) => i !== index))}
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  )}
                </div>
              </div>
              <button
                type="button"
                className="text-xs text-indigo-600 dark:text-indigo-400 flex items-center"
                onClick={() => toggle(index)}
              >
                {expanded ? <ChevronDown className="h-3 w-3 mr-1" /> : <ChevronRight className="h-3 w-3 mr-1" />}
                Project, grant, activity and budget line
              </button>
              {expanded && (
                <LineDimensions
                  value={line}
                  options={options}
                  disabled={disabled}
                  onChange={(field, value) => update(index, field, value)}
                />
              )}
            </div>
          );
        })}
      </div>
      <div className="flex items-center justify-between px-4 py-2 bg-gray-50 dark:bg-gray-700/50 border-t border-gray-200 dark:border-gray-700 text-sm">
        <span className="text-xs text-gray-500">{accountHint}</span>
        <span className="font-medium text-gray-900 dark:text-white">
          Total: {formatCurrency(total, currency || undefined)}
        </span>
      </div>
    </div>
  );
};

export default DocumentLinesEditor;

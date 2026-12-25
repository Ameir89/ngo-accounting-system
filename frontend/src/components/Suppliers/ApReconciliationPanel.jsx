// frontend/src/components/Suppliers/ApReconciliationPanel.jsx
// Accounts payable in the ledger vs the open supplier invoice balances
// (GET /suppliers/reconciliation/ap).
import { CheckCircle, XCircle } from "lucide-react";
import { useState } from "react";
import { useLanguage } from "../../contexts/LanguageContext";
import { useApReconciliation } from "../../hooks/useApi/documents";
import { EmptyRow, Field, todayIso } from "../Treasury/shared";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";

const ApReconciliationPanel = () => {
  const { formatCurrency } = useLanguage();
  const [asOfDate, setAsOfDate] = useState(todayIso());
  const { data, isLoading, error, refetch } = useApReconciliation({ as_of_date: asOfDate });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <Field label="As of">
          <input type="date" className="form-input" value={asOfDate} onChange={(e) => setAsOfDate(e.target.value)} />
        </Field>
        {data && (
          <span
            className={`flex items-center text-sm font-medium ${
              data.reconciled ? "text-green-700 dark:text-green-400" : "text-red-700 dark:text-red-400"
            }`}
          >
            {data.reconciled ? <CheckCircle className="h-5 w-5 mr-1" /> : <XCircle className="h-5 w-5 mr-1" />}
            {data.reconciled ? "Reconciled" : "Not reconciled"}
          </span>
        )}
      </div>

      {isLoading ? (
        <LoadingSpinner message="Reconciling accounts payable..." />
      ) : error ? (
        <ErrorMessage message={error.message} onRetry={refetch} />
      ) : (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            {[
              [`Ledger balance${data.ap_account ? ` (${data.ap_account.code} ${data.ap_account.name})` : ""}`, data.ledger_balance],
              ["Open invoices", data.open_invoices_balance],
              ["Difference", data.difference],
            ].map(([label, value]) => (
              <div key={label} className="rounded-lg bg-gray-50 dark:bg-gray-700/50 p-3">
                <div className="text-xs text-gray-500">{label}</div>
                <div className="text-lg font-semibold text-gray-900 dark:text-white">{formatCurrency(value || 0)}</div>
              </div>
            ))}
          </div>

          <div className="overflow-x-auto">
            <table className="table">
              <thead className="bg-gray-50 dark:bg-gray-700">
                <tr>
                  <th className="table-header">Supplier</th>
                  <th className="table-header text-right">Open invoices</th>
                  <th className="table-header text-right">Open balance</th>
                </tr>
              </thead>
              <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
                {(data.by_supplier || []).length === 0 ? (
                  <EmptyRow colSpan={3}>No open supplier balances</EmptyRow>
                ) : (
                  data.by_supplier.map((row) => (
                    <tr key={row.supplier_id || row.supplier_name}>
                      <td className="table-cell">{row.supplier_name}</td>
                      <td className="table-cell text-right">{row.open_invoices}</td>
                      <td className="table-cell text-right">{formatCurrency(row.open_balance || 0)}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          {(data.unposted_legacy_invoices || []).length > 0 && (
            <div className="rounded-md border border-yellow-300 bg-yellow-50 p-3 text-sm text-yellow-800 dark:border-yellow-700 dark:bg-yellow-900/20 dark:text-yellow-300">
              <p className="font-medium mb-1">
                Invoices recorded before AP posting existed (not in the ledger):
              </p>
              <ul className="list-disc pl-5">
                {data.unposted_legacy_invoices.map((invoice) => (
                  <li key={`${invoice.supplier_name}-${invoice.invoice_number}`}>
                    {invoice.supplier_name} {invoice.invoice_number}: {formatCurrency(invoice.outstanding || 0)}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </div>
  );
};

export default ApReconciliationPanel;

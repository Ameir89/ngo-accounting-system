// frontend/src/components/Treasury/BankAccountsTab.jsx
// Bank and cash accounts: each is tied to one postable asset ledger account.
import { Edit, Plus } from "lucide-react";
import { useMemo, useState } from "react";
import { useAuth } from "../../contexts/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import { useAccounts } from "../../hooks/useApi/accounts";
import { useCurrencies } from "../../hooks/useApi/other";
import {
  useBankAccounts,
  useCreateBankAccount,
  useUpdateBankAccount,
} from "../../hooks/useApi/treasury";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";
import Modal from "../UI/Modal";
import { EmptyRow, Field } from "./shared";

const BankAccountForm = ({ editData, banks, onDone }) => {
  const { hasPermission } = useAuth();
  const { data: accountsData } = useAccounts({ per_page: 1000 });
  const { data: currenciesData } = useCurrencies(
    { is_active: true, per_page: 100 },
    { enabled: hasPermission("currency_read") }
  );
  const createBank = useCreateBankAccount();
  const updateBank = useUpdateBankAccount();
  const [form, setForm] = useState({
    name: editData?.name || "",
    account_id: editData?.account_id ? String(editData.account_id) : "",
    bank_name: editData?.bank_name || "",
    account_number: editData?.account_number || "",
    currency_id: editData?.currency_id ? String(editData.currency_id) : "",
    is_active: editData ? editData.is_active !== false : true,
  });
  const set = (field) => (e) => setForm((prev) => ({ ...prev, [field]: e.target.value }));

  // Postable asset accounts not already used by another bank account
  const usedAccounts = useMemo(
    () => new Set(banks.filter((b) => b.id !== editData?.id).map((b) => b.account_id)),
    [banks, editData]
  );
  const assetAccounts = (accountsData?.accounts || []).filter(
    (a) =>
      a.account_type === "asset" &&
      a.is_active &&
      a.is_postable !== false &&
      !usedAccounts.has(a.id)
  );
  const currencies = currenciesData?.currencies || [];
  const busy = createBank.isLoading || updateBank.isLoading;

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!form.name.trim()) return;
    try {
      if (editData) {
        await updateBank.mutateAsync({
          id: editData.id,
          data: {
            name: form.name.trim(),
            bank_name: form.bank_name.trim() || null,
            account_number: form.account_number.trim() || null,
            is_active: form.is_active,
          },
        });
      } else {
        if (!form.account_id) return;
        const payload = {
          name: form.name.trim(),
          account_id: Number(form.account_id),
          bank_name: form.bank_name.trim() || null,
          account_number: form.account_number.trim() || null,
        };
        if (form.currency_id) payload.currency_id = Number(form.currency_id);
        await createBank.mutateAsync(payload);
      }
      onDone();
    } catch {
      // Reported by the api.js interceptor
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <Field label="Name *">
          <input className="form-input" value={form.name} onChange={set("name")} required />
        </Field>
        <Field
          label="Ledger account *"
          hint={editData ? "The ledger account cannot be changed." : "A postable asset (cash or bank) account."}
        >
          <select
            className="form-select"
            value={form.account_id}
            onChange={set("account_id")}
            disabled={!!editData}
            required={!editData}
          >
            <option value="">Select account</option>
            {editData && (
              <option value={editData.account_id}>
                {editData.account_code} - {editData.account_name}
              </option>
            )}
            {!editData &&
              assetAccounts.map((account) => (
                <option key={account.id} value={account.id}>
                  {account.code} - {account.name}
                </option>
              ))}
          </select>
        </Field>
        <Field label="Bank name">
          <input className="form-input" value={form.bank_name} onChange={set("bank_name")} />
        </Field>
        <Field label="Account number">
          <input className="form-input" value={form.account_number} onChange={set("account_number")} />
        </Field>
        <Field label="Currency" hint={editData ? "The currency cannot be changed." : "Blank = base currency."}>
          <select
            className="form-select"
            value={form.currency_id}
            onChange={set("currency_id")}
            disabled={!!editData}
          >
            <option value="">{editData ? editData.currency_code : "Base currency"}</option>
            {!editData &&
              currencies.map((currency) => (
                <option key={currency.id} value={currency.id}>
                  {currency.code} - {currency.name}
                </option>
              ))}
          </select>
        </Field>
        {editData && (
          <div className="flex items-end">
            <label className="flex items-center text-sm text-gray-700 dark:text-gray-300">
              <input
                type="checkbox"
                className="form-checkbox mr-2"
                checked={form.is_active}
                onChange={(e) => setForm((prev) => ({ ...prev, is_active: e.target.checked }))}
              />
              Active
            </label>
          </div>
        )}
      </div>
      <div className="flex justify-end space-x-3 pt-4 border-t border-gray-200 dark:border-gray-700">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={busy}>
          Cancel
        </button>
        <button type="submit" className="btn-primary" disabled={busy}>
          {busy ? "Saving..." : editData ? "Save Changes" : "Create Bank Account"}
        </button>
      </div>
    </form>
  );
};

const BankAccountsTab = () => {
  const { formatCurrency } = useLanguage();
  const { hasPermission } = useAuth();
  const canManage = hasPermission("bank_account_manage");
  const { data, isLoading, error, refetch } = useBankAccounts();
  const [editing, setEditing] = useState(null); // null | "new" | bank

  const banks = data?.bank_accounts || [];

  if (isLoading) return <LoadingSpinner message="Loading bank accounts..." />;
  if (error) return <ErrorMessage message={error.message} onRetry={refetch} />;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <p className="text-sm text-gray-500 dark:text-gray-400">
          Cash and bank accounts used by vouchers, payments, advances and reconciliation.
        </p>
        {canManage && (
          <button className="btn-primary" onClick={() => setEditing("new")}>
            <Plus className="h-4 w-4 mr-2" />
            New Bank Account
          </button>
        )}
      </div>

      <div className="card overflow-x-auto">
        <table className="table">
          <thead className="bg-gray-50 dark:bg-gray-700">
            <tr>
              <th className="table-header">Name</th>
              <th className="table-header">Bank / Number</th>
              <th className="table-header">Ledger Account</th>
              <th className="table-header">Currency</th>
              <th className="table-header text-right">Ledger Balance</th>
              <th className="table-header">Status</th>
              {canManage && <th className="table-header">Actions</th>}
            </tr>
          </thead>
          <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
            {banks.length === 0 ? (
              <EmptyRow colSpan={canManage ? 7 : 6}>No bank accounts yet</EmptyRow>
            ) : (
              banks.map((bank) => (
                <tr key={bank.id}>
                  <td className="table-cell font-medium text-gray-900 dark:text-white">{bank.name}</td>
                  <td className="table-cell text-gray-500">
                    {[bank.bank_name, bank.account_number].filter(Boolean).join(" · ") || "-"}
                  </td>
                  <td className="table-cell text-gray-500">
                    {bank.account_code} - {bank.account_name}
                  </td>
                  <td className="table-cell">{bank.currency_code}</td>
                  <td className="table-cell text-right font-medium">
                    {formatCurrency(bank.ledger_balance || 0, bank.currency_code)}
                  </td>
                  <td className="table-cell">
                    <span className={`badge ${bank.is_active ? "badge-success" : "badge-gray"}`}>
                      {bank.is_active ? "Active" : "Inactive"}
                    </span>
                  </td>
                  {canManage && (
                    <td className="table-cell">
                      <button
                        className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400"
                        title="Edit"
                        onClick={() => setEditing(bank)}
                      >
                        <Edit className="h-4 w-4" />
                      </button>
                    </td>
                  )}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      <Modal
        isOpen={!!editing}
        onClose={() => setEditing(null)}
        title={editing === "new" ? "New Bank Account" : `Edit ${editing?.name || ""}`}
        size="lg"
      >
        {editing && (
          <BankAccountForm
            key={editing === "new" ? "new" : editing.id}
            editData={editing === "new" ? null : editing}
            banks={banks}
            onDone={() => setEditing(null)}
          />
        )}
      </Modal>
    </div>
  );
};

export default BankAccountsTab;

// frontend/src/components/Grants/GrantCategories.jsx - the donor budget of a
// grant: categories mapped to expense accounts, budget vs actual vs variance,
// over-flexibility flags and spending outside the donor budget.
import { AlertTriangle, Edit, Plus, Save, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { useLanguage } from "../../contexts/LanguageContext";
import { useAccounts } from "../../hooks/useApi/accounts";
import {
  useCreateGrantCategory,
  useDeleteGrantCategory,
  useGrantCategories,
  useUpdateGrantCategory,
} from "../../hooks/useApi/grants";
import { EmptyRow, Field } from "../Treasury/shared";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";
import { InlinePanel, numOrNull, ProgressBar, SectionTitle, StatCard } from "./shared";

const GrantCategories = ({ grant, terms, can }) => {
  const { t, formatCurrency } = useLanguage();
  const { data, isLoading, error, refetch } = useGrantCategories(grant.id);
  const deleteCategory = useDeleteGrantCategory();
  const [editing, setEditing] = useState(null); // category or {} for a new one

  if (isLoading) return <LoadingSpinner message={t("gmLoadingCategories", "Loading donor budget...")} />;
  if (error) return <ErrorMessage message={error.response?.data?.message || error.message} onRetry={refetch} />;

  const currency = data?.currency;
  const report = data?.report || [];
  const categories = data?.categories || [];
  const unbudgeted = data?.unbudgeted || { actual: 0, accounts: [] };
  const totals = report.reduce(
    (sum, row) => ({ budgeted: sum.budgeted + row.budgeted, actual: sum.actual + row.actual }),
    { budgeted: 0, actual: 0 }
  );

  const handleDelete = async (row) => {
    if (!window.confirm(`${t("gmDeleteCategoryConfirm", "Delete category")} ${row.code}?`)) return;
    try {
      await deleteCategory.mutateAsync(row.id);
    } catch {
      // Reported by the api.js interceptor (409 when spending is recorded)
    }
  };

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <StatCard
          label={t("gmBudgetedTotal", "Budgeted in categories")}
          value={formatCurrency(data?.budgeted_total || 0, currency)}
          hint={`${t("gmOfGrant", "of grant")} ${formatCurrency(data?.grant_amount || 0, currency)}`}
        />
        <StatCard
          label={t("gmActual", "Actual")}
          value={formatCurrency(totals.actual + (unbudgeted.actual || 0), currency)}
        />
        <StatCard
          label={t("gmFlexibility", "Budget flexibility %")}
          value={`${terms.flexibility_pct ?? 0}%`}
          hint={t("gmFlexDefaultHint", "Grant default; a category may override it")}
        />
      </div>

      <SectionTitle
        action={
          can.update && (
            <button className="btn-primary btn-sm" onClick={() => setEditing({})}>
              <Plus className="h-4 w-4 mr-1" />
              {t("gmAddCategory", "Add category")}
            </button>
          )
        }
      >
        {t("gmCategories", "Donor Budget")}
      </SectionTitle>

      {editing && (
        <InlinePanel
          title={editing.id ? t("gmEditCategory", "Edit category") : t("gmAddCategory", "Add category")}
          onClose={() => setEditing(null)}
        >
          <CategoryForm
            key={editing.id || "new"}
            grantId={grant.id}
            category={editing.id ? categories.find((c) => c.id === editing.id) || editing : null}
            currency={currency}
            onDone={() => setEditing(null)}
          />
        </InlinePanel>
      )}

      <div className="overflow-x-auto">
        <table className="table">
          <thead className="bg-gray-50 dark:bg-gray-700">
            <tr>
              <th className="table-header">{t("gmCategory", "Category")}</th>
              <th className="table-header">{t("gmAccounts", "Accounts")}</th>
              <th className="table-header text-right">{t("gmBudget", "Budget")}</th>
              <th className="table-header text-right">{t("gmActual", "Actual")}</th>
              <th className="table-header text-right">{t("gmVariance", "Variance")}</th>
              <th className="table-header">{t("gmUtilization", "Utilization")}</th>
              {can.update && <th className="table-header">{t("gmActions", "Actions")}</th>}
            </tr>
          </thead>
          <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
            {report.length === 0 ? (
              <EmptyRow colSpan={can.update ? 7 : 6}>
                {t("gmNoCategories", "No donor budget categories yet")}
              </EmptyRow>
            ) : (
              report.map((row) => (
                <tr key={row.id} className={row.over_flexibility ? "bg-red-50 dark:bg-red-900/10" : ""}>
                  <td className="table-cell">
                    <div className="text-sm font-medium">
                      {row.code} - {row.name}
                    </div>
                    {row.over_flexibility && (
                      <span className="badge badge-danger mt-1 flex items-center w-fit">
                        <AlertTriangle className="h-3 w-3 mr-1" />
                        {t("gmOverFlexibility", "Over flexibility")} ({row.flexibility_pct}%)
                      </span>
                    )}
                  </td>
                  <td className="table-cell text-xs text-gray-600 dark:text-gray-400 max-w-xs">
                    {(row.accounts || []).map((a) => a.code).join(", ") || "-"}
                  </td>
                  <td className="table-cell text-right">{formatCurrency(row.budgeted, currency)}</td>
                  <td className="table-cell text-right">{formatCurrency(row.actual, currency)}</td>
                  <td className={`table-cell text-right ${row.variance < 0 ? "text-red-600" : ""}`}>
                    {formatCurrency(row.variance, currency)}
                  </td>
                  <td className="table-cell">
                    <ProgressBar value={row.utilization_pct} />
                  </td>
                  {can.update && (
                    <td className="table-cell">
                      <div className="flex items-center gap-x-2">
                        <button
                          className="text-indigo-600 hover:text-indigo-900"
                          title={t("gmEdit", "Edit")}
                          onClick={() => setEditing({ id: row.id })}
                        >
                          <Edit className="h-4 w-4" />
                        </button>
                        <button
                          className="text-red-600 hover:text-red-800"
                          title={t("delete", "Delete")}
                          disabled={deleteCategory.isLoading}
                          onClick={() => handleDelete(row)}
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </div>
                    </td>
                  )}
                </tr>
              ))
            )}
            {report.length > 0 && (
              <tr className="font-medium bg-gray-50 dark:bg-gray-700">
                <td className="table-cell" colSpan={2}>
                  {t("gmTotal", "Total")}
                </td>
                <td className="table-cell text-right">{formatCurrency(totals.budgeted, currency)}</td>
                <td className="table-cell text-right">{formatCurrency(totals.actual, currency)}</td>
                <td className="table-cell text-right">
                  {formatCurrency(totals.budgeted - totals.actual, currency)}
                </td>
                <td className="table-cell" colSpan={can.update ? 2 : 1}></td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {(unbudgeted.actual || 0) !== 0 && (
        <div className="rounded-md border border-yellow-300 bg-yellow-50 p-3 text-sm text-yellow-800 dark:border-yellow-700 dark:bg-yellow-900/20 dark:text-yellow-300">
          <p className="font-medium flex items-center">
            <AlertTriangle className="h-4 w-4 mr-1" />
            {t("gmUnbudgeted", "Spending outside the donor budget")}:{" "}
            {formatCurrency(unbudgeted.actual, currency)}
          </p>
          <ul className="mt-1 list-disc ps-5">
            {(unbudgeted.accounts || []).map((a) => (
              <li key={a.code}>
                {a.code} - {a.name}: {formatCurrency(a.amount, currency)}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
};

const CategoryForm = ({ grantId, category, currency, onDone }) => {
  const { t } = useLanguage();
  const createCategory = useCreateGrantCategory();
  const updateCategory = useUpdateGrantCategory();
  const { data: accountsData, isLoading: accountsLoading } = useAccounts({ type: "expense", per_page: 1000 });
  const accounts = useMemo(
    () => (accountsData?.accounts || []).filter((a) => a.is_active !== false),
    [accountsData]
  );
  const [values, setValues] = useState({
    code: category?.code || "",
    name: category?.name || "",
    budgeted_amount: category?.budgeted_amount ?? "",
    flexibility_pct: category?.flexibility_pct ?? "",
  });
  const [selected, setSelected] = useState(() => new Set((category?.accounts || []).map((a) => a.id)));
  const [filter, setFilter] = useState("");
  const loading = createCategory.isLoading || updateCategory.isLoading;
  const setField = (name, value) => setValues((prev) => ({ ...prev, [name]: value }));
  const valid = values.code.trim() && values.name.trim() && values.budgeted_amount !== "";

  const toggle = (id) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const shown = accounts.filter((a) => {
    const q = filter.trim().toLowerCase();
    return !q || a.code.toLowerCase().includes(q) || a.name.toLowerCase().includes(q) || selected.has(a.id);
  });

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!valid) return;
    const data = {
      name: values.name.trim(),
      budgeted_amount: Number(values.budgeted_amount),
      flexibility_pct: numOrNull(values.flexibility_pct),
      account_ids: [...selected],
    };
    try {
      if (category) await updateCategory.mutateAsync({ categoryId: category.id, data });
      else await createCategory.mutateAsync({ grantId, data: { ...data, code: values.code.trim() } });
      onDone();
    } catch {
      // Reported by the api.js interceptor
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
        <Field label={`${t("code", "Code")} *`}>
          <input
            type="text"
            maxLength={20}
            className="form-input"
            value={values.code}
            disabled={!!category}
            onChange={(e) => setField("code", e.target.value)}
          />
        </Field>
        <Field label={`${t("name", "Name")} *`} className="sm:col-span-3">
          <input
            type="text"
            maxLength={200}
            className="form-input"
            value={values.name}
            onChange={(e) => setField("name", e.target.value)}
          />
        </Field>
        <Field label={`${t("gmBudget", "Budget")} (${currency || ""}) *`} className="sm:col-span-2">
          <input
            type="number"
            min="0"
            step="0.01"
            className="form-input"
            value={values.budgeted_amount}
            onChange={(e) => setField("budgeted_amount", e.target.value)}
          />
        </Field>
        <Field
          label={t("gmFlexibility", "Budget flexibility %")}
          hint={t("gmFlexEmptyHint", "Empty: use the grant flexibility")}
          className="sm:col-span-2"
        >
          <input
            type="number"
            min="0"
            step="0.01"
            className="form-input"
            value={values.flexibility_pct}
            onChange={(e) => setField("flexibility_pct", e.target.value)}
          />
        </Field>
      </div>

      <Field
        label={`${t("gmExpenseAccounts", "Expense accounts")} (${selected.size})`}
        hint={t(
          "gmAccountsHint",
          "Spending on these accounts (and their sub-accounts) counts against the category. An account can belong to one category only."
        )}
      >
        <input
          type="text"
          className="form-input mb-2"
          placeholder={t("gmFilterAccounts", "Filter accounts...")}
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
        <div className="max-h-48 overflow-y-auto rounded-md border border-gray-200 dark:border-gray-700 divide-y divide-gray-100 dark:divide-gray-700">
          {accountsLoading ? (
            <p className="p-2 text-sm text-gray-500">{t("loading", "Loading...")}</p>
          ) : shown.length === 0 ? (
            <p className="p-2 text-sm text-gray-500">{t("noData", "No data available")}</p>
          ) : (
            shown.map((account) => (
              <label
                key={account.id}
                className="flex items-center gap-x-2 px-2 py-1 text-sm cursor-pointer hover:bg-gray-50 dark:hover:bg-gray-700"
              >
                <input
                  type="checkbox"
                  className="rounded-sm border-gray-300 text-indigo-600"
                  checked={selected.has(account.id)}
                  onChange={() => toggle(account.id)}
                />
                <span className="font-medium">{account.code}</span>
                <span className="truncate">{account.name}</span>
              </label>
            ))
          )}
        </div>
      </Field>

      <div className="flex justify-end gap-x-3">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={loading}>
          {t("cancel", "Cancel")}
        </button>
        <button type="submit" className="btn-primary" disabled={loading || !valid}>
          <Save className="h-4 w-4 mr-2" />
          {loading ? t("gmSaving", "Saving...") : t("save", "Save")}
        </button>
      </div>
    </form>
  );
};

export default GrantCategories;

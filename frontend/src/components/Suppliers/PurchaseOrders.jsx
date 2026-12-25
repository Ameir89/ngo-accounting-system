// frontend/src/components/Suppliers/PurchaseOrders.jsx
// Purchase orders of a supplier: pending --approve--> approved --> ordered
// --> received (or cancelled). Approving checks the budget lines of the order
// (budget_warnings) and is refused (403) for the preparer.
import { ArrowLeft, Eye, Plus, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { useAuth } from "../../contexts/AuthContext";
import { useSegregationOfDuties } from "../../hooks/useSegregationOfDuties";
import { useLanguage } from "../../contexts/LanguageContext";
import { useAccounts } from "../../hooks/useApi/accounts";
import { useApprovedBudgetLines } from "../../hooks/useApi/budgets";
import {
  useCreatePurchaseOrder,
  usePurchaseOrder,
  usePurchaseOrders,
  useUpdatePurchaseOrderStatus,
} from "../../hooks/useApi/documents";
import { useCurrencies } from "../../hooks/useApi/other";
import { useProjects } from "../../hooks/useApi/projects";
import AttachmentsPanel from "../Attachments/AttachmentsPanel";
import {
  BudgetWarningsNotice,
  DetailItem,
  DocStatusBadge,
  EmptyRow,
  Field,
  todayIso,
} from "../Treasury/shared";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";

const emptyPoLine = () => ({
  description: "",
  quantity: "1",
  unit_price: "",
  account_id: "",
  budget_line_id: "",
});

// Next statuses offered from each status
const NEXT_STATUSES = {
  pending: [
    { status: "approved", label: "Approve", className: "btn-primary", approve: true },
    { status: "cancelled", label: "Cancel", className: "btn-danger" },
  ],
  approved: [
    { status: "ordered", label: "Mark Ordered", className: "btn-primary" },
    { status: "cancelled", label: "Cancel", className: "btn-danger" },
  ],
  ordered: [{ status: "received", label: "Mark Received", className: "btn-primary" }],
};

// ---------------------------------------------------------------- form
const PurchaseOrderForm = ({ supplier, onDone }) => {
  const { hasPermission } = useAuth();
  const createOrder = useCreatePurchaseOrder();
  const { data: accountsData } = useAccounts({ per_page: 1000 });
  const { data: currenciesData } = useCurrencies(
    { is_active: true, per_page: 100 },
    { enabled: hasPermission("currency_read") }
  );
  const { data: projectsData } = useProjects(
    { per_page: 100 },
    { enabled: hasPermission("project_read") }
  );
  const { lines: budgetLines } = useApprovedBudgetLines({ enabled: hasPermission("budget_read") });
  const accounts = (accountsData?.accounts || []).filter(
    (a) => a.is_active && a.is_postable !== false && ["expense", "asset"].includes(a.account_type)
  );
  const currencies = currenciesData?.currencies || [];
  const projects = (projectsData?.projects || []).filter((p) => p.is_active !== false);

  const [form, setForm] = useState({
    order_date: todayIso(),
    delivery_date: "",
    currency_id: "",
    project_id: "",
    notes: "",
  });
  const [lines, setLines] = useState([emptyPoLine()]);
  const [formError, setFormError] = useState("");
  const set = (field) => (e) => setForm((prev) => ({ ...prev, [field]: e.target.value }));
  const setLine = (index, field, value) =>
    setLines((prev) =>
      prev.map((line, i) => {
        if (i !== index) return line;
        const next = { ...line, [field]: value };
        // A budget line belongs to one account
        if (field === "account_id") next.budget_line_id = "";
        return next;
      })
    );
  const total = lines.reduce(
    (sum, l) => sum + (Number(l.quantity) || 0) * (Number(l.unit_price) || 0),
    0
  );

  const handleSubmit = async (e) => {
    e.preventDefault();
    setFormError("");
    if (form.delivery_date && form.delivery_date <= form.order_date) {
      return setFormError("The delivery date must be after the order date.");
    }
    const payloadLines = [];
    for (const [index, line] of lines.entries()) {
      if (!line.description && !line.unit_price) continue;
      if (!line.description.trim() || !(Number(line.quantity) > 0) || !(Number(line.unit_price) > 0)) {
        return setFormError(`Line ${index + 1}: description, quantity and unit price are required.`);
      }
      payloadLines.push({
        description: line.description.trim(),
        quantity: Number(line.quantity),
        unit_price: Number(line.unit_price),
        account_id: line.account_id ? Number(line.account_id) : null,
        budget_line_id: line.budget_line_id ? Number(line.budget_line_id) : null,
      });
    }
    if (!payloadLines.length) return setFormError("Add at least one line.");
    const payload = {
      supplier_id: supplier.id,
      order_date: form.order_date,
      delivery_date: form.delivery_date || null,
      project_id: form.project_id ? Number(form.project_id) : null,
      notes: form.notes.trim() || null,
      lines: payloadLines,
    };
    if (form.currency_id) payload.currency_id = Number(form.currency_id);
    try {
      await createOrder.mutateAsync(payload);
      onDone();
    } catch {
      // Reported by the api.js interceptor
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <Field label="Order date *">
          <input type="date" className="form-input" value={form.order_date} onChange={set("order_date")} required />
        </Field>
        <Field label="Delivery date">
          <input type="date" className="form-input" value={form.delivery_date} onChange={set("delivery_date")} />
        </Field>
        <Field label="Currency">
          <select className="form-select" value={form.currency_id} onChange={set("currency_id")}>
            <option value="">Base currency</option>
            {currencies
              .filter((c) => !c.is_base_currency)
              .map((c) => (
                <option key={c.id} value={c.id}>
                  {c.code} - {c.name}
                </option>
              ))}
          </select>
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
        <Field label="Notes" className="md:col-span-4">
          <input className="form-input" value={form.notes} onChange={set("notes")} />
        </Field>
      </div>

      <div className="rounded-lg border border-gray-200 dark:border-gray-700">
        <div className="flex items-center justify-between px-4 py-2 bg-gray-50 dark:bg-gray-700/50 border-b border-gray-200 dark:border-gray-700">
          <h4 className="text-sm font-medium">Lines</h4>
          <button type="button" className="btn-secondary btn-sm" onClick={() => setLines((p) => [...p, emptyPoLine()])}>
            <Plus className="h-4 w-4 mr-1" />
            Add Line
          </button>
        </div>
        <div className="divide-y divide-gray-200 dark:divide-gray-700">
          {lines.map((line, index) => {
            const lineBudgets = budgetLines.filter(
              (b) =>
                line.account_id &&
                b.account_id === Number(line.account_id) &&
                (!form.project_id || !b.budget_project_id || String(b.budget_project_id) === String(form.project_id))
            );
            return (
              <div key={index} className="p-3 grid grid-cols-12 gap-2 items-start">
                <input
                  className="form-input text-sm col-span-12 md:col-span-4"
                  placeholder="Description *"
                  value={line.description}
                  onChange={(e) => setLine(index, "description", e.target.value)}
                />
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  className="form-input text-sm col-span-4 md:col-span-1 text-right"
                  placeholder="Qty"
                  value={line.quantity}
                  onChange={(e) => setLine(index, "quantity", e.target.value)}
                />
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  className="form-input text-sm col-span-8 md:col-span-2 text-right"
                  placeholder="Unit price"
                  value={line.unit_price}
                  onChange={(e) => setLine(index, "unit_price", e.target.value)}
                />
                <select
                  className="form-select text-sm col-span-12 md:col-span-2"
                  value={line.account_id}
                  onChange={(e) => setLine(index, "account_id", e.target.value)}
                >
                  <option value="">Account (optional)</option>
                  {accounts.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.code} - {a.name}
                    </option>
                  ))}
                </select>
                <select
                  className="form-select text-sm col-span-10 md:col-span-2"
                  value={line.budget_line_id}
                  disabled={!line.account_id}
                  onChange={(e) => setLine(index, "budget_line_id", e.target.value)}
                >
                  <option value="">
                    {!line.account_id ? "Budget line" : lineBudgets.length ? "No budget line" : "No approved budget line"}
                  </option>
                  {lineBudgets.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.budget_name}
                      {b.cost_center_name ? ` / ${b.cost_center_name}` : ""}
                    </option>
                  ))}
                </select>
                <div className="col-span-2 md:col-span-1 flex justify-end">
                  {lines.length > 1 && (
                    <button
                      type="button"
                      className="text-red-600 hover:text-red-800 p-2"
                      title="Remove line"
                      onClick={() => setLines((p) => p.filter((_, i) => i !== index))}
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
        <div className="px-4 py-2 text-right text-sm font-medium bg-gray-50 dark:bg-gray-700/50 border-t border-gray-200 dark:border-gray-700">
          Total: {total.toFixed(2)}
        </div>
      </div>

      {formError && <p className="text-sm text-red-600">{formError}</p>}
      <div className="flex justify-end space-x-3 pt-4 border-t border-gray-200 dark:border-gray-700">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={createOrder.isLoading}>
          Cancel
        </button>
        <button type="submit" className="btn-primary" disabled={createOrder.isLoading || total <= 0}>
          {createOrder.isLoading ? "Saving..." : "Create Purchase Order"}
        </button>
      </div>
    </form>
  );
};

// ---------------------------------------------------------------- details
const PurchaseOrderDetails = ({ orderId, onBack }) => {
  const { formatCurrency, formatDate } = useLanguage();
  const { hasPermission } = useAuth();
  const canUpdate = hasPermission("purchase_order_update");
  const { data, isLoading, error, refetch } = usePurchaseOrder(orderId);
  const updateStatus = useUpdatePurchaseOrderStatus();
  const [lastResult, setLastResult] = useState(null);
  const { isOwn } = useSegregationOfDuties();

  if (isLoading) return <LoadingSpinner message="Loading purchase order..." />;
  if (error) return <ErrorMessage message={error.message} onRetry={refetch} />;

  const po = data.purchase_order;
  const lines = data.lines || [];
  const currency = po.currency?.code;
  // The preparer of an order cannot approve it (segregation of duties)
  const actions = (canUpdate ? NEXT_STATUSES[po.status] || [] : []).filter(
    (action) => !(action.approve && isOwn(po.created_by))
  );

  const change = async (action) => {
    if (!window.confirm(`${action.label} purchase order ${po.po_number}?`)) return;
    try {
      const response = await updateStatus.mutateAsync({ id: po.id, status: action.status });
      setLastResult(response?.data);
      refetch();
    } catch {
      // Reported by the api.js interceptor (403 for the preparer, 409 budget blocked)
    }
  };

  return (
    <div className="space-y-6">
      <button className="text-sm text-indigo-600 dark:text-indigo-400 flex items-center" onClick={onBack}>
        <ArrowLeft className="h-4 w-4 mr-1" />
        Back to purchase orders
      </button>
      <BudgetWarningsNotice data={lastResult} />
      <dl className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <DetailItem label="PO number">{po.po_number}</DetailItem>
        <DetailItem label="Status">
          <DocStatusBadge status={po.status} />
        </DetailItem>
        <DetailItem label="Order date">{formatDate(po.order_date)}</DetailItem>
        <DetailItem label="Delivery date">{po.delivery_date ? formatDate(po.delivery_date) : "-"}</DetailItem>
        <DetailItem label="Total">{formatCurrency(po.total_amount, currency)}</DetailItem>
        {po.notes && (
          <div className="col-span-2 md:col-span-3">
            <DetailItem label="Notes">{po.notes}</DetailItem>
          </div>
        )}
      </dl>
      <div className="overflow-x-auto">
        <table className="table">
          <thead className="bg-gray-50 dark:bg-gray-700">
            <tr>
              <th className="table-header">#</th>
              <th className="table-header">Description</th>
              <th className="table-header text-right">Qty</th>
              <th className="table-header text-right">Unit price</th>
              <th className="table-header text-right">Total</th>
            </tr>
          </thead>
          <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
            {lines.length === 0 ? (
              <EmptyRow colSpan={5}>No lines</EmptyRow>
            ) : (
              lines.map((line) => (
                <tr key={line.id}>
                  <td className="table-cell">{line.line_number}</td>
                  <td className="table-cell">{line.description}</td>
                  <td className="table-cell text-right">{line.quantity}</td>
                  <td className="table-cell text-right">{formatCurrency(line.unit_price, currency)}</td>
                  <td className="table-cell text-right">{formatCurrency(line.total_amount, currency)}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      <AttachmentsPanel entityType="purchase_order" entityId={po.id} />

      {po.status === "pending" && canUpdate && (
        <p className="text-xs text-gray-500">
          The person who created the order cannot approve it (segregation of duties).
        </p>
      )}
      {actions.length > 0 && (
        <div className="flex justify-end flex-wrap gap-3 pt-4 border-t border-gray-200 dark:border-gray-700">
          {actions.map((action) => (
            <button
              key={action.status}
              className={action.className}
              disabled={updateStatus.isLoading}
              onClick={() => change(action)}
            >
              {action.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
};

// ---------------------------------------------------------------- list
const PurchaseOrders = ({ supplier }) => {
  const { formatCurrency, formatDate } = useLanguage();
  const { hasPermission } = useAuth();
  const canCreate = hasPermission("purchase_order_create");
  const canReadDetail = hasPermission("purchase_order_read");
  const { data, isLoading, error, refetch } = usePurchaseOrders(supplier.id);
  const [view, setView] = useState({ mode: "list" });
  const orders = useMemo(() => data?.purchase_orders || [], [data]);

  if (view.mode === "new") {
    return <PurchaseOrderForm supplier={supplier} onDone={() => setView({ mode: "list" })} />;
  }
  if (view.mode === "detail") {
    return <PurchaseOrderDetails orderId={view.id} onBack={() => setView({ mode: "list" })} />;
  }
  if (isLoading) return <LoadingSpinner message="Loading purchase orders..." />;
  if (error) return <ErrorMessage message={error.message} onRetry={refetch} />;

  return (
    <div className="space-y-4">
      <div className="flex justify-end">
        {canCreate && supplier.is_active && (
          <button className="btn-primary" onClick={() => setView({ mode: "new" })}>
            <Plus className="h-4 w-4 mr-2" />
            New Purchase Order
          </button>
        )}
      </div>
      <div className="overflow-x-auto">
        <table className="table">
          <thead className="bg-gray-50 dark:bg-gray-700">
            <tr>
              <th className="table-header">PO</th>
              <th className="table-header">Order date</th>
              <th className="table-header">Delivery</th>
              <th className="table-header text-right">Total</th>
              <th className="table-header">Status</th>
              <th className="table-header"></th>
            </tr>
          </thead>
          <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
            {orders.length === 0 ? (
              <EmptyRow colSpan={6}>No purchase orders for this supplier</EmptyRow>
            ) : (
              orders.map((po) => (
                <tr key={po.id} className="hover:bg-gray-50 dark:hover:bg-gray-700">
                  <td className="table-cell font-medium">{po.po_number}</td>
                  <td className="table-cell">{formatDate(po.order_date)}</td>
                  <td className="table-cell">{po.delivery_date ? formatDate(po.delivery_date) : "-"}</td>
                  <td className="table-cell text-right">{formatCurrency(po.total_amount, po.currency_code)}</td>
                  <td className="table-cell">
                    <DocStatusBadge status={po.status} />
                  </td>
                  <td className="table-cell">
                    {canReadDetail && (
                      <button
                        className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400"
                        title="View"
                        onClick={() => setView({ mode: "detail", id: po.id })}
                      >
                        <Eye className="h-4 w-4" />
                      </button>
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

export default PurchaseOrders;

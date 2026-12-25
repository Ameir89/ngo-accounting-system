// frontend/src/components/Procurement/PurchaseOrdersTab.jsx - all purchase
// orders (G24) with the three-way matching view (ordered / received /
// accepted / billed / billable per line) and goods receipts. Approving a
// pending order uses the existing PUT /suppliers/purchase-orders/<id>/status.
import { Eye, PackageCheck } from "lucide-react";
import { useState } from "react";
import { useAuth } from "../../contexts/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import { useUpdatePurchaseOrderStatus } from "../../hooks/useApi/documents";
import { useAllPurchaseOrders, useCreateGoodsReceipt, usePoMatching } from "../../hooks/useApi/procurement";
import { useSegregationOfDuties } from "../../hooks/useSegregationOfDuties";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";
import {
  BackLink,
  BudgetWarningsNotice,
  DetailItem,
  EmptyRow,
  Field,
  METHOD_LABELS,
  ProcStatusBadge,
  TableShell,
  apiErrorMessage,
  todayIso,
} from "./shared";

const STATUSES = ["pending", "approved", "ordered", "partially_received", "received", "cancelled"];
const RECEIVABLE = ["approved", "ordered", "partially_received"];

// ---------------------------------------------------------------- receipt form
const ReceiptForm = ({ poId, lines, onDone }) => {
  const { t } = useLanguage();
  const createReceipt = useCreateGoodsReceipt();
  const [receiptDate, setReceiptDate] = useState(todayIso());
  const [notes, setNotes] = useState("");
  const [quantities, setQuantities] = useState(() =>
    Object.fromEntries(
      lines.map((l) => {
        const open = Math.max(0, l.ordered - l.accepted);
        return [l.po_line_id, { received: open ? String(open) : "", accepted: open ? String(open) : "" }];
      })
    )
  );
  const [error, setError] = useState("");

  const setQty = (lineId, field, value) =>
    setQuantities((prev) => {
      const current = prev[lineId];
      const next = { ...current, [field]: value };
      // Accepted follows received until the user changes it.
      if (field === "received" && current.accepted === current.received) next.accepted = value;
      return { ...prev, [lineId]: next };
    });

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    const payload = [];
    for (const line of lines) {
      const q = quantities[line.po_line_id];
      const received = Number(q.received) || 0;
      const accepted = q.accepted === "" ? received : Number(q.accepted) || 0;
      if (!received) continue;
      if (accepted > received || accepted < 0) {
        return setError(`${t("Line")} ${line.line_number}: ${t("accepted cannot exceed received.")}`);
      }
      if (line.accepted + accepted > line.ordered + 1e-9) {
        return setError(`${t("Line")} ${line.line_number}: ${t("accepting more than ordered.")}`);
      }
      payload.push({ po_line_id: line.po_line_id, quantity_received: received, quantity_accepted: accepted });
    }
    if (!payload.length) return setError(t("Enter the quantity received on at least one line."));
    try {
      await createReceipt.mutateAsync({
        poId,
        data: { receipt_date: receiptDate, notes: notes.trim() || null, lines: payload },
      });
      onDone();
    } catch (err) {
      setError(apiErrorMessage(err));
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <Field label={`${t("Receipt date")} *`}>
          <input type="date" className="form-input" value={receiptDate} onChange={(e) => setReceiptDate(e.target.value)} required />
        </Field>
        <Field label={t("Notes")} className="md:col-span-2">
          <input className="form-input" value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
      </div>
      <TableShell
        headers={[
          "#",
          t("Description"),
          { label: t("Ordered"), right: true },
          { label: t("Accepted so far"), right: true },
          { label: t("Quantity received"), right: true },
          { label: t("Quantity accepted"), right: true },
        ]}
      >
        {lines.map((line) => (
          <tr key={line.po_line_id}>
            <td className="table-cell">{line.line_number}</td>
            <td className="table-cell">{line.description}</td>
            <td className="table-cell text-right">{line.ordered}</td>
            <td className="table-cell text-right">{line.accepted}</td>
            <td className="table-cell text-right">
              <input
                type="number"
                min="0"
                step="0.01"
                className="form-input text-sm w-28 inline-block"
                value={quantities[line.po_line_id].received}
                onChange={(e) => setQty(line.po_line_id, "received", e.target.value)}
              />
            </td>
            <td className="table-cell text-right">
              <input
                type="number"
                min="0"
                step="0.01"
                className="form-input text-sm w-28 inline-block"
                value={quantities[line.po_line_id].accepted}
                onChange={(e) => setQty(line.po_line_id, "accepted", e.target.value)}
              />
            </td>
          </tr>
        ))}
      </TableShell>
      {error && <p className="text-sm text-red-600">{error}</p>}
      <div className="flex justify-end space-x-3 rtl:space-x-reverse">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={createReceipt.isLoading}>
          {t("cancel")}
        </button>
        <button type="submit" className="btn-primary" disabled={createReceipt.isLoading}>
          {createReceipt.isLoading ? t("Saving...") : t("Record goods receipt")}
        </button>
      </div>
    </form>
  );
};

// ---------------------------------------------------------------- details
const PoMatchingDetails = ({ po, onBack }) => {
  const { t, formatCurrency, formatDate } = useLanguage();
  const { hasPermission } = useAuth();
  const { isOwn } = useSegregationOfDuties();
  const { data: matching, isLoading, error, refetch } = usePoMatching(po.id);
  const updateStatus = useUpdatePurchaseOrderStatus();
  const [receiving, setReceiving] = useState(false);
  const [lastResult, setLastResult] = useState(null);
  const [actionError, setActionError] = useState("");

  if (isLoading) return <LoadingSpinner message={t("Loading matching...")} />;
  if (error) return <ErrorMessage message={apiErrorMessage(error)} onRetry={refetch} />;

  const status = matching.status || po.status;
  const canApprove = status === "pending" && hasPermission("purchase_order_update") && !isOwn(po.created_by);
  const canReceive = RECEIVABLE.includes(status) && hasPermission("goods_receipt_create");
  const money = (amount) => formatCurrency(amount || 0, po.currency_code);

  const approve = async () => {
    if (!window.confirm(t("Approve this purchase order? The budget lines are checked."))) return;
    setActionError("");
    try {
      const response = await updateStatus.mutateAsync({ id: po.id, status: "approved" });
      setLastResult(response?.data);
      refetch();
    } catch (err) {
      setActionError(apiErrorMessage(err));
    }
  };

  return (
    <div className="space-y-6">
      <BackLink onClick={onBack}>{t("Back to purchase orders")}</BackLink>
      <BudgetWarningsNotice data={lastResult} />
      {actionError && <p className="text-sm text-red-600">{actionError}</p>}

      <dl className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <DetailItem label={t("Purchase order")}>{po.po_number}</DetailItem>
        <DetailItem label={t("status")}>
          <ProcStatusBadge status={status} />
        </DetailItem>
        <DetailItem label={t("Supplier")}>{po.supplier_name}</DetailItem>
        <DetailItem label={t("Order date")}>{formatDate(po.order_date)}</DetailItem>
        <DetailItem label={t("Total")}>{money(po.total_amount)}</DetailItem>
        <DetailItem label={t("Procurement method")}>
          {po.procurement_method ? t(METHOD_LABELS[po.procurement_method] || po.procurement_method) : "-"}
        </DetailItem>
      </dl>

      <div>
        <h4 className="text-sm font-medium text-gray-900 dark:text-white mb-2">{t("Three-way matching")}</h4>
        <TableShell
          headers={[
            "#",
            t("Description"),
            { label: t("Unit price"), right: true },
            { label: t("Ordered"), right: true },
            { label: t("Received"), right: true },
            { label: t("Accepted"), right: true },
            { label: t("Billed"), right: true },
            { label: t("Billable"), right: true },
          ]}
        >
          {(matching.lines || []).length === 0 ? (
            <EmptyRow colSpan={8}>{t("No lines")}</EmptyRow>
          ) : (
            matching.lines.map((line) => (
              <tr key={line.po_line_id}>
                <td className="table-cell">{line.line_number}</td>
                <td className="table-cell">{line.description}</td>
                <td className="table-cell text-right">{money(line.unit_price)}</td>
                <td className="table-cell text-right">{line.ordered}</td>
                <td className="table-cell text-right">{line.received}</td>
                <td className="table-cell text-right">{line.accepted}</td>
                <td className="table-cell text-right">{line.billed}</td>
                <td className={`table-cell text-right font-medium ${line.billable > 0 ? "text-indigo-600 dark:text-indigo-400" : ""}`}>
                  {line.billable}
                </td>
              </tr>
            ))
          )}
        </TableShell>
      </div>

      <div>
        <h4 className="text-sm font-medium text-gray-900 dark:text-white mb-2">
          {t("Goods receipts")} ({(matching.receipts || []).length})
        </h4>
        {(matching.receipts || []).length === 0 ? (
          <p className="text-sm text-gray-500">{t("No goods received yet.")}</p>
        ) : (
          <ul className="divide-y divide-gray-200 dark:divide-gray-700 text-sm">
            {matching.receipts.map((receipt) => (
              <li key={receipt.id} className="py-2">
                <div className="flex justify-between gap-3">
                  <span className="font-medium">{receipt.grn_number}</span>
                  <span>{formatDate(receipt.receipt_date)}</span>
                  <span className="text-gray-500">{receipt.notes || ""}</span>
                </div>
                <div className="text-xs text-gray-500">
                  {receipt.lines
                    .map((l) => {
                      const line = matching.lines.find((m) => m.po_line_id === l.po_line_id);
                      return `#${line?.line_number ?? "?"}: ${l.quantity_received} ${t("received")} / ${l.quantity_accepted} ${t("accepted")}`;
                    })
                    .join(" · ")}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>

      {receiving && (
        <div className="rounded-lg border border-gray-200 dark:border-gray-700 p-4">
          <h4 className="text-sm font-medium mb-3">{t("Record goods receipt")}</h4>
          <ReceiptForm poId={po.id} lines={matching.lines || []} onDone={() => setReceiving(false)} />
        </div>
      )}

      {status === "pending" && hasPermission("purchase_order_update") && !canApprove && (
        <p className="text-xs text-gray-500">
          {t("You prepared this purchase order; another user must approve it (segregation of duties).")}
        </p>
      )}

      <div className="flex justify-end flex-wrap gap-3 pt-4 border-t border-gray-200 dark:border-gray-700">
        {canApprove && (
          <button className="btn-primary" disabled={updateStatus.isLoading} onClick={approve}>
            {t("Approve")}
          </button>
        )}
        {canReceive && !receiving && (
          <button className="btn-primary" onClick={() => setReceiving(true)}>
            <PackageCheck className="h-4 w-4 mr-2" />
            {t("Record goods receipt")}
          </button>
        )}
      </div>
    </div>
  );
};

// ---------------------------------------------------------------- list
const PurchaseOrdersTab = () => {
  const { t, formatCurrency, formatDate } = useLanguage();
  const [status, setStatus] = useState("");
  const [selected, setSelected] = useState(null);
  const { data, isLoading, error, refetch } = useAllPurchaseOrders({ status });
  const orders = data?.purchase_orders || [];

  if (selected) {
    return (
      <div className="card card-body">
        <PoMatchingDetails po={selected} onBack={() => setSelected(null)} />
      </div>
    );
  }

  return (
    <div className="card card-body space-y-4">
      <select className="form-select w-56" value={status} onChange={(e) => setStatus(e.target.value)}>
        <option value="">{t("All statuses")}</option>
        {STATUSES.map((s) => (
          <option key={s} value={s}>
            {t(s.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase()))}
          </option>
        ))}
      </select>
      {isLoading ? (
        <LoadingSpinner message={t("Loading purchase orders...")} />
      ) : error ? (
        <ErrorMessage message={apiErrorMessage(error)} onRetry={refetch} />
      ) : (
        <TableShell
          headers={[
            t("Purchase order"),
            t("Supplier"),
            t("Order date"),
            t("Procurement method"),
            { label: t("Total"), right: true },
            t("status"),
            "",
          ]}
        >
          {orders.length === 0 ? (
            <EmptyRow colSpan={7}>{t("No purchase orders")}</EmptyRow>
          ) : (
            orders.map((po) => (
              <tr key={po.id} className="hover:bg-gray-50 dark:hover:bg-gray-700">
                <td className="table-cell font-medium">{po.po_number}</td>
                <td className="table-cell">{po.supplier_name}</td>
                <td className="table-cell">{formatDate(po.order_date)}</td>
                <td className="table-cell">
                  {po.procurement_method ? t(METHOD_LABELS[po.procurement_method] || po.procurement_method) : "-"}
                </td>
                <td className="table-cell text-right">{formatCurrency(po.total_amount, po.currency_code)}</td>
                <td className="table-cell">
                  <ProcStatusBadge status={po.status} />
                </td>
                <td className="table-cell">
                  <button className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400" title={t("view")} onClick={() => setSelected(po)}>
                    <Eye className="h-4 w-4" />
                  </button>
                </td>
              </tr>
            ))
          )}
        </TableShell>
      )}
    </div>
  );
};

export default PurchaseOrdersTab;

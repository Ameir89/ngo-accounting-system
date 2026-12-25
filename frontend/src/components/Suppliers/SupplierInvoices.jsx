// frontend/src/components/Suppliers/SupplierInvoices.jsx
// Supplier invoices (G17): draft --approve--> pending (Dr lines / Cr AP)
// --payments--> partial / paid; drafts can be cancelled.
import { ArrowLeft, Eye, Plus } from "lucide-react";
import { useMemo, useState } from "react";
import { useAuth } from "../../contexts/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import {
  useApproveSupplierInvoice,
  useCancelSupplierInvoice,
  useCreateSupplierInvoice,
  useInvoicePayments,
  usePurchaseOrder,
  usePurchaseOrders,
  useRecordPayment,
  useSupplierInvoice,
  useSupplierInvoices,
} from "../../hooks/useApi/documents";
import { useCurrencies } from "../../hooks/useApi/other";
import { usePoMatching } from "../../hooks/useApi/procurement";
import { useBankAccounts } from "../../hooks/useApi/treasury";
import { useSegregationOfDuties } from "../../hooks/useSegregationOfDuties";
import AttachmentsPanel from "../Attachments/AttachmentsPanel";
import DocumentLinesEditor, {
  documentLinesPayload,
  documentLinesTotal,
  emptyDocumentLine,
} from "../Forms/DocumentLinesEditor";
import { DimensionTags, useDimensionOptions } from "../Forms/LineDimensions";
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

const INVOICE_ACCOUNT_TYPES = ["expense", "asset"];
const BILLABLE_PO_STATUSES = ["approved", "ordered", "partially_received", "received"];

// Lines documentLinesPayload keeps (it skips completely empty ones), so the
// purchase order fields can be matched to the payload by position.
const keptLines = (lines) =>
  lines.filter((line) => line.account_id || Number(line.amount) || line.description);

const round2 = (value) => Math.round(value * 100) / 100;

// ---------------------------------------------------------------- PO matching (G24)
// Each invoice line may name the purchase order line it bills and the
// quantity billed; approval runs the three-way match on the server.
const PoLineMatching = ({ poId, lines, setLines, onCurrency }) => {
  const { t, formatCurrency } = useLanguage();
  const { data: poData } = usePurchaseOrder(poId);
  const { data: matching } = usePoMatching(poId);
  const poLines = poData?.lines || [];
  const currencyCode = poData?.purchase_order?.currency?.code;
  const billable = (poLineId) =>
    matching?.lines?.find((m) => m.po_line_id === Number(poLineId))?.billable;

  const update = (index, field, value) =>
    setLines((prev) =>
      prev.map((line, i) => {
        if (i !== index) return line;
        const next = { ...line, [field]: value };
        const poLine = poLines.find((l) => String(l.id) === String(next.po_line_id));
        if (poLine) {
          if (!next.account_id && poLine.account_id) next.account_id = String(poLine.account_id);
          if (!next.description) next.description = poLine.description;
          if (Number(next.quantity) > 0) next.amount = String(round2(Number(next.quantity) * poLine.unit_price));
        }
        if (field === "po_line_id" && !value) next.quantity = "";
        return next;
      })
    );

  const fillFromOrder = () => {
    const rows = poLines
      .map((poLine) => {
        const open = billable(poLine.id);
        const quantity = open === undefined ? poLine.quantity : open;
        if (!(quantity > 0)) return null;
        return {
          ...emptyDocumentLine(),
          account_id: poLine.account_id ? String(poLine.account_id) : "",
          description: poLine.description,
          amount: String(round2(quantity * poLine.unit_price)),
          budget_line_id: poLine.budget_line_id ? String(poLine.budget_line_id) : "",
          po_line_id: String(poLine.id),
          quantity: String(quantity),
        };
      })
      .filter(Boolean);
    if (rows.length) setLines(rows);
    onCurrency(poData?.purchase_order?.currency);
  };

  return (
    <div className="rounded-lg border border-indigo-200 dark:border-indigo-800 p-3 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 className="text-sm font-medium text-gray-900 dark:text-white">{t("Purchase order lines billed")}</h4>
          <p className="text-xs text-gray-500 dark:text-gray-400">
            {t("Pick the purchase order line each invoice line bills and the quantity; approval checks it against the goods accepted.")}
            {currencyCode && ` ${t("The invoice must be in")} ${currencyCode}.`}
          </p>
        </div>
        <button type="button" className="btn-secondary btn-sm" onClick={fillFromOrder} disabled={!poLines.length}>
          {t("Fill lines from the purchase order")}
        </button>
      </div>
      <div className="space-y-2">
        {lines.map((line, index) => (
          <div key={index} className="grid grid-cols-12 gap-2 items-center text-sm">
            <span className="col-span-12 md:col-span-3 text-gray-600 dark:text-gray-300 truncate">
              {t("Line")} {index + 1}{line.description ? `: ${line.description}` : ""}
            </span>
            <select
              className="form-select text-sm col-span-8 md:col-span-6"
              value={line.po_line_id || ""}
              onChange={(e) => update(index, "po_line_id", e.target.value)}
            >
              <option value="">{t("Not linked to a purchase order line")}</option>
              {poLines.map((poLine) => (
                <option key={poLine.id} value={poLine.id}>
                  #{poLine.line_number} {poLine.description} · {formatCurrency(poLine.unit_price, currencyCode)}
                  {billable(poLine.id) !== undefined ? ` · ${t("billable")} ${billable(poLine.id)}` : ""}
                </option>
              ))}
            </select>
            <input
              type="number"
              min="0"
              step="0.01"
              placeholder={t("Quantity")}
              className="form-input text-sm col-span-4 md:col-span-3"
              value={line.quantity || ""}
              disabled={!line.po_line_id}
              onChange={(e) => update(index, "quantity", e.target.value)}
            />
          </div>
        ))}
      </div>
    </div>
  );
};

// ---------------------------------------------------------------- form
const InvoiceForm = ({ supplier, onDone }) => {
  const { hasPermission } = useAuth();
  const createInvoice = useCreateSupplierInvoice();
  const { data: currenciesData } = useCurrencies(
    { is_active: true, per_page: 100 },
    { enabled: hasPermission("currency_read") }
  );
  const { data: ordersData } = usePurchaseOrders(supplier.id);
  const currencies = currenciesData?.currencies || [];
  const approvedOrders = (ordersData?.purchase_orders || []).filter((po) =>
    BILLABLE_PO_STATUSES.includes(po.status)
  );
  const [form, setForm] = useState({
    invoice_number: "",
    invoice_date: todayIso(),
    due_date: "",
    currency_id: "",
    exchange_rate: "",
    purchase_order_id: "",
    notes: "",
  });
  const [lines, setLines] = useState([emptyDocumentLine()]);
  const [formError, setFormError] = useState("");
  const set = (field) => (e) => setForm((prev) => ({ ...prev, [field]: e.target.value }));
  const currency = currencies.find((c) => String(c.id) === String(form.currency_id));
  const isForeign = !!currency && !currency.is_base_currency;
  const total = documentLinesTotal(lines);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setFormError("");
    if (!form.invoice_number.trim()) return setFormError("The supplier's invoice number is required.");
    if (form.due_date && form.due_date < form.invoice_date) {
      return setFormError("The due date cannot be before the invoice date.");
    }
    const { lines: basicLines, error } = documentLinesPayload(lines);
    if (error) return setFormError(error);
    // Purchase order line and quantity billed (G24 three-way match)
    const kept = keptLines(lines);
    let payloadLines = basicLines;
    if (form.purchase_order_id) {
      payloadLines = [];
      for (const [index, line] of basicLines.entries()) {
        const source = kept[index] || {};
        if (source.po_line_id && !(Number(source.quantity) > 0)) {
          return setFormError(`Line ${index + 1}: enter the quantity billed on the purchase order line.`);
        }
        payloadLines.push(
          source.po_line_id
            ? { ...line, po_line_id: Number(source.po_line_id), quantity: Number(source.quantity) }
            : line
        );
      }
    }
    const payload = {
      supplier_id: supplier.id,
      invoice_number: form.invoice_number.trim(),
      invoice_date: form.invoice_date,
      due_date: form.due_date || null,
      total_amount: total,
      notes: form.notes.trim() || null,
      purchase_order_id: form.purchase_order_id ? Number(form.purchase_order_id) : null,
      lines: payloadLines,
    };
    if (form.currency_id) payload.currency_id = Number(form.currency_id);
    if (isForeign && form.exchange_rate) payload.exchange_rate = Number(form.exchange_rate);
    try {
      await createInvoice.mutateAsync(payload);
      onDone();
    } catch (err) {
      setFormError(err?.response?.data?.message || "");
    }
  };

  const takeOrderCurrency = (orderCurrency) => {
    if (!orderCurrency) return;
    const match = currencies.find((c) => c.id === orderCurrency.id);
    setForm((prev) => ({ ...prev, currency_id: match && !match.is_base_currency ? String(match.id) : "" }));
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <Field label="Invoice number *">
          <input className="form-input" value={form.invoice_number} onChange={set("invoice_number")} required />
        </Field>
        <Field label="Invoice date *">
          <input type="date" className="form-input" value={form.invoice_date} onChange={set("invoice_date")} required />
        </Field>
        <Field label="Due date">
          <input type="date" className="form-input" value={form.due_date} onChange={set("due_date")} />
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
        <Field label="Exchange rate" hint={isForeign ? "Blank = the rate of the invoice date." : "Base currency: 1."}>
          <input
            type="number"
            min="0"
            step="0.000001"
            className="form-input"
            value={form.exchange_rate}
            onChange={set("exchange_rate")}
            disabled={!isForeign}
          />
        </Field>
        <Field label="Purchase order">
          <select className="form-select" value={form.purchase_order_id} onChange={set("purchase_order_id")}>
            <option value="">None</option>
            {approvedOrders.map((po) => (
              <option key={po.id} value={po.id}>
                {po.po_number} ({po.status})
              </option>
            ))}
          </select>
        </Field>
        <Field label="Notes" className="md:col-span-3">
          <input className="form-input" value={form.notes} onChange={set("notes")} />
        </Field>
      </div>

      <DocumentLinesEditor
        lines={lines}
        onChange={setLines}
        currency={currency?.code}
        accountFilter={(account) => INVOICE_ACCOUNT_TYPES.includes(account.account_type)}
        accountHint="Expense or asset accounts. The total is credited to accounts payable on approval."
      />

      {form.purchase_order_id && hasPermission("purchase_order_read") && (
        <PoLineMatching
          poId={Number(form.purchase_order_id)}
          lines={lines}
          setLines={setLines}
          onCurrency={takeOrderCurrency}
        />
      )}

      {formError && <p className="text-sm text-red-600">{formError}</p>}
      <div className="flex justify-end space-x-3 pt-4 border-t border-gray-200 dark:border-gray-700">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={createInvoice.isLoading}>
          Cancel
        </button>
        <button type="submit" className="btn-primary" disabled={createInvoice.isLoading || total <= 0}>
          {createInvoice.isLoading ? "Saving..." : "Save Draft Invoice"}
        </button>
      </div>
    </form>
  );
};

// ---------------------------------------------------------------- payment
const PaymentForm = ({ invoice, onDone }) => {
  const { hasPermission } = useAuth();
  const canReadBanks = hasPermission("bank_account_read");
  const { data: banksData, isLoading } = useBankAccounts({ enabled: canReadBanks });
  const recordPayment = useRecordPayment();
  // The bank must be in the invoice currency
  const banks = (banksData?.bank_accounts || []).filter(
    (b) => b.is_active && b.currency_code === invoice.currency_code
  );
  const [form, setForm] = useState({
    payment_date: todayIso(),
    amount: String(invoice.outstanding_amount || ""),
    bank_account_id: "",
    exchange_rate: "",
    payment_method: "bank_transfer",
    reference_number: "",
    notes: "",
  });
  const set = (field) => (e) => setForm((prev) => ({ ...prev, [field]: e.target.value }));
  const bankId = form.bank_account_id || (banks[0] ? String(banks[0].id) : "");
  const tooMuch = Number(form.amount) > invoice.outstanding_amount + 0.001;

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!bankId || !(Number(form.amount) > 0) || tooMuch) return;
    const data = {
      payment_date: form.payment_date,
      amount: Number(form.amount),
      bank_account_id: Number(bankId),
      payment_method: form.payment_method || null,
      reference_number: form.reference_number.trim() || null,
      notes: form.notes.trim() || null,
    };
    if (form.exchange_rate) data.exchange_rate = Number(form.exchange_rate);
    try {
      await recordPayment.mutateAsync({ id: invoice.id, data });
      onDone();
    } catch {
      // Reported by the api.js interceptor
    }
  };

  if (!canReadBanks) {
    return <p className="text-sm text-gray-500">Paying invoices needs access to bank accounts (bank_account_read).</p>;
  }
  if (isLoading) return <LoadingSpinner size="sm" message="Loading bank accounts..." />;
  if (!banks.length) {
    return (
      <p className="text-sm text-gray-500">
        No active bank account in {invoice.currency_code}. Create one in Treasury first.
      </p>
    );
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <Field label="Payment date *">
          <input type="date" className="form-input" value={form.payment_date} onChange={set("payment_date")} required />
        </Field>
        <Field label={`Amount (${invoice.currency_code}) *`}>
          <input type="number" min="0.01" step="0.01" className="form-input" value={form.amount} onChange={set("amount")} required />
        </Field>
        <Field label="Bank account *">
          <select className="form-select" value={bankId} onChange={set("bank_account_id")} required>
            {banks.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Method">
          <select className="form-select" value={form.payment_method} onChange={set("payment_method")}>
            <option value="bank_transfer">Bank transfer</option>
            <option value="cheque">Cheque</option>
            <option value="cash">Cash</option>
            <option value="mobile_money">Mobile money</option>
          </select>
        </Field>
        <Field label="Reference">
          <input className="form-input" value={form.reference_number} onChange={set("reference_number")} />
        </Field>
        <Field label="Exchange rate" hint="Foreign currency only; blank = rate of the payment date.">
          <input type="number" min="0" step="0.000001" className="form-input" value={form.exchange_rate} onChange={set("exchange_rate")} />
        </Field>
        <Field label="Notes" className="md:col-span-3">
          <input className="form-input" value={form.notes} onChange={set("notes")} />
        </Field>
      </div>
      {tooMuch && <p className="text-sm text-red-600">The payment exceeds the outstanding amount.</p>}
      <div className="flex justify-end space-x-3">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={recordPayment.isLoading}>
          Cancel
        </button>
        <button type="submit" className="btn-primary" disabled={recordPayment.isLoading || tooMuch}>
          {recordPayment.isLoading ? "Posting..." : "Record Payment"}
        </button>
      </div>
    </form>
  );
};

// ---------------------------------------------------------------- details
const InvoiceDetails = ({ invoiceId, onBack }) => {
  const { formatCurrency, formatDate } = useLanguage();
  const { hasPermission } = useAuth();
  const { isOwn } = useSegregationOfDuties();
  const { data: invoice, isLoading, error, refetch } = useSupplierInvoice(invoiceId);
  const { data: paymentsData } = useInvoicePayments(invoiceId, {
    enabled: hasPermission("payment_read"),
  });
  const dimensionOptions = useDimensionOptions();
  const approve = useApproveSupplierInvoice();
  const cancel = useCancelSupplierInvoice();
  const [paying, setPaying] = useState(false);
  const [lastResult, setLastResult] = useState(null);
  const [actionError, setActionError] = useState("");

  if (isLoading) return <LoadingSpinner message="Loading invoice..." />;
  if (error) return <ErrorMessage message={error.message} onRetry={refetch} />;

  const money = (amount) => formatCurrency(amount || 0, invoice.currency_code);
  const isDraft = invoice.status === "draft";
  const canApprove = isDraft && hasPermission("supplier_invoice_approve") && !isOwn(invoice.created_by);
  const canCancel = isDraft && hasPermission("supplier_invoice_create");
  const canPay = ["pending", "partial"].includes(invoice.status) && hasPermission("payment_create");
  const payments = paymentsData?.payments || [];

  const run = async (mutation, message) => {
    if (!window.confirm(message)) return;
    setActionError("");
    try {
      const response = await mutation.mutateAsync(invoice.id);
      setLastResult(response?.data);
    } catch (err) {
      // Also toasted by the api.js interceptor (403 own invoice, 409 attachment
      // missing or the three-way match against the purchase order failed)
      setActionError(err?.response?.data?.message || "");
    }
  };

  return (
    <div className="space-y-6">
      <button className="text-sm text-indigo-600 dark:text-indigo-400 flex items-center" onClick={onBack}>
        <ArrowLeft className="h-4 w-4 mr-1" />
        Back to invoices
      </button>
      <BudgetWarningsNotice data={lastResult} />
      {actionError && (
        <div className="rounded-md border border-red-300 bg-red-50 p-3 text-sm text-red-800 dark:border-red-700 dark:bg-red-900/20 dark:text-red-300">
          {actionError}
        </div>
      )}

      <dl className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <DetailItem label="Invoice number">{invoice.invoice_number}</DetailItem>
        <DetailItem label="Status">
          <DocStatusBadge status={invoice.status} />
        </DetailItem>
        <DetailItem label="Invoice date">{formatDate(invoice.invoice_date)}</DetailItem>
        <DetailItem label="Due date">{invoice.due_date ? formatDate(invoice.due_date) : "-"}</DetailItem>
        <DetailItem label="Total">
          {money(invoice.total_amount)}
          {invoice.exchange_rate !== 1 ? ` @ ${invoice.exchange_rate}` : ""}
        </DetailItem>
        <DetailItem label="Paid">{money(invoice.paid_amount)}</DetailItem>
        <DetailItem label="Outstanding">{money(invoice.outstanding_amount)}</DetailItem>
        <DetailItem label="Journal entry">{invoice.journal_entry?.entry_number}</DetailItem>
        {invoice.notes && (
          <div className="col-span-2 md:col-span-4">
            <DetailItem label="Notes">{invoice.notes}</DetailItem>
          </div>
        )}
      </dl>

      <div className="overflow-x-auto">
        <table className="table">
          <thead className="bg-gray-50 dark:bg-gray-700">
            <tr>
              <th className="table-header">Account</th>
              <th className="table-header">Description</th>
              <th className="table-header text-right">Amount</th>
            </tr>
          </thead>
          <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
            {(invoice.lines || []).length === 0 ? (
              <EmptyRow colSpan={3}>No lines</EmptyRow>
            ) : (
              invoice.lines.map((line) => (
                <tr key={line.id}>
                  <td className="table-cell">
                    {line.account_code} - {line.account_name}
                  </td>
                  <td className="table-cell text-gray-500">
                    {line.description || "-"}
                    {line.po_line_id && (
                      <span className="ml-2 rtl:mr-2 rtl:ml-0 badge badge-info">
                        PO line {line.po_line_id} · qty {line.quantity}
                      </span>
                    )}
                    <DimensionTags line={line} options={dimensionOptions} />
                  </td>
                  <td className="table-cell text-right">{money(line.amount)}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {hasPermission("payment_read") && (
        <div>
          <h4 className="text-sm font-medium text-gray-900 dark:text-white mb-2">Payments ({payments.length})</h4>
          {payments.length === 0 ? (
            <p className="text-sm text-gray-500">No payments yet.</p>
          ) : (
            <ul className="divide-y divide-gray-200 dark:divide-gray-700 text-sm">
              {payments.map((payment) => (
                <li key={payment.id} className="py-2 flex justify-between gap-3">
                  <span className="font-medium">{payment.payment_number}</span>
                  <span>{formatDate(payment.payment_date)}</span>
                  <span className="text-gray-500">
                    {[payment.payment_method, payment.reference_number].filter(Boolean).join(" · ")}
                  </span>
                  <span>{money(payment.amount)}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <AttachmentsPanel entityType="supplier_invoice" entityId={invoice.id} locked={!isDraft} />

      {isDraft && hasPermission("supplier_invoice_approve") && !canApprove && (
        <p className="text-xs text-gray-500">
          You recorded this invoice; another user must approve it (segregation of duties).
        </p>
      )}

      {paying && (
        <div className="rounded-lg border border-gray-200 dark:border-gray-700 p-4">
          <h4 className="text-sm font-medium mb-3">Record a payment</h4>
          <PaymentForm invoice={invoice} onDone={() => setPaying(false)} />
        </div>
      )}

      <div className="flex justify-end flex-wrap gap-3 pt-4 border-t border-gray-200 dark:border-gray-700">
        {canCancel && (
          <button
            className="btn-danger"
            disabled={approve.isLoading || cancel.isLoading}
            onClick={() => run(cancel, `Cancel draft invoice ${invoice.invoice_number}?`)}
          >
            Cancel Invoice
          </button>
        )}
        {canApprove && (
          <button
            className="btn-primary"
            disabled={approve.isLoading || cancel.isLoading}
            onClick={() =>
              run(approve, `Approve invoice ${invoice.invoice_number}? It is posted to accounts payable.`)
            }
          >
            {approve.isLoading ? "Posting..." : "Approve & Post"}
          </button>
        )}
        {canPay && !paying && (
          <button className="btn-primary" onClick={() => setPaying(true)}>
            Record Payment
          </button>
        )}
      </div>
    </div>
  );
};

// ---------------------------------------------------------------- list
const SupplierInvoices = ({ supplier }) => {
  const { formatCurrency, formatDate } = useLanguage();
  const { hasPermission } = useAuth();
  const canCreate = hasPermission("supplier_invoice_create");
  const { data, isLoading, error, refetch } = useSupplierInvoices(supplier.id);
  const [view, setView] = useState({ mode: "list" }); // list | new | detail
  const invoices = useMemo(() => data?.invoices || [], [data]);
  const summary = data?.summary;

  if (view.mode === "new") {
    return <InvoiceForm supplier={supplier} onDone={() => setView({ mode: "list" })} />;
  }
  if (view.mode === "detail") {
    return <InvoiceDetails invoiceId={view.id} onBack={() => setView({ mode: "list" })} />;
  }
  if (isLoading) return <LoadingSpinner message="Loading invoices..." />;
  if (error) return <ErrorMessage message={error.message} onRetry={refetch} />;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        {summary ? (
          <p className="text-sm text-gray-600 dark:text-gray-400">
            {summary.total_invoices} invoices · outstanding {formatCurrency(summary.total_outstanding || 0)}
            {summary.overdue_invoices > 0 && (
              <span className="text-red-600"> · {summary.overdue_invoices} overdue</span>
            )}
          </p>
        ) : (
          <span />
        )}
        {canCreate && supplier.is_active && (
          <button className="btn-primary" onClick={() => setView({ mode: "new" })}>
            <Plus className="h-4 w-4 mr-2" />
            New Invoice
          </button>
        )}
      </div>
      <div className="overflow-x-auto">
        <table className="table">
          <thead className="bg-gray-50 dark:bg-gray-700">
            <tr>
              <th className="table-header">Invoice</th>
              <th className="table-header">Date</th>
              <th className="table-header">Due</th>
              <th className="table-header text-right">Total</th>
              <th className="table-header text-right">Outstanding</th>
              <th className="table-header">Status</th>
              <th className="table-header"></th>
            </tr>
          </thead>
          <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
            {invoices.length === 0 ? (
              <EmptyRow colSpan={7}>No invoices for this supplier</EmptyRow>
            ) : (
              invoices.map((invoice) => (
                <tr key={invoice.id} className="hover:bg-gray-50 dark:hover:bg-gray-700">
                  <td className="table-cell font-medium">{invoice.invoice_number}</td>
                  <td className="table-cell">{formatDate(invoice.invoice_date)}</td>
                  <td className="table-cell">
                    {invoice.due_date ? formatDate(invoice.due_date) : "-"}
                    {invoice.days_overdue > 0 && (
                      <div className="text-xs text-red-600">{invoice.days_overdue} days overdue</div>
                    )}
                  </td>
                  <td className="table-cell text-right">{formatCurrency(invoice.total_amount, invoice.currency_code)}</td>
                  <td className="table-cell text-right">
                    {formatCurrency(invoice.outstanding_amount, invoice.currency_code)}
                  </td>
                  <td className="table-cell">
                    <DocStatusBadge status={invoice.status} />
                  </td>
                  <td className="table-cell">
                    <button
                      className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400"
                      title="View"
                      onClick={() => setView({ mode: "detail", id: invoice.id })}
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
    </div>
  );
};

export default SupplierInvoices;

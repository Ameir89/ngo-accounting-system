// frontend/src/components/Treasury/VouchersTab.jsx
// Receipt and payment vouchers: draft --approve--> posted (or cancelled).
//   receipt: Dr bank / Cr lines      payment: Dr lines / Cr bank
import { Eye, Plus } from "lucide-react";
import { useState } from "react";
import { useAuth } from "../../contexts/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import {
  useApproveVoucher,
  useBankAccounts,
  useCancelVoucher,
  useCreateVoucher,
  useVoucher,
  useVouchers,
} from "../../hooks/useApi/treasury";
import { useSegregationOfDuties } from "../../hooks/useSegregationOfDuties";
import AttachmentsPanel from "../Attachments/AttachmentsPanel";
import DocumentLinesEditor, {
  documentLinesPayload,
  documentLinesTotal,
  emptyDocumentLine,
} from "../Forms/DocumentLinesEditor";
import { DimensionTags, useDimensionOptions } from "../Forms/LineDimensions";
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

const TYPE_LABELS = { receipt: "Receipt", payment: "Payment" };

// ---------------------------------------------------------------- form
const VoucherForm = ({ banks, onDone }) => {
  const createVoucher = useCreateVoucher();
  const activeBanks = banks.filter((b) => b.is_active);
  const [form, setForm] = useState({
    voucher_type: "payment",
    voucher_date: todayIso(),
    bank_account_id: activeBanks[0] ? String(activeBanks[0].id) : "",
    counterparty: "",
    description: "",
    reference_number: "",
    exchange_rate: "",
  });
  const [lines, setLines] = useState([emptyDocumentLine()]);
  const [formError, setFormError] = useState("");
  const set = (field) => (e) => setForm((prev) => ({ ...prev, [field]: e.target.value }));
  const bank = activeBanks.find((b) => String(b.id) === String(form.bank_account_id));

  const handleSubmit = async (e) => {
    e.preventDefault();
    setFormError("");
    if (!form.bank_account_id) return setFormError("Choose the bank account.");
    if (!form.description.trim()) return setFormError("A description is required.");
    const { lines: payloadLines, error } = documentLinesPayload(lines);
    if (error) return setFormError(error);
    const payload = {
      voucher_type: form.voucher_type,
      voucher_date: form.voucher_date,
      bank_account_id: Number(form.bank_account_id),
      counterparty: form.counterparty.trim() || null,
      description: form.description.trim(),
      reference_number: form.reference_number.trim() || null,
      lines: payloadLines,
    };
    if (form.exchange_rate) payload.exchange_rate = Number(form.exchange_rate);
    try {
      await createVoucher.mutateAsync(payload);
      onDone();
    } catch {
      // Reported by the api.js interceptor
    }
  };

  if (!activeBanks.length) {
    return (
      <p className="text-sm text-gray-500">
        Create an active bank account first (Bank Accounts tab).
      </p>
    );
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <Field label="Type *">
          <select className="form-select" value={form.voucher_type} onChange={set("voucher_type")}>
            <option value="payment">Payment (money out)</option>
            <option value="receipt">Receipt (money in)</option>
          </select>
        </Field>
        <Field label="Date *">
          <input type="date" className="form-input" value={form.voucher_date} onChange={set("voucher_date")} required />
        </Field>
        <Field label="Bank account *">
          <select className="form-select" value={form.bank_account_id} onChange={set("bank_account_id")} required>
            {activeBanks.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name} ({b.currency_code})
              </option>
            ))}
          </select>
        </Field>
        <Field label={form.voucher_type === "payment" ? "Paid to" : "Received from"}>
          <input className="form-input" value={form.counterparty} onChange={set("counterparty")} />
        </Field>
        <Field label="Reference">
          <input className="form-input" value={form.reference_number} onChange={set("reference_number")} />
        </Field>
        <Field label="Exchange rate" hint="Foreign-currency banks only; blank = the rate of the day.">
          <input
            type="number"
            min="0"
            step="0.000001"
            className="form-input"
            value={form.exchange_rate}
            onChange={set("exchange_rate")}
          />
        </Field>
        <Field label="Description *" className="md:col-span-3">
          <input className="form-input" value={form.description} onChange={set("description")} required />
        </Field>
      </div>

      <DocumentLinesEditor
        lines={lines}
        onChange={setLines}
        currency={bank?.currency_code}
        accountFilter={(account) => !bank || account.id !== bank.account_id}
        accountHint={
          form.voucher_type === "payment"
            ? "Lines are debited; the bank is credited."
            : "Lines are credited; the bank is debited."
        }
      />

      {formError && <p className="text-sm text-red-600">{formError}</p>}

      <div className="flex justify-end space-x-3 pt-4 border-t border-gray-200 dark:border-gray-700">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={createVoucher.isLoading}>
          Cancel
        </button>
        <button
          type="submit"
          className="btn-primary"
          disabled={createVoucher.isLoading || documentLinesTotal(lines) <= 0}
        >
          {createVoucher.isLoading ? "Saving..." : "Save Draft Voucher"}
        </button>
      </div>
    </form>
  );
};

// ---------------------------------------------------------------- details
const VoucherDetails = ({ voucherId, onClose }) => {
  const { formatCurrency, formatDate } = useLanguage();
  const { hasPermission } = useAuth();
  const { isOwn } = useSegregationOfDuties();
  const { data: voucher, isLoading, error, refetch } = useVoucher(voucherId);
  const dimensionOptions = useDimensionOptions();
  const approve = useApproveVoucher();
  const cancel = useCancelVoucher();
  const [lastResult, setLastResult] = useState(null);

  if (isLoading) return <LoadingSpinner message="Loading voucher..." />;
  if (error) return <ErrorMessage message={error.message} onRetry={refetch} />;

  const money = (amount) => formatCurrency(amount || 0, voucher.currency_code);
  const isDraft = voucher.status === "draft";
  const canApprove = isDraft && hasPermission("voucher_approve") && !isOwn(voucher.created_by);
  const canCancel = isDraft && hasPermission("voucher_create");

  const run = async (mutation, message) => {
    if (!window.confirm(message)) return;
    try {
      const response = await mutation.mutateAsync(voucher.id);
      setLastResult(response?.data);
    } catch {
      // Reported by the api.js interceptor (403 own voucher, 409 attachment/period/budget)
    }
  };

  return (
    <div className="space-y-6">
      <BudgetWarningsNotice data={lastResult} />
      <dl className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <DetailItem label="Number">{voucher.voucher_number}</DetailItem>
        <DetailItem label="Type">{TYPE_LABELS[voucher.voucher_type]}</DetailItem>
        <DetailItem label="Status">
          <DocStatusBadge status={voucher.status} />
        </DetailItem>
        <DetailItem label="Date">{formatDate(voucher.voucher_date)}</DetailItem>
        <DetailItem label="Bank account">{voucher.bank_account_name}</DetailItem>
        <DetailItem label={voucher.voucher_type === "payment" ? "Paid to" : "Received from"}>
          {voucher.counterparty}
        </DetailItem>
        <DetailItem label="Reference">{voucher.reference_number}</DetailItem>
        <DetailItem label="Amount">
          {money(voucher.amount)}
          {voucher.exchange_rate !== 1 ? ` @ ${voucher.exchange_rate}` : ""}
        </DetailItem>
        <DetailItem label="Journal entry">{voucher.journal_entry?.entry_number}</DetailItem>
        <div className="col-span-2 md:col-span-3">
          <DetailItem label="Description">{voucher.description}</DetailItem>
        </div>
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
            {(voucher.lines || []).map((line) => (
              <tr key={line.id}>
                <td className="table-cell">
                  {line.account_code} - {line.account_name}
                </td>
                <td className="table-cell text-gray-500">
                  {line.description || "-"}
                  <DimensionTags line={line} options={dimensionOptions} />
                </td>
                <td className="table-cell text-right">{money(line.amount)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <AttachmentsPanel entityType="voucher" entityId={voucher.id} locked={!isDraft} />

      {isDraft && hasPermission("voucher_approve") && !canApprove && (
        <p className="text-xs text-gray-500">
          You prepared this voucher; another user must approve it (segregation of duties).
        </p>
      )}

      <div className="flex justify-end flex-wrap gap-3 pt-4 border-t border-gray-200 dark:border-gray-700">
        <button className="btn-secondary" onClick={onClose}>
          Close
        </button>
        {canCancel && (
          <button
            className="btn-danger"
            disabled={cancel.isLoading || approve.isLoading}
            onClick={() => run(cancel, `Cancel draft voucher ${voucher.voucher_number}?`)}
          >
            Cancel Voucher
          </button>
        )}
        {canApprove && (
          <button
            className="btn-primary"
            disabled={cancel.isLoading || approve.isLoading}
            onClick={() =>
              run(approve, `Approve and post voucher ${voucher.voucher_number}? It can no longer be changed.`)
            }
          >
            {approve.isLoading ? "Posting..." : "Approve & Post"}
          </button>
        )}
      </div>
    </div>
  );
};

// ---------------------------------------------------------------- tab
const VouchersTab = () => {
  const { formatCurrency, formatDate } = useLanguage();
  const { hasPermission } = useAuth();
  const canCreate = hasPermission("voucher_create");
  const [filters, setFilters] = useState({ voucher_type: "", status: "", bank_account_id: "" });
  const [page, setPage] = useState(1);
  const [showForm, setShowForm] = useState(false);
  const [detailsId, setDetailsId] = useState(null);

  const { data: banksData } = useBankAccounts({ enabled: hasPermission("bank_account_read") });
  const banks = banksData?.bank_accounts || [];
  const { data, isLoading, error, refetch } = useVouchers({ ...filters, page });
  const vouchers = data?.vouchers || [];

  const setFilter = (field) => (e) => {
    setFilters((prev) => ({ ...prev, [field]: e.target.value }));
    setPage(1);
  };

  return (
    <div className="space-y-4">
      <div className="card">
        <div className="card-body grid grid-cols-1 sm:grid-cols-4 gap-4 items-end">
          <Field label="Type">
            <select className="form-select" value={filters.voucher_type} onChange={setFilter("voucher_type")}>
              <option value="">All types</option>
              <option value="payment">Payments</option>
              <option value="receipt">Receipts</option>
            </select>
          </Field>
          <Field label="Status">
            <select className="form-select" value={filters.status} onChange={setFilter("status")}>
              <option value="">All statuses</option>
              <option value="draft">Draft</option>
              <option value="posted">Posted</option>
              <option value="cancelled">Cancelled</option>
            </select>
          </Field>
          <Field label="Bank account">
            <select className="form-select" value={filters.bank_account_id} onChange={setFilter("bank_account_id")}>
              <option value="">All accounts</option>
              {banks.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </select>
          </Field>
          <div className="flex justify-end">
            {canCreate && (
              <button className="btn-primary" onClick={() => setShowForm(true)}>
                <Plus className="h-4 w-4 mr-2" />
                New Voucher
              </button>
            )}
          </div>
        </div>
      </div>

      {isLoading ? (
        <LoadingSpinner message="Loading vouchers..." />
      ) : error ? (
        <ErrorMessage message={error.message} onRetry={refetch} />
      ) : (
        <div className="card overflow-x-auto">
          <table className="table">
            <thead className="bg-gray-50 dark:bg-gray-700">
              <tr>
                <th className="table-header">Number</th>
                <th className="table-header">Date</th>
                <th className="table-header">Type</th>
                <th className="table-header">Bank</th>
                <th className="table-header">Counterparty / Description</th>
                <th className="table-header text-right">Amount</th>
                <th className="table-header">Status</th>
                <th className="table-header"></th>
              </tr>
            </thead>
            <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
              {vouchers.length === 0 ? (
                <EmptyRow colSpan={8}>No vouchers found</EmptyRow>
              ) : (
                vouchers.map((voucher) => (
                  <tr key={voucher.id} className="hover:bg-gray-50 dark:hover:bg-gray-700">
                    <td className="table-cell font-medium">{voucher.voucher_number}</td>
                    <td className="table-cell">{formatDate(voucher.voucher_date)}</td>
                    <td className="table-cell">{TYPE_LABELS[voucher.voucher_type]}</td>
                    <td className="table-cell">{voucher.bank_account_name}</td>
                    <td className="table-cell">
                      <div className="text-sm text-gray-900 dark:text-white">{voucher.counterparty || "-"}</div>
                      <div className="text-xs text-gray-500">{voucher.description}</div>
                    </td>
                    <td className="table-cell text-right">
                      {formatCurrency(voucher.amount, voucher.currency_code)}
                    </td>
                    <td className="table-cell">
                      <DocStatusBadge status={voucher.status} />
                    </td>
                    <td className="table-cell">
                      <button
                        className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400"
                        title="View"
                        onClick={() => setDetailsId(voucher.id)}
                      >
                        <Eye className="h-4 w-4" />
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
          {data?.pages > 1 && (
            <div className="flex items-center justify-between px-4 py-3 border-t border-gray-200 dark:border-gray-700">
              <span className="text-sm text-gray-600 dark:text-gray-300">
                Page {page} of {data.pages} ({data.total} vouchers)
              </span>
              <div className="space-x-2">
                <button className="btn-secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                  Previous
                </button>
                <button className="btn-secondary" disabled={page >= data.pages} onClick={() => setPage(page + 1)}>
                  Next
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      <Modal isOpen={showForm} onClose={() => setShowForm(false)} title="New Voucher" size="2xl">
        {showForm && <VoucherForm banks={banks} onDone={() => setShowForm(false)} />}
      </Modal>
      <Modal isOpen={!!detailsId} onClose={() => setDetailsId(null)} title="Voucher" size="xl">
        {detailsId && <VoucherDetails voucherId={detailsId} onClose={() => setDetailsId(null)} />}
      </Modal>
    </div>
  );
};

export default VouchersTab;

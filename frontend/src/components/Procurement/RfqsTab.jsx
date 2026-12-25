// frontend/src/components/Procurement/RfqsTab.jsx - requests for quotations
// (G24): record supplier quotations against the requisition lines, compare
// them (rank, base total, lowest, excluded / expired) and award one, which
// creates the purchase order. The requester of the requisition cannot award.
import { Award, Eye, Plus } from "lucide-react";
import { useState } from "react";
import { useAuth } from "../../contexts/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import { useCurrencies, useSuppliers } from "../../hooks/useApi/other";
import {
  useAddQuotation,
  useAwardRfq,
  useCancelRfq,
  useRfq,
  useRfqComparison,
  useRfqs,
} from "../../hooks/useApi/procurement";
import { useSegregationOfDuties } from "../../hooks/useSegregationOfDuties";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";
import Modal from "../UI/Modal";
import {
  BackLink,
  DetailItem,
  EmptyRow,
  Field,
  METHOD_LABELS,
  ProcStatusBadge,
  TableShell,
  apiErrorMessage,
  todayIso,
} from "./shared";

const STATUSES = ["open", "awarded", "cancelled"];

// ---------------------------------------------------------------- quotation form
const QuotationForm = ({ rfq, lines, onDone }) => {
  const { t } = useLanguage();
  const { hasPermission } = useAuth();
  const addQuotation = useAddQuotation();
  const { data: suppliersData } = useSuppliers({ per_page: 100, is_active: true });
  const { data: currenciesData } = useCurrencies(
    { is_active: true, per_page: 100 },
    { enabled: hasPermission("currency_read") }
  );
  const suppliers = suppliersData?.suppliers || [];
  const currencies = currenciesData?.currencies || [];
  const [form, setForm] = useState({
    supplier_id: "",
    quote_date: todayIso(),
    valid_until: "",
    currency_id: "",
    quote_reference: "",
    delivery_days: "",
    notes: "",
  });
  const [prices, setPrices] = useState({});
  const [error, setError] = useState("");
  const set = (field) => (e) => setForm((prev) => ({ ...prev, [field]: e.target.value }));
  const total = lines.reduce((sum, l) => sum + (Number(prices[l.id]) || 0) * Number(l.quantity), 0);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    if (!form.supplier_id) return setError(t("Select a supplier."));
    if (lines.some((l) => prices[l.id] === undefined || prices[l.id] === "" || Number(prices[l.id]) < 0)) {
      return setError(t("Enter a unit price for every requisition line."));
    }
    if (form.valid_until && form.valid_until < form.quote_date) {
      return setError(t("The quotation cannot expire before its date."));
    }
    const data = {
      supplier_id: Number(form.supplier_id),
      quote_date: form.quote_date,
      valid_until: form.valid_until || null,
      quote_reference: form.quote_reference.trim() || null,
      delivery_days: form.delivery_days === "" ? null : Number(form.delivery_days),
      notes: form.notes.trim() || null,
      lines: lines.map((l) => ({ requisition_line_id: l.id, unit_price: Number(prices[l.id]) })),
    };
    if (form.currency_id) data.currency_id = Number(form.currency_id);
    try {
      await addQuotation.mutateAsync({ id: rfq.id, data });
      onDone();
    } catch (err) {
      setError(apiErrorMessage(err));
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <Field label={`${t("Supplier")} *`} className="md:col-span-2">
          <select className="form-select" value={form.supplier_id} onChange={set("supplier_id")} required>
            <option value="">{t("Select supplier")}</option>
            {suppliers.map((s) => (
              <option key={s.id} value={s.id}>
                {s.supplier_number} - {s.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("Reference")}>
          <input className="form-input" value={form.quote_reference} onChange={set("quote_reference")} maxLength={50} />
        </Field>
        <Field label={`${t("Quotation date")} *`}>
          <input type="date" className="form-input" value={form.quote_date} onChange={set("quote_date")} required />
        </Field>
        <Field label={t("Valid until")}>
          <input type="date" className="form-input" value={form.valid_until} onChange={set("valid_until")} />
        </Field>
        <Field label={t("Delivery days")}>
          <input type="number" min="0" step="1" className="form-input" value={form.delivery_days} onChange={set("delivery_days")} />
        </Field>
        <Field label={t("Currency")}>
          <select className="form-select" value={form.currency_id} onChange={set("currency_id")}>
            <option value="">{t("Requisition currency")}</option>
            {currencies.map((c) => (
              <option key={c.id} value={c.id}>
                {c.code} - {c.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("Notes")} className="md:col-span-2">
          <input className="form-input" value={form.notes} onChange={set("notes")} />
        </Field>
      </div>
      <TableShell headers={[t("Description"), { label: t("Quantity"), right: true }, { label: t("Unit price"), right: true }]}>
        {lines.map((line) => (
          <tr key={line.id}>
            <td className="table-cell">{line.description}</td>
            <td className="table-cell text-right">{line.quantity}</td>
            <td className="table-cell text-right">
              <input
                type="number"
                min="0"
                step="0.01"
                className="form-input text-sm w-32 inline-block"
                value={prices[line.id] ?? ""}
                onChange={(e) => setPrices((prev) => ({ ...prev, [line.id]: e.target.value }))}
              />
            </td>
          </tr>
        ))}
      </TableShell>
      <p className="text-sm text-right font-medium">
        {t("Total")}: {total.toFixed(2)}
      </p>
      {error && <p className="text-sm text-red-600">{error}</p>}
      <div className="flex justify-end space-x-3 rtl:space-x-reverse">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={addQuotation.isLoading}>
          {t("cancel")}
        </button>
        <button type="submit" className="btn-primary" disabled={addQuotation.isLoading}>
          {addQuotation.isLoading ? t("Saving...") : t("Record quotation")}
        </button>
      </div>
    </form>
  );
};

// ---------------------------------------------------------------- details
const RfqDetails = ({ rfqId, onBack }) => {
  const { t, formatCurrency, formatDate } = useLanguage();
  const { hasPermission } = useAuth();
  const { isOwn } = useSegregationOfDuties();
  const { data: rfq, isLoading, error, refetch } = useRfq(rfqId);
  const { data: comparison } = useRfqComparison(rfqId);
  const award = useAwardRfq();
  const cancel = useCancelRfq();
  const [adding, setAdding] = useState(false);
  const [awarding, setAwarding] = useState(null); // quotation row
  const [justification, setJustification] = useState("");
  const [actionError, setActionError] = useState("");
  const [awardResult, setAwardResult] = useState(null);

  if (isLoading) return <LoadingSpinner message={t("Loading request...")} />;
  if (error) return <ErrorMessage message={apiErrorMessage(error)} onRetry={refetch} />;

  const requisition = rfq.requisition || {};
  const lines = requisition.lines || [];
  const canManage = hasPermission("rfq_manage") && rfq.status === "open";
  const isRequester = isOwn(requisition.created_by);
  const ranked = comparison?.quotations || [];
  const excluded = comparison?.excluded || [];
  const purchaseOrder = awardResult?.purchase_order || rfq.purchase_order;

  const doAward = async () => {
    setActionError("");
    if (!awarding.lowest && !justification.trim()) {
      return setActionError(t("This is not the lowest quotation; give a justification for the selection."));
    }
    try {
      const response = await award.mutateAsync({
        id: rfq.id,
        quotation_id: awarding.id,
        justification: justification.trim() || null,
      });
      setAwardResult(response?.data);
      setAwarding(null);
      setJustification("");
    } catch (err) {
      setActionError(apiErrorMessage(err));
    }
  };

  const doCancel = async () => {
    if (!window.confirm(t("Cancel this request for quotations?"))) return;
    setActionError("");
    try {
      await cancel.mutateAsync(rfq.id);
    } catch (err) {
      setActionError(apiErrorMessage(err));
    }
  };

  return (
    <div className="space-y-6">
      <BackLink onClick={onBack}>{t("Back to requests for quotations")}</BackLink>
      {purchaseOrder && (
        <div className="rounded-md border border-green-300 bg-green-50 p-3 text-sm text-green-800 dark:border-green-700 dark:bg-green-900/20 dark:text-green-300">
          {t("Purchase order created")}: <strong>{purchaseOrder.po_number}</strong>
        </div>
      )}
      {actionError && <p className="text-sm text-red-600">{actionError}</p>}

      <dl className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <DetailItem label={t("Request for quotations")}>{rfq.rfq_number}</DetailItem>
        <DetailItem label={t("status")}>
          <ProcStatusBadge status={rfq.status} />
        </DetailItem>
        <DetailItem label={t("Requisition")}>{rfq.pr_number}</DetailItem>
        <DetailItem label={t("Procurement method")}>{t(METHOD_LABELS[rfq.method] || rfq.method)}</DetailItem>
        <DetailItem label={t("Issue date")}>{formatDate(rfq.issue_date)}</DetailItem>
        <DetailItem label={t("Closing date")}>{rfq.closing_date ? formatDate(rfq.closing_date) : "-"}</DetailItem>
        <DetailItem label={t("Minimum quotations")}>{rfq.min_quotations}</DetailItem>
        <DetailItem label={t("Quotations")}>{rfq.quotation_count}</DetailItem>
        {rfq.selection_justification && (
          <div className="col-span-2 md:col-span-4">
            <DetailItem label={t("Selection justification")}>{rfq.selection_justification}</DetailItem>
          </div>
        )}
      </dl>

      <div>
        <h4 className="text-sm font-medium text-gray-900 dark:text-white mb-2">{t("Requisition lines")}</h4>
        <TableShell headers={["#", t("Description"), { label: t("Quantity"), right: true }, { label: t("Estimated unit price"), right: true }]}>
          {lines.map((line) => (
            <tr key={line.id}>
              <td className="table-cell">{line.line_number}</td>
              <td className="table-cell">{line.description}</td>
              <td className="table-cell text-right">{line.quantity}</td>
              <td className="table-cell text-right">{formatCurrency(line.estimated_unit_price, requisition.currency)}</td>
            </tr>
          ))}
        </TableShell>
      </div>

      <div>
        <div className="flex items-center justify-between mb-2">
          <h4 className="text-sm font-medium text-gray-900 dark:text-white">{t("Quotation comparison")}</h4>
          {canManage && !adding && (
            <button className="btn-secondary btn-sm" onClick={() => setAdding(true)}>
              <Plus className="h-4 w-4 mr-1" />
              {t("Add quotation")}
            </button>
          )}
        </div>
        {comparison && (
          <p className={`text-xs mb-2 ${comparison.enough_quotations ? "text-green-700 dark:text-green-400" : "text-yellow-700 dark:text-yellow-400"}`}>
            {comparison.valid_count} / {comparison.min_quotations} {t("valid quotations")}
            {!comparison.enough_quotations && ` · ${t("more quotations are needed before an award")}`}
          </p>
        )}
        <TableShell
          headers={[
            t("Rank"),
            t("Supplier"),
            t("Reference"),
            t("Valid until"),
            t("Delivery days"),
            { label: t("Total"), right: true },
            { label: t("Base total"), right: true },
            t("status"),
            "",
          ]}
        >
          {ranked.length === 0 && excluded.length === 0 ? (
            <EmptyRow colSpan={9}>{t("No quotations yet")}</EmptyRow>
          ) : (
            <>
              {ranked.map((q) => (
                <tr key={q.id} className={q.lowest ? "bg-green-50 dark:bg-green-900/10" : ""}>
                  <td className="table-cell font-medium">{q.rank}</td>
                  <td className="table-cell">
                    {q.supplier}
                    {q.lowest && <span className="badge badge-success ml-2 rtl:mr-2 rtl:ml-0">{t("Lowest")}</span>}
                  </td>
                  <td className="table-cell">{q.quote_reference || "-"}</td>
                  <td className="table-cell">{q.valid_until ? formatDate(q.valid_until) : "-"}</td>
                  <td className="table-cell">{q.delivery_days ?? "-"}</td>
                  <td className="table-cell text-right">{formatCurrency(q.total_amount, q.currency)}</td>
                  <td className="table-cell text-right">{formatCurrency(q.base_total)}</td>
                  <td className="table-cell">
                    <ProcStatusBadge status={q.status} />
                  </td>
                  <td className="table-cell">
                    {canManage && !isRequester && comparison?.enough_quotations && (
                      <button className="btn-primary btn-sm" onClick={() => setAwarding(q)}>
                        <Award className="h-4 w-4 mr-1" />
                        {t("Award")}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
              {excluded.map((q) => (
                <tr key={q.id} className="text-gray-400">
                  <td className="table-cell">-</td>
                  <td className="table-cell">{q.supplier}</td>
                  <td className="table-cell">{q.quote_reference || "-"}</td>
                  <td className="table-cell">{q.valid_until ? formatDate(q.valid_until) : "-"}</td>
                  <td className="table-cell">{q.delivery_days ?? "-"}</td>
                  <td className="table-cell text-right">{formatCurrency(q.total_amount, q.currency)}</td>
                  <td className="table-cell text-right">-</td>
                  <td className="table-cell">
                    <span className="badge badge-gray">{t("Excluded / expired")}</span>
                  </td>
                  <td className="table-cell" />
                </tr>
              ))}
            </>
          )}
        </TableShell>
        {canManage && isRequester && (
          <p className="text-xs text-gray-500 mt-2">
            {t("You requested this purchase; another user must award it (segregation of duties).")}
          </p>
        )}
      </div>

      {adding && (
        <div className="rounded-lg border border-gray-200 dark:border-gray-700 p-4">
          <h4 className="text-sm font-medium mb-3">{t("Add quotation")}</h4>
          <QuotationForm rfq={rfq} lines={lines} onDone={() => setAdding(false)} />
        </div>
      )}

      {canManage && (
        <div className="flex justify-end pt-4 border-t border-gray-200 dark:border-gray-700">
          <button className="btn-danger" disabled={cancel.isLoading} onClick={doCancel}>
            {t("Cancel request")}
          </button>
        </div>
      )}

      <Modal isOpen={!!awarding} onClose={() => setAwarding(null)} title={t("Award quotation")} size="md">
        {awarding && (
          <div className="space-y-4">
            <p className="text-sm">
              {awarding.supplier} · {formatCurrency(awarding.total_amount, awarding.currency)}
            </p>
            {!awarding.lowest && (
              <p className="text-sm text-yellow-700 dark:text-yellow-400">
                {t("This is not the lowest quotation; a justification is required.")}
              </p>
            )}
            <Field label={`${t("Justification")}${awarding.lowest ? "" : " *"}`}>
              <textarea className="form-input" rows={3} value={justification} onChange={(e) => setJustification(e.target.value)} />
            </Field>
            {actionError && <p className="text-sm text-red-600">{actionError}</p>}
            <div className="flex justify-end space-x-3 rtl:space-x-reverse">
              <button className="btn-secondary" onClick={() => setAwarding(null)}>
                {t("cancel")}
              </button>
              <button className="btn-primary" disabled={award.isLoading} onClick={doAward}>
                {award.isLoading ? t("Saving...") : t("Award and create purchase order")}
              </button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
};

// ---------------------------------------------------------------- list
const RfqsTab = ({ openId, onOpen }) => {
  const { t, formatDate } = useLanguage();
  const [status, setStatus] = useState("");
  const { data, isLoading, error, refetch } = useRfqs({ status });
  const rfqs = data?.rfqs || [];

  if (openId) {
    return (
      <div className="card card-body">
        <RfqDetails rfqId={openId} onBack={() => onOpen(null)} />
      </div>
    );
  }

  return (
    <div className="card card-body space-y-4">
      <select className="form-select w-48" value={status} onChange={(e) => setStatus(e.target.value)}>
        <option value="">{t("All statuses")}</option>
        {STATUSES.map((s) => (
          <option key={s} value={s}>
            {t(s.charAt(0).toUpperCase() + s.slice(1))}
          </option>
        ))}
      </select>
      {isLoading ? (
        <LoadingSpinner message={t("Loading requests...")} />
      ) : error ? (
        <ErrorMessage message={apiErrorMessage(error)} onRetry={refetch} />
      ) : (
        <TableShell
          headers={[
            t("Request for quotations"),
            t("Requisition"),
            t("Procurement method"),
            t("Issue date"),
            t("Closing date"),
            t("Quotations"),
            t("Purchase order"),
            t("status"),
            "",
          ]}
        >
          {rfqs.length === 0 ? (
            <EmptyRow colSpan={9}>{t("No requests for quotations")}</EmptyRow>
          ) : (
            rfqs.map((rfq) => (
              <tr key={rfq.id} className="hover:bg-gray-50 dark:hover:bg-gray-700">
                <td className="table-cell font-medium">{rfq.rfq_number}</td>
                <td className="table-cell">{rfq.pr_number}</td>
                <td className="table-cell">{t(METHOD_LABELS[rfq.method] || rfq.method)}</td>
                <td className="table-cell">{formatDate(rfq.issue_date)}</td>
                <td className="table-cell">{rfq.closing_date ? formatDate(rfq.closing_date) : "-"}</td>
                <td className="table-cell">
                  {rfq.quotation_count} / {rfq.min_quotations}
                </td>
                <td className="table-cell">{rfq.purchase_order?.po_number || "-"}</td>
                <td className="table-cell">
                  <ProcStatusBadge status={rfq.status} />
                </td>
                <td className="table-cell">
                  <button className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400" title={t("view")} onClick={() => onOpen(rfq.id)}>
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

export default RfqsTab;

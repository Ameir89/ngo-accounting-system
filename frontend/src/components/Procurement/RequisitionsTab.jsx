// frontend/src/components/Procurement/RequisitionsTab.jsx - purchase
// requisitions (G24): draft -> submitted -> approved -> ordered (or
// cancelled; reject returns a submitted one to draft). An approved
// requisition goes to a request for quotations, or straight to a purchase
// order when its threshold needs a single quotation.
import { Eye, Plus, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { useAuth } from "../../contexts/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import { useAccounts } from "../../hooks/useApi/accounts";
import { useCurrencies, useSuppliers } from "../../hooks/useApi/other";
import {
  useApproveRequisition,
  useCancelRequisition,
  useCreateRfq,
  useDeleteRequisition,
  useDirectPurchaseOrder,
  useRejectRequisition,
  useRequisition,
  useRequisitions,
  useSaveRequisition,
  useSubmitRequisition,
} from "../../hooks/useApi/procurement";
import { useSegregationOfDuties } from "../../hooks/useSegregationOfDuties";
import { useDimensionOptions } from "../Forms/LineDimensions";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";
import Modal from "../UI/Modal";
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

const STATUSES = ["draft", "submitted", "approved", "ordered", "cancelled"];
const LINE_ACCOUNT_TYPES = ["expense", "asset"];

const emptyLine = () => ({
  description: "",
  quantity: "1",
  estimated_unit_price: "",
  account_id: "",
  budget_line_id: "",
  grant_id: "",
});

const lineTotal = (line) => (Number(line.quantity) || 0) * (Number(line.estimated_unit_price) || 0);

// ---------------------------------------------------------------- threshold
export const ThresholdNotice = ({ threshold, currency }) => {
  const { t, formatCurrency } = useLanguage();
  if (!threshold) return null;
  return (
    <div className="rounded-md border border-indigo-200 bg-indigo-50 p-3 text-sm text-indigo-900 dark:border-indigo-800 dark:bg-indigo-900/20 dark:text-indigo-200">
      <p className="font-medium">
        {t("Procurement method")}: {t(METHOD_LABELS[threshold.method] || threshold.method)} ·{" "}
        {t("Minimum quotations")}: {threshold.min_quotations}
      </p>
      <p className="text-xs mt-1">
        {t("Amount in base currency")}: {formatCurrency(threshold.amount || 0, currency)}
        {(threshold.rules || []).length > 0 &&
          ` · ${t("Rules applied")}: ${threshold.rules
            .map((r) => `${r.donor ? `${r.donor}: ` : ""}${r.min_amount}${r.max_amount !== null ? `-${r.max_amount}` : "+"}`)
            .join(", ")}`}
      </p>
    </div>
  );
};

// ---------------------------------------------------------------- form
const RequisitionForm = ({ requisition, onDone }) => {
  const { t, formatCurrency } = useLanguage();
  const { hasPermission } = useAuth();
  const save = useSaveRequisition();
  const options = useDimensionOptions();
  const { data: accountsData } = useAccounts({ per_page: 1000 });
  const { data: currenciesData } = useCurrencies(
    { is_active: true, per_page: 100 },
    { enabled: hasPermission("currency_read") }
  );
  const accounts = useMemo(
    () =>
      (accountsData?.accounts || []).filter(
        (a) => a.is_active && a.is_postable !== false && LINE_ACCOUNT_TYPES.includes(a.account_type)
      ),
    [accountsData]
  );
  const currencies = currenciesData?.currencies || [];
  const [form, setForm] = useState({
    request_date: requisition?.request_date || todayIso(),
    needed_by: requisition?.needed_by || "",
    project_id: requisition?.project_id ? String(requisition.project_id) : "",
    currency_id: requisition?.currency_id ? String(requisition.currency_id) : "",
    justification: requisition?.justification || "",
  });
  const [lines, setLines] = useState(() =>
    requisition?.lines?.length
      ? requisition.lines.map((l) => ({
          description: l.description,
          quantity: String(l.quantity),
          estimated_unit_price: String(l.estimated_unit_price),
          account_id: l.account_id ? String(l.account_id) : "",
          budget_line_id: l.budget_line_id ? String(l.budget_line_id) : "",
          grant_id: l.grant_id ? String(l.grant_id) : "",
        }))
      : [emptyLine()]
  );
  const [formError, setFormError] = useState("");
  const set = (field) => (e) => setForm((prev) => ({ ...prev, [field]: e.target.value }));
  const setLine = (index, field, value) =>
    setLines((prev) =>
      prev.map((line, i) => {
        if (i !== index) return line;
        const next = { ...line, [field]: value };
        if (field === "account_id") next.budget_line_id = "";
        return next;
      })
    );
  const total = lines.reduce((sum, line) => sum + lineTotal(line), 0);
  const currencyCode = currencies.find((c) => String(c.id) === form.currency_id)?.code;

  const budgetLinesFor = (line) =>
    options.budgetLines.filter(
      (b) =>
        line.account_id &&
        b.account_id === Number(line.account_id) &&
        (!form.project_id || !b.budget_project_id || String(b.budget_project_id) === form.project_id)
    );

  const handleSubmit = async (e) => {
    e.preventDefault();
    setFormError("");
    if (form.needed_by && form.needed_by < form.request_date) {
      return setFormError(t("The needed-by date cannot be before the request date."));
    }
    const payloadLines = [];
    for (const [index, line] of lines.entries()) {
      if (!line.description.trim() && !line.estimated_unit_price) continue;
      if (!line.description.trim() || !(Number(line.quantity) > 0) || Number(line.estimated_unit_price) < 0 || line.estimated_unit_price === "") {
        return setFormError(`${t("Line")} ${index + 1}: ${t("description, a positive quantity and a unit price are required.")}`);
      }
      payloadLines.push({
        description: line.description.trim(),
        quantity: Number(line.quantity),
        estimated_unit_price: Number(line.estimated_unit_price),
        account_id: line.account_id ? Number(line.account_id) : null,
        budget_line_id: line.budget_line_id ? Number(line.budget_line_id) : null,
        grant_id: line.grant_id ? Number(line.grant_id) : null,
      });
    }
    if (!payloadLines.length) return setFormError(t("Add at least one line."));
    const data = {
      request_date: form.request_date,
      needed_by: form.needed_by || null,
      project_id: form.project_id ? Number(form.project_id) : null,
      justification: form.justification.trim() || null,
      lines: payloadLines,
    };
    if (form.currency_id) data.currency_id = Number(form.currency_id);
    try {
      await save.mutateAsync({ id: requisition?.id, data });
      onDone();
    } catch (error) {
      setFormError(apiErrorMessage(error));
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <Field label={`${t("Request date")} *`}>
          <input type="date" className="form-input" value={form.request_date} onChange={set("request_date")} required />
        </Field>
        <Field label={t("Needed by")}>
          <input type="date" className="form-input" value={form.needed_by} onChange={set("needed_by")} />
        </Field>
        <Field label={t("Project")}>
          <select className="form-select" value={form.project_id} onChange={set("project_id")}>
            <option value="">{t("No project")}</option>
            {options.projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.code ? `${p.code} - ` : ""}
                {p.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("Currency")}>
          <select className="form-select" value={form.currency_id} onChange={set("currency_id")}>
            <option value="">{t("Base currency")}</option>
            {currencies.map((c) => (
              <option key={c.id} value={c.id}>
                {c.code} - {c.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("Justification")} className="md:col-span-4">
          <textarea className="form-input" rows={2} value={form.justification} onChange={set("justification")} />
        </Field>
      </div>

      <div className="rounded-lg border border-gray-200 dark:border-gray-700">
        <div className="flex items-center justify-between px-4 py-2 bg-gray-50 dark:bg-gray-700/50 border-b border-gray-200 dark:border-gray-700">
          <h4 className="text-sm font-medium text-gray-900 dark:text-white">{t("Lines")}</h4>
          <button type="button" className="btn-secondary btn-sm" onClick={() => setLines((prev) => [...prev, emptyLine()])}>
            <Plus className="h-4 w-4 mr-1" />
            {t("Add Line")}
          </button>
        </div>
        <div className="divide-y divide-gray-200 dark:divide-gray-700">
          {lines.map((line, index) => {
            const budgetLines = budgetLinesFor(line);
            return (
              <div key={index} className="p-3 grid grid-cols-12 gap-2 items-end">
                <Field label={t("Description")} className="col-span-12 md:col-span-4">
                  <input className="form-input text-sm" value={line.description} onChange={(e) => setLine(index, "description", e.target.value)} />
                </Field>
                <Field label={t("Quantity")} className="col-span-4 md:col-span-2">
                  <input type="number" min="0.01" step="0.01" className="form-input text-sm" value={line.quantity} onChange={(e) => setLine(index, "quantity", e.target.value)} />
                </Field>
                <Field label={t("Estimated unit price")} className="col-span-4 md:col-span-2">
                  <input type="number" min="0" step="0.01" className="form-input text-sm" value={line.estimated_unit_price} onChange={(e) => setLine(index, "estimated_unit_price", e.target.value)} />
                </Field>
                <div className="col-span-3 md:col-span-3 text-sm text-right pb-2 text-gray-700 dark:text-gray-300">
                  {formatCurrency(lineTotal(line), currencyCode)}
                </div>
                <div className="col-span-1 pb-1 text-right">
                  <button
                    type="button"
                    className="text-red-600 hover:text-red-800 disabled:opacity-40"
                    title={t("Remove line")}
                    disabled={lines.length === 1}
                    onClick={() => setLines((prev) => prev.filter((_, i) => i !== index))}
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
                <Field label={t("Account")} className="col-span-12 md:col-span-4">
                  <select className="form-select text-sm" value={line.account_id} onChange={(e) => setLine(index, "account_id", e.target.value)}>
                    <option value="">{t("No account")}</option>
                    {accounts.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.code} - {a.name}
                      </option>
                    ))}
                  </select>
                </Field>
                <Field label={t("Budget line")} className="col-span-12 md:col-span-4">
                  <select
                    className="form-select text-sm"
                    value={line.budget_line_id}
                    disabled={!line.account_id}
                    onChange={(e) => setLine(index, "budget_line_id", e.target.value)}
                  >
                    <option value="">
                      {!line.account_id ? t("Select an account first") : budgetLines.length ? t("No budget line") : t("No approved budget line for this account")}
                    </option>
                    {budgetLines.map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.budget_name}
                        {b.cost_center_name ? ` / ${b.cost_center_name}` : ""}
                      </option>
                    ))}
                  </select>
                </Field>
                <Field label={t("Grant")} className="col-span-12 md:col-span-4">
                  <select className="form-select text-sm" value={line.grant_id} onChange={(e) => setLine(index, "grant_id", e.target.value)}>
                    <option value="">{t("No grant")}</option>
                    {options.grants.map((g) => (
                      <option key={g.id} value={g.id}>
                        {g.grant_number} - {g.title}
                      </option>
                    ))}
                  </select>
                </Field>
              </div>
            );
          })}
        </div>
        <div className="px-4 py-2 text-right text-sm font-medium border-t border-gray-200 dark:border-gray-700">
          {t("Estimated total")}: {formatCurrency(total, currencyCode)}
        </div>
      </div>

      {formError && <p className="text-sm text-red-600">{formError}</p>}
      <div className="flex justify-end space-x-3 rtl:space-x-reverse pt-4 border-t border-gray-200 dark:border-gray-700">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={save.isLoading}>
          {t("cancel")}
        </button>
        <button type="submit" className="btn-primary" disabled={save.isLoading}>
          {save.isLoading ? t("Saving...") : t("Save Draft")}
        </button>
      </div>
    </form>
  );
};

// ---------------------------------------------------------------- direct PO
const DirectOrderForm = ({ requisition, onDone }) => {
  const { t } = useLanguage();
  const { hasPermission } = useAuth();
  const { data: suppliersData } = useSuppliers({ per_page: 100, is_active: true });
  const directOrder = useDirectPurchaseOrder();
  const suppliers = suppliersData?.suppliers || [];
  const [supplierId, setSupplierId] = useState("");
  const [prices, setPrices] = useState(() =>
    Object.fromEntries((requisition.lines || []).map((l) => [l.id, String(l.estimated_unit_price)]))
  );
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    if (!supplierId) return setError(t("Select a supplier."));
    try {
      const response = await directOrder.mutateAsync({
        id: requisition.id,
        supplier_id: Number(supplierId),
        unit_prices: Object.fromEntries(Object.entries(prices).map(([k, v]) => [k, Number(v) || 0])),
      });
      setResult(response?.data);
    } catch (err) {
      setError(apiErrorMessage(err));
    }
  };

  if (!hasPermission("supplier_read")) {
    return <p className="text-sm text-gray-500">{t("Choosing a supplier needs the supplier_read permission.")}</p>;
  }
  if (result) {
    return (
      <div className="space-y-3">
        <p className="text-sm text-green-700 dark:text-green-400">
          {t("Purchase order created")}: <strong>{result.po_number}</strong>
        </p>
        <p className="text-xs text-gray-500">{t("It must be approved under Suppliers > Purchase orders or the Purchase orders tab.")}</p>
        <div className="flex justify-end">
          <button className="btn-primary" onClick={onDone}>
            {t("Close")}
          </button>
        </div>
      </div>
    );
  }
  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <Field label={`${t("Supplier")} *`}>
        <select className="form-select" value={supplierId} onChange={(e) => setSupplierId(e.target.value)} required>
          <option value="">{t("Select supplier")}</option>
          {suppliers.map((s) => (
            <option key={s.id} value={s.id}>
              {s.supplier_number} - {s.name}
            </option>
          ))}
        </select>
      </Field>
      <TableShell headers={[t("Description"), { label: t("Quantity"), right: true }, { label: t("Unit price"), right: true }]}>
        {(requisition.lines || []).map((line) => (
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
      {error && <p className="text-sm text-red-600">{error}</p>}
      <div className="flex justify-end space-x-3 rtl:space-x-reverse">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={directOrder.isLoading}>
          {t("cancel")}
        </button>
        <button type="submit" className="btn-primary" disabled={directOrder.isLoading}>
          {directOrder.isLoading ? t("Saving...") : t("Create purchase order")}
        </button>
      </div>
    </form>
  );
};

// ---------------------------------------------------------------- details
const RequisitionDetails = ({ requisitionId, onBack, onEdit, onOpenRfq }) => {
  const { t, formatCurrency, formatDate } = useLanguage();
  const { hasPermission } = useAuth();
  const { isOwn } = useSegregationOfDuties();
  const { data: pr, isLoading, error, refetch } = useRequisition(requisitionId);
  const options = useDimensionOptions();
  const submit = useSubmitRequisition();
  const approve = useApproveRequisition();
  const reject = useRejectRequisition();
  const cancel = useCancelRequisition();
  const remove = useDeleteRequisition();
  const createRfq = useCreateRfq();
  const [lastResult, setLastResult] = useState(null);
  const [actionError, setActionError] = useState("");
  const [modal, setModal] = useState(null); // approve | reject | rfq | direct
  const [text, setText] = useState("");

  if (isLoading) return <LoadingSpinner message={t("Loading requisition...")} />;
  if (error) return <ErrorMessage message={apiErrorMessage(error)} onRetry={refetch} />;

  const money = (amount) => formatCurrency(amount || 0, pr.currency);
  const threshold = pr.threshold;
  const canCreate = hasPermission("requisition_create");
  const canApprove = hasPermission("requisition_approve") && pr.status === "submitted";
  const own = isOwn(pr.created_by);
  const hasOpenRfq = (pr.rfqs || []).some((r) => r.status === "open");
  const busy = [submit, approve, reject, cancel, remove, createRfq].some((m) => m.isLoading);
  const grantName = (id) => options.grants.find((g) => g.id === id)?.grant_number || id;
  const budgetName = (id) => options.budgetLines.find((b) => b.id === id)?.budget_name || id;

  const run = async (fn) => {
    setActionError("");
    try {
      const response = await fn();
      setLastResult(response?.data);
      setModal(null);
      setText("");
      return response;
    } catch (err) {
      setActionError(apiErrorMessage(err));
      return null;
    }
  };

  const closeModal = () => {
    setModal(null);
    setText("");
  };

  return (
    <div className="space-y-6">
      <BackLink onClick={onBack}>{t("Back to requisitions")}</BackLink>
      <BudgetWarningsNotice data={lastResult} />
      {actionError && <p className="text-sm text-red-600">{actionError}</p>}

      <dl className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <DetailItem label={t("Requisition")}>{pr.pr_number}</DetailItem>
        <DetailItem label={t("status")}>
          <ProcStatusBadge status={pr.status} />
        </DetailItem>
        <DetailItem label={t("Request date")}>{formatDate(pr.request_date)}</DetailItem>
        <DetailItem label={t("Needed by")}>{pr.needed_by ? formatDate(pr.needed_by) : "-"}</DetailItem>
        <DetailItem label={t("Project")}>{pr.project}</DetailItem>
        <DetailItem label={t("Estimated total")}>{money(pr.estimated_total)}</DetailItem>
        <DetailItem label={t("Requests for quotations")}>
          {(pr.rfqs || []).map((r) => (
            <button key={r.id} className="text-indigo-600 dark:text-indigo-400 mr-2" onClick={() => onOpenRfq?.(r.id)}>
              {r.rfq_number} ({t(r.status)})
            </button>
          ))}
        </DetailItem>
        <DetailItem label={t("Purchase orders")}>
          {(pr.purchase_orders || []).map((po) => `${po.po_number} (${t(po.status)})`).join(", ")}
        </DetailItem>
        {pr.justification && (
          <div className="col-span-2 md:col-span-4">
            <DetailItem label={t("Justification")}>{pr.justification}</DetailItem>
          </div>
        )}
        {pr.review_notes && (
          <div className="col-span-2 md:col-span-4">
            <DetailItem label={t("Review notes")}>{pr.review_notes}</DetailItem>
          </div>
        )}
      </dl>

      <ThresholdNotice threshold={threshold} />

      <TableShell
        headers={[
          "#",
          t("Description"),
          { label: t("Quantity"), right: true },
          { label: t("Estimated unit price"), right: true },
          { label: t("Total"), right: true },
          t("Budget line"),
          t("Grant"),
        ]}
      >
        {(pr.lines || []).length === 0 ? (
          <EmptyRow colSpan={7}>{t("No lines")}</EmptyRow>
        ) : (
          pr.lines.map((line) => (
            <tr key={line.id}>
              <td className="table-cell">{line.line_number}</td>
              <td className="table-cell">{line.description}</td>
              <td className="table-cell text-right">{line.quantity}</td>
              <td className="table-cell text-right">{money(line.estimated_unit_price)}</td>
              <td className="table-cell text-right">{money(line.estimated_total)}</td>
              <td className="table-cell text-gray-500">{line.budget_line_id ? budgetName(line.budget_line_id) : "-"}</td>
              <td className="table-cell text-gray-500">{line.grant_id ? grantName(line.grant_id) : "-"}</td>
            </tr>
          ))
        )}
      </TableShell>

      {canApprove && own && (
        <p className="text-xs text-gray-500">
          {t("You prepared this requisition; another user must approve it (segregation of duties).")}
        </p>
      )}

      <div className="flex justify-end flex-wrap gap-3 pt-4 border-t border-gray-200 dark:border-gray-700">
        {pr.status === "draft" && canCreate && (
          <>
            <button
              className="btn-danger"
              disabled={busy}
              onClick={() => window.confirm(t("Delete this draft requisition?")) && run(() => remove.mutateAsync(pr.id)).then((r) => r && onBack())}
            >
              {t("delete")}
            </button>
            <button className="btn-secondary" disabled={busy} onClick={() => onEdit(pr)}>
              {t("edit")}
            </button>
            <button className="btn-primary" disabled={busy} onClick={() => run(() => submit.mutateAsync(pr.id))}>
              {t("Submit for approval")}
            </button>
          </>
        )}
        {["submitted", "approved"].includes(pr.status) && canCreate && (
          <button
            className="btn-danger"
            disabled={busy}
            onClick={() => window.confirm(t("Cancel this requisition? Open requests for quotations are cancelled too.")) && run(() => cancel.mutateAsync({ id: pr.id }))}
          >
            {t("Cancel requisition")}
          </button>
        )}
        {canApprove && (
          <button className="btn-secondary" disabled={busy} onClick={() => setModal("reject")}>
            {t("Reject")}
          </button>
        )}
        {canApprove && !own && (
          <button className="btn-primary" disabled={busy} onClick={() => setModal("approve")}>
            {t("Approve")}
          </button>
        )}
        {pr.status === "approved" && hasPermission("rfq_manage") && !hasOpenRfq && (
          <button className="btn-primary" disabled={busy} onClick={() => setModal("rfq")}>
            {t("Request quotations")}
          </button>
        )}
        {pr.status === "approved" && hasPermission("purchase_order_create") && threshold?.min_quotations === 1 && (
          <button className="btn-primary" disabled={busy} onClick={() => setModal("direct")}>
            {t("Direct purchase order")}
          </button>
        )}
      </div>

      <Modal isOpen={modal === "approve"} onClose={closeModal} title={t("Approve requisition")} size="md">
        <div className="space-y-4">
          <ThresholdNotice threshold={threshold} />
          <Field label={t("Notes")}>
            <textarea className="form-input" rows={2} value={text} onChange={(e) => setText(e.target.value)} />
          </Field>
          {actionError && <p className="text-sm text-red-600">{actionError}</p>}
          <div className="flex justify-end space-x-3 rtl:space-x-reverse">
            <button className="btn-secondary" onClick={closeModal}>{t("cancel")}</button>
            <button className="btn-primary" disabled={busy} onClick={() => run(() => approve.mutateAsync({ id: pr.id, notes: text.trim() }))}>
              {approve.isLoading ? t("Saving...") : t("Approve")}
            </button>
          </div>
        </div>
      </Modal>

      <Modal isOpen={modal === "reject"} onClose={closeModal} title={t("Reject requisition")} size="md">
        <div className="space-y-4">
          <Field label={`${t("Reason")} *`}>
            <textarea className="form-input" rows={3} value={text} onChange={(e) => setText(e.target.value)} />
          </Field>
          {actionError && <p className="text-sm text-red-600">{actionError}</p>}
          <div className="flex justify-end space-x-3 rtl:space-x-reverse">
            <button className="btn-secondary" onClick={closeModal}>{t("cancel")}</button>
            <button
              className="btn-danger"
              disabled={busy || !text.trim()}
              onClick={() => run(() => reject.mutateAsync({ id: pr.id, reason: text.trim() }))}
            >
              {t("Reject")}
            </button>
          </div>
        </div>
      </Modal>

      <Modal isOpen={modal === "rfq"} onClose={closeModal} title={t("Request quotations")} size="md">
        <div className="space-y-4">
          <ThresholdNotice threshold={threshold} />
          <Field label={t("Closing date")}>
            <input type="date" className="form-input" value={text} onChange={(e) => setText(e.target.value)} />
          </Field>
          {actionError && <p className="text-sm text-red-600">{actionError}</p>}
          <div className="flex justify-end space-x-3 rtl:space-x-reverse">
            <button className="btn-secondary" onClick={closeModal}>{t("cancel")}</button>
            <button
              className="btn-primary"
              disabled={busy}
              onClick={async () => {
                const response = await run(() => createRfq.mutateAsync({ id: pr.id, closing_date: text || null }));
                if (response?.data?.id) onOpenRfq?.(response.data.id);
              }}
            >
              {t("Issue request")}
            </button>
          </div>
        </div>
      </Modal>

      <Modal isOpen={modal === "direct"} onClose={closeModal} title={t("Direct purchase order")} size="lg">
        {modal === "direct" && <DirectOrderForm requisition={pr} onDone={closeModal} />}
      </Modal>
    </div>
  );
};

// ---------------------------------------------------------------- list
const RequisitionsTab = ({ onOpenRfq }) => {
  const { t, formatCurrency, formatDate } = useLanguage();
  const { hasPermission } = useAuth();
  const [status, setStatus] = useState("");
  const [view, setView] = useState({ mode: "list" }); // list | form | detail
  const { data, isLoading, error, refetch } = useRequisitions({ status });
  const requisitions = data?.requisitions || [];

  if (view.mode === "form") {
    return (
      <div className="card card-body space-y-4">
        <h3 className="text-lg font-medium text-gray-900 dark:text-white">
          {view.requisition ? `${t("Edit requisition")} ${view.requisition.pr_number}` : t("New requisition")}
        </h3>
        <RequisitionForm
          requisition={view.requisition}
          onDone={() => setView(view.requisition ? { mode: "detail", id: view.requisition.id } : { mode: "list" })}
        />
      </div>
    );
  }
  if (view.mode === "detail") {
    return (
      <div className="card card-body">
        <RequisitionDetails
          requisitionId={view.id}
          onBack={() => setView({ mode: "list" })}
          onEdit={(requisition) => setView({ mode: "form", requisition })}
          onOpenRfq={onOpenRfq}
        />
      </div>
    );
  }

  return (
    <div className="card card-body space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <select className="form-select w-48" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">{t("All statuses")}</option>
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {t(s.charAt(0).toUpperCase() + s.slice(1))}
            </option>
          ))}
        </select>
        {hasPermission("requisition_create") && (
          <button className="btn-primary" onClick={() => setView({ mode: "form" })}>
            <Plus className="h-4 w-4 mr-2" />
            {t("New requisition")}
          </button>
        )}
      </div>
      {isLoading ? (
        <LoadingSpinner message={t("Loading requisitions...")} />
      ) : error ? (
        <ErrorMessage message={apiErrorMessage(error)} onRetry={refetch} />
      ) : (
        <TableShell
          headers={[
            t("Requisition"),
            t("Request date"),
            t("Needed by"),
            t("Project"),
            { label: t("Estimated total"), right: true },
            t("status"),
            "",
          ]}
        >
          {requisitions.length === 0 ? (
            <EmptyRow colSpan={7}>{t("No requisitions")}</EmptyRow>
          ) : (
            requisitions.map((pr) => (
              <tr key={pr.id} className="hover:bg-gray-50 dark:hover:bg-gray-700">
                <td className="table-cell font-medium">{pr.pr_number}</td>
                <td className="table-cell">{formatDate(pr.request_date)}</td>
                <td className="table-cell">{pr.needed_by ? formatDate(pr.needed_by) : "-"}</td>
                <td className="table-cell">{pr.project || "-"}</td>
                <td className="table-cell text-right">{formatCurrency(pr.estimated_total || 0, pr.currency)}</td>
                <td className="table-cell">
                  <ProcStatusBadge status={pr.status} />
                </td>
                <td className="table-cell">
                  <button
                    className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400"
                    title={t("view")}
                    onClick={() => setView({ mode: "detail", id: pr.id })}
                  >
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

export default RequisitionsTab;

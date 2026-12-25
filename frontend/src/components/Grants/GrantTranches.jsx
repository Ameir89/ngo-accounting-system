// frontend/src/components/Grants/GrantTranches.jsx - planned and received
// grant tranches. Receiving a tranche posts it to the ledger.
import { Ban, Download, Edit, Plus, Save } from "lucide-react";
import { useState } from "react";
import { useLanguage } from "../../contexts/LanguageContext";
import {
  useCancelTranche,
  useCreateTranche,
  useGrantTranches,
  useReceiveTranche,
  useUpdateTranche,
} from "../../hooks/useApi/grants";
import { useBankAccounts } from "../../hooks/useApi/treasury";
import { EmptyRow, Field, todayIso } from "../Treasury/shared";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";
import { InlinePanel, numOrNull, ProgressBar, SectionTitle, StatCard, useFmtDate } from "./shared";

const TRANCHE_BADGES = { planned: "badge-info", received: "badge-success", cancelled: "badge-gray" };

const GrantTranches = ({ grant, can }) => {
  const { t, formatCurrency } = useLanguage();
  const fmtDate = useFmtDate();
  const { data, isLoading, error, refetch } = useGrantTranches(grant.id);
  const cancelTranche = useCancelTranche();
  const [editing, setEditing] = useState(null); // tranche or {} for a new one
  const [receiving, setReceiving] = useState(null); // tranche

  if (isLoading) return <LoadingSpinner message={t("gmLoadingTranches", "Loading tranches...")} />;
  if (error) return <ErrorMessage message={error.response?.data?.message || error.message} onRetry={refetch} />;

  const tranches = data?.tranches || [];
  const currency = data?.currency;
  const grantAmount = data?.grant_amount || 0;
  const received = data?.received_total || 0;
  const planned = tranches
    .filter((tr) => tr.status === "planned")
    .reduce((sum, tr) => sum + (tr.amount || 0), 0);

  const statusText = (status) =>
    ({
      planned: t("gmPlanned", "Planned"),
      received: t("gmReceivedStatus", "Received"),
      cancelled: t("gmCancelled", "Cancelled"),
    }[status] || status);

  const handleCancel = async (tranche) => {
    if (
      !window.confirm(
        `${t("gmCancelTrancheConfirm", "Cancel tranche")} ${tranche.tranche_number}?`
      )
    )
      return;
    try {
      await cancelTranche.mutateAsync(tranche.id);
    } catch {
      // Reported by the api.js interceptor
    }
  };

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <StatCard label={t("gmGrantAmount", "Grant amount")} value={formatCurrency(grantAmount, currency)} />
        <StatCard
          label={t("gmReceived", "Received")}
          value={formatCurrency(received, currency)}
          hint={<ProgressBar value={grantAmount ? (received / grantAmount) * 100 : 0} color="bg-green-500" />}
        />
        <StatCard label={t("gmPlannedOpen", "Still planned")} value={formatCurrency(planned, currency)} />
      </div>

      <SectionTitle
        action={
          can.update && (
            <button className="btn-primary btn-sm" onClick={() => setEditing({})}>
              <Plus className="h-4 w-4 mr-1" />
              {t("gmAddTranche", "Add tranche")}
            </button>
          )
        }
      >
        {t("gmTranches", "Tranches")} ({tranches.length})
      </SectionTitle>

      {editing && (
        <InlinePanel
          title={editing.id ? t("gmEditTranche", "Edit tranche") : t("gmAddTranche", "Add tranche")}
          onClose={() => setEditing(null)}
        >
          <TrancheForm
            key={editing.id || "new"}
            grantId={grant.id}
            tranche={editing.id ? editing : null}
            currency={currency}
            onDone={() => setEditing(null)}
          />
        </InlinePanel>
      )}

      {receiving && (
        <InlinePanel
          title={`${t("gmReceiveTranche", "Receive tranche")} ${receiving.tranche_number}`}
          onClose={() => setReceiving(null)}
        >
          <ReceiveForm
            key={receiving.id}
            tranche={receiving}
            currency={currency}
            onDone={() => setReceiving(null)}
          />
        </InlinePanel>
      )}

      <div className="overflow-x-auto">
        <table className="table">
          <thead className="bg-gray-50 dark:bg-gray-700">
            <tr>
              <th className="table-header">#</th>
              <th className="table-header">{t("gmDescription", "Description")}</th>
              <th className="table-header">{t("gmExpectedDate", "Expected")}</th>
              <th className="table-header text-right">{t("gmAmount", "Amount")}</th>
              <th className="table-header">{t("gmStatus", "Status")}</th>
              <th className="table-header">{t("gmReceivedCol", "Received")}</th>
              <th className="table-header">{t("gmJournalEntry", "Journal entry")}</th>
              <th className="table-header">{t("gmActions", "Actions")}</th>
            </tr>
          </thead>
          <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
            {tranches.length === 0 ? (
              <EmptyRow colSpan={8}>{t("gmNoTranches", "No tranches planned yet")}</EmptyRow>
            ) : (
              tranches.map((tranche) => (
                <tr key={tranche.id}>
                  <td className="table-cell">{tranche.tranche_number}</td>
                  <td className="table-cell">
                    <div className="text-sm">{tranche.description || "-"}</div>
                    {tranche.conditions && (
                      <div className="text-xs text-gray-500 max-w-xs truncate" title={tranche.conditions}>
                        {tranche.conditions}
                      </div>
                    )}
                  </td>
                  <td className="table-cell">{fmtDate(tranche.expected_date)}</td>
                  <td className="table-cell text-right">{formatCurrency(tranche.amount, currency)}</td>
                  <td className="table-cell">
                    <span className={`badge ${TRANCHE_BADGES[tranche.status] || "badge-gray"}`}>
                      {statusText(tranche.status)}
                    </span>
                    {tranche.overdue && (
                      <span className="badge badge-danger ml-1">{t("gmOverdue", "Overdue")}</span>
                    )}
                  </td>
                  <td className="table-cell text-sm">
                    {tranche.status === "received" ? (
                      <>
                        <div>{formatCurrency(tranche.received_amount ?? tranche.amount, currency)}</div>
                        <div className="text-xs text-gray-500">
                          {fmtDate(tranche.received_date)}
                          {tranche.exchange_rate ? ` @ ${tranche.exchange_rate}` : ""}
                        </div>
                      </>
                    ) : (
                      "-"
                    )}
                  </td>
                  <td className="table-cell text-sm">{tranche.journal_entry?.entry_number || "-"}</td>
                  <td className="table-cell">
                    {tranche.status === "planned" && (
                      <div className="flex items-center gap-x-2">
                        {can.receive && (
                          <button
                            className="text-green-600 hover:text-green-800"
                            title={t("gmReceive", "Receive")}
                            onClick={() => setReceiving(tranche)}
                          >
                            <Download className="h-4 w-4" />
                          </button>
                        )}
                        {can.update && (
                          <>
                            <button
                              className="text-indigo-600 hover:text-indigo-900"
                              title={t("gmEdit", "Edit")}
                              onClick={() => setEditing(tranche)}
                            >
                              <Edit className="h-4 w-4" />
                            </button>
                            <button
                              className="text-red-600 hover:text-red-800"
                              title={t("gmCancelTranche", "Cancel tranche")}
                              disabled={cancelTranche.isLoading}
                              onClick={() => handleCancel(tranche)}
                            >
                              <Ban className="h-4 w-4" />
                            </button>
                          </>
                        )}
                      </div>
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

const TrancheForm = ({ grantId, tranche, currency, onDone }) => {
  const { t } = useLanguage();
  const createTranche = useCreateTranche();
  const updateTranche = useUpdateTranche();
  const [values, setValues] = useState({
    amount: tranche?.amount ?? "",
    expected_date: tranche?.expected_date || "",
    description: tranche?.description || "",
    conditions: tranche?.conditions || "",
  });
  const loading = createTranche.isLoading || updateTranche.isLoading;
  const setField = (name, value) => setValues((prev) => ({ ...prev, [name]: value }));
  const valid = Number(values.amount) > 0 && values.expected_date;

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!valid) return;
    const data = {
      amount: Number(values.amount),
      expected_date: values.expected_date,
      description: values.description.trim() || null,
      conditions: values.conditions.trim() || null,
    };
    try {
      if (tranche) await updateTranche.mutateAsync({ trancheId: tranche.id, data });
      else await createTranche.mutateAsync({ grantId, data });
      onDone();
    } catch {
      // Reported by the api.js interceptor
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <Field label={`${t("gmAmount", "Amount")} (${currency || ""}) *`}>
          <input
            type="number"
            min="0.01"
            step="0.01"
            className="form-input"
            value={values.amount}
            onChange={(e) => setField("amount", e.target.value)}
          />
        </Field>
        <Field label={`${t("gmExpectedDate", "Expected")} *`}>
          <input
            type="date"
            className="form-input"
            value={values.expected_date}
            onChange={(e) => setField("expected_date", e.target.value)}
          />
        </Field>
      </div>
      <Field label={t("gmDescription", "Description")}>
        <input
          type="text"
          maxLength={200}
          className="form-input"
          value={values.description}
          onChange={(e) => setField("description", e.target.value)}
        />
      </Field>
      <Field label={t("gmConditions", "Conditions")}>
        <textarea
          rows={2}
          className="form-textarea"
          value={values.conditions}
          onChange={(e) => setField("conditions", e.target.value)}
        />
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

const ReceiveForm = ({ tranche, currency, onDone }) => {
  const { t, formatCurrency } = useLanguage();
  const receive = useReceiveTranche();
  const { data: banksData, isLoading: banksLoading } = useBankAccounts();
  // Only bank accounts in the grant currency can receive the tranche
  const banks = (banksData?.bank_accounts || []).filter(
    (bank) => bank.is_active !== false && bank.currency_code === currency
  );
  const [values, setValues] = useState({
    bank_account_id: "",
    amount: tranche.amount,
    received_date: todayIso(),
    exchange_rate: "",
  });
  const setField = (name, value) => setValues((prev) => ({ ...prev, [name]: value }));
  const valid = values.bank_account_id && Number(values.amount) > 0 && values.received_date;

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!valid) return;
    const data = {
      trancheId: tranche.id,
      bank_account_id: Number(values.bank_account_id),
      amount: Number(values.amount),
      received_date: values.received_date,
    };
    const rate = numOrNull(values.exchange_rate);
    if (rate) data.exchange_rate = rate;
    try {
      await receive.mutateAsync(data);
      onDone();
    } catch {
      // Reported by the api.js interceptor
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <p className="text-sm text-gray-600 dark:text-gray-400">
        {t("gmTrancheAmount", "Tranche amount")}: {formatCurrency(tranche.amount, currency)} -{" "}
        {t("gmExpectedDate", "Expected")} {tranche.expected_date}
      </p>
      <Field
        label={`${t("gmBankAccount", "Bank account")} *`}
        hint={t("gmBankCurrencyHint", "Only bank accounts in the grant currency are listed.")}
      >
        <select
          className="form-select"
          value={values.bank_account_id}
          disabled={banksLoading}
          onChange={(e) => setField("bank_account_id", e.target.value)}
        >
          <option value="">
            {banksLoading ? t("loading", "Loading...") : t("gmSelectBank", "Select bank account")}
          </option>
          {banks.map((bank) => (
            <option key={bank.id} value={bank.id}>
              {bank.name} ({bank.currency_code})
            </option>
          ))}
        </select>
        {!banksLoading && banks.length === 0 && (
          <p className="mt-1 text-xs text-red-600">
            {t("gmNoBankInCurrency", "No active bank account in this currency.")} ({currency})
          </p>
        )}
      </Field>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <Field label={`${t("gmAmount", "Amount")} *`}>
          <input
            type="number"
            min="0.01"
            step="0.01"
            className="form-input"
            value={values.amount}
            onChange={(e) => setField("amount", e.target.value)}
          />
        </Field>
        <Field label={`${t("gmDate", "Date")} *`}>
          <input
            type="date"
            className="form-input"
            value={values.received_date}
            onChange={(e) => setField("received_date", e.target.value)}
          />
        </Field>
        <Field label={t("gmExchangeRateOptional", "Exchange rate (optional)")}>
          <input
            type="number"
            min="0"
            step="0.000001"
            className="form-input"
            value={values.exchange_rate}
            onChange={(e) => setField("exchange_rate", e.target.value)}
          />
        </Field>
      </div>
      <div className="flex justify-end gap-x-3">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={receive.isLoading}>
          {t("cancel", "Cancel")}
        </button>
        <button type="submit" className="btn-success" disabled={receive.isLoading || !valid}>
          <Download className="h-4 w-4 mr-2" />
          {receive.isLoading ? t("gmPosting", "Posting...") : t("gmReceiveAndPost", "Receive and post")}
        </button>
      </div>
    </form>
  );
};

export default GrantTranches;

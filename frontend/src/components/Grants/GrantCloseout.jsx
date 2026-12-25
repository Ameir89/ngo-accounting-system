// frontend/src/components/Grants/GrantCloseout.jsx - release of spent funds
// from restriction and the grant closeout (preview, then confirm with refund
// or retain of the unspent balance).
import { AlertTriangle, Lock, Unlock } from "lucide-react";
import { useState } from "react";
import { useLanguage } from "../../contexts/LanguageContext";
import { useCloseoutGrant, useGrantCloseoutPreview, useReleaseGrant } from "../../hooks/useApi/grants";
import { Field, todayIso } from "../Treasury/shared";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";
import { ReadOnlyNotice, SectionTitle, StatCard, useFmtDate } from "./shared";

const defaultCloseDate = (grant) => {
  const today = todayIso();
  const end = grant.timeline?.end_date;
  return end && end < today ? end : today;
};

const GrantCloseout = ({ grant, terms, can, currency }) => {
  const { t } = useLanguage();
  const fmtDate = useFmtDate();

  if (terms.closed) {
    return (
      <div className="space-y-3">
        <ReadOnlyNotice>
          <p className="font-medium flex items-center">
            <Lock className="h-4 w-4 mr-1" />
            {t("gmGrantClosed", "This grant is closed and read-only.")}
          </p>
          <p className="mt-1">
            {t("gmClosedOn", "Closed")}: {fmtDate(terms.closed_at)} -{" "}
            {terms.closeout_treatment === "refund"
              ? t("gmTreatmentRefund", "Refund to donor")
              : t("gmTreatmentRetain", "Retain")}
          </p>
          {terms.closeout_notes && <p className="mt-1 whitespace-pre-line">{terms.closeout_notes}</p>}
        </ReadOnlyNotice>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <ReleaseSection grant={grant} can={can} />
      <CloseoutSection grant={grant} can={can} currency={currency} />
    </div>
  );
};

const ReleaseSection = ({ grant, can }) => {
  const { t } = useLanguage();
  const release = useReleaseGrant();
  const [asOf, setAsOf] = useState(todayIso());
  const [result, setResult] = useState(null);

  const handleRelease = async () => {
    try {
      const response = await release.mutateAsync({ grantId: grant.id, as_of: asOf });
      setResult(response?.data || null);
    } catch {
      // Reported by the api.js interceptor
    }
  };

  return (
    <div className="rounded-lg border border-gray-200 dark:border-gray-700 p-4">
      <SectionTitle>{t("gmReleaseTitle", "Release from restriction")}</SectionTitle>
      <p className="text-sm text-gray-600 dark:text-gray-400 mb-3">
        {t(
          "gmReleaseHelp",
          "Moves restricted net assets equal to the eligible spending up to the date into unrestricted net assets."
        )}
      </p>
      {can.receive ? (
        <div className="flex flex-wrap items-end gap-3">
          <Field label={t("gmAsOf", "As of")}>
            <input type="date" className="form-input" value={asOf} onChange={(e) => setAsOf(e.target.value)} />
          </Field>
          <button type="button" className="btn-primary" onClick={handleRelease} disabled={release.isLoading || !asOf}>
            <Unlock className="h-4 w-4 mr-2" />
            {release.isLoading ? t("gmPosting", "Posting...") : t("gmRelease", "Release")}
          </button>
          {result && (
            <span className="text-sm text-gray-600 dark:text-gray-400">
              {result.message}
              {result.entry?.entry_number ? ` (${result.entry.entry_number})` : ""}
            </span>
          )}
        </div>
      ) : (
        <p className="text-xs text-gray-500">{t("gmNoReceivePerm", "You do not have permission to record grant funds.")}</p>
      )}
    </div>
  );
};

const CloseoutSection = ({ grant, can, currency }) => {
  const { t, formatCurrency, formatNumber } = useLanguage();
  // Ledger figures of the preview are in the base currency
  const baseAmount = (value) =>
    `${formatNumber(Math.round((Number(value) || 0) * 100) / 100)} (${t("gmBase", "base")})`;
  const closeout = useCloseoutGrant();
  const [closeDate, setCloseDate] = useState(defaultCloseDate(grant));
  const [treatment, setTreatment] = useState("refund");
  const [notes, setNotes] = useState("");
  const { data: preview, isLoading, error, refetch } = useGrantCloseoutPreview(grant.id, closeDate);

  const handleCloseout = async () => {
    if (
      !window.confirm(
        t(
          "gmCloseoutConfirm",
          "Close out this grant? Planned tranches are cancelled, the ledger entries are posted and the grant becomes read-only."
        )
      )
    )
      return;
    try {
      await closeout.mutateAsync({
        grantId: grant.id,
        treatment,
        close_date: closeDate,
        notes: notes.trim() || null,
      });
    } catch {
      // Reported by the api.js interceptor
    }
  };

  return (
    <div className="rounded-lg border border-gray-200 dark:border-gray-700 p-4 space-y-4">
      <SectionTitle>{t("gmCloseoutTitle", "Grant closeout")}</SectionTitle>
      <Field label={t("gmCloseDate", "Close date")}>
        <input
          type="date"
          className="form-input w-auto"
          value={closeDate}
          onChange={(e) => setCloseDate(e.target.value)}
        />
      </Field>

      {isLoading ? (
        <LoadingSpinner message={t("gmLoadingPreview", "Loading closeout preview...")} />
      ) : error ? (
        <ErrorMessage message={error.response?.data?.message || error.message} onRetry={refetch} />
      ) : (
        preview && (
          <>
            <div className="grid grid-cols-2 lg:grid-cols-3 gap-3">
              <StatCard label={t("gmReceived", "Received")} value={formatCurrency(preview.received || 0, currency)} />
              <StatCard label={t("gmSpent", "Spent")} value={baseAmount(preview.spent)} />
              <StatCard label={t("gmUnspent", "Unspent balance")} value={baseAmount(preview.unspent_balance)} />
              <StatCard label={t("gmToRelease", "Still to release")} value={baseAmount(preview.to_release)} />
              <StatCard
                label={t("gmUncollected", "Uncollected receivable")}
                value={baseAmount(preview.uncollected_receivable)}
              />
              <StatCard
                label={t("gmPendingEntries", "Unposted entries")}
                value={preview.pending_entries || 0}
                tone={preview.pending_entries ? "text-red-600" : ""}
              />
            </div>
            {(preview.pending_entries > 0 || (preview.planned_tranches || []).length > 0) && (
              <div className="rounded-md border border-yellow-300 bg-yellow-50 p-3 text-sm text-yellow-800 dark:border-yellow-700 dark:bg-yellow-900/20 dark:text-yellow-300">
                <p className="font-medium flex items-center">
                  <AlertTriangle className="h-4 w-4 mr-1" />
                  {t("gmBeforeClosing", "Before closing")}
                </p>
                <ul className="mt-1 list-disc ps-5">
                  {preview.pending_entries > 0 && (
                    <li>
                      {preview.pending_entries}{" "}
                      {t("gmPendingEntriesHelp", "draft or pending journal entries are tagged with this grant")}
                    </li>
                  )}
                  {(preview.planned_tranches || []).length > 0 && (
                    <li>
                      {t("gmPlannedWillCancel", "Planned tranches that will be cancelled")}:{" "}
                      {preview.planned_tranches.join(", ")}
                    </li>
                  )}
                </ul>
              </div>
            )}
          </>
        )
      )}

      {can.closeout ? (
        <div className="space-y-3">
          <Field label={t("gmTreatment", "Unspent balance treatment")}>
            <div className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
              <label className="flex items-center gap-x-2">
                <input
                  type="radio"
                  name="treatment"
                  value="refund"
                  checked={treatment === "refund"}
                  onChange={() => setTreatment("refund")}
                />
                {t("gmTreatmentRefund", "Refund to donor")}
              </label>
              <label className="flex items-center gap-x-2">
                <input
                  type="radio"
                  name="treatment"
                  value="retain"
                  checked={treatment === "retain"}
                  onChange={() => setTreatment("retain")}
                />
                {t("gmTreatmentRetain", "Retain")}
              </label>
            </div>
          </Field>
          <Field label={t("gmNotes", "Notes")}>
            <textarea rows={2} className="form-textarea" value={notes} onChange={(e) => setNotes(e.target.value)} />
          </Field>
          <div className="flex justify-end">
            <button
              type="button"
              className="btn-danger"
              onClick={handleCloseout}
              disabled={closeout.isLoading || !closeDate}
            >
              <Lock className="h-4 w-4 mr-2" />
              {closeout.isLoading ? t("gmPosting", "Posting...") : t("gmConfirmCloseout", "Close out grant")}
            </button>
          </div>
        </div>
      ) : (
        <p className="text-xs text-gray-500">
          {t("gmNoCloseoutPerm", "You do not have permission to close out grants.")}
        </p>
      )}
    </div>
  );
};

export default GrantCloseout;

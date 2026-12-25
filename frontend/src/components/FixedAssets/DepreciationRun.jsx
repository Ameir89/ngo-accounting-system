// frontend/src/components/FixedAssets/DepreciationRun.jsx
// Monthly depreciation into the ledger (G21): preview a month, run it (one
// journal entry for all due assets; idempotent per month) and discard an
// unposted run. A scheduled job charges the previous month on the 1st of each
// month, so this is for catch-up and first use.
import { CheckCircle, Clock, Play, RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";
import toast from "react-hot-toast";
import { Link } from "react-router-dom";
import { useAuth } from "../../contexts/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import {
  useDepreciationPreview,
  useDiscardDepreciationEntry,
  useRunDepreciation,
} from "../../hooks/useApi/other";
import LoadingSpinner from "../UI/LoadingSpinner";

const pad = (n) => String(n).padStart(2, "0");

const monthKey = (date) => `${date.getFullYear()}-${pad(date.getMonth() + 1)}`;

export const lastMonth = () => {
  const now = new Date();
  return monthKey(new Date(now.getFullYear(), now.getMonth() - 1, 1));
};

const STATUS_BADGES = {
  due: ["badge-info", "Due"],
  already_charged: ["badge-success", "Already charged"],
  nothing_due: ["badge-gray", "Nothing due"],
  blocked: ["badge-danger", "Blocked"],
};

const DepreciationRun = ({ onClose }) => {
  const { t, formatCurrency, formatDate } = useLanguage();
  const { hasPermission } = useAuth();
  const canRun = hasPermission("asset_update");
  const [period, setPeriod] = useState(lastMonth);
  const [result, setResult] = useState(null);
  const [discarded, setDiscarded] = useState(false);

  const preview = useDepreciationPreview(period);
  const runMutation = useRunDepreciation();
  const discardMutation = useDiscardDepreciationEntry();

  const rows = preview.data?.assets || [];
  const dueCount = rows.filter((row) => row.status === "due").length;

  const changePeriod = (value) => {
    setPeriod(value);
    setResult(null);
    setDiscarded(false);
  };

  const handleRun = async () => {
    if (
      !window.confirm(
        `${t("Charge depreciation for")} ${period}? ${t(
          "One journal entry is created for all due assets."
        )}`
      )
    )
      return;
    try {
      const response = await runMutation.mutateAsync(period);
      const data = response.data;
      setResult(data);
      setDiscarded(false);
      if (!data.entry_id) toast.success(t("Nothing to charge for this month."));
      else if (data.posted) toast.success(t("Depreciation posted to the ledger."));
      else toast.success(t("Depreciation entry submitted for approval."));
      preview.refetch();
    } catch {
      // The API layer already showed the error (e.g. closed period).
    }
  };

  const handleDiscard = async () => {
    if (!result?.entry_id) return;
    if (
      !window.confirm(
        `${t("Discard depreciation entry")} ${result.entry_number}? ${t(
          "Its charges are undone and the month can be run again."
        )}`
      )
    )
      return;
    try {
      await discardMutation.mutateAsync(result.entry_id);
      setDiscarded(true);
      toast.success(t("Depreciation entry discarded"));
      preview.refetch();
    } catch {
      // The API layer already showed the error.
    }
  };

  return (
    <div className="space-y-6">
      <p className="text-sm text-gray-600 dark:text-gray-400">
        {t(
          "Depreciation for the previous month is charged automatically on the 1st of each month. Use this to catch up on earlier months or for the first run."
        )}
      </p>

      <div className="flex flex-wrap items-end gap-4">
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
            {t("Month")}
          </label>
          <input
            type="month"
            className="form-input"
            value={period}
            max={monthKey(new Date())}
            onChange={(e) => e.target.value && changePeriod(e.target.value)}
          />
        </div>
        <button
          type="button"
          className="btn-secondary"
          onClick={() => preview.refetch()}
          disabled={preview.isFetching}
        >
          <RefreshCw className="h-4 w-4 me-2" />
          {t("Refresh preview")}
        </button>
        {canRun && (
          <button
            type="button"
            className="btn-primary"
            onClick={handleRun}
            disabled={runMutation.isLoading || preview.isFetching || dueCount === 0}
            title={dueCount === 0 ? t("No assets are due for this month.") : undefined}
          >
            <Play className="h-4 w-4 me-2" />
            {runMutation.isLoading ? t("Running...") : t("Run depreciation")}
          </button>
        )}
      </div>

      {result && (
        <RunResult
          result={result}
          discarded={discarded}
          canDiscard={canRun}
          discarding={discardMutation.isLoading}
          onDiscard={handleDiscard}
        />
      )}

      <div>
        <div className="flex items-center justify-between mb-2">
          <h4 className="text-sm font-medium text-gray-900 dark:text-white">
            {t("Preview")}
            {preview.data?.period_end &&
              ` - ${t("period ending")} ${formatDate(preview.data.period_end)}`}
          </h4>
          {preview.data && (
            <span className="text-sm font-semibold text-gray-900 dark:text-white">
              {t("Total due")}: {formatCurrency(preview.data.total || 0)}
            </span>
          )}
        </div>
        {preview.isLoading ? (
          <LoadingSpinner />
        ) : preview.isError ? (
          <p className="text-sm text-red-600">
            {preview.error?.response?.data?.message || t("Could not load the preview.")}
          </p>
        ) : rows.length === 0 ? (
          <p className="text-sm text-gray-500 dark:text-gray-400">
            {t("No active assets to depreciate.")}
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="table">
              <thead className="bg-gray-50 dark:bg-gray-700">
                <tr>
                  <th className="table-header text-start">{t("Asset")}</th>
                  <th className="table-header text-end">{t("Amount")}</th>
                  <th className="table-header text-start">{t("status")}</th>
                  <th className="table-header text-start">{t("Notes")}</th>
                </tr>
              </thead>
              <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">
                {rows.map((row) => {
                  const [badgeClass, label] = STATUS_BADGES[row.status] || ["badge-gray", row.status];
                  return (
                    <tr key={row.asset_id}>
                      <td className="table-cell">
                        <div className="text-sm font-medium text-gray-900 dark:text-white">
                          {row.name}
                        </div>
                        <div className="text-xs text-gray-500 dark:text-gray-400">
                          {row.asset_number}
                        </div>
                      </td>
                      <td className="table-cell text-end">
                        {formatCurrency(row.amount || 0)}
                      </td>
                      <td className="table-cell">
                        <span className={`badge ${badgeClass}`}>{t(label)}</span>
                      </td>
                      <td
                        className={`table-cell text-sm ${
                          row.status === "blocked" ? "text-red-600 dark:text-red-400" : "text-gray-500 dark:text-gray-400"
                        }`}
                      >
                        {row.message || "-"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="flex justify-end pt-4 border-t border-gray-200 dark:border-gray-700">
        <button type="button" className="btn-secondary" onClick={onClose}>
          {t("Close")}
        </button>
      </div>
    </div>
  );
};

const RunResult = ({ result, discarded, canDiscard, discarding, onDiscard }) => {
  const { t, formatCurrency } = useLanguage();

  if (!result.entry_id) {
    return (
      <div className="rounded-lg border border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-700 p-4 text-sm text-gray-700 dark:text-gray-300">
        {t("Nothing to charge: this month has already been charged or no asset is due.")}
        <SkippedList skipped={result.skipped} />
      </div>
    );
  }

  return (
    <div
      className={`rounded-lg border p-4 text-sm space-y-2 ${
        discarded
          ? "border-gray-300 bg-gray-50 dark:bg-gray-700 dark:border-gray-600"
          : result.posted
          ? "border-green-300 bg-green-50 dark:bg-green-900/20 dark:border-green-800"
          : "border-yellow-300 bg-yellow-50 dark:bg-yellow-900/20 dark:border-yellow-800"
      }`}
    >
      <div className="flex items-start gap-2">
        {result.posted ? (
          <CheckCircle className="h-5 w-5 text-green-600 flex-shrink-0" />
        ) : (
          <Clock className="h-5 w-5 text-yellow-600 flex-shrink-0" />
        )}
        <div className="text-gray-800 dark:text-gray-200">
          <p className="font-medium">
            {t("Journal entry")} <span dir="ltr">{result.entry_number}</span>:{" "}
            {result.assets_charged} {t("assets charged")}, {t("total")}{" "}
            {formatCurrency(result.total || 0)}
          </p>
          {discarded ? (
            <p>{t("This run was discarded. The month can be run again.")}</p>
          ) : result.posted ? (
            <p>{t("The entry was posted to the ledger.")}</p>
          ) : (
            <p>
              {t("The entry was submitted and awaits approval in")}{" "}
              <Link to="/journal-entries" className="text-indigo-600 hover:underline dark:text-indigo-400">
                {t("journalEntries")}
              </Link>
              . {t("It is posted once approved.")}
            </p>
          )}
        </div>
      </div>
      <SkippedList skipped={result.skipped} />
      {!result.posted && !discarded && canDiscard && (
        <div className="flex justify-end">
          <button
            type="button"
            className="btn-secondary text-red-600 dark:text-red-400"
            onClick={onDiscard}
            disabled={discarding}
          >
            <Trash2 className="h-4 w-4 me-2" />
            {discarding ? t("Discarding...") : t("Discard this run")}
          </button>
        </div>
      )}
    </div>
  );
};

const SkippedList = ({ skipped }) => {
  const { t } = useLanguage();
  if (!skipped || skipped.length === 0) return null;
  return (
    <div className="mt-2">
      <p className="font-medium text-gray-800 dark:text-gray-200">{t("Skipped assets")}:</p>
      <ul className="list-disc ps-5 text-gray-700 dark:text-gray-300">
        {skipped.map((item, index) => (
          <li key={`${item.asset_number}-${index}`}>
            <span dir="ltr">{item.asset_number}</span>: {item.message}
          </li>
        ))}
      </ul>
    </div>
  );
};

export default DepreciationRun;

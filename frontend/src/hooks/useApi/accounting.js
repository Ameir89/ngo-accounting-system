// frontend/src/hooks/useApi/accounting.js - fiscal years, accounting periods,
// year-end close and FX revaluation. Shapes follow backend/api/periods.py and
// backend/api/currencies.py (POST /currencies/revaluation).
//
// HTTP errors are already toasted by the axios interceptor in services/api.js
// (409 messages explain closed periods or unposted entries), so these hooks
// only toast on success.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import toast from "react-hot-toast";
import { apiService } from "../../services/api";
import { defaultQueryOptions } from "./core";

const pickData = (response) => response.data;

// GET /fiscal-years -> { fiscal_years: [{ ..., periods: [...] }] }
export const useFiscalYears = (options = {}) =>
  useQuery({
    queryKey: ["fiscal-years"],
    queryFn: () => apiService.fiscalYears.getAll(),
    select: (response) => response.data?.fiscal_years || [],
    ...defaultQueryOptions,
    staleTime: 60 * 1000,
    ...options,
  });

// GET /fiscal-years/<id>/closing-preview ->
//   { fiscal_year, surplus, pending_entries, lines }
export const useClosingPreview = (yearId, options = {}) =>
  useQuery({
    queryKey: ["fiscal-years", "closing-preview", yearId],
    queryFn: () => apiService.fiscalYears.getClosingPreview(yearId),
    select: pickData,
    enabled: !!yearId,
    ...defaultQueryOptions,
    staleTime: 0,
    ...options,
  });

const usePeriodMutation = (mutationFn, successMessage, extraKeys = []) => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: (response) => {
      queryClient.invalidateQueries({ queryKey: ["fiscal-years"] });
      extraKeys.forEach((key) => queryClient.invalidateQueries({ queryKey: key }));
      toast.success(response?.data?.message || successMessage);
      return response.data;
    },
    onError: (error) => console.error(successMessage, error),
  });
};

// { name, start_date, end_date } -> creates the year with monthly periods
export const useCreateFiscalYear = () =>
  usePeriodMutation(
    (data) => apiService.fiscalYears.create(data),
    "Fiscal year created"
  );

// Posts the closing entry to net assets and locks every period of the year.
export const useCloseFiscalYear = () =>
  usePeriodMutation(
    (id) => apiService.fiscalYears.close(id),
    "Fiscal year closed",
    [["journal-entries"], ["reports"], ["dashboard"]]
  );

// { periodId, action: 'close' | 'reopen' | 'lock' }. Locking is final.
const PERIOD_ACTIONS = {
  close: (id) => apiService.fiscalYears.closePeriod(id),
  reopen: (id) => apiService.fiscalYears.reopenPeriod(id),
  lock: (id) => apiService.fiscalYears.lockPeriod(id),
};

export const useChangePeriodStatus = () =>
  usePeriodMutation(
    ({ periodId, action }) => PERIOD_ACTIONS[action](periodId),
    "Accounting period updated"
  );

// { as_of_date, rates?, dry_run? } -> { as_of_date, dry_run, currencies }
// A dry run only previews; it changes nothing, so it does not toast.
export const useFxRevaluation = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data) => apiService.currencies.revalue(data),
    onSuccess: (response, variables) => {
      if (variables?.dry_run) return;
      queryClient.invalidateQueries({ queryKey: ["journal-entries"] });
      queryClient.invalidateQueries({ queryKey: ["reports"] });
      queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      const posted = (response.data?.currencies || []).filter((c) => c.entry);
      toast.success(
        posted.length
          ? `Revaluation posted: ${posted.map((c) => c.entry.entry_number).join(", ")}`
          : "Revaluation complete: no differences to post"
      );
    },
    onError: (error) => console.error("FX revaluation failed", error),
  });
};

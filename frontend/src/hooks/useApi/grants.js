// frontend/src/hooks/useApi/grants.js - advanced grant management (G22):
// terms, tranches, donor budget categories, eligibility rules, donor
// financial report, release from restriction and closeout
// (backend/api/grant_management.py, under /grants).
//
// HTTP errors (with the backend message) are toasted by the axios
// interceptor in services/api.js, so these hooks only toast on success.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import toast from "react-hot-toast";
import { apiService } from "../../services/api";
import { notifyBudgetWarnings } from "../../utils/budgetWarnings";
import { defaultQueryOptions } from "./core";

const pickData = (response) => response.data;
const gm = apiService.grantManagement;

// Everything under ["grants"] (list, summary, detail and the keys below) is
// refreshed after a change; postings also touch the ledger views.
const GRANT_KEYS = [["grants"], ["journal-entries"], ["dashboard"], ["reports"], ["treasury"]];

const grantQuery = (grantId, key, queryFn, options = {}) => ({
  queryKey: ["grants", grantId, "manage", ...key],
  queryFn,
  select: pickData,
  enabled: !!grantId,
  ...defaultQueryOptions,
  staleTime: 30 * 1000,
  ...options,
});

const useGrantMutation = (mutationFn, successMessage) => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: (response) => {
      GRANT_KEYS.forEach((queryKey) => queryClient.invalidateQueries({ queryKey }));
      notifyBudgetWarnings(response?.data);
      toast.success(response?.data?.message || successMessage);
      return response?.data;
    },
    onError: (error) => console.error(successMessage, error),
  });
};

// ===== TERMS =====
export const useGrantTerms = (grantId) =>
  useQuery(grantQuery(grantId, ["terms"], () => gm.getTerms(grantId)));

// { grantId, data: { revenue_recognition?, revenue_account_id?, cost_share_amount?, flexibility_pct? } }
export const useUpdateGrantTerms = () =>
  useGrantMutation(({ grantId, data }) => gm.updateTerms(grantId, data), "Grant terms saved");

// { grantId, date?, exchange_rate? }
export const useRecognizeGrant = () =>
  useGrantMutation(({ grantId, ...data }) => gm.recognize(grantId, data), "Grant recognized");

// ===== TRANCHES =====
export const useGrantTranches = (grantId) =>
  useQuery(grantQuery(grantId, ["tranches"], () => gm.getTranches(grantId)));

export const useCreateTranche = () =>
  useGrantMutation(({ grantId, data }) => gm.createTranche(grantId, data), "Tranche added");

export const useUpdateTranche = () =>
  useGrantMutation(({ trancheId, data }) => gm.updateTranche(trancheId, data), "Tranche updated");

export const useCancelTranche = () =>
  useGrantMutation((trancheId) => gm.cancelTranche(trancheId), "Tranche cancelled");

// { trancheId, bank_account_id, amount?, received_date?, exchange_rate? }
export const useReceiveTranche = () =>
  useGrantMutation(
    ({ trancheId, ...data }) => gm.receiveTranche(trancheId, data),
    "Tranche received and posted"
  );

// ===== DONOR BUDGET CATEGORIES =====
export const useGrantCategories = (grantId) =>
  useQuery(grantQuery(grantId, ["categories"], () => gm.getCategories(grantId)));

export const useCreateGrantCategory = () =>
  useGrantMutation(({ grantId, data }) => gm.createCategory(grantId, data), "Category added");

export const useUpdateGrantCategory = () =>
  useGrantMutation(
    ({ categoryId, data }) => gm.updateCategory(categoryId, data),
    "Category updated"
  );

export const useDeleteGrantCategory = () =>
  useGrantMutation((categoryId) => gm.deleteCategory(categoryId), "Category deleted");

// ===== ELIGIBILITY RULES =====
// Grant rules plus the donor's rules that apply to the grant
export const useGrantRules = (grantId) =>
  useQuery(grantQuery(grantId, ["rules"], () => gm.getRules(grantId)));

export const useDonorRules = (donorId) =>
  useQuery({
    queryKey: ["grants", "donor-rules", donorId],
    queryFn: () => gm.getDonorRules({ donor_id: donorId }),
    select: pickData,
    enabled: !!donorId,
    ...defaultQueryOptions,
    staleTime: 30 * 1000,
  });

export const useCreateGrantRule = () =>
  useGrantMutation(({ grantId, data }) => gm.createRule(grantId, data), "Rule added");

export const useCreateDonorRule = () =>
  useGrantMutation((data) => gm.createDonorRule(data), "Donor rule added");

export const useUpdateGrantRule = () =>
  useGrantMutation(({ ruleId, data }) => gm.updateRule(ruleId, data), "Rule updated");

export const useDeactivateGrantRule = () =>
  useGrantMutation((ruleId) => gm.deactivateRule(ruleId), "Rule deactivated");

// ===== RELEASE / REPORT / CLOSEOUT =====
// { grantId, as_of? }
export const useReleaseGrant = () =>
  useGrantMutation(({ grantId, ...data }) => gm.release(grantId, data), "Released from restriction");

export const useGrantFinancialReport = (grantId, asOf) =>
  useQuery(
    grantQuery(grantId, ["financial-report", asOf || ""], () =>
      gm.getFinancialReport(grantId, asOf ? { as_of: asOf } : {})
    )
  );

export const useGrantCloseoutPreview = (grantId, closeDate, options = {}) =>
  useQuery(
    grantQuery(
      grantId,
      ["closeout-preview", closeDate || ""],
      () => gm.getCloseoutPreview(grantId, closeDate ? { close_date: closeDate } : {}),
      { staleTime: 0, ...options }
    )
  );

// { grantId, treatment: 'refund'|'retain', close_date?, notes? }
export const useCloseoutGrant = () =>
  useGrantMutation(({ grantId, ...data }) => gm.closeout(grantId, data), "Grant closed out");

/** Download the donor report as CSV through the authenticated client. */
export const downloadGrantReportCsv = async (grantId, asOf, grantNumber) => {
  const response = await gm.downloadFinancialReport(grantId, asOf ? { as_of: asOf } : {});
  const blob =
    response.data instanceof Blob ? response.data : new Blob([response.data], { type: "text/csv" });
  const url = window.URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `grant-${grantNumber || grantId}-${asOf || "report"}.csv`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(url);
};

// frontend/src/hooks/useApi/treasury.js - bank accounts, receipt/payment
// vouchers, bank statements and reconciliation, staff advances
// (backend/api/treasury.py, blueprint /treasury).
//
// HTTP errors are already toasted by the axios interceptor in services/api.js,
// so these hooks only toast on success (plus budget warnings when present).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import toast from "react-hot-toast";
import { apiService } from "../../services/api";
import { notifyBudgetWarnings } from "../../utils/budgetWarnings";
import { cleanParams } from "./admin";
import { defaultQueryOptions } from "./core";

const pickData = (response) => response.data;

const TREASURY = ["treasury"];
const POSTING_KEYS = [["journal-entries"], ["dashboard"], ["reports"], ["budgets"]];

const useTreasuryMutation = (mutationFn, successMessage, extraKeys = []) => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: (response) => {
      [TREASURY, ...extraKeys].forEach((queryKey) =>
        queryClient.invalidateQueries({ queryKey })
      );
      notifyBudgetWarnings(response?.data);
      toast.success(response?.data?.message || successMessage);
      return response?.data;
    },
    onError: (error) => console.error(successMessage, error),
  });
};

const treasuryQuery = (queryKey, queryFn, options = {}) => ({
  queryKey: [...TREASURY, ...queryKey],
  queryFn,
  select: pickData,
  ...defaultQueryOptions,
  staleTime: 30 * 1000,
  ...options,
});

// ===== BANK ACCOUNTS =====
// -> { bank_accounts: [{ id, name, account_code, currency_code, is_active, ledger_balance, ... }] }
export const useBankAccounts = (options = {}) =>
  useQuery(
    treasuryQuery(["bank-accounts"], () => apiService.treasury.getBankAccounts(), options)
  );

export const useCreateBankAccount = () =>
  useTreasuryMutation(
    (data) => apiService.treasury.createBankAccount(data),
    "Bank account created"
  );

export const useUpdateBankAccount = () =>
  useTreasuryMutation(
    ({ id, data }) => apiService.treasury.updateBankAccount(id, data),
    "Bank account updated"
  );

// ===== VOUCHERS =====
// -> { vouchers, total, pages, current_page }
export const useVouchers = (params = {}, options = {}) =>
  useQuery(
    treasuryQuery(
      ["vouchers", params],
      () => apiService.treasury.getVouchers(cleanParams(params)),
      { keepPreviousData: true, ...options }
    )
  );

export const useVoucher = (id) =>
  useQuery(
    treasuryQuery(["voucher", id], () => apiService.treasury.getVoucher(id), {
      enabled: !!id,
      staleTime: 0,
    })
  );

export const useCreateVoucher = () =>
  useTreasuryMutation(
    (data) => apiService.treasury.createVoucher(data),
    "Voucher saved as draft"
  );

// Posts the voucher (status 'posted'); may return budget_warnings.
export const useApproveVoucher = () =>
  useTreasuryMutation(
    (id) => apiService.treasury.approveVoucher(id),
    "Voucher approved and posted",
    POSTING_KEYS
  );

export const useCancelVoucher = () =>
  useTreasuryMutation(
    (id) => apiService.treasury.cancelVoucher(id),
    "Voucher cancelled"
  );

// ===== STATEMENTS & RECONCILIATION =====
export const useBankStatements = (bankId, options = {}) =>
  useQuery(
    treasuryQuery(["statements", bankId], () => apiService.treasury.getStatements(bankId), {
      enabled: !!bankId,
      ...options,
    })
  );

export const useBankStatement = (id) =>
  useQuery(
    treasuryQuery(["statement", id], () => apiService.treasury.getStatement(id), {
      enabled: !!id,
      staleTime: 0,
    })
  );

export const useBankReconciliation = (bankId, params = {}, options = {}) =>
  useQuery(
    treasuryQuery(
      ["reconciliation", bankId, params],
      () => apiService.treasury.getReconciliation(bankId, cleanParams(params)),
      { enabled: !!bankId, staleTime: 0, ...options }
    )
  );

// { bankId, data } - data is FormData (CSV upload) or a JSON body
export const useImportStatement = () =>
  useTreasuryMutation(
    ({ bankId, data }) => apiService.treasury.importStatement(bankId, data),
    "Statement imported"
  );

export const useAutoMatchStatement = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id) => apiService.treasury.autoMatch(id),
    onSuccess: (response) => {
      queryClient.invalidateQueries({ queryKey: TREASURY });
      const matched = response?.data?.newly_matched || 0;
      toast.success(
        matched
          ? `${matched} statement line${matched === 1 ? "" : "s"} matched`
          : "No new matches found"
      );
    },
    onError: (error) => console.error("Auto-match failed", error),
  });
};

// { lineId, journalEntryLineId }
export const useMatchStatementLine = () =>
  useTreasuryMutation(
    ({ lineId, journalEntryLineId }) =>
      apiService.treasury.matchLine(lineId, {
        journal_entry_line_id: journalEntryLineId,
      }),
    "Statement line matched"
  );

export const useUnmatchStatementLine = () =>
  useTreasuryMutation(
    (lineId) => apiService.treasury.unmatchLine(lineId),
    "Match removed"
  );

// ===== STAFF ADVANCES =====
// -> { advances: [...] }
export const useAdvances = (params = {}, options = {}) =>
  useQuery(
    treasuryQuery(
      ["advances", params],
      () => apiService.treasury.getAdvances(cleanParams(params)),
      options
    )
  );

export const useAdvance = (id) =>
  useQuery(
    treasuryQuery(["advance", id], () => apiService.treasury.getAdvance(id), {
      enabled: !!id,
      staleTime: 0,
    })
  );

export const useCreateAdvance = () =>
  useTreasuryMutation(
    (data) => apiService.treasury.createAdvance(data),
    "Advance request saved as draft"
  );

// { id, issue_date? } - pays the advance out (Dr advances / Cr bank)
export const useApproveAdvance = () =>
  useTreasuryMutation(
    ({ id, issue_date }) =>
      apiService.treasury.approveAdvance(id, issue_date ? { issue_date } : {}),
    "Advance approved and issued",
    POSTING_KEYS
  );

// { id, date, lines } - may return budget_warnings
export const useSettleAdvance = () =>
  useTreasuryMutation(
    ({ id, ...data }) => apiService.treasury.settleAdvance(id, data),
    "Advance settlement posted",
    POSTING_KEYS
  );

// { id, date, amount }
export const useRefundAdvance = () =>
  useTreasuryMutation(
    ({ id, ...data }) => apiService.treasury.refundAdvance(id, data),
    "Advance refund posted",
    POSTING_KEYS
  );

// frontend/src/hooks/useApi/procurement.js - Phase 4 (G24) procurement:
// thresholds, purchase requisitions, RFQs / quotations / award, the global
// purchase order list, goods receipts and the three-way matching view
// (backend/api/procurement.py, blueprint /procurement).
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
const PROCUREMENT = ["procurement"];
const RELATED_KEYS = [["purchase-orders"], ["suppliers"], ["budgets"]];

const procurementQuery = (queryKey, queryFn, options = {}) => ({
  queryKey: [...PROCUREMENT, ...queryKey],
  queryFn,
  select: pickData,
  ...defaultQueryOptions,
  staleTime: 15 * 1000,
  ...options,
});

const useProcurementMutation = (mutationFn, successMessage) => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: (response) => {
      [PROCUREMENT, ...RELATED_KEYS].forEach((queryKey) =>
        queryClient.invalidateQueries({ queryKey })
      );
      notifyBudgetWarnings(response?.data);
      toast.success(response?.data?.message || successMessage);
      return response?.data;
    },
    onError: (error) => console.error(successMessage, error),
  });
};

// ===== THRESHOLDS =====
export const useProcurementThresholds = (options = {}) =>
  useQuery(procurementQuery(["thresholds"], () => apiService.procurement.getThresholds(), options));

export const useSaveThreshold = () =>
  useProcurementMutation(
    ({ id, data }) =>
      id ? apiService.procurement.updateThreshold(id, data) : apiService.procurement.createThreshold(data),
    "Threshold saved"
  );

// ===== REQUISITIONS =====
export const useRequisitions = (params = {}, options = {}) =>
  useQuery(
    procurementQuery(
      ["requisitions", params],
      () => apiService.procurement.getRequisitions(cleanParams(params)),
      { keepPreviousData: true, ...options }
    )
  );

// Detail adds threshold { method, min_quotations, rules, amount }
export const useRequisition = (id, options = {}) =>
  useQuery(
    procurementQuery(["requisition", id], () => apiService.procurement.getRequisition(id), {
      enabled: !!id,
      staleTime: 0,
      ...options,
    })
  );

export const useSaveRequisition = () =>
  useProcurementMutation(
    ({ id, data }) =>
      id ? apiService.procurement.updateRequisition(id, data) : apiService.procurement.createRequisition(data),
    "Requisition saved as draft"
  );

export const useDeleteRequisition = () =>
  useProcurementMutation((id) => apiService.procurement.deleteRequisition(id), "Requisition deleted");

export const useSubmitRequisition = () =>
  useProcurementMutation((id) => apiService.procurement.submitRequisition(id), "Requisition submitted");

// { id, notes? } - may return budget_warnings
export const useApproveRequisition = () =>
  useProcurementMutation(
    ({ id, notes }) => apiService.procurement.approveRequisition(id, notes ? { notes } : {}),
    "Requisition approved"
  );

export const useRejectRequisition = () =>
  useProcurementMutation(
    ({ id, reason }) => apiService.procurement.rejectRequisition(id, { reason }),
    "Requisition returned to the requester"
  );

export const useCancelRequisition = () =>
  useProcurementMutation(
    ({ id, reason }) => apiService.procurement.cancelRequisition(id, reason ? { reason } : {}),
    "Requisition cancelled"
  );

// { id, closing_date? }
export const useCreateRfq = () =>
  useProcurementMutation(
    ({ id, closing_date }) =>
      apiService.procurement.createRfq(id, closing_date ? { closing_date } : {}),
    "Request for quotations issued"
  );

// { id, supplier_id, unit_prices? }
export const useDirectPurchaseOrder = () =>
  useProcurementMutation(
    ({ id, ...data }) => apiService.procurement.directPurchaseOrder(id, data),
    "Purchase order created"
  );

// ===== RFQs =====
export const useRfqs = (params = {}, options = {}) =>
  useQuery(
    procurementQuery(["rfqs", params], () => apiService.procurement.getRfqs(cleanParams(params)), {
      keepPreviousData: true,
      ...options,
    })
  );

// -> rfq + requisition + quotations
export const useRfq = (id) =>
  useQuery(
    procurementQuery(["rfq", id], () => apiService.procurement.getRfq(id), { enabled: !!id, staleTime: 0 })
  );

export const useRfqComparison = (id) =>
  useQuery(
    procurementQuery(["rfq-comparison", id], () => apiService.procurement.getComparison(id), {
      enabled: !!id,
      staleTime: 0,
    })
  );

// { id, data }
export const useAddQuotation = () =>
  useProcurementMutation(
    ({ id, data }) => apiService.procurement.addQuotation(id, data),
    "Quotation recorded"
  );

// { id, quotation_id, justification? } -> { rfq, purchase_order }
export const useAwardRfq = () =>
  useProcurementMutation(
    ({ id, ...data }) => apiService.procurement.awardRfq(id, data),
    "Request awarded; purchase order created"
  );

export const useCancelRfq = () =>
  useProcurementMutation((id) => apiService.procurement.cancelRfq(id), "Request for quotations cancelled");

// ===== PURCHASE ORDERS / GOODS RECEIPTS =====
export const useAllPurchaseOrders = (params = {}, options = {}) =>
  useQuery(
    procurementQuery(
      ["purchase-orders", params],
      () => apiService.procurement.getPurchaseOrders(cleanParams(params)),
      { keepPreviousData: true, ...options }
    )
  );

export const usePoMatching = (poId) =>
  useQuery(
    procurementQuery(["matching", poId], () => apiService.procurement.getMatching(poId), {
      enabled: !!poId,
      staleTime: 0,
    })
  );

// { poId, data: { receipt_date?, notes?, lines } }
export const useCreateGoodsReceipt = () =>
  useProcurementMutation(
    ({ poId, data }) => apiService.procurement.createReceipt(poId, data),
    "Goods receipt recorded"
  );

// frontend/src/hooks/useApi/documents.js - supporting documents (attachments),
// supplier invoices and payments, purchase orders and the accounts payable
// reconciliation. Shapes follow backend/api/attachments.py and
// backend/api/suppliers.py.
//
// HTTP errors are already toasted by the axios interceptor in services/api.js
// (409 explains a missing attachment, a closed period or a blocked budget),
// so these hooks only toast on success.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import toast from "react-hot-toast";
import { apiService } from "../../services/api";
import { notifyBudgetWarnings } from "../../utils/budgetWarnings";
import { defaultQueryOptions } from "./core";

const pickData = (response) => response.data;

export const ATTACHMENT_EXTENSIONS = [
  "pdf", "png", "jpg", "jpeg", "gif", "xlsx", "xls", "csv", "docx", "doc", "txt",
];
export const ATTACHMENT_MAX_BYTES = 10 * 1024 * 1024;

const useDocumentMutation = (mutationFn, queryKeys, successMessage) => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: (response) => {
      queryKeys.forEach((queryKey) => queryClient.invalidateQueries({ queryKey }));
      notifyBudgetWarnings(response?.data);
      toast.success(response?.data?.message || successMessage);
      return response?.data;
    },
    onError: (error) => console.error(successMessage, error),
  });
};

// ===== ATTACHMENTS =====
// GET /attachments?entity_type=&entity_id= -> { attachments, required }
export const useAttachments = (entityType, entityId, options = {}) =>
  useQuery({
    queryKey: ["attachments", entityType, entityId],
    queryFn: () =>
      apiService.attachments.getAll({ entity_type: entityType, entity_id: entityId }),
    select: pickData,
    enabled: !!entityType && !!entityId,
    ...defaultQueryOptions,
    staleTime: 30 * 1000,
    ...options,
  });

// Attachment counts shown on documents come with the document queries.
const ATTACHMENT_OWNER_KEYS = [["supplier-invoices"], ["treasury"], ["journal-entries"]];

// { entityType, entityId, file, description? }
export const useUploadAttachment = () =>
  useDocumentMutation(
    ({ entityType, entityId, file, description }) => {
      const form = new FormData();
      form.append("entity_type", entityType);
      form.append("entity_id", String(entityId));
      form.append("file", file);
      if (description) form.append("description", description);
      return apiService.attachments.upload(form);
    },
    [["attachments"], ...ATTACHMENT_OWNER_KEYS],
    "Attachment uploaded"
  );

// Refused (409) once the document is posted or approved.
export const useDeleteAttachment = () =>
  useDocumentMutation(
    (id) => apiService.attachments.delete(id),
    [["attachments"], ...ATTACHMENT_OWNER_KEYS],
    "Attachment deleted"
  );

// ===== SUPPLIER INVOICES =====
// GET /suppliers/<id>/invoices -> { supplier, invoices, summary }
export const useSupplierInvoices = (supplierId, options = {}) =>
  useQuery({
    queryKey: ["supplier-invoices", "supplier", supplierId],
    queryFn: () => apiService.suppliers.getInvoices(supplierId),
    select: pickData,
    enabled: !!supplierId,
    ...defaultQueryOptions,
    staleTime: 30 * 1000,
    ...options,
  });

export const useSupplierInvoice = (id) =>
  useQuery({
    queryKey: ["supplier-invoices", "detail", id],
    queryFn: () => apiService.suppliers.getInvoice(id),
    select: pickData,
    enabled: !!id,
    ...defaultQueryOptions,
    staleTime: 0,
  });

export const useInvoicePayments = (id, options = {}) =>
  useQuery({
    queryKey: ["supplier-invoices", "payments", id],
    queryFn: () => apiService.suppliers.getInvoicePayments(id),
    select: pickData,
    enabled: !!id,
    ...defaultQueryOptions,
    staleTime: 0,
    ...options,
  });

const INVOICE_KEYS = [["supplier-invoices"], ["suppliers"], ["ap-reconciliation"]];
const POSTING_KEYS = [["journal-entries"], ["dashboard"], ["reports"], ["budgets"], ["treasury"]];

export const useCreateSupplierInvoice = () =>
  useDocumentMutation(
    (data) => apiService.suppliers.createInvoice(data),
    INVOICE_KEYS,
    "Supplier invoice recorded as draft"
  );

// Posts Dr lines / Cr accounts payable; may return budget_warnings.
export const useApproveSupplierInvoice = () =>
  useDocumentMutation(
    (id) => apiService.suppliers.approveInvoice(id),
    [...INVOICE_KEYS, ...POSTING_KEYS],
    "Invoice approved and posted"
  );

export const useCancelSupplierInvoice = () =>
  useDocumentMutation(
    (id) => apiService.suppliers.cancelInvoice(id),
    INVOICE_KEYS,
    "Invoice cancelled"
  );

// { id, data: { payment_date, amount, bank_account_id, ... } }
export const useRecordPayment = () =>
  useDocumentMutation(
    ({ id, data }) => apiService.suppliers.recordPayment(id, data),
    [...INVOICE_KEYS, ...POSTING_KEYS],
    "Payment recorded"
  );

// GET /suppliers/reconciliation/ap?as_of_date=
export const useApReconciliation = (params = {}, options = {}) =>
  useQuery({
    queryKey: ["ap-reconciliation", params],
    queryFn: () => apiService.suppliers.getApReconciliation(params),
    select: pickData,
    ...defaultQueryOptions,
    staleTime: 0,
    ...options,
  });

// ===== PURCHASE ORDERS =====
// GET /suppliers/<id>/purchase-orders -> { supplier, purchase_orders, total_orders }
export const usePurchaseOrders = (supplierId, options = {}) =>
  useQuery({
    queryKey: ["purchase-orders", "supplier", supplierId],
    queryFn: () => apiService.suppliers.getPurchaseOrders(supplierId),
    select: pickData,
    enabled: !!supplierId,
    ...defaultQueryOptions,
    staleTime: 30 * 1000,
    ...options,
  });

// GET /suppliers/purchase-orders/<id> -> { purchase_order, lines }
export const usePurchaseOrder = (id) =>
  useQuery({
    queryKey: ["purchase-orders", "detail", id],
    queryFn: () => apiService.suppliers.getPurchaseOrder(id),
    select: pickData,
    enabled: !!id,
    ...defaultQueryOptions,
    staleTime: 0,
  });

export const useCreatePurchaseOrder = () =>
  useDocumentMutation(
    (data) => apiService.suppliers.createPurchaseOrder(data),
    [["purchase-orders"], ["suppliers"]],
    "Purchase order created"
  );

// { id, status }. Approving checks the budget (budget_warnings) and is
// refused (403) for the preparer.
export const useUpdatePurchaseOrderStatus = () =>
  useDocumentMutation(
    ({ id, status }) => apiService.suppliers.updatePurchaseOrderStatus(id, { status }),
    [["purchase-orders"], ["suppliers"], ["budgets"]],
    "Purchase order updated"
  );

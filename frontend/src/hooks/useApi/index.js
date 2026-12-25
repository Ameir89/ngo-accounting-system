// This file aggregates and exports all hooks from the modular structure

// Import all hooks from their respective modules
export {
  useAccounts,
  useAccount,
  useAccountsHierarchy,
  useCreateAccount,
  useUpdateAccount,
  useDeleteAccount,
} from "./accounts";

export {
  useJournalEntries,
  useJournalEntry,
  useCreateJournalEntry,
  useUpdateJournalEntry,
  usePostJournalEntry,
  useDeleteJournalEntry,
  useSubmitJournalEntry,
  useApproveJournalEntry,
  useRejectJournalEntry,
  useReverseJournalEntry,
} from "./journalEntries";

export {
  useFiscalYears,
  useClosingPreview,
  useCreateFiscalYear,
  useCloseFiscalYear,
  useChangePeriodStatus,
  useFxRevaluation,
} from "./accounting";

export {
  useProjects,
  useProject,
  useCreateProject,
  useUpdateProject,
  useDeleteProject,
  useProjectExpenses,
  useProjectActivities,
  useCreateProjectActivity,
  useUpdateProjectActivity,
} from "./projects";

export {
  useBudgets,
  useBudget,
  useCreateBudget,
  useUpdateBudget,
  useDeleteBudget,
  useApproveBudget,
  useBudgetLines,
  useBudgetVarianceAnalysis,
  useBudgetAvailability,
  useBudgetRevisions,
  useBudgetTransfer,
  useProposeBudgetRevision,
  useApproveBudgetRevision,
  useRejectBudgetRevision,
  useApprovedBudgetLines,
} from "./budgets";

export {
  useAttachments,
  useUploadAttachment,
  useDeleteAttachment,
  useSupplierInvoices,
  useSupplierInvoice,
  useInvoicePayments,
  useCreateSupplierInvoice,
  useApproveSupplierInvoice,
  useCancelSupplierInvoice,
  useRecordPayment,
  useApReconciliation,
  usePurchaseOrders,
  usePurchaseOrder,
  useCreatePurchaseOrder,
  useUpdatePurchaseOrderStatus,
} from "./documents";

export {
  useBankAccounts,
  useCreateBankAccount,
  useUpdateBankAccount,
  useVouchers,
  useVoucher,
  useCreateVoucher,
  useApproveVoucher,
  useCancelVoucher,
  useBankStatements,
  useBankStatement,
  useBankReconciliation,
  useImportStatement,
  useAutoMatchStatement,
  useMatchStatementLine,
  useUnmatchStatementLine,
  useAdvances,
  useAdvance,
  useCreateAdvance,
  useApproveAdvance,
  useSettleAdvance,
  useRefundAdvance,
} from "./treasury";

export {
  useSuppliers,
  useSupplier,
  useCreateSupplier,
  useUpdateSupplier,
  useDeleteSupplier,
  useGrants,
  useGrant,
  useGrantUtilization,
  useCreateGrant,
  useFixedAssets,
  useFixedAsset,
  useCreateFixedAsset,
  useDepreciationPreview,
  useRunDepreciation,
  useDiscardDepreciationEntry,
  useCostCenters,
  useCostCenter,
  useCreateCostCenter,
  useUpdateCostCenter,
  useDeleteCostCenter,
} from "./other";

export {
  useDashboardData,
  useDashboardOverview,
  useDashboardFinancialSummary,
  useDashboardCharts,
  useComprehensiveDashboard,
  useTrialBalance,
  useBalanceSheet,
  useIncomeStatement,
  useCashFlow,
  useApiHealth,
  useAdvancedApi,
} from "./reportsAndDashboard";

// Export core utilities for advanced usage
export {
  handleMutationError,
  createOptimisticUpdate,
  defaultQueryOptions,
  createMutationSuccessHandler,
  createMutationErrorHandler,
} from "./core";

// Import hooks for the legacy collection export
import {
  useAccounts,
  useAccount,
  useAccountsHierarchy,
  useCreateAccount,
  useUpdateAccount,
  useDeleteAccount,
} from "./accounts";

import {
  useJournalEntries,
  useJournalEntry,
  useCreateJournalEntry,
  useUpdateJournalEntry,
  usePostJournalEntry,
  useDeleteJournalEntry,
} from "./journalEntries";

import {
  useSuppliers,
  useSupplier,
  useCreateSupplier,
  useUpdateSupplier,
  useDeleteSupplier,
  useGrants,
  useGrant,
  useGrantUtilization,
  useCreateGrant,
  useFixedAssets,
  useFixedAsset,
  useCreateFixedAsset,
  useCostCenters,
  useCostCenter,
  useCreateCostCenter,
  useUpdateCostCenter,
  useDeleteCostCenter,
} from "./other";

import {
  useDashboardData,
  useDashboardOverview,
  useDashboardFinancialSummary,
  useDashboardCharts,
  useComprehensiveDashboard,
  useTrialBalance,
  useBalanceSheet,
  useIncomeStatement,
  useCashFlow,
  useApiHealth,
  useAdvancedApi,
} from "./reportsAndDashboard";

import {
  useProjects,
  useProject,
  useCreateProject,
  useUpdateProject,
  useDeleteProject,
  useProjectExpenses,
} from "./projects";

import {
  useBudgets,
  useBudget,
  useCreateBudget,
  useUpdateBudget,
  useDeleteBudget,
  useApproveBudget,
  useBudgetLines,
  useBudgetVarianceAnalysis,
} from "./budgets";

// Export all hooks as a collection for easier imports (backward compatibility)
export const apiHooks = {
  // Accounts
  useAccounts,
  useAccount,
  useAccountsHierarchy,
  useCreateAccount,
  useUpdateAccount,
  useDeleteAccount,

  // Journal Entries
  useJournalEntries,
  useJournalEntry,
  useCreateJournalEntry,
  useUpdateJournalEntry,
  usePostJournalEntry,
  useDeleteJournalEntry,

  // Suppliers
  useSuppliers,
  useSupplier,
  useCreateSupplier,
  useUpdateSupplier,
  useDeleteSupplier,

  // Grants
  useGrants,
  useGrant,
  useGrantUtilization,
  useCreateGrant,

  // Fixed Assets
  useFixedAssets,
  useFixedAsset,
  useCreateFixedAsset,

  // Dashboard
  useDashboardData,
  useDashboardOverview,
  useDashboardFinancialSummary,
  useDashboardCharts,
  useComprehensiveDashboard,

  // Reports
  useTrialBalance,
  useBalanceSheet,
  useIncomeStatement,
  useCashFlow,

  // Cost Centers & Projects
  useCostCenters,
  useCostCenter,
  useCreateCostCenter,
  useUpdateCostCenter,
  useDeleteCostCenter,
  useProjects,
  useProject,
  useCreateProject,
  useUpdateProject,
  useDeleteProject,
  useProjectExpenses,

  // Budgets
  useBudgets,
  useBudget,
  useCreateBudget,
  useUpdateBudget,
  useDeleteBudget,
  useApproveBudget,
  useBudgetLines,
  useBudgetVarianceAnalysis,

  // Utility
  useApiHealth,
  useAdvancedApi,
};

// frontend/src/pages/ChartOfAccounts.jsx
import { Plus, Search } from "lucide-react";
import { useState } from "react";
import AccountForm, {
  CLASSIFICATION_LABELS,
  FUNCTIONAL_CLASSES,
} from "../components/Forms/AccountForm";
import AccountsTable from "../components/Tables/AccountsTable";
import ErrorMessage from "../components/UI/ErrorMessage";
import LoadingSpinner from "../components/UI/LoadingSpinner";
import Modal from "../components/UI/Modal";
import { useAuth } from "../contexts/AuthContext";
import { useLanguage } from "../contexts/LanguageContext";
import {
  useAccounts,
  useCreateAccount,
  useDeleteAccount,
  useUpdateAccount,
} from "../hooks/useApi/accounts";

const ChartOfAccounts = () => {
  const [searchTerm, setSearchTerm] = useState("");
  const [selectedType, setSelectedType] = useState("");
  const [currentPage, setCurrentPage] = useState(1);
  const [showForm, setShowForm] = useState(false);
  const [editingAccount, setEditingAccount] = useState(null);
  const [viewingAccount, setViewingAccount] = useState(null);

  const { t, formatDate } = useLanguage();
  const { hasPermission } = useAuth();

  // Backend filters: search, type, page, per_page
  const {
    data: accountsData,
    isLoading,
    error,
    refetch,
  } = useAccounts({
    page: currentPage,
    per_page: 20,
    ...(searchTerm ? { search: searchTerm } : {}),
    ...(selectedType ? { type: selectedType } : {}),
  });

  const createAccountMutation = useCreateAccount();
  const updateAccountMutation = useUpdateAccount();
  const deleteAccountMutation = useDeleteAccount();

  if (isLoading) return <LoadingSpinner />;
  if (error) return <ErrorMessage message={error.message} onRetry={refetch} />;

  const accounts = accountsData?.accounts || [];
  const totalPages = accountsData?.pages || 1;

  const accountTypes = [
    { value: "", label: "All Types" },
    { value: "asset", label: t("asset") },
    { value: "liability", label: t("liability") },
    { value: "equity", label: t("equity") },
    { value: "revenue", label: t("revenue") },
    { value: "expense", label: t("expense") },
  ];

  const closeForm = () => {
    setShowForm(false);
    setEditingAccount(null);
  };

  const handleSubmitAccount = async (accountData) => {
    try {
      if (editingAccount) {
        await updateAccountMutation.mutateAsync({
          id: editingAccount.id,
          data: accountData,
        });
      } else {
        await createAccountMutation.mutateAsync(accountData);
      }
      closeForm();
    } catch {
      // The api.js interceptor already reported the error; keep the form open
    }
  };

  const handleEdit = (account) => {
    setEditingAccount(account);
    setShowForm(true);
  };

  const handleDelete = async (account) => {
    if (
      !window.confirm(
        `Deactivate account ${account.code} - ${account.name}? Accounts with sub-accounts or journal lines cannot be deleted.`
      )
    ) {
      return;
    }
    try {
      await deleteAccountMutation.mutateAsync(account.id);
    } catch {
      // Reported by the api.js interceptor
    }
  };

  const withPageReset = (setter) => (e) => {
    setter(e.target.value);
    setCurrentPage(1);
  };

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="md:flex md:items-center md:justify-between">
        <div className="flex-1 min-w-0">
          <h2 className="text-2xl font-bold leading-7 text-gray-900 dark:text-white sm:text-3xl sm:truncate">
            {t("chartOfAccounts")}
          </h2>
          <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
            Manage your organization's chart of accounts
          </p>
        </div>
        {hasPermission("account_create") && (
          <div className="mt-4 flex md:mt-0 md:ml-4">
            <button onClick={() => setShowForm(true)} className="btn-primary">
              <Plus className="h-4 w-4 mr-2" />
              {t("Add Account")}
            </button>
          </div>
        )}
      </div>

      {/* Filters */}
      <div className="card">
        <div className="card-body">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
                {t("search")}
              </label>
              <div className="mt-1 relative">
                <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none">
                  <Search className="h-5 w-5 text-gray-400" />
                </div>
                <input
                  type="text"
                  className="form-input pl-10!"
                  placeholder="Search accounts..."
                  value={searchTerm}
                  onChange={withPageReset(setSearchTerm)}
                />
              </div>
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300">
                {t("accountType")}
              </label>
              <select
                className="form-select mt-1"
                value={selectedType}
                onChange={withPageReset(setSelectedType)}
              >
                {accountTypes.map((type) => (
                  <option key={type.value} value={type.value}>
                    {type.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="flex items-end">
              <button
                onClick={() => {
                  setSearchTerm("");
                  setSelectedType("");
                  setCurrentPage(1);
                }}
                className="btn-secondary"
              >
                Clear Filters
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Accounts Table */}
      <div className="card">
        <AccountsTable
          accounts={accounts}
          onView={setViewingAccount}
          onEdit={hasPermission("account_update") ? handleEdit : undefined}
          onDelete={hasPermission("account_delete") ? handleDelete : undefined}
        />

        {/* Pagination */}
        {totalPages > 1 && (
          <div className="bg-white dark:bg-gray-800 px-4 py-3 flex items-center justify-between border-t border-gray-200 dark:border-gray-700 sm:px-6">
            <div className="flex-1 flex justify-between sm:hidden">
              <button
                onClick={() => setCurrentPage(Math.max(1, currentPage - 1))}
                disabled={currentPage === 1}
                className="btn-secondary"
              >
                Previous
              </button>
              <button
                onClick={() =>
                  setCurrentPage(Math.min(totalPages, currentPage + 1))
                }
                disabled={currentPage === totalPages}
                className="btn-secondary"
              >
                Next
              </button>
            </div>
            <div className="hidden sm:flex-1 sm:flex sm:items-center sm:justify-between">
              <div>
                <p className="text-sm text-gray-700 dark:text-gray-300">
                  Page <span className="font-medium">{currentPage}</span> of{" "}
                  <span className="font-medium">{totalPages}</span>
                </p>
              </div>
              <div className="flex items-center space-x-2">
                {[...Array(Math.min(5, totalPages))].map((_, index) => {
                  const page = index + 1;
                  return (
                    <button
                      key={page}
                      onClick={() => setCurrentPage(page)}
                      className={`px-3 py-2 text-sm rounded-md ${
                        currentPage === page
                          ? "bg-indigo-600 text-white"
                          : "text-gray-500 hover:text-gray-700 dark:text-gray-400 dark:hover:text-gray-200"
                      }`}
                    >
                      {page}
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Account Form Modal */}
      <Modal
        isOpen={showForm}
        onClose={closeForm}
        title={editingAccount ? `Edit Account ${editingAccount.code}` : "Add New Account"}
      >
        <AccountForm
          key={editingAccount?.id || "new"}
          editData={editingAccount}
          onSubmit={handleSubmitAccount}
          onCancel={closeForm}
          loading={createAccountMutation.isLoading || updateAccountMutation.isLoading}
        />
      </Modal>

      {/* Account Details Modal */}
      <Modal
        isOpen={!!viewingAccount}
        onClose={() => setViewingAccount(null)}
        title={`Account ${viewingAccount?.code || ""}`}
      >
        {viewingAccount && (
          <dl className="grid grid-cols-2 gap-4 text-sm">
            <div>
              <dt className="font-medium text-gray-500">{t("code")}</dt>
              <dd className="text-gray-900 dark:text-white">{viewingAccount.code}</dd>
            </div>
            <div>
              <dt className="font-medium text-gray-500">{t("type")}</dt>
              <dd className="text-gray-900 dark:text-white">{t(viewingAccount.account_type)}</dd>
            </div>
            <div>
              <dt className="font-medium text-gray-500">{t("name")}</dt>
              <dd className="text-gray-900 dark:text-white">{viewingAccount.name}</dd>
            </div>
            <div>
              <dt className="font-medium text-gray-500">{t("name")} (AR)</dt>
              <dd className="text-gray-900 dark:text-white" dir="rtl">{viewingAccount.name_ar || "-"}</dd>
            </div>
            <div>
              <dt className="font-medium text-gray-500">Parent Account</dt>
              <dd className="text-gray-900 dark:text-white">{viewingAccount.parent_name || "-"}</dd>
            </div>
            <div>
              <dt className="font-medium text-gray-500">Level / Sub-accounts</dt>
              <dd className="text-gray-900 dark:text-white">
                {viewingAccount.level} / {viewingAccount.children_count}
              </dd>
            </div>
            <div>
              <dt className="font-medium text-gray-500">Status</dt>
              <dd className="text-gray-900 dark:text-white">
                {viewingAccount.is_active ? t("active") : t("inactive")}
              </dd>
            </div>
            <div>
              <dt className="font-medium text-gray-500">Created</dt>
              <dd className="text-gray-900 dark:text-white">
                {viewingAccount.created_at ? formatDate(viewingAccount.created_at) : "-"}
              </dd>
            </div>
            <div>
              <dt className="font-medium text-gray-500">Statement classification</dt>
              <dd className="text-gray-900 dark:text-white">
                {CLASSIFICATION_LABELS[viewingAccount.effective_classification] ||
                  viewingAccount.effective_classification ||
                  "-"}
                {!viewingAccount.statement_classification &&
                  viewingAccount.effective_classification && (
                    <span className="text-xs text-gray-500"> (inherited / default)</span>
                  )}
              </dd>
            </div>
            <div>
              <dt className="font-medium text-gray-500">Normal balance</dt>
              <dd className="text-gray-900 dark:text-white capitalize">
                {viewingAccount.effective_normal_balance || "-"}
                {viewingAccount.is_contra && (
                  <span className="badge badge-warning ml-2">Contra</span>
                )}
                {viewingAccount.is_postable === false && (
                  <span className="badge badge-gray ml-2">Header</span>
                )}
              </dd>
            </div>
            {viewingAccount.account_type === "expense" && (
              <div>
                <dt className="font-medium text-gray-500">Functional class</dt>
                <dd className="text-gray-900 dark:text-white">
                  {(FUNCTIONAL_CLASSES.find(
                    ([value]) => value === viewingAccount.effective_functional_class
                  ) || [])[1] ||
                    viewingAccount.effective_functional_class ||
                    "-"}
                </dd>
              </div>
            )}
            <div className="col-span-2">
              <dt className="font-medium text-gray-500">{t("description")}</dt>
              <dd className="text-gray-900 dark:text-white">{viewingAccount.description || "-"}</dd>
            </div>
          </dl>
        )}
      </Modal>
    </div>
  );
};

export default ChartOfAccounts;

import { useEffect } from "react";
import { useForm } from "react-hook-form";
import { useLanguage } from "../../contexts/LanguageContext";
import { useAccounts } from "../../hooks/useApi/accounts";

// account_type values accepted by backend/api/accounts.py (AccountType enum)
const ACCOUNT_TYPES = ["asset", "liability", "equity", "revenue", "expense"];

/**
 * Create or edit an account.
 * Create sends { code, name, name_ar, account_type, parent_id, description }.
 * Edit sends only what PUT /accounts/<id> changes: { name, name_ar, description, is_active };
 * code, type and parent are fixed once the account exists.
 */
const AccountForm = ({ onSubmit, onCancel, loading, editData = null }) => {
  const { t } = useLanguage();
  const isEdit = !!editData;
  const { data: accountsData } = useAccounts({ per_page: 1000 });
  const {
    register,
    handleSubmit,
    watch,
    setValue,
    getValues,
    formState: { errors },
  } = useForm({
    defaultValues: {
      code: editData?.code || "",
      name: editData?.name || "",
      name_ar: editData?.name_ar || "",
      account_type: editData?.account_type || "asset",
      parent_id: editData?.parent_id ? String(editData.parent_id) : "",
      description: editData?.description || "",
      is_active: editData ? !!editData.is_active : true,
    },
  });

  const accountType = watch("account_type");

  // Parents must be active accounts of the same type
  const availableParents =
    accountsData?.accounts?.filter(
      (account) =>
        account.is_active &&
        account.account_type === accountType &&
        account.id !== editData?.id
    ) || [];

  // Changing the type invalidates a parent of another type
  useEffect(() => {
    if (isEdit) return;
    const parentId = getValues("parent_id");
    if (
      parentId &&
      !availableParents.some((account) => String(account.id) === parentId)
    ) {
      setValue("parent_id", "");
    }
  }, [accountType, isEdit, availableParents, getValues, setValue]);

  const submit = (data) => {
    const common = {
      name: data.name.trim(),
      name_ar: data.name_ar?.trim() || null,
      description: data.description?.trim() || null,
    };
    if (isEdit) {
      onSubmit({ ...common, is_active: !!data.is_active });
    } else {
      onSubmit({
        ...common,
        code: data.code.trim(),
        account_type: data.account_type,
        parent_id: data.parent_id ? Number(data.parent_id) : null,
      });
    }
  };

  return (
    <form onSubmit={handleSubmit(submit)} className="space-y-6">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <div>
          <label className="block text-sm font-medium text-gray-700">
            {t("accountCode")}
          </label>
          <input
            {...register("code", isEdit ? {} : {
              required: "Account code is required",
              pattern: {
                value: /^[A-Za-z0-9]{3,20}$/,
                message: "Account code must be 3-20 alphanumeric characters",
              },
            })}
            className="form-input"
            placeholder="e.g., 1100"
            disabled={isEdit}
          />
          {errors.code && (
            <p className="mt-1 text-sm text-red-600">{errors.code.message}</p>
          )}
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700">
            {t("accountType")}
          </label>
          <select
            {...register("account_type", { required: true })}
            className="form-select"
            disabled={isEdit}
          >
            {ACCOUNT_TYPES.map((type) => (
              <option key={type} value={type}>
                {t(type)}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700">
            {t("accountName")} (English)
          </label>
          <input
            {...register("name", { required: "Account name is required" })}
            className="form-input"
            placeholder="e.g., Cash and Cash Equivalents"
          />
          {errors.name && (
            <p className="mt-1 text-sm text-red-600">{errors.name.message}</p>
          )}
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700">
            {t("accountName")} (Arabic)
          </label>
          <input
            {...register("name_ar")}
            className="form-input"
            placeholder="النقد وما في حكمه"
            dir="rtl"
          />
        </div>

        <div className="md:col-span-2">
          <label className="block text-sm font-medium text-gray-700">
            {t("parentAccount")}
          </label>
          {isEdit ? (
            <input
              className="form-input"
              value={editData.parent_name || `-- ${t("No Parent Account")} --`}
              disabled
            />
          ) : (
            <select {...register("parent_id")} className="form-select">
              <option value="">-- {t("No Parent Account")} --</option>
              {availableParents.map((account) => (
                <option key={account.id} value={account.id}>
                  {account.code} - {account.name}
                </option>
              ))}
            </select>
          )}
        </div>

        <div className="md:col-span-2">
          <label className="block text-sm font-medium text-gray-700">
            {t("description")}
          </label>
          <textarea
            {...register("description")}
            rows={3}
            className="form-textarea"
            placeholder="Optional description..."
          />
        </div>

        {isEdit && (
          <div className="md:col-span-2 flex items-center">
            <input
              id="account-is-active"
              type="checkbox"
              {...register("is_active")}
              className="form-checkbox"
            />
            <label
              htmlFor="account-is-active"
              className="ml-2 text-sm text-gray-700"
            >
              {t("active")}
            </label>
          </div>
        )}
      </div>

      {isEdit && (
        <p className="text-xs text-gray-500">
          Code, type and parent cannot be changed after an account is created.
        </p>
      )}

      <div className="flex items-center justify-end space-x-3">
        <button
          type="button"
          onClick={onCancel}
          className="btn-secondary"
          disabled={loading}
        >
          {t("cancel")}
        </button>
        <button type="submit" disabled={loading} className="btn-primary">
          {loading ? t("saving...") : t("save")}
        </button>
      </div>
    </form>
  );
};

export default AccountForm;

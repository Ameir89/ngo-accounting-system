import { useEffect, useMemo } from "react";
import { useForm } from "react-hook-form";
import { useLanguage } from "../../contexts/LanguageContext";
import { useAccounts } from "../../hooks/useApi/accounts";

// account_type values accepted by backend/api/accounts.py (AccountType enum)
const ACCOUNT_TYPES = ["asset", "liability", "equity", "revenue", "expense"];

// statement_classification values that fit each account type (utils/account_rules.py)
const CLASSIFICATIONS_BY_TYPE = {
  asset: [
    ["current_asset", "Current asset"],
    ["non_current_asset", "Non-current asset"],
  ],
  liability: [
    ["current_liability", "Current liability"],
    ["non_current_liability", "Non-current liability"],
  ],
  equity: [
    ["net_assets_unrestricted", "Net assets without donor restrictions"],
    ["net_assets_restricted", "Net assets with donor restrictions"],
  ],
  revenue: [["revenue", "Revenue"]],
  expense: [["expense", "Expense"]],
};

export const CLASSIFICATION_LABELS = Object.fromEntries(
  Object.values(CLASSIFICATIONS_BY_TYPE).flat()
);

export const FUNCTIONAL_CLASSES = [
  ["program", "Program services"],
  ["management_general", "Management & general"],
  ["fundraising", "Fundraising"],
];

/**
 * Create or edit an account.
 * Create sends { code, name, name_ar, account_type, parent_id, description }.
 * Edit sends only what PUT /accounts/<id> changes: { name, name_ar, description, is_active }.
 * Both also send the classification fields: statement_classification,
 * functional_class (expense only), normal_balance, is_contra, is_postable;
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
      statement_classification: editData?.statement_classification || "",
      functional_class: editData?.functional_class || "",
      normal_balance: editData?.normal_balance || "",
      is_contra: editData ? !!editData.is_contra : false,
      is_postable: editData ? editData.is_postable !== false : true,
    },
  });

  // A disabled select (edit mode) may not report a value, so fall back to the account's type.
  const accountType = watch("account_type") || editData?.account_type;

  // Parents must be active accounts of the same type
  const editId = editData?.id;
  const availableParents = useMemo(
    () =>
      accountsData?.accounts?.filter(
        (account) =>
          account.is_active &&
          account.account_type === accountType &&
          account.id !== editId
      ) || [],
    [accountsData, accountType, editId]
  );

  // Changing the type invalidates a classification of another type
  useEffect(() => {
    const current = getValues("statement_classification");
    if (
      current &&
      !(CLASSIFICATIONS_BY_TYPE[accountType] || []).some(([value]) => value === current)
    ) {
      setValue("statement_classification", "");
    }
    if (accountType !== "expense" && getValues("functional_class")) {
      setValue("functional_class", "");
    }
  }, [accountType, getValues, setValue]);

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
      // Empty values mean "inherit from the parent / default for the type"
      statement_classification: data.statement_classification || null,
      functional_class:
        accountType === "expense" ? data.functional_class || null : null,
      normal_balance: data.normal_balance || null,
      is_contra: !!data.is_contra,
      is_postable: !!data.is_postable,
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

        <div>
          <label className="block text-sm font-medium text-gray-700">
            Statement classification
          </label>
          <select {...register("statement_classification")} className="form-select">
            <option value="">
              -- Inherit / default
              {editData?.effective_classification
                ? ` (${CLASSIFICATION_LABELS[editData.effective_classification] || editData.effective_classification})`
                : ""}{" "}
              --
            </option>
            {(CLASSIFICATIONS_BY_TYPE[accountType] || []).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </div>

        {accountType === "expense" ? (
          <div>
            <label className="block text-sm font-medium text-gray-700">
              Functional class
            </label>
            <select {...register("functional_class")} className="form-select">
              <option value="">
                -- Inherit / default
                {editData?.effective_functional_class
                  ? ` (${(FUNCTIONAL_CLASSES.find(([v]) => v === editData.effective_functional_class) || [])[1] || editData.effective_functional_class})`
                  : ""}{" "}
                --
              </option>
              {FUNCTIONAL_CLASSES.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </div>
        ) : (
          <div />
        )}

        <div>
          <label className="block text-sm font-medium text-gray-700">
            Normal balance
          </label>
          <select {...register("normal_balance")} className="form-select">
            <option value="">
              -- Automatic
              {editData?.effective_normal_balance
                ? ` (${editData.effective_normal_balance})`
                : ""}{" "}
              --
            </option>
            <option value="debit">Debit</option>
            <option value="credit">Credit</option>
          </select>
          <p className="mt-1 text-xs text-gray-500">
            Automatic follows the account type; a contra account takes the opposite side.
          </p>
        </div>

        <div className="space-y-2 pt-6">
          <label className="flex items-center text-sm text-gray-700">
            <input type="checkbox" {...register("is_contra")} className="form-checkbox mr-2" />
            Contra account (e.g. accumulated depreciation)
          </label>
          <label className="flex items-center text-sm text-gray-700">
            <input type="checkbox" {...register("is_postable")} className="form-checkbox mr-2" />
            Postable (untick for header accounts that only group others)
          </label>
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

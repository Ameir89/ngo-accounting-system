// frontend/src/components/Governance/shared.jsx - helpers shared by the
// organization structure / governance screens (G25).
import { Building2 } from "lucide-react";
import { useMemo } from "react";
import { useAuth } from "../../contexts/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import { useUsers } from "../../hooks/useApi/admin";

export const DOCUMENT_TYPE_LABELS = {
  journal_entry: "Journal entries",
  supplier_invoice: "Supplier invoices",
  purchase_order: "Purchase orders",
  purchase_requisition: "Purchase requisitions",
  voucher: "Vouchers",
  advance: "Staff advances",
  budget: "Budgets",
};

export const UNIT_TYPES = ["branch", "office", "department"];

export const unitLabel = (unit, language) =>
  unit ? `${unit.code} - ${language === "ar" && unit.name_ar ? unit.name_ar : unit.name}` : "-";

/** Active users for pickers ({ id, label }); empty without user_read. */
export const useUserOptions = () => {
  const { hasPermission } = useAuth();
  const { data } = useUsers({ per_page: 100, is_active: true }, { enabled: hasPermission("user_read") });
  return useMemo(
    () =>
      (data?.users || []).map((u) => ({
        id: u.id,
        label: `${u.personal_info?.full_name || u.username} (@${u.username})`,
      })),
    [data]
  );
};

/** Notice shown instead of organization-wide figures to unit-scoped users. */
export const OrgWideScopeNotice = ({ className = "" }) => {
  const { t } = useLanguage();
  return (
    <div
      className={`rounded-lg border border-indigo-200 bg-indigo-50 p-4 text-sm text-indigo-900 dark:border-indigo-800 dark:bg-indigo-900/20 dark:text-indigo-200 flex items-start ${className}`}
    >
      <Building2 className="h-5 w-5 mr-2 rtl:ml-2 rtl:mr-0 flex-shrink-0" />
      <div>
        <p className="font-medium">{t("Organization-wide figures need an organization-wide data scope")}</p>
        <p className="mt-1 text-xs">
          {t("Your account sees the data of your unit only. Ask an administrator for an organization-wide data scope, or use the project and grant screens for your unit.")}
        </p>
      </div>
    </div>
  );
};

/** true when the signed-in user may only see their own unit. */
export const useIsUnitScoped = () => {
  const { user } = useAuth();
  return user?.data_scope === "unit";
};

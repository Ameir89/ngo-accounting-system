// frontend/src/components/Grants/GrantManagement.jsx - grant management (G22):
// terms, tranches, donor budget categories, eligibility rules, the donor
// financial report, release from restriction and closeout. A closed grant
// is read-only.
import { BarChart3, Coins, FileText, Layers, Lock, Settings2, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { useAuth } from "../../contexts/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import { useGrantTerms } from "../../hooks/useApi/grants";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";
import GrantCategories from "./GrantCategories";
import GrantCloseout from "./GrantCloseout";
import GrantFinancialReport from "./GrantFinancialReport";
import GrantRules from "./GrantRules";
import GrantTerms from "./GrantTerms";
import GrantTranches from "./GrantTranches";
import { SubTabs, useFmtDate } from "./shared";

const GrantManagement = ({ grant }) => {
  const { t } = useLanguage();
  const fmtDate = useFmtDate();
  const { hasPermission } = useAuth();
  const [tab, setTab] = useState("terms");
  const { data: terms, isLoading, error, refetch } = useGrantTerms(grant.id);

  if (isLoading) return <LoadingSpinner message={t("gmLoading", "Loading grant...")} />;
  if (error) return <ErrorMessage message={error.response?.data?.message || error.message} onRetry={refetch} />;

  const closed = !!terms?.closed;
  const can = {
    update: hasPermission("grant_update") && !closed,
    receive: hasPermission("grant_receive") && !closed,
    closeout: hasPermission("grant_closeout") && !closed,
  };
  const currency = grant.financial?.currency_code;

  const tabs = [
    { id: "terms", label: t("gmTerms", "Terms"), icon: Settings2 },
    { id: "tranches", label: t("gmTranches", "Tranches"), icon: Coins },
    { id: "categories", label: t("gmCategories", "Donor Budget"), icon: Layers },
    { id: "rules", label: t("gmRules", "Eligibility Rules"), icon: ShieldCheck },
    { id: "report", label: t("gmReport", "Financial Report"), icon: BarChart3 },
    { id: "closeout", label: t("gmCloseout", "Release & Closeout"), icon: FileText },
  ];

  const props = { grant, terms, can, currency };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            {grant.grant_number} - {grant.donor?.name || "-"}
          </p>
          <p className="text-xs text-gray-500 dark:text-gray-400">
            {fmtDate(grant.timeline?.start_date)} - {fmtDate(grant.timeline?.end_date)} ({currency})
          </p>
        </div>
        {closed && (
          <span className="badge badge-gray flex items-center gap-x-1">
            <Lock className="h-3 w-3" />
            {t("gmClosedOn", "Closed")} {fmtDate(terms.closed_at)}
            {terms.closeout_treatment &&
              ` - ${
                terms.closeout_treatment === "refund"
                  ? t("gmTreatmentRefund", "Refund to donor")
                  : t("gmTreatmentRetain", "Retain")
              }`}
          </span>
        )}
      </div>

      <SubTabs tabs={tabs} active={tab} onChange={setTab} />

      {tab === "terms" && <GrantTerms {...props} />}
      {tab === "tranches" && <GrantTranches {...props} />}
      {tab === "categories" && <GrantCategories {...props} />}
      {tab === "rules" && <GrantRules {...props} />}
      {tab === "report" && <GrantFinancialReport {...props} />}
      {tab === "closeout" && <GrantCloseout {...props} />}
    </div>
  );
};

export default GrantManagement;

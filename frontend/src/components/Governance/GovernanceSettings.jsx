// frontend/src/components/Governance/GovernanceSettings.jsx - the Settings
// "Governance" tab (G25): organization units, approval matrix, delegations
// and my approval authority. Each section shows only with its permission.
import { useAuth } from "../../contexts/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import ApprovalMatrixSettings from "./ApprovalMatrixSettings";
import DelegationsSettings from "./DelegationsSettings";
import OrgUnitsSettings from "./OrgUnitsSettings";

const GovernanceSettings = () => {
  const { t } = useLanguage();
  const { hasPermission } = useAuth();
  return (
    <div className="space-y-8">
      <div>
        <h3 className="text-lg font-medium text-gray-900 dark:text-white">{t("Organization structure and governance")}</h3>
        <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
          {t("Branches, offices and departments, who approves what, and temporary delegation of approval authority.")}
        </p>
      </div>
      {hasPermission("org_unit_read") && <OrgUnitsSettings />}
      {hasPermission("approval_rule_read") && (
        <div className="pt-6 border-t border-gray-200 dark:border-gray-700">
          <ApprovalMatrixSettings />
        </div>
      )}
      <div className="pt-6 border-t border-gray-200 dark:border-gray-700">
        <DelegationsSettings />
      </div>
    </div>
  );
};

export default GovernanceSettings;

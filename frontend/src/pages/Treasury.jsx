// frontend/src/pages/Treasury.jsx - bank accounts, receipt/payment vouchers,
// bank statement reconciliation and staff advances (backend /treasury).
import { Banknote, FileText, Landmark, Scale } from "lucide-react";
import { useState } from "react";
import AdvancesTab from "../components/Treasury/AdvancesTab";
import BankAccountsTab from "../components/Treasury/BankAccountsTab";
import ReconciliationTab from "../components/Treasury/ReconciliationTab";
import VouchersTab from "../components/Treasury/VouchersTab";
import { useAuth } from "../contexts/AuthContext";
import { useLanguage } from "../contexts/LanguageContext";

const TABS = [
  { id: "vouchers", label: "Vouchers", icon: FileText, permission: "voucher_read", Component: VouchersTab },
  { id: "banks", label: "Bank Accounts", icon: Landmark, permission: "bank_account_read", Component: BankAccountsTab },
  { id: "reconciliation", label: "Reconciliation", icon: Scale, permission: "bank_account_read", Component: ReconciliationTab },
  { id: "advances", label: "Staff Advances", icon: Banknote, permission: "advance_read", Component: AdvancesTab },
];

const Treasury = () => {
  const { t } = useLanguage();
  const { hasPermission } = useAuth();
  const tabs = TABS.filter((tab) => hasPermission(tab.permission));
  const [activeId, setActiveId] = useState(tabs[0]?.id);
  const active = tabs.find((tab) => tab.id === activeId) || tabs[0];

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold leading-7 text-gray-900 dark:text-white sm:text-3xl">
          {t("Treasury")}
        </h2>
        <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
          Bank accounts, receipts and payments, bank reconciliation and staff advances
        </p>
      </div>

      {tabs.length === 0 ? (
        <div className="card card-body text-sm text-gray-500">
          You do not have access to any treasury function.
        </div>
      ) : (
        <>
          <div className="border-b border-gray-200 dark:border-gray-700">
            <nav className="-mb-px flex space-x-6 overflow-x-auto">
              {tabs.map((tab) => {
                const Icon = tab.icon;
                const selected = tab.id === active.id;
                return (
                  <button
                    key={tab.id}
                    onClick={() => setActiveId(tab.id)}
                    className={`whitespace-nowrap py-3 px-1 border-b-2 text-sm font-medium flex items-center ${
                      selected
                        ? "border-indigo-500 text-indigo-600 dark:text-indigo-400"
                        : "border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300 dark:text-gray-400"
                    }`}
                  >
                    <Icon className="h-4 w-4 mr-2" />
                    {t(tab.label)}
                  </button>
                );
              })}
            </nav>
          </div>
          <active.Component />
        </>
      )}
    </div>
  );
};

export default Treasury;

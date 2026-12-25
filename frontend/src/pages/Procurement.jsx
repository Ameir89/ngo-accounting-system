// frontend/src/pages/Procurement.jsx - Phase 4 (G24) procurement: purchase
// requisitions, requests for quotations, purchase orders with goods receipts
// and three-way matching, and procurement thresholds (backend /procurement).
import { ClipboardList, FileSearch, Scale, ShoppingCart } from "lucide-react";
import { useState } from "react";
import PurchaseOrdersTab from "../components/Procurement/PurchaseOrdersTab";
import RequisitionsTab from "../components/Procurement/RequisitionsTab";
import RfqsTab from "../components/Procurement/RfqsTab";
import ThresholdsTab from "../components/Procurement/ThresholdsTab";
import { useAuth } from "../contexts/AuthContext";
import { useLanguage } from "../contexts/LanguageContext";

const TABS = [
  { id: "requisitions", label: "Requisitions", icon: ClipboardList, permission: "requisition_read" },
  { id: "rfqs", label: "Requests for quotations", icon: FileSearch, permission: "requisition_read" },
  { id: "orders", label: "Purchase orders", icon: ShoppingCart, permission: "purchase_order_read" },
  { id: "thresholds", label: "Thresholds", icon: Scale, permission: "requisition_read" },
];

const Procurement = () => {
  const { t } = useLanguage();
  const { hasPermission } = useAuth();
  const tabs = TABS.filter((tab) => hasPermission(tab.permission));
  const [activeId, setActiveId] = useState(tabs[0]?.id);
  const [openRfqId, setOpenRfqId] = useState(null);
  const active = tabs.find((tab) => tab.id === activeId) || tabs[0];

  const openRfq = (id) => {
    setOpenRfqId(id);
    if (id) setActiveId("rfqs");
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold leading-7 text-gray-900 dark:text-white sm:text-3xl">{t("Procurement")}</h2>
        <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
          {t("Purchase requisitions, quotations, purchase orders, goods receipts and thresholds")}
        </p>
      </div>

      {tabs.length === 0 ? (
        <div className="card card-body text-sm text-gray-500">{t("You do not have access to any procurement function.")}</div>
      ) : (
        <>
          <div className="border-b border-gray-200 dark:border-gray-700">
            <nav className="-mb-px flex space-x-6 rtl:space-x-reverse overflow-x-auto">
              {tabs.map((tab) => {
                const Icon = tab.icon;
                const selected = tab.id === active.id;
                return (
                  <button
                    key={tab.id}
                    onClick={() => {
                      setActiveId(tab.id);
                      if (tab.id === "rfqs") setOpenRfqId(null);
                    }}
                    className={`whitespace-nowrap py-3 px-1 border-b-2 text-sm font-medium flex items-center ${
                      selected
                        ? "border-indigo-500 text-indigo-600 dark:text-indigo-400"
                        : "border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300 dark:text-gray-400"
                    }`}
                  >
                    <Icon className="h-4 w-4 mr-2 rtl:ml-2 rtl:mr-0" />
                    {t(tab.label)}
                  </button>
                );
              })}
            </nav>
          </div>
          {active.id === "requisitions" && <RequisitionsTab onOpenRfq={openRfq} />}
          {active.id === "rfqs" && <RfqsTab openId={openRfqId} onOpen={setOpenRfqId} />}
          {active.id === "orders" && <PurchaseOrdersTab />}
          {active.id === "thresholds" && <ThresholdsTab />}
        </>
      )}
    </div>
  );
};

export default Procurement;

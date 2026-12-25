// frontend/src/components/Procurement/shared.jsx - small pieces shared by the
// procurement tabs (G24).
import { useLanguage } from "../../contexts/LanguageContext";
import { statusLabel } from "../Treasury/shared";

export { BudgetWarningsNotice, DetailItem, EmptyRow, Field, todayIso } from "../Treasury/shared";

const BADGES = {
  draft: "badge-gray",
  submitted: "badge-warning",
  pending: "badge-warning",
  approved: "badge-success",
  ordered: "badge-info",
  partially_received: "badge-warning",
  received: "badge-success",
  cancelled: "badge-danger",
  rejected: "badge-danger",
  open: "badge-info",
  awarded: "badge-success",
  selected: "badge-success",
  expired: "badge-gray",
};

export const ProcStatusBadge = ({ status }) => {
  const { t } = useLanguage();
  return <span className={`badge ${BADGES[status] || "badge-gray"}`}>{t(statusLabel(status))}</span>;
};

export const METHOD_LABELS = { direct: "Direct purchase", rfq: "Request for quotations", tender: "Tender" };

/** The backend `message` of an axios error, else a fallback. */
export const apiErrorMessage = (error, fallback = "The request failed") =>
  error?.response?.data?.message || error?.message || fallback;

export const numberOrNull = (value) =>
  value === "" || value === null || value === undefined ? null : Number(value);

export const TableShell = ({ headers, children }) => (
  <div className="overflow-x-auto">
    <table className="table">
      <thead className="bg-gray-50 dark:bg-gray-700">
        <tr>
          {headers.map((header, index) => (
            <th
              key={index}
              className={`table-header ${typeof header === "object" && header?.right ? "text-right" : ""}`}
            >
              {typeof header === "object" && header !== null ? header.label : header}
            </th>
          ))}
        </tr>
      </thead>
      <tbody className="bg-white dark:bg-gray-800 divide-y divide-gray-200 dark:divide-gray-700">{children}</tbody>
    </table>
  </div>
);

export const BackLink = ({ onClick, children }) => (
  <button className="text-sm text-indigo-600 dark:text-indigo-400 flex items-center" onClick={onClick}>
    <span className="mr-1 rtl:ml-1 rtl:mr-0">&larr;</span>
    {children}
  </button>
);

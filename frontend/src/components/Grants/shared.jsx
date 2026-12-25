// frontend/src/components/Grants/shared.jsx - small pieces shared by the grant
// management tabs (G22) and the project management tabs (G23).
import { useLanguage } from "../../contexts/LanguageContext";

/** Date formatter that tolerates empty values. */
export const useFmtDate = () => {
  const { formatDate } = useLanguage();
  return (value) => (value ? formatDate(value) : "-");
};

/** Number input value -> number or null. */
export const numOrNull = (value) =>
  value === "" || value === null || value === undefined ? null : Number(value);

export const pctText = (value, digits = 1) =>
  value === null || value === undefined ? "-" : `${Number(value).toFixed(digits)}%`;

/** Horizontal tab bar; tabs: [{ id, label, icon? }] */
export const SubTabs = ({ tabs, active, onChange }) => (
  <div className="border-b border-gray-200 dark:border-gray-700">
    <nav className="-mb-px flex gap-x-5 overflow-x-auto">
      {tabs.map((tab) => {
        const Icon = tab.icon;
        const selected = tab.id === active;
        return (
          <button
            key={tab.id}
            type="button"
            onClick={() => onChange(tab.id)}
            className={`whitespace-nowrap py-2 px-1 border-b-2 text-sm font-medium flex items-center gap-x-1.5 ${
              selected
                ? "border-indigo-500 text-indigo-600 dark:text-indigo-400"
                : "border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300 dark:text-gray-400"
            }`}
          >
            {Icon && <Icon className="h-4 w-4" />}
            {tab.label}
          </button>
        );
      })}
    </nav>
  </div>
);

/** Progress bar; colour by value unless a colour class is given. */
export const ProgressBar = ({ value, color, height = "h-2", showLabel = true }) => {
  const pct = Number(value) || 0;
  const barColor =
    color || (pct > 100 ? "bg-red-500" : pct >= 90 ? "bg-yellow-500" : "bg-green-500");
  return (
    <div className="min-w-[6rem]">
      {showLabel && (
        <div className="text-xs text-gray-700 dark:text-gray-300">
          {value === null || value === undefined ? "-" : `${pct.toFixed(1)}%`}
        </div>
      )}
      <div className={`w-full bg-gray-200 dark:bg-gray-700 rounded-full ${height} mt-0.5`}>
        <div
          className={`${height} rounded-full ${barColor}`}
          style={{ width: `${Math.max(0, Math.min(pct, 100))}%` }}
        />
      </div>
    </div>
  );
};

export const StatCard = ({ label, value, hint, tone = "" }) => (
  <div className="rounded-lg border border-gray-200 dark:border-gray-700 p-3">
    <div className="text-xs font-medium text-gray-500 dark:text-gray-400">{label}</div>
    <div className={`text-lg font-semibold text-gray-900 dark:text-white ${tone}`}>{value}</div>
    {hint && <div className="text-xs text-gray-500 dark:text-gray-400 mt-0.5">{hint}</div>}
  </div>
);

export const SectionTitle = ({ children, action }) => (
  <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
    <h4 className="text-sm font-semibold text-gray-900 dark:text-white">{children}</h4>
    {action}
  </div>
);

export const ReadOnlyNotice = ({ children }) => (
  <div className="rounded-md border border-gray-200 bg-gray-50 p-3 text-sm text-gray-600 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-300">
    {children}
  </div>
);

/** Inline form panel (used instead of a nested modal inside the management modal). */
export const InlinePanel = ({ title, onClose, children }) => (
  <div className="rounded-lg border border-indigo-200 bg-indigo-50/40 p-4 dark:border-indigo-800 dark:bg-indigo-900/10">
    <div className="flex items-center justify-between mb-3">
      <h4 className="text-sm font-semibold text-gray-900 dark:text-white">{title}</h4>
      {onClose && (
        <button type="button" onClick={onClose} className="text-gray-400 hover:text-gray-600" aria-label="Close">
          &times;
        </button>
      )}
    </div>
    {children}
  </div>
);

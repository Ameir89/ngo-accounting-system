// frontend/src/utils/budgetWarnings.js - budget control notices (G19).
// Actions that can exceed a budget line (journal posting, invoice / voucher /
// purchase order approval, advance settlement) answer with
// budget_warnings: [{ message, shortfall, ... }] when the control mode is
// 'warn'. In 'block' mode the server refuses with 409 instead (toasted by the
// axios interceptor).
import toast from "react-hot-toast";

export const budgetWarningsOf = (data) =>
  Array.isArray(data?.budget_warnings) ? data.budget_warnings : [];

/** Show the warnings of a response body as one long-lived warning toast. */
export const notifyBudgetWarnings = (data) => {
  const warnings = budgetWarningsOf(data);
  if (!warnings.length) return warnings;
  const text = warnings
    .map((warning) => warning.message || "A budget line is exceeded")
    .join("\n");
  toast(`Budget warning:\n${text}`, {
    duration: 10000,
    style: {
      background: "#fffbeb",
      color: "#92400e",
      border: "1px solid #fcd34d",
      whiteSpace: "pre-line",
    },
  });
  return warnings;
};

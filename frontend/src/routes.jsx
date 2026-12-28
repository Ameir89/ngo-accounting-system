// frontend/src/routes.jsx - the signed-in pages and the permission each one needs.
// The menu (components/Layout/Navigation.jsx) shows the same pages; a test keeps the two in step.
import { lazy } from "react";
import { Navigate, Route, Routes } from "react-router";
import { RequirePermission } from "./components/Auth/RouteGuards";

// Lazy load pages for better performance
const Dashboard = lazy(() => import("./pages/Dashboard"));
const ChartOfAccounts = lazy(() => import("./pages/ChartOfAccounts"));
const JournalEntries = lazy(() => import("./pages/JournalEntries"));
const CostCenters = lazy(() => import("./pages/CostCenters"));
const Suppliers = lazy(() => import("./pages/Suppliers"));
const Projects = lazy(() => import("./pages/Projects"));
const Grants = lazy(() => import("./pages/Grants"));
const FixedAssets = lazy(() => import("./pages/FixedAssets"));
const Reports = lazy(() => import("./pages/Reports"));
const Settings = lazy(() => import("./pages/Settings"));
const BudgetManagement = lazy(() => import("./pages/BudgetManagement"));
const AuditTrail = lazy(() => import("./pages/AuditTrail"));
const UserManagement = lazy(() => import("./pages/UserManagement"));
const Treasury = lazy(() => import("./pages/Treasury"));
const Procurement = lazy(() => import("./pages/Procurement"));

// permission: the page needs it; anyOf: the page needs at least one of them;
// neither: open to every signed-in user.
export const APP_ROUTES = [
  { path: "/", Component: Dashboard, permission: "dashboard_read" },
  { path: "/accounts", Component: ChartOfAccounts, permission: "account_read" },
  { path: "/journal-entries", Component: JournalEntries, permission: "journal_read" },
  { path: "/cost-centers", Component: CostCenters, permission: "cost_center_read" },
  { path: "/audit-trail", Component: AuditTrail, permission: "audit_read" },
  { path: "/users", Component: UserManagement, permission: "user_read" },
  { path: "/projects", Component: Projects, permission: "project_read" },
  { path: "/budgets", Component: BudgetManagement, permission: "budget_read" },
  { path: "/suppliers", Component: Suppliers, permission: "supplier_read" },
  { path: "/treasury", Component: Treasury, anyOf: ["bank_account_read", "voucher_read", "advance_read"] },
  { path: "/procurement", Component: Procurement, anyOf: ["requisition_read", "purchase_order_read"] },
  { path: "/grants", Component: Grants, permission: "grant_read" },
  { path: "/fixed-assets", Component: FixedAssets, permission: "asset_read" },
  { path: "/reports", Component: Reports, permission: "reports_read" },
  // Open to every user: profile, password and 2FA tabs; the other tabs check permissions.
  { path: "/settings", Component: Settings },
];

// The signed-in pages; an unknown path goes to the dashboard.
export const AuthenticatedRoutes = ({ routes = APP_ROUTES }) => (
  <Routes>
    {routes.map(({ path, Component, permission, anyOf }) => (
      <Route
        key={path}
        path={path}
        element={
          permission || anyOf ? (
            <RequirePermission permission={permission} anyOf={anyOf}>
              <Component />
            </RequirePermission>
          ) : (
            <Component />
          )
        }
      />
    ))}
    <Route path="*" element={<Navigate to="/" replace />} />
  </Routes>
);

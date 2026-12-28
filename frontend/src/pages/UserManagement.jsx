// frontend/src/pages/UserManagement.jsx - users and roles via /users and /users/roles
import {
  Building2,
  Copy,
  Edit,
  KeyRound,
  Lock,
  Plus,
  Shield,
  ShieldCheck,
  ShieldOff,
  Unlock,
  User,
  UserCheck,
  UserX,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import toast from "react-hot-toast";
import UserScopeForm from "../components/Governance/UserScopeForm";
import DataTable from "../components/Tables/DataTable";
import ErrorMessage from "../components/UI/ErrorMessage";
import Modal, { ConfirmModal } from "../components/UI/Modal";
import { useAuth } from "../contexts/AuthContext";
import { useLanguage } from "../contexts/LanguageContext";
import {
  useCreateRole,
  useCreateUser,
  useResetUserPassword,
  useResetUserTwoFactor,
  useUnlockUser,
  useRoles,
  useSetRoleTwoFactor,
  useUpdateRole,
  useUpdateUser,
  useUsers,
} from "../hooks/useApi/admin";
import { useOrgUnits } from "../hooks/useApi/governance";

const PER_PAGE = 20;

// Mirrors PERMISSION_GROUPS in backend/utils/permissions.py (the backend has
// no endpoint listing the permission catalogue). Permissions found on
// existing roles are merged in, so nothing the server knows is hidden.
const PERMISSION_GROUPS = {
  account: ["account_read", "account_create", "account_update", "account_delete"],
  journal: ["journal_read", "journal_create", "journal_update", "journal_delete", "journal_post"],
  cost_center: ["cost_center_read", "cost_center_create", "cost_center_update", "cost_center_delete"],
  project: ["project_read", "project_create", "project_update", "project_delete", "project_close", "mel_update"],
  budget: ["budget_read", "budget_create", "budget_update", "budget_delete", "budget_approve"],
  donor: ["donor_read", "donor_create", "donor_update", "donor_delete"],
  grant: ["grant_read", "grant_create", "grant_update", "grant_delete", "grant_receive", "grant_closeout"],
  currency: ["currency_read", "currency_create", "currency_update"],
  supplier: ["supplier_read", "supplier_create", "supplier_update", "supplier_delete", "supplier_invoice_create"],
  purchase_order: ["purchase_order_read", "purchase_order_create", "purchase_order_update"],
  procurement: [
    "requisition_read", "requisition_create", "requisition_approve", "rfq_manage",
    "goods_receipt_create", "procurement_policy_manage",
  ],
  governance: ["org_unit_read", "org_unit_manage", "approval_rule_read", "approval_rule_manage", "delegation_manage"],
  payment: ["payment_read", "payment_create"],
  asset: ["asset_read", "asset_create", "asset_update", "asset_delete"],
  reporting: ["reports_read", "dashboard_read"],
  audit: ["audit_read"],
  organization: ["organization_read", "organization_update"],
  data: ["data_import"],
  users: ["user_read", "user_create", "user_update", "user_admin"],
  system: ["system_admin"],
};

// Same rules as utils/validators.validate_password on the server.
const passwordProblems = (password) => {
  const problems = [];
  if (password.length < 8) problems.push("at least 8 characters");
  if (!/[a-z]/.test(password) || !/[A-Z]/.test(password))
    problems.push("upper and lower case letters");
  if (!/\d/.test(password)) problems.push("a number");
  if (!/[!@#$%^&*(),.?":{}|<>]/.test(password))
    problems.push("a special character");
  return problems;
};

// Flatten the GET /users item shape for the table and the form.
const toUserRow = (u) => ({
  id: u.id,
  username: u.username,
  email: u.email,
  first_name: u.personal_info?.first_name || "",
  last_name: u.personal_info?.last_name || "",
  full_name: u.personal_info?.full_name || u.username,
  phone: u.personal_info?.phone || "",
  role_id: u.account_info?.role?.id,
  role_name: u.account_info?.role?.name || "",
  language: u.account_info?.language || "en",
  is_active: !!u.account_info?.is_active,
  last_login: u.account_info?.last_login,
  created_at: u.account_info?.created_at,
  org_unit_id: u.account_info?.org_unit_id ?? null,
  data_scope: u.account_info?.data_scope || "all",
  two_factor_enabled: !!(u.two_factor_enabled ?? u.account_info?.two_factor_enabled),
  must_change_password: !!u.account_info?.must_change_password,
  locked_until: u.account_info?.locked_until || null,
});

// User Form Component
const UserForm = ({
  user = null,
  roles = [],
  canChangeRoleAndStatus,
  isSelf,
  onSubmit,
  onCancel,
  loading,
}) => {
  const { t } = useLanguage();
  const [formData, setFormData] = useState({
    username: user?.username || "",
    email: user?.email || "",
    first_name: user?.first_name || "",
    last_name: user?.last_name || "",
    role_id: user?.role_id ? String(user.role_id) : "",
    phone: user?.phone || "",
    language: user?.language || "en",
    is_active: user ? user.is_active : true,
    password: "",
    confirm_password: "",
  });
  const [errors, setErrors] = useState({});

  const validateForm = () => {
    const newErrors = {};

    if (!user) {
      if (!formData.username.trim()) {
        newErrors.username = "Username is required";
      } else if (
        formData.username.trim().length < 3 ||
        formData.username.trim().length > 50
      ) {
        newErrors.username = "Username must be between 3 and 50 characters";
      } else if (!/^[A-Za-z0-9_-]+$/.test(formData.username.trim())) {
        newErrors.username =
          "Username can only contain letters, numbers, underscores and hyphens";
      }
    }

    if (!formData.email.trim()) {
      newErrors.email = "Email is required";
    } else if (!/\S+@\S+\.\S+/.test(formData.email)) {
      newErrors.email = "Please enter a valid email address";
    }

    if (!formData.first_name.trim()) newErrors.first_name = "First name is required";
    if (!formData.last_name.trim()) newErrors.last_name = "Last name is required";
    if (!formData.role_id) newErrors.role_id = "Role is required";

    if (!user) {
      const problems = passwordProblems(formData.password);
      if (!formData.password) {
        newErrors.password = "Password is required for new users";
      } else if (problems.length) {
        newErrors.password = `Password needs ${problems.join(", ")}`;
      }
      if (formData.password !== formData.confirm_password) {
        newErrors.confirm_password = "Passwords do not match";
      }
    }

    setErrors(newErrors);
    return Object.keys(newErrors).length === 0;
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!validateForm()) return;

    const payload = {
      email: formData.email.trim(),
      first_name: formData.first_name.trim(),
      last_name: formData.last_name.trim(),
      phone: formData.phone.trim(),
      language: formData.language,
    };

    if (!user) {
      onSubmit({
        ...payload,
        username: formData.username.trim(),
        password: formData.password,
        role_id: Number(formData.role_id),
      });
      return;
    }

    // Role and status are admin-only on the server: send them only when changed.
    if (canChangeRoleAndStatus) {
      if (Number(formData.role_id) !== user.role_id) {
        payload.role_id = Number(formData.role_id);
      }
      if (!isSelf && formData.is_active !== user.is_active) {
        payload.is_active = formData.is_active;
      }
    }
    onSubmit(payload);
  };

  const handleChange = (field, value) => {
    setFormData((prev) => ({ ...prev, [field]: value }));
    if (errors[field]) {
      setErrors((prev) => ({ ...prev, [field]: null }));
    }
  };

  const roleDisabled = !!user && !canChangeRoleAndStatus;

  return (
    <form onSubmit={handleSubmit} className="space-y-6">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        {/* Username */}
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
            {t("Username")} *
          </label>
          <input
            type="text"
            value={formData.username}
            onChange={(e) => handleChange("username", e.target.value)}
            className={`form-input ${errors.username ? "border-red-500" : ""}`}
            placeholder="Enter username"
            disabled={!!user} // Username cannot be changed after creation
            autoComplete="off"
          />
          {errors.username && (
            <p className="mt-1 text-sm text-red-600">{errors.username}</p>
          )}
        </div>

        {/* Email */}
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
            {t("Email")} *
          </label>
          <input
            type="email"
            value={formData.email}
            onChange={(e) => handleChange("email", e.target.value)}
            className={`form-input ${errors.email ? "border-red-500" : ""}`}
            placeholder="user@example.com"
          />
          {errors.email && (
            <p className="mt-1 text-sm text-red-600">{errors.email}</p>
          )}
        </div>

        {/* First Name */}
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
            {t("First Name")} *
          </label>
          <input
            type="text"
            value={formData.first_name}
            onChange={(e) => handleChange("first_name", e.target.value)}
            className={`form-input ${errors.first_name ? "border-red-500" : ""}`}
            placeholder="First name"
            maxLength={50}
          />
          {errors.first_name && (
            <p className="mt-1 text-sm text-red-600">{errors.first_name}</p>
          )}
        </div>

        {/* Last Name */}
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
            {t("Last Name")} *
          </label>
          <input
            type="text"
            value={formData.last_name}
            onChange={(e) => handleChange("last_name", e.target.value)}
            className={`form-input ${errors.last_name ? "border-red-500" : ""}`}
            placeholder="Last name"
            maxLength={50}
          />
          {errors.last_name && (
            <p className="mt-1 text-sm text-red-600">{errors.last_name}</p>
          )}
        </div>

        {/* Phone */}
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
            {t("Phone")}
          </label>
          <input
            type="tel"
            value={formData.phone}
            onChange={(e) => handleChange("phone", e.target.value)}
            className="form-input"
            placeholder="+1-234-567-8900"
            maxLength={20}
          />
        </div>

        {/* Language */}
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
            {t("Language")}
          </label>
          <select
            value={formData.language}
            onChange={(e) => handleChange("language", e.target.value)}
            className="form-select"
          >
            <option value="en">English</option>
            <option value="ar">العربية (Arabic)</option>
          </select>
        </div>

        {/* Role */}
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
            {t("Role")} *
          </label>
          <select
            value={formData.role_id}
            onChange={(e) => handleChange("role_id", e.target.value)}
            className={`form-select ${errors.role_id ? "border-red-500" : ""}`}
            disabled={roleDisabled}
          >
            <option value="">{t("Select a role")}</option>
            {roles.map((role) => (
              <option key={role.id} value={String(role.id)}>
                {role.name}
              </option>
            ))}
          </select>
          {errors.role_id && (
            <p className="mt-1 text-sm text-red-600">{errors.role_id}</p>
          )}
          {roleDisabled && (
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
              Only an administrator can change roles.
            </p>
          )}
        </div>
      </div>

      {/* Password Section (new users only) */}
      {!user && (
        <div>
          <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-4">
            {t("Password")}
          </h3>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                {t("Password")} *
              </label>
              <input
                type="password"
                value={formData.password}
                onChange={(e) => handleChange("password", e.target.value)}
                className={`form-input ${errors.password ? "border-red-500" : ""}`}
                placeholder="Enter password"
                autoComplete="new-password"
              />
              {errors.password && (
                <p className="mt-1 text-sm text-red-600">{errors.password}</p>
              )}
              <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
                At least 8 characters with upper and lower case letters, a
                number and a special character.
              </p>
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                {t("Confirm Password")} *
              </label>
              <input
                type="password"
                value={formData.confirm_password}
                onChange={(e) => handleChange("confirm_password", e.target.value)}
                className={`form-input ${
                  errors.confirm_password ? "border-red-500" : ""
                }`}
                placeholder="Confirm password"
                autoComplete="new-password"
              />
              {errors.confirm_password && (
                <p className="mt-1 text-sm text-red-600">
                  {errors.confirm_password}
                </p>
              )}
            </div>
          </div>
        </div>
      )}

      {/* User Status (edit only; new users are created active) */}
      {user && canChangeRoleAndStatus && (
        <div className="flex items-center">
          <input
            type="checkbox"
            id="is_active"
            checked={formData.is_active}
            onChange={(e) => handleChange("is_active", e.target.checked)}
            disabled={isSelf}
            className="h-4 w-4 text-blue-600 focus:ring-blue-500 border-gray-300 rounded-sm"
          />
          <label
            htmlFor="is_active"
            className="ml-2 block text-sm text-gray-700 dark:text-gray-300"
          >
            {t("Active user account")}
            {isSelf && " (you cannot deactivate your own account)"}
          </label>
        </div>
      )}

      {/* Form Actions */}
      <div className="flex items-center justify-end space-x-3 pt-6 border-t border-gray-200 dark:border-gray-700">
        <button type="button" onClick={onCancel} disabled={loading} className="btn-secondary">
          {t("Cancel")}
        </button>
        <button type="submit" disabled={loading} className="btn-primary flex items-center">
          {loading && (
            <div className="animate-spin rounded-full h-4 w-4 border-b-2 border-white mr-2"></div>
          )}
          {user ? t("Update User") : t("Create User")}
        </button>
      </div>
    </form>
  );
};

// Role Form Component
const RoleForm = ({ role = null, availablePermissions, onSubmit, onCancel, loading }) => {
  const { t } = useLanguage();
  const [name, setName] = useState(role?.name || "");
  const [description, setDescription] = useState(role?.description || "");
  const [permissions, setPermissions] = useState(
    new Set((role?.permissions || []).filter((p) => p !== "*"))
  );
  const [error, setError] = useState(null);

  const togglePermission = (permission) => {
    setPermissions((prev) => {
      const next = new Set(prev);
      if (next.has(permission)) next.delete(permission);
      else next.add(permission);
      return next;
    });
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!name.trim()) {
      setError("Role name is required");
      return;
    }
    onSubmit({
      name: name.trim(),
      description: description.trim(),
      permissions: [...permissions].sort(),
    });
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-6">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
            {t("Role Name")} *
          </label>
          <input
            type="text"
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              setError(null);
            }}
            className={`form-input ${error ? "border-red-500" : ""}`}
          />
          {error && <p className="mt-1 text-sm text-red-600">{error}</p>}
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
            {t("Description")}
          </label>
          <input
            type="text"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            className="form-input"
          />
        </div>
      </div>

      <div>
        <h3 className="text-lg font-medium text-gray-900 dark:text-white mb-2">
          {t("Permissions")} ({permissions.size})
        </h3>
        <div className="max-h-96 overflow-y-auto space-y-4 border border-gray-200 dark:border-gray-700 rounded-lg p-4">
          {Object.entries(availablePermissions).map(([group, perms]) => (
            <div key={group}>
              <p className="text-xs font-semibold uppercase tracking-wider text-gray-500 dark:text-gray-400 mb-2">
                {group.replace(/_/g, " ")}
              </p>
              <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2">
                {perms.map((permission) => (
                  <label
                    key={permission}
                    className="flex items-center text-sm text-gray-700 dark:text-gray-300"
                  >
                    <input
                      type="checkbox"
                      checked={permissions.has(permission)}
                      onChange={() => togglePermission(permission)}
                      className="h-4 w-4 text-blue-600 focus:ring-blue-500 border-gray-300 rounded-sm mr-2"
                    />
                    <span className="font-mono text-xs">{permission}</span>
                  </label>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="flex items-center justify-end space-x-3 pt-6 border-t border-gray-200 dark:border-gray-700">
        <button type="button" onClick={onCancel} disabled={loading} className="btn-secondary">
          {t("Cancel")}
        </button>
        <button type="submit" disabled={loading} className="btn-primary flex items-center">
          {loading && (
            <div className="animate-spin rounded-full h-4 w-4 border-b-2 border-white mr-2"></div>
          )}
          {role ? t("Update Role") : t("Create Role")}
        </button>
      </div>
    </form>
  );
};

// Full class names so Tailwind keeps them in the build.
const STAT_COLORS = {
  blue: ["bg-blue-100 dark:bg-blue-900/20", "text-blue-600 dark:text-blue-400"],
  green: ["bg-green-100 dark:bg-green-900/20", "text-green-600 dark:text-green-400"],
  red: ["bg-red-100 dark:bg-red-900/20", "text-red-600 dark:text-red-400"],
  purple: ["bg-purple-100 dark:bg-purple-900/20", "text-purple-600 dark:text-purple-400"],
};

const StatCard = ({ icon: Icon, color, label, value }) => {
  const [bg, fg] = STAT_COLORS[color];
  return (
    <div className="bg-white dark:bg-gray-800 rounded-lg shadow-sm p-6">
      <div className="flex items-center">
        <div className={`p-2 rounded-lg ${bg}`}>
          <Icon className={`h-5 w-5 ${fg}`} />
        </div>
        <div className="ml-3">
          <p className="text-sm font-medium text-gray-500 dark:text-gray-400">{label}</p>
          <p className="text-2xl font-semibold text-gray-900 dark:text-white">{value}</p>
        </div>
      </div>
    </div>
  );
};

const getRoleBadgeColor = (role) => {
  switch (role) {
    case "Administrator":
      return "badge-danger";
    case "Financial Manager":
      return "badge-warning";
    case "Accountant":
      return "badge-info";
    case "Auditor":
      return "badge-success";
    default:
      return "badge-secondary";
  }
};

const UserManagement = () => {
  const { t, formatDate } = useLanguage();
  const { user: currentUser, hasPermission } = useAuth();

  const canCreate = hasPermission("user_create");
  const canUpdate = hasPermission("user_update");
  const canAdmin = hasPermission("user_admin");

  const [activeTab, setActiveTab] = useState("users");
  const [page, setPage] = useState(1);
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [roleFilter, setRoleFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");

  const [showCreateModal, setShowCreateModal] = useState(false);
  const [selectedUser, setSelectedUser] = useState(null);
  const [userToResetPassword, setUserToResetPassword] = useState(null);
  const [resetResult, setResetResult] = useState(null);
  const [roleModal, setRoleModal] = useState(null); // { role: null|role }
  const [scopeUser, setScopeUser] = useState(null); // G25 unit / data scope
  const [userToResetTwoFactor, setUserToResetTwoFactor] = useState(null);
  const [roleTwoFactorChange, setRoleTwoFactorChange] = useState(null); // { role, required }
  const canManageUnits = hasPermission("org_unit_manage");
  const orgUnitsQuery = useOrgUnits({ enabled: hasPermission("org_unit_read") });
  const unitCode = (id) =>
    (orgUnitsQuery.data?.org_units || []).find((unit) => unit.id === id)?.code || (id ? `#${id}` : "");

  // Debounce the server-side search
  useEffect(() => {
    const timer = setTimeout(() => {
      setSearch(searchInput.trim());
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [searchInput]);

  const usersQuery = useUsers({
    page,
    per_page: PER_PAGE,
    search,
    role_id: roleFilter,
    is_active: statusFilter,
  });
  const rolesQuery = useRoles();

  const createUser = useCreateUser();
  const updateUser = useUpdateUser();
  const statusUpdate = useUpdateUser({ silent: true });
  const resetPassword = useResetUserPassword();
  const createRole = useCreateRole();
  const updateRole = useUpdateRole();
  const resetTwoFactor = useResetUserTwoFactor();
  const unlockUser = useUnlockUser();
  const setRoleTwoFactor = useSetRoleTwoFactor();

  const users = useMemo(
    () => (usersQuery.data?.users || []).map(toUserRow),
    [usersQuery.data]
  );
  const roles = useMemo(() => rolesQuery.data?.roles || [], [rolesQuery.data]);
  const summary = usersQuery.data?.summary;
  const pagination = usersQuery.data?.pagination;

  const adminCount = roles
    .filter((role) => role.is_admin_role)
    .reduce((sum, role) => sum + (role.user_count || 0), 0);

  const availablePermissions = useMemo(() => {
    const known = new Set(Object.values(PERMISSION_GROUPS).flat());
    const extra = [
      ...new Set(roles.flatMap((role) => role.permissions || [])),
    ].filter((p) => p !== "*" && !known.has(p));
    return extra.length
      ? { ...PERMISSION_GROUPS, other: extra.sort() }
      : PERMISSION_GROUPS;
  }, [roles]);

  const formatDateTime = useCallback(
    (dateString) => {
      if (!dateString) return t("Never");
      const date = new Date(dateString);
      if (Number.isNaN(date.getTime())) return "-";
      return `${formatDate(date)} ${date.toLocaleTimeString()}`;
    },
    [formatDate, t]
  );

  const isSelf = (user) => user?.id === currentUser?.id;
  // The server lets a non-admin edit only their own profile.
  const canEditUser = (user) => canUpdate && (canAdmin || isSelf(user));

  const handleCreateUser = async (userData) => {
    await createUser.mutateAsync(userData);
    setShowCreateModal(false);
  };

  const handleEditUser = async (userData) => {
    await updateUser.mutateAsync({ id: selectedUser.id, data: userData });
    setSelectedUser(null);
  };

  const handleToggleUserStatus = async (user) => {
    await statusUpdate.mutateAsync({
      id: user.id,
      data: { is_active: !user.is_active },
    });
    toast.success(
      user.is_active
        ? `${user.username} deactivated; their sessions were signed out`
        : `${user.username} activated`
    );
  };

  const handleResetPassword = async () => {
    if (!userToResetPassword) return;
    const response = await resetPassword.mutateAsync(userToResetPassword.id);
    // The server returns a one-time temporary password for the admin to hand
    // over. It is shown once and dropped when the dialog closes; never logged.
    setResetResult({
      username: userToResetPassword.username,
      temporaryPassword: response.data?.temporary_password,
      instructions: response.data?.instructions,
    });
  };

  const handleRoleSubmit = async (data) => {
    if (roleModal?.role) {
      await updateRole.mutateAsync({ id: roleModal.role.id, data });
    } else {
      await createRole.mutateAsync(data);
    }
    setRoleModal(null);
  };

  const handleResetTwoFactor = async () => {
    if (!userToResetTwoFactor) return;
    await resetTwoFactor.mutateAsync(userToResetTwoFactor.id);
    toast.success(
      `${userToResetTwoFactor.username}: ${t("two-factor authentication was reset and their sessions were signed out")}`
    );
    setUserToResetTwoFactor(null);
  };

  const handleUnlock = async (user) => {
    await unlockUser.mutateAsync(user.id);
    toast.success(`${user.username}: ${t("Account unlocked")}`);
  };

  const handleRoleTwoFactor = async () => {
    if (!roleTwoFactorChange) return;
    const { role, required } = roleTwoFactorChange;
    const response = await setRoleTwoFactor.mutateAsync({ id: role.id, required });
    const pending = response.data?.users_without_two_factor || 0;
    toast.success(
      required
        ? `${role.name}: ${t("two-factor authentication is now required")}${
            pending ? ` (${pending} ${t("users still need to set it up")})` : ""
          }`
        : `${role.name}: ${t("two-factor authentication is no longer required")}`
    );
    setRoleTwoFactorChange(null);
  };

  const closeResetResult = () => {
    setResetResult(null);
    resetPassword.reset(); // drop the response (and its password) from the mutation cache
  };

  const copyTemporaryPassword = async () => {
    try {
      await navigator.clipboard.writeText(resetResult?.temporaryPassword || "");
      toast.success(t("Copied to clipboard"));
    } catch {
      toast.error(t("Could not copy; select the text and copy it manually"));
    }
  };

  const columns = [
    {
      key: "username",
      title: t("User"),
      render: (value, user) => (
        <div className="flex items-center space-x-3">
          <div className="w-10 h-10 bg-indigo-100 dark:bg-indigo-900/20 rounded-full flex items-center justify-center">
            <User className="h-5 w-5 text-indigo-600 dark:text-indigo-400" />
          </div>
          <div>
            <div className="text-sm font-medium text-gray-900 dark:text-white">
              {user.full_name}
            </div>
            <div className="text-sm text-gray-500 dark:text-gray-400">@{value}</div>
          </div>
        </div>
      ),
    },
    {
      key: "email",
      title: t("Email"),
      render: (value) => (
        <div className="text-sm text-gray-900 dark:text-white">{value}</div>
      ),
    },
    {
      key: "role_name",
      title: t("Role"),
      render: (value) => (
        <span className={`badge ${getRoleBadgeColor(value)}`}>{value}</span>
      ),
    },
    {
      key: "data_scope",
      title: t("Unit / data scope"),
      render: (value, user) => (
        <div className="text-sm">
          <div className="text-gray-900 dark:text-white">{user.org_unit_id ? unitCode(user.org_unit_id) : t("No unit")}</div>
          <span className={`badge ${value === "unit" ? "badge-warning" : "badge-gray"}`}>
            {value === "unit" ? t("My unit only") : t("Whole organization")}
          </span>
        </div>
      ),
    },
    {
      key: "phone",
      title: t("Phone"),
      render: (value) => (
        <div className="text-sm text-gray-600 dark:text-gray-400">{value || "N/A"}</div>
      ),
    },
    {
      key: "last_login",
      title: t("Last Login"),
      render: (value) => (
        <div className="text-sm text-gray-600 dark:text-gray-400">
          {formatDateTime(value)}
        </div>
      ),
    },
    {
      key: "two_factor_enabled",
      title: t("2FA"),
      render: (value) =>
        value ? (
          <span className="badge badge-success inline-flex items-center gap-1">
            <ShieldCheck className="h-3 w-3" />
            {t("On")}
          </span>
        ) : (
          <span className="badge badge-gray">{t("Off")}</span>
        ),
    },
    {
      key: "is_active",
      title: t("Status"),
      render: (value, user) => (
        <div className="flex flex-wrap gap-1">
          {value ? (
            <span className="badge badge-success inline-flex items-center">
              <UserCheck className="h-3 w-3 mr-1" />
              {t("Active")}
            </span>
          ) : (
            <span className="badge badge-danger inline-flex items-center">
              <UserX className="h-3 w-3 mr-1" />
              {t("Inactive")}
            </span>
          )}
          {user.locked_until && (
            <span className="badge badge-danger inline-flex items-center" title={formatDateTime(user.locked_until)}>
              <Lock className="h-3 w-3 mr-1" />
              {t("Locked")}
            </span>
          )}
          {user.must_change_password && (
            <span className="badge badge-warning inline-flex items-center">
              <KeyRound className="h-3 w-3 mr-1" />
              {t("Must change password")}
            </span>
          )}
        </div>
      ),
    },
  ];

  const actions = [
    {
      key: "edit",
      title: t("Edit User"),
      icon: <Edit className="h-4 w-4" />,
      className: "text-indigo-600 hover:text-indigo-900 dark:text-indigo-400",
      condition: (user) => canEditUser(user),
    },
    {
      key: "deactivate",
      title: t("Deactivate"),
      icon: <UserX className="h-4 w-4" />,
      className: "text-red-600 hover:text-red-900",
      condition: (user) => canAdmin && user.is_active && !isSelf(user),
      disabled: () => statusUpdate.isLoading,
    },
    {
      key: "activate",
      title: t("Activate"),
      icon: <UserCheck className="h-4 w-4" />,
      className: "text-green-600 hover:text-green-900",
      condition: (user) => canAdmin && !user.is_active,
      disabled: () => statusUpdate.isLoading,
    },
    {
      key: "set_scope",
      title: t("Unit and data scope"),
      icon: <Building2 className="h-4 w-4" />,
      className: "text-purple-600 hover:text-purple-900",
      condition: () => canManageUnits,
    },
    {
      key: "reset_password",
      title: t("Reset Password"),
      icon: <Lock className="h-4 w-4" />,
      className: "text-orange-600 hover:text-orange-900",
      condition: (user) => canAdmin && !isSelf(user),
    },
    {
      key: "reset_two_factor",
      title: t("Reset two-factor authentication"),
      icon: <ShieldOff className="h-4 w-4" />,
      className: "text-red-600 hover:text-red-900",
      condition: (user) => canAdmin && user.two_factor_enabled && !isSelf(user),
    },
    {
      key: "unlock",
      title: t("Unlock account"),
      icon: <Unlock className="h-4 w-4" />,
      className: "text-green-600 hover:text-green-900",
      condition: (user) => canAdmin && !!user.locked_until,
      disabled: () => unlockUser.isLoading,
    },
  ];

  const handleRowAction = (action, user) => {
    switch (action) {
      case "edit":
        setSelectedUser(user);
        break;
      case "deactivate":
      case "activate":
        handleToggleUserStatus(user).catch(() => {});
        break;
      case "reset_password":
        setUserToResetPassword(user);
        break;
      case "set_scope":
        setScopeUser(user);
        break;
      case "reset_two_factor":
        setUserToResetTwoFactor(user);
        break;
      case "unlock":
        handleUnlock(user).catch(() => {});
        break;
      default:
        break;
    }
  };

  const roleColumns = [
    {
      key: "name",
      title: t("Role"),
      render: (value, role) => (
        <div>
          <span className={`badge ${getRoleBadgeColor(value)}`}>{value}</span>
          {role.description && (
            <div className="text-xs text-gray-500 dark:text-gray-400 mt-1">
              {role.description}
            </div>
          )}
        </div>
      ),
    },
    {
      key: "permission_count",
      title: t("Permissions"),
      render: (value, role) => (
        <span className="text-sm text-gray-700 dark:text-gray-300">
          {role.is_admin_role ? t("All (administrator)") : value}
        </span>
      ),
    },
    {
      key: "user_count",
      title: t("Users"),
      render: (value) => (
        <span className="text-sm text-gray-700 dark:text-gray-300">{value}</span>
      ),
    },
    {
      key: "require_two_factor",
      title: t("Require 2FA"),
      render: (value, role) =>
        canAdmin ? (
          <button
            type="button"
            role="switch"
            aria-checked={!!value}
            aria-label={`${t("Require 2FA")}: ${role.name}`}
            disabled={setRoleTwoFactor.isLoading}
            onClick={(e) => {
              e.stopPropagation();
              setRoleTwoFactorChange({ role, required: !value });
            }}
            className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors disabled:opacity-50 ${
              value ? "bg-indigo-600" : "bg-gray-300 dark:bg-gray-600"
            }`}
          >
            <span
              className={`inline-block h-4 w-4 rounded-full bg-white shadow-sm transition-transform ${
                value ? "translate-x-6 rtl:-translate-x-6" : "translate-x-1 rtl:-translate-x-1"
              }`}
            />
          </button>
        ) : (
          <span className={`badge ${value ? "badge-success" : "badge-gray"}`}>
            {value ? t("Required") : t("Optional")}
          </span>
        ),
    },
  ];

  const roleActions = [
    {
      key: "edit_role",
      title: t("Edit Role"),
      icon: <Edit className="h-4 w-4" />,
      className: "text-indigo-600 hover:text-indigo-900 dark:text-indigo-400",
      // The server refuses to modify the Administrator role.
      condition: (role) => canAdmin && role.name !== "Administrator",
    },
  ];

  if (usersQuery.isError && !usersQuery.data) {
    return (
      <ErrorMessage
        message={
          usersQuery.error?.response?.data?.message || t("Failed to load users")
        }
        onRetry={() => usersQuery.refetch()}
      />
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center space-x-3">
          <div className="p-2 bg-indigo-100 dark:bg-indigo-900/20 rounded-lg">
            <User className="h-6 w-6 text-indigo-600 dark:text-indigo-400" />
          </div>
          <div>
            <h1 className="text-2xl font-bold text-gray-900 dark:text-white">
              {t("User Management")}
            </h1>
            <p className="text-sm text-gray-500 dark:text-gray-400">
              {t("Manage system users and their permissions")}
            </p>
          </div>
        </div>

        {activeTab === "users" && canCreate && (
          <button onClick={() => setShowCreateModal(true)} className="btn-primary">
            <Plus className="h-4 w-4 mr-2" />
            {t("Add User")}
          </button>
        )}
        {activeTab === "roles" && canAdmin && (
          <button onClick={() => setRoleModal({ role: null })} className="btn-primary">
            <Plus className="h-4 w-4 mr-2" />
            {t("Add Role")}
          </button>
        )}
      </div>

      {/* Stats Cards */}
      <div className="grid grid-cols-1 md:grid-cols-4 gap-6">
        <StatCard icon={User} color="blue" label={t("Total Users")} value={summary?.total_users ?? "-"} />
        <StatCard icon={UserCheck} color="green" label={t("Active Users")} value={summary?.active_users ?? "-"} />
        <StatCard icon={UserX} color="red" label={t("Inactive Users")} value={summary?.inactive_users ?? "-"} />
        <StatCard icon={Shield} color="purple" label={t("Admins")} value={rolesQuery.data ? adminCount : "-"} />
      </div>

      {/* Tabs */}
      <div className="border-b border-gray-200 dark:border-gray-700">
        <nav className="-mb-px flex space-x-8">
          {[
            { id: "users", label: t("Users"), icon: User },
            { id: "roles", label: t("Roles"), icon: KeyRound },
          ].map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              onClick={() => setActiveTab(id)}
              className={`py-3 px-1 border-b-2 font-medium text-sm flex items-center space-x-2 ${
                activeTab === id
                  ? "border-indigo-500 text-indigo-600 dark:text-indigo-400"
                  : "border-transparent text-gray-500 hover:text-gray-700 dark:text-gray-400"
              }`}
            >
              <Icon className="h-4 w-4" />
              <span>{label}</span>
            </button>
          ))}
        </nav>
      </div>

      {activeTab === "users" && (
        <>
          {/* Server-side filters */}
          <div className="bg-white dark:bg-gray-800 rounded-lg shadow-sm p-4 grid grid-cols-1 md:grid-cols-3 gap-4">
            <input
              type="text"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              className="form-input"
              placeholder={t("Search by name, username or email")}
            />
            <select
              value={roleFilter}
              onChange={(e) => {
                setRoleFilter(e.target.value);
                setPage(1);
              }}
              className="form-select"
            >
              <option value="">{t("All Roles")}</option>
              {roles.map((role) => (
                <option key={role.id} value={String(role.id)}>
                  {role.name}
                </option>
              ))}
            </select>
            <select
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setPage(1);
              }}
              className="form-select"
            >
              <option value="">{t("All Statuses")}</option>
              <option value="true">{t("Active")}</option>
              <option value="false">{t("Inactive")}</option>
            </select>
          </div>

          <DataTable
            data={users}
            columns={columns}
            actions={actions}
            onRowAction={handleRowAction}
            loading={usersQuery.isLoading}
            pagination={pagination}
            onPageChange={setPage}
            rowsPerPage={PER_PAGE}
            emptyMessage={t("No users found")}
            searchable={false}
            exportable={false}
          />
        </>
      )}

      {activeTab === "roles" && (
        <DataTable
          data={roles}
          columns={roleColumns}
          actions={roleActions}
          onRowAction={(action, role) => {
            if (action === "edit_role") setRoleModal({ role });
          }}
          loading={rolesQuery.isLoading}
          emptyMessage={t("No roles found")}
          searchable={false}
          exportable={false}
        />
      )}

      {/* Unit and data scope (G25) */}
      <Modal
        isOpen={!!scopeUser}
        onClose={() => setScopeUser(null)}
        title={t("Unit and data scope")}
        size="md"
      >
        {scopeUser && <UserScopeForm user={scopeUser} onDone={() => setScopeUser(null)} />}
      </Modal>

      {/* Create User Modal */}
      <Modal
        isOpen={showCreateModal}
        onClose={() => setShowCreateModal(false)}
        title={t("Create New User")}
        size="xl"
      >
        <UserForm
          roles={roles}
          canChangeRoleAndStatus={canAdmin}
          onSubmit={(data) => handleCreateUser(data).catch(() => {})}
          onCancel={() => setShowCreateModal(false)}
          loading={createUser.isLoading}
        />
      </Modal>

      {/* Edit User Modal */}
      <Modal
        isOpen={!!selectedUser}
        onClose={() => setSelectedUser(null)}
        title={t("Edit User")}
        size="xl"
      >
        {selectedUser && (
          <UserForm
            key={selectedUser.id}
            user={selectedUser}
            roles={roles}
            canChangeRoleAndStatus={canAdmin}
            isSelf={isSelf(selectedUser)}
            onSubmit={(data) => handleEditUser(data).catch(() => {})}
            onCancel={() => setSelectedUser(null)}
            loading={updateUser.isLoading}
          />
        )}
      </Modal>

      {/* Role Modal */}
      <Modal
        isOpen={!!roleModal}
        onClose={() => setRoleModal(null)}
        title={roleModal?.role ? t("Edit Role") : t("Create Role")}
        size="xl"
      >
        {roleModal && (
          <RoleForm
            key={roleModal.role?.id || "new"}
            role={roleModal.role}
            availablePermissions={availablePermissions}
            onSubmit={(data) => handleRoleSubmit(data).catch(() => {})}
            onCancel={() => setRoleModal(null)}
            loading={createRole.isLoading || updateRole.isLoading}
          />
        )}
      </Modal>

      {/* Reset Password Confirmation Modal */}
      <ConfirmModal
        isOpen={!!userToResetPassword}
        onClose={() => setUserToResetPassword(null)}
        onConfirm={handleResetPassword}
        title={t("Reset Password")}
        message={`Generate a new temporary password for "${userToResetPassword?.username}"? Their current password stops working and all their sessions are signed out.`}
        confirmText={t("Reset Password")}
        type="warning"
        loading={resetPassword.isLoading}
      />

      {/* Reset 2FA Confirmation Modal */}
      <ConfirmModal
        isOpen={!!userToResetTwoFactor}
        onClose={() => setUserToResetTwoFactor(null)}
        onConfirm={handleResetTwoFactor}
        title={t("Reset two-factor authentication")}
        message={`${t("Turn off two-factor authentication for")} "${userToResetTwoFactor?.username}"? ${t("All their sessions are signed out. If their role requires 2FA they must set it up again at their next sign-in.")}`}
        confirmText={t("Reset 2FA")}
        cancelText={t("Cancel")}
        type="danger"
        loading={resetTwoFactor.isLoading}
      />

      {/* Role 2FA requirement Confirmation Modal */}
      <ConfirmModal
        isOpen={!!roleTwoFactorChange}
        onClose={() => setRoleTwoFactorChange(null)}
        onConfirm={handleRoleTwoFactor}
        title={t("Require 2FA")}
        message={
          roleTwoFactorChange?.required
            ? `${t("Require two-factor authentication for every user with the role")} "${roleTwoFactorChange?.role?.name}"? ${t("Users who have not set it up will have to do so before they can continue working.")}`
            : `${t("Stop requiring two-factor authentication for the role")} "${roleTwoFactorChange?.role?.name}"? ${t("Users who already turned it on keep it.")}`
        }
        confirmText={t("Confirm")}
        cancelText={t("Cancel")}
        type="warning"
        loading={setRoleTwoFactor.isLoading}
      />

      {/* Temporary password (shown once) */}
      <Modal
        isOpen={!!resetResult}
        onClose={closeResetResult}
        title={t("Temporary Password")}
        size="md"
      >
        {resetResult && (
          <div className="space-y-4">
            <p className="text-sm text-gray-700 dark:text-gray-300">
              The password for <strong>{resetResult.username}</strong> was reset.
              Give them this temporary password through a secure channel. It is
              shown only once.
            </p>
            <div className="flex items-center space-x-2">
              <code className="flex-1 font-mono text-sm bg-gray-100 dark:bg-gray-700 px-3 py-2 rounded-sm select-all break-all">
                {resetResult.temporaryPassword}
              </code>
              <button type="button" onClick={copyTemporaryPassword} className="btn-secondary" title={t("Copy")}>
                <Copy className="h-4 w-4" />
              </button>
            </div>
            {resetResult.instructions && (
              <p className="text-xs text-gray-500 dark:text-gray-400">
                {resetResult.instructions}
              </p>
            )}
            <div className="flex justify-end">
              <button type="button" onClick={closeResetResult} className="btn-primary">
                {t("Done")}
              </button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
};

export default UserManagement;

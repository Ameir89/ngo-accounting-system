// frontend/src/components/Governance/UserScopeForm.jsx - set a user's
// organization unit and data scope (G25, PUT /governance/users/<id>/scope).
// A 'unit' scope limits the user to the projects of their unit (and its
// sub-units) and refuses organization-wide reports and the dashboard.
import { useState } from "react";
import { useLanguage } from "../../contexts/LanguageContext";
import { useOrgUnits, useSetUserScope } from "../../hooks/useApi/governance";

const UserScopeForm = ({ user, onDone }) => {
  const { t, language } = useLanguage();
  const { data } = useOrgUnits();
  const setScope = useSetUserScope();
  const units = (data?.org_units || []).filter((u) => u.is_active || u.id === user.org_unit_id);
  const [unitId, setUnitId] = useState(user.org_unit_id ? String(user.org_unit_id) : "");
  const [scope, setScopeValue] = useState(user.data_scope || "all");
  const [error, setError] = useState("");

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    if (scope === "unit" && !unitId) return setError(t("A unit data scope needs an organization unit."));
    try {
      await setScope.mutateAsync({ userId: user.id, org_unit_id: unitId ? Number(unitId) : null, data_scope: scope });
      onDone();
    } catch (err) {
      setError(err?.response?.data?.message || "");
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <p className="text-sm text-gray-600 dark:text-gray-400">@{user.username}</p>
      <label className="block text-sm">
        <span className="font-medium text-gray-700 dark:text-gray-300">{t("Organization unit")}</span>
        <select className="form-select mt-1" value={unitId} onChange={(e) => setUnitId(e.target.value)}>
          <option value="">{t("No unit")}</option>
          {units.map((u) => (
            <option key={u.id} value={u.id}>
              {u.code} - {language === "ar" && u.name_ar ? u.name_ar : u.name}
            </option>
          ))}
        </select>
      </label>
      <fieldset className="text-sm space-y-1">
        <legend className="font-medium text-gray-700 dark:text-gray-300">{t("Data scope")}</legend>
        <label className="flex items-center">
          <input type="radio" className="mr-2 rtl:ml-2 rtl:mr-0" checked={scope === "all"} onChange={() => setScopeValue("all")} />
          {t("Whole organization")}
        </label>
        <label className="flex items-center">
          <input type="radio" className="mr-2 rtl:ml-2 rtl:mr-0" checked={scope === "unit"} onChange={() => setScopeValue("unit")} />
          {t("My unit only")}
        </label>
        <p className="text-xs text-gray-500">
          {t("Unit-scoped users see only the projects of their unit and its sub-units, and cannot open organization-wide reports or the dashboard.")}
        </p>
      </fieldset>
      {error && <p className="text-sm text-red-600">{error}</p>}
      <div className="flex justify-end space-x-3 rtl:space-x-reverse">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={setScope.isLoading}>
          {t("cancel")}
        </button>
        <button type="submit" className="btn-primary" disabled={setScope.isLoading}>
          {setScope.isLoading ? t("Saving...") : t("save")}
        </button>
      </div>
    </form>
  );
};

export default UserScopeForm;

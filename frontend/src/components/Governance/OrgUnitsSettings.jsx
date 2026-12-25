// frontend/src/components/Governance/OrgUnitsSettings.jsx - organization
// units tree (branches, offices, departments) with add / edit (G25).
import { Edit, Plus } from "lucide-react";
import { useMemo, useState } from "react";
import { useAuth } from "../../contexts/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import { useOrgUnits, useSaveOrgUnit } from "../../hooks/useApi/governance";
import ErrorMessage from "../UI/ErrorMessage";
import LoadingSpinner from "../UI/LoadingSpinner";
import Modal from "../UI/Modal";
import { UNIT_TYPES, useUserOptions } from "./shared";

const apiMessage = (error) => error?.response?.data?.message || error?.message || "";

// Ids of a unit and everything under it (a unit cannot move below itself).
const subtreeIds = (units, rootId) => {
  const ids = new Set([rootId]);
  let grew = true;
  while (grew) {
    grew = false;
    units.forEach((u) => {
      if (u.parent_id && ids.has(u.parent_id) && !ids.has(u.id)) {
        ids.add(u.id);
        grew = true;
      }
    });
  }
  return ids;
};

const OrgUnitForm = ({ unit, units, onDone }) => {
  const { t } = useLanguage();
  const save = useSaveOrgUnit();
  const users = useUserOptions();
  const [form, setForm] = useState({
    code: unit?.code || "",
    name: unit?.name || "",
    name_ar: unit?.name_ar || "",
    unit_type: unit?.unit_type || "department",
    parent_id: unit?.parent_id ? String(unit.parent_id) : "",
    head_user_id: unit?.head_user_id ? String(unit.head_user_id) : "",
    is_active: unit ? unit.is_active : true,
  });
  const [error, setError] = useState("");
  const set = (field) => (e) => setForm((prev) => ({ ...prev, [field]: e.target.value }));
  const excluded = useMemo(() => (unit ? subtreeIds(units, unit.id) : new Set()), [unit, units]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    if (!form.code.trim() || !form.name.trim()) return setError(t("Code and name are required."));
    const data = {
      code: form.code.trim(),
      name: form.name.trim(),
      name_ar: form.name_ar.trim() || null,
      unit_type: form.unit_type,
      parent_id: form.parent_id ? Number(form.parent_id) : null,
      head_user_id: form.head_user_id ? Number(form.head_user_id) : null,
      is_active: form.is_active,
    };
    try {
      await save.mutateAsync({ id: unit?.id, data });
      onDone();
    } catch (err) {
      setError(apiMessage(err));
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <label className="block text-sm">
          <span className="font-medium text-gray-700 dark:text-gray-300">{t("Code")} *</span>
          <input className="form-input mt-1" value={form.code} onChange={set("code")} maxLength={20} required />
        </label>
        <label className="block text-sm">
          <span className="font-medium text-gray-700 dark:text-gray-300">{t("Unit type")}</span>
          <select className="form-select mt-1" value={form.unit_type} onChange={set("unit_type")}>
            {UNIT_TYPES.map((type) => (
              <option key={type} value={type}>
                {t(type.charAt(0).toUpperCase() + type.slice(1))}
              </option>
            ))}
          </select>
        </label>
        <label className="block text-sm">
          <span className="font-medium text-gray-700 dark:text-gray-300">{t("Name")} *</span>
          <input className="form-input mt-1" value={form.name} onChange={set("name")} maxLength={100} required />
        </label>
        <label className="block text-sm">
          <span className="font-medium text-gray-700 dark:text-gray-300">{t("Arabic name")}</span>
          <input className="form-input mt-1" dir="rtl" value={form.name_ar} onChange={set("name_ar")} maxLength={100} />
        </label>
        <label className="block text-sm">
          <span className="font-medium text-gray-700 dark:text-gray-300">{t("Parent unit")}</span>
          <select className="form-select mt-1" value={form.parent_id} onChange={set("parent_id")}>
            <option value="">{t("None (top level)")}</option>
            {units
              .filter((u) => !excluded.has(u.id))
              .map((u) => (
                <option key={u.id} value={u.id}>
                  {u.code} - {u.name}
                </option>
              ))}
          </select>
        </label>
        <label className="block text-sm">
          <span className="font-medium text-gray-700 dark:text-gray-300">{t("Head of unit")}</span>
          <select className="form-select mt-1" value={form.head_user_id} onChange={set("head_user_id")}>
            <option value="">{t("None")}</option>
            {users.map((u) => (
              <option key={u.id} value={u.id}>
                {u.label}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center text-sm text-gray-700 dark:text-gray-300">
          <input
            type="checkbox"
            className="form-checkbox mr-2 rtl:ml-2 rtl:mr-0"
            checked={form.is_active}
            onChange={(e) => setForm((prev) => ({ ...prev, is_active: e.target.checked }))}
          />
          {t("Active")}
        </label>
      </div>
      {error && <p className="text-sm text-red-600">{error}</p>}
      <div className="flex justify-end space-x-3 rtl:space-x-reverse">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={save.isLoading}>
          {t("cancel")}
        </button>
        <button type="submit" className="btn-primary" disabled={save.isLoading}>
          {save.isLoading ? t("Saving...") : t("save")}
        </button>
      </div>
    </form>
  );
};

const UnitNode = ({ node, depth, canManage, onEdit }) => {
  const { t, language } = useLanguage();
  return (
    <>
      <li
        className={`flex items-center justify-between py-2 ${node.is_active ? "" : "opacity-60"}`}
        style={{ paddingInlineStart: `${depth * 1.5}rem` }}
      >
        <div>
          <span className="font-medium text-gray-900 dark:text-white">{node.code}</span>{" "}
          <span className="text-gray-700 dark:text-gray-300">
            {language === "ar" && node.name_ar ? node.name_ar : node.name}
          </span>
          <span className="badge badge-gray ml-2 rtl:mr-2 rtl:ml-0">{t(node.unit_type.charAt(0).toUpperCase() + node.unit_type.slice(1))}</span>
          {!node.is_active && <span className="badge badge-danger ml-2 rtl:mr-2 rtl:ml-0">{t("Inactive")}</span>}
          <span className="text-xs text-gray-500 ml-2 rtl:mr-2 rtl:ml-0">
            {node.user_count} {t("users")} · {node.project_count} {t("projects")}
          </span>
        </div>
        {canManage && (
          <button className="text-indigo-600 hover:text-indigo-900 dark:text-indigo-400" title={t("edit")} onClick={() => onEdit(node)}>
            <Edit className="h-4 w-4" />
          </button>
        )}
      </li>
      {(node.children || []).map((child) => (
        <UnitNode key={child.id} node={child} depth={depth + 1} canManage={canManage} onEdit={onEdit} />
      ))}
    </>
  );
};

const OrgUnitsSettings = () => {
  const { t } = useLanguage();
  const { hasPermission } = useAuth();
  const canManage = hasPermission("org_unit_manage");
  const { data, isLoading, error, refetch } = useOrgUnits();
  const [editing, setEditing] = useState(null); // { unit } | null
  const units = data?.org_units || [];
  const tree = data?.tree || [];

  if (isLoading) return <LoadingSpinner size="sm" message={t("loading")} />;
  if (error) return <ErrorMessage message={apiMessage(error)} onRetry={refetch} />;

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <h4 className="text-md font-medium text-gray-900 dark:text-white">{t("Organization units")}</h4>
        {canManage && (
          <button className="btn-primary btn-sm" onClick={() => setEditing({ unit: null })}>
            <Plus className="h-4 w-4 mr-1" />
            {t("Add unit")}
          </button>
        )}
      </div>
      {tree.length === 0 ? (
        <p className="text-sm text-gray-500">{t("No units yet. Every user and project then belongs to the whole organization.")}</p>
      ) : (
        <ul className="divide-y divide-gray-200 dark:divide-gray-700 text-sm">
          {tree.map((node) => (
            <UnitNode key={node.id} node={node} depth={0} canManage={canManage} onEdit={(unit) => setEditing({ unit })} />
          ))}
        </ul>
      )}
      <Modal isOpen={!!editing} onClose={() => setEditing(null)} title={editing?.unit ? t("Edit unit") : t("Add unit")} size="lg">
        {editing && (
          <OrgUnitForm
            unit={editing.unit ? units.find((u) => u.id === editing.unit.id) || editing.unit : null}
            units={units}
            onDone={() => setEditing(null)}
          />
        )}
      </Modal>
    </div>
  );
};

export default OrgUnitsSettings;

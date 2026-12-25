// frontend/src/components/Governance/ProjectUnitSelect.jsx - assign a
// project to an organization unit (G25, PUT /governance/projects/<id>/org-unit).
//
// Usage: <ProjectUnitSelect project={project} />  (project: { id, org_unit_id })
// Renders nothing without org_unit_read; read-only without org_unit_manage.
import { useEffect, useState } from "react";
import { useAuth } from "../../contexts/AuthContext";
import { useLanguage } from "../../contexts/LanguageContext";
import { useOrgUnits, useSetProjectOrgUnit } from "../../hooks/useApi/governance";

const ProjectUnitSelect = ({ project, className = "" }) => {
  const { t, language } = useLanguage();
  const { hasPermission } = useAuth();
  const canRead = hasPermission("org_unit_read");
  const canManage = hasPermission("org_unit_manage");
  const { data } = useOrgUnits({ enabled: canRead });
  const setUnit = useSetProjectOrgUnit();
  const current = project?.org_unit_id ? String(project.org_unit_id) : "";
  const [value, setValue] = useState(current);

  useEffect(() => setValue(current), [current]);

  if (!canRead || !project?.id) return null;
  const units = (data?.org_units || []).filter((u) => u.is_active || String(u.id) === value);
  const name = (u) => `${u.code} - ${language === "ar" && u.name_ar ? u.name_ar : u.name}`;

  const handleChange = async (e) => {
    const next = e.target.value;
    setValue(next);
    try {
      await setUnit.mutateAsync({ projectId: project.id, org_unit_id: next ? Number(next) : null });
    } catch {
      setValue(current); // reported by the api.js interceptor
    }
  };

  return (
    <label className={`block text-sm ${className}`}>
      <span className="font-medium text-gray-700 dark:text-gray-300">{t("Organization unit")}</span>
      <select
        className="form-select mt-1"
        value={value}
        onChange={handleChange}
        disabled={!canManage || setUnit.isLoading}
        title={canManage ? undefined : t("Changing the unit needs the org_unit_manage permission.")}
      >
        <option value="">{t("No unit (whole organization)")}</option>
        {units.map((u) => (
          <option key={u.id} value={u.id}>
            {name(u)}
          </option>
        ))}
      </select>
    </label>
  );
};

export default ProjectUnitSelect;

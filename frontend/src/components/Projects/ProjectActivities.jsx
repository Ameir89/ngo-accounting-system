// frontend/src/components/Projects/ProjectActivities.jsx
// Activities of a project: a reporting dimension of journal, invoice,
// voucher and settlement lines (G14).
import { Plus } from "lucide-react";
import { useState } from "react";
import {
  useCreateProjectActivity,
  useProjectActivities,
  useUpdateProjectActivity,
} from "../../hooks/useApi/projects";
import LoadingSpinner from "../UI/LoadingSpinner";

const ProjectActivities = ({ projectId, canUpdate }) => {
  const { data: activities = [], isLoading } = useProjectActivities(projectId);
  const createActivity = useCreateProjectActivity();
  const updateActivity = useUpdateProjectActivity();
  const [form, setForm] = useState({ code: "", name: "" });
  const [editing, setEditing] = useState(null); // { id, name }

  const handleCreate = async (e) => {
    e.preventDefault();
    if (!form.code.trim() || !form.name.trim()) return;
    try {
      await createActivity.mutateAsync({ projectId, code: form.code.trim(), name: form.name.trim() });
      setForm({ code: "", name: "" });
    } catch {
      // Reported by the api.js interceptor
    }
  };

  const saveName = async () => {
    if (!editing?.name.trim()) return;
    try {
      await updateActivity.mutateAsync({ activityId: editing.id, name: editing.name.trim() });
      setEditing(null);
    } catch {
      // Reported by the api.js interceptor
    }
  };

  const toggleActive = async (activity) => {
    try {
      await updateActivity.mutateAsync({ activityId: activity.id, is_active: !activity.is_active });
    } catch {
      // Reported by the api.js interceptor
    }
  };

  return (
    <div>
      <h4 className="text-sm font-medium text-gray-900 dark:text-white mb-2">
        Activities ({activities.length})
      </h4>
      {isLoading ? (
        <LoadingSpinner size="sm" message="Loading activities..." />
      ) : activities.length === 0 ? (
        <p className="text-sm text-gray-500">
          No activities yet. Activities let you tag expenses with the project activity they fund.
        </p>
      ) : (
        <ul className="divide-y divide-gray-200 dark:divide-gray-700 text-sm">
          {activities.map((activity) => (
            <li key={activity.id} className="py-2 flex items-center justify-between gap-3">
              <span className="flex items-center gap-2 min-w-0">
                <span className="font-medium">{activity.code}</span>
                {editing?.id === activity.id ? (
                  <input
                    className="form-input text-sm"
                    value={editing.name}
                    onChange={(e) => setEditing({ ...editing, name: e.target.value })}
                  />
                ) : (
                  <span className="truncate">{activity.name}</span>
                )}
                {!activity.is_active && <span className="badge badge-gray">Inactive</span>}
              </span>
              {canUpdate && (
                <span className="flex items-center gap-2 flex-shrink-0">
                  {editing?.id === activity.id ? (
                    <>
                      <button className="btn-secondary btn-sm" onClick={() => setEditing(null)}>
                        Cancel
                      </button>
                      <button className="btn-primary btn-sm" onClick={saveName} disabled={updateActivity.isLoading}>
                        Save
                      </button>
                    </>
                  ) : (
                    <>
                      <button
                        className="text-indigo-600 hover:text-indigo-900 text-xs"
                        onClick={() => setEditing({ id: activity.id, name: activity.name })}
                      >
                        Rename
                      </button>
                      <button
                        className="text-gray-600 hover:text-gray-900 text-xs"
                        disabled={updateActivity.isLoading}
                        onClick={() => toggleActive(activity)}
                      >
                        {activity.is_active ? "Deactivate" : "Activate"}
                      </button>
                    </>
                  )}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      {canUpdate && (
        <form onSubmit={handleCreate} className="mt-3 grid grid-cols-12 gap-2">
          <input
            className="form-input text-sm col-span-3"
            placeholder="Code"
            maxLength={20}
            value={form.code}
            onChange={(e) => setForm((p) => ({ ...p, code: e.target.value }))}
          />
          <input
            className="form-input text-sm col-span-6"
            placeholder="Activity name"
            value={form.name}
            onChange={(e) => setForm((p) => ({ ...p, name: e.target.value }))}
          />
          <button
            type="submit"
            className="btn-secondary btn-sm col-span-3"
            disabled={createActivity.isLoading || !form.code.trim() || !form.name.trim()}
          >
            <Plus className="h-4 w-4 mr-1" />
            Add
          </button>
        </form>
      )}
    </div>
  );
};

export default ProjectActivities;

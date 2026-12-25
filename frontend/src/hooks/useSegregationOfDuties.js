// frontend/src/hooks/useSegregationOfDuties.js
// Whether the current user may be offered "approve" on a document they
// prepared. The server enforces the rule (403); this only hides buttons.
import { useAuth } from "../contexts/AuthContext";
import { preparedByCurrentUser } from "../utils/journalWorkflow";
import { useOrganizationSettings } from "./useApi/admin";

export const useSegregationOfDuties = () => {
  const { user, hasPermission } = useAuth();
  const { data } = useOrganizationSettings({
    enabled: hasPermission("organization_read"),
  });
  const segregationOff =
    data?.accounting_policies?.enforce_segregation_of_duties === false;
  return {
    user,
    segregationOff,
    // true when approving a document created by `createdBy` must not be offered
    isOwn: (createdBy) => preparedByCurrentUser(createdBy, user, segregationOff),
  };
};

export default useSegregationOfDuties;

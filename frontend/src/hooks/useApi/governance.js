// frontend/src/hooks/useApi/governance.js - Phase 4 (G25) organization
// structure and governance: org units, user data scope, project units, the
// approval matrix, delegations and "my approval authority"
// (backend/api/governance.py, blueprint /governance).
//
// HTTP errors are already toasted by the axios interceptor in services/api.js.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import toast from "react-hot-toast";
import { apiService } from "../../services/api";
import { cleanParams } from "./admin";
import { defaultQueryOptions } from "./core";

const pickData = (response) => response.data;
const GOVERNANCE = ["governance"];

export const DOCUMENT_TYPES = [
  "journal_entry",
  "supplier_invoice",
  "purchase_order",
  "purchase_requisition",
  "voucher",
  "advance",
  "budget",
];

const governanceQuery = (queryKey, queryFn, options = {}) => ({
  queryKey: [...GOVERNANCE, ...queryKey],
  queryFn,
  select: pickData,
  ...defaultQueryOptions,
  staleTime: 60 * 1000,
  ...options,
});

const useGovernanceMutation = (mutationFn, successMessage, extraKeys = []) => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: (response) => {
      [GOVERNANCE, ...extraKeys].forEach((queryKey) => queryClient.invalidateQueries({ queryKey }));
      toast.success(response?.data?.message || successMessage);
      return response?.data;
    },
    onError: (error) => console.error(successMessage, error),
  });
};

// -> { org_units: [...], tree: [{ ...unit, children }] }
export const useOrgUnits = (options = {}) =>
  useQuery(governanceQuery(["org-units"], () => apiService.governance.getOrgUnits(), options));

export const useSaveOrgUnit = () =>
  useGovernanceMutation(
    ({ id, data }) =>
      id ? apiService.governance.updateOrgUnit(id, data) : apiService.governance.createOrgUnit(data),
    "Unit saved"
  );

// { userId, org_unit_id, data_scope }
export const useSetUserScope = () =>
  useGovernanceMutation(
    ({ userId, ...data }) => apiService.governance.setUserScope(userId, data),
    "User unit and data scope saved",
    [["users"]]
  );

// { projectId, org_unit_id }
export const useSetProjectOrgUnit = () =>
  useGovernanceMutation(
    ({ projectId, org_unit_id }) => apiService.governance.setProjectOrgUnit(projectId, { org_unit_id }),
    "Project unit saved",
    [["projects"]]
  );

// -> { rules, document_types }
export const useApprovalRules = (params = {}, options = {}) =>
  useQuery(
    governanceQuery(
      ["approval-rules", params],
      () => apiService.governance.getApprovalRules(cleanParams(params)),
      options
    )
  );

export const useSaveApprovalRule = () =>
  useGovernanceMutation(
    ({ id, data }) =>
      id ? apiService.governance.updateApprovalRule(id, data) : apiService.governance.createApprovalRule(data),
    "Approval rule saved"
  );

export const useDeactivateApprovalRule = () =>
  useGovernanceMutation((id) => apiService.governance.deactivateApprovalRule(id), "Approval rule deactivated");

// -> { delegations }
export const useDelegations = (options = {}) =>
  useQuery(governanceQuery(["delegations"], () => apiService.governance.getDelegations(), options));

export const useCreateDelegation = () =>
  useGovernanceMutation((data) => apiService.governance.createDelegation(data), "Delegation created");

export const useRevokeDelegation = () =>
  useGovernanceMutation((id) => apiService.governance.revokeDelegation(id), "Delegation revoked");

// -> { own: [rule], delegated: [rule + on_behalf_of, until], data_scope, org_unit_id }
export const useMyAuthority = (options = {}) =>
  useQuery(governanceQuery(["my-authority"], () => apiService.governance.getMyAuthority(), options));

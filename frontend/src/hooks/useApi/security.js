// frontend/src/hooks/useApi/security.js - two-factor authentication of the
// signed-in user (backend/api/auth.py /auth/2fa*).
//
// HTTP errors (wrong code, wrong password) are toasted by the axios
// interceptor in services/api.js. Mutations never retry: a retried code
// would count as another failed attempt.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiService } from "../../services/api";

const TWO_FACTOR_KEY = ["auth", "two-factor"];

// Requests carrying a password or a code: keep them out of the dev console.
const withoutRequestBody = (promise) =>
  promise.catch((error) => {
    if (error?.config) error.config = { ...error.config, data: undefined };
    throw error;
  });

// GET /auth/2fa -> { enabled, enabled_at, required_by_role, setup_pending, recovery_codes_remaining }
export const useTwoFactorStatus = (options = {}) =>
  useQuery({
    queryKey: TWO_FACTOR_KEY,
    queryFn: () => apiService.auth.getTwoFactorStatus(),
    select: (response) => response.data,
    staleTime: 30 * 1000,
    retry: false,
    ...options,
  });

// POST /auth/2fa/setup -> { secret, otpauth_uri, qr_code }
export const useSetupTwoFactor = () =>
  useMutation({
    mutationFn: () => apiService.auth.setupTwoFactor(),
    retry: false,
    cacheTime: 0, // the response holds the TOTP secret
  });

const useStatusMutation = (call) => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data) => withoutRequestBody(call(data)),
    retry: false,
    cacheTime: 0, // responses may hold recovery codes
    onSuccess: () => queryClient.invalidateQueries({ queryKey: TWO_FACTOR_KEY }),
  });
};

// POST /auth/2fa/enable { code } -> { recovery_codes, ...status }
export const useEnableTwoFactor = () =>
  useStatusMutation((data) => apiService.auth.enableTwoFactor(data));

// POST /auth/2fa/disable { password, code | recovery_code } -> status
export const useDisableTwoFactor = () =>
  useStatusMutation((data) => apiService.auth.disableTwoFactor(data));

// POST /auth/2fa/recovery-codes { password, code | recovery_code } -> { recovery_codes, ...status }
export const useRegenerateRecoveryCodes = () =>
  useStatusMutation((data) => apiService.auth.regenerateRecoveryCodes(data));

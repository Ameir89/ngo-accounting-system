import toast from "react-hot-toast";
// Mutation callbacks run outside React render, so they must not call the
// useQueryClient() hook; they use the app's shared client instead.
import { queryClient } from "../../services/queryClient";

// Utility function to handle API errors consistently. HTTP errors are already
// shown by the axios interceptor in services/api.js; only toast the others
// (network errors excepted, which the interceptor also reports).
export const handleMutationError = (error, defaultMessage) => {
  if (!error?.response && error?.message !== "Network error") {
    toast.error(error?.message || defaultMessage);
  }
  console.error("Mutation error:", error?.message || error);
};

// Utility function to handle optimistic updates
export const createOptimisticUpdate = (queryKey, updateFn) => ({
  onMutate: async (variables) => {
    await queryClient.cancelQueries({ queryKey });
    const previousData = queryClient.getQueryData(queryKey);

    if (updateFn) {
      queryClient.setQueryData(queryKey, (old) => updateFn(old, variables));
    }

    return { previousData };
  },
  onError: (err, variables, context) => {
    if (context?.previousData) {
      queryClient.setQueryData(queryKey, context.previousData);
    }
  },
  onSettled: () => {
    queryClient.invalidateQueries({ queryKey });
  },
});

// Common query options
export const defaultQueryOptions = {
  staleTime: 5 * 60 * 1000, // 5 minutes
  retry: (failureCount, error) => {
    if (error?.response?.status >= 400 && error?.response?.status < 500) {
      return false;
    }
    return failureCount < 3;
  },
};

// Common mutation success handler factory
export const createMutationSuccessHandler = (queryKeys, message) => {
  return (response) => {
    queryKeys.forEach((key) => {
      queryClient.invalidateQueries({ queryKey: key });
    });
    toast.success(message);
    return response.data;
  };
};

// Common mutation error handler factory
export const createMutationErrorHandler = (message) => {
  return (error) => handleMutationError(error, message);
};

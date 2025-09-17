// frontend/src/App-minimal.jsx - Use this temporarily to debug
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from 'react';

// Minimal Query Client
const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      retry: 1,
      staleTime: 5 * 60 * 1000,
    },
  },
});

// Simple test component
const TestComponent = () => {
  const [count, setCount] = useState(0);
  
  return (
    <div className="p-8">
      <h1 className="text-2xl font-bold mb-4">Hook Test</h1>
      <p>Count: {count}</p>
      <button 
        onClick={() => setCount(c => c + 1)}
        className="bg-blue-500 text-white px-4 py-2 rounded"
      >
        Increment
      </button>
    </div>
  );
};

// Minimal App
const MinimalApp = () => {
  console.log('MinimalApp rendering...');
  
  return (
    <QueryClientProvider client={queryClient}>
      <div className="min-h-screen bg-gray-100">
        <TestComponent />
      </div>
    </QueryClientProvider>
  );
};

export default MinimalApp;

// To use this:
// 1. Temporarily rename your current App.jsx to App-full.jsx
// 2. Rename this file to App.jsx
// 3. If this works, the error is in one of your contexts or components
// 4. Gradually add back components to find the issue
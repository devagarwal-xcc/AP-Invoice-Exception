/** Test documents (sample files) are only offered when the app is started in demo mode. */
export const useDemoMode = () => import.meta.env.VITE_DEMO_MODE === '1';

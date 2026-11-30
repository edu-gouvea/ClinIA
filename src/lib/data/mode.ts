/** Where the screens get their data. The real API is the default; `NEXT_PUBLIC_DATA_SOURCE=demo`
 * keeps the self-contained demonstration (browser storage, fictitious users, simulated AI). */
export type DataMode = 'http' | 'demo';
export const dataMode: DataMode = process.env.NEXT_PUBLIC_DATA_SOURCE === 'demo' ? 'demo' : 'http';
export const isDemo = dataMode === 'demo';
/** Base URL of the ClinIA API, including the `/api/v1` prefix. */
export const apiBaseUrl = (process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api/v1').replace(/\/+$/, '');

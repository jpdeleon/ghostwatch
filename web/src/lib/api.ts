import type {
  VerificationResult,
  OverviewStats,
  Pagination,
} from "@/types/project";
import type { ContractorsDoc, FloodDistrictsDoc } from "@/types/accountability";

// Static deploy: the Python pipeline bakes real DPWH + satellite data into
// /public/data/*.json at build time. There is no backend at request time —
// the browser reads these files directly off the Vercel edge.
const BASE = process.env.NEXT_PUBLIC_BASE_PATH || "";
const DATA = `${BASE}/data`;

/** Prefix a root-absolute public path (e.g. "/data/tiles/x.png") with the deploy base path. */
export function withBase(path: string): string {
  return path.startsWith("/") ? `${BASE}${path}` : path;
}

async function getJSON<T>(file: string): Promise<T> {
  const res = await fetch(`${DATA}/${file}`);
  if (!res.ok) {
    throw new Error(`data load failed ${res.status}: ${file}`);
  }
  return res.json();
}

export const api = {
  analytics: {
    overview: () => getJSON<{ data: OverviewStats }>("overview.json"),
    charts: () => getJSON<{ data: unknown }>("charts.json"),
  },
  satellite: {
    cases: () =>
      getJSON<{ data: VerificationResult[]; pagination: Pagination }>("cases.json"),
  },
  accountability: {
    contractors: () => getJSON<ContractorsDoc>("contractors.json"),
    floodDistricts: () => getJSON<FloodDistrictsDoc>("flood_districts.json"),
  },
};

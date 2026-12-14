import type { Project, VerificationStatus } from "@/types/project";

export function categoryFilters(projects: Project[], availableTypes: string[] = []) {
  const filters = [
    { label: "All", value: "ALL" },
    { label: "Flood control", value: "FLOOD_CONTROL" },
    { label: "Bridges", value: "BRIDGE" },
  ];
  const available = new Set([...availableTypes, ...projects.map((p) => p.project_type)]);
  for (const [value, label] of [
    ["ROAD", "Roads"], ["BUILDING", "Buildings & facilities"],
    ["WATER_SUPPLY", "Water supply & storage"], ["WASTEWATER", "Sewerage plants"],
    ["SEAPORT", "Ports & causeways"],
  ]) {
    if (available.has(value)) filters.push({ label, value });
  }
  return filters;
}

export function mapSelection(
  projects: Project[], category: string, tier: VerificationStatus | "ALL",
) {
  const byCategory = category === "ALL" ? projects : projects.filter((p) => p.project_type === category);
  const counts: Record<string, number> = { ALL: byCategory.length };
  for (const project of byCategory) {
    counts[project.verification_status] = (counts[project.verification_status] ?? 0) + 1;
  }
  const notAssessed = byCategory.length > 0 && counts.UNVERIFIED === byCategory.length;
  const activeTier = notAssessed ? "ALL" : tier;
  return {
    byCategory, counts, notAssessed, activeTier,
    assessedCount: byCategory.length - (counts.UNVERIFIED ?? 0),
    filtered: activeTier === "ALL" ? byCategory : byCategory.filter((p) => p.verification_status === activeTier),
  };
}


/** Additional map partitions needed for a selected source class. */
export function contextFiles(mapFiles: Record<string, string[]>, category: string): string[] {
  return Object.entries(mapFiles)
    .filter(([name, kinds]) => name !== "highlights.json" && name !== "context.json" &&
      (category === "ALL" || kinds.includes(category)))
    .map(([name]) => name);
}

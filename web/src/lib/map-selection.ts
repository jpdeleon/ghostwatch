import type { Project, VerificationStatus } from "@/types/project";

export function categoryFilters(projects: Project[]) {
  const filters = [
    { label: "All", value: "ALL" },
    { label: "Flood control", value: "FLOOD_CONTROL" },
    { label: "Bridges", value: "BRIDGE" },
  ];
  if (projects.some((project) => project.project_type === "ROAD")) {
    filters.push({ label: "New roads", value: "ROAD" });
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

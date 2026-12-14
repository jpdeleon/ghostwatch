"use client";

import { useEffect, useState, useMemo, useRef, useCallback } from "react";
import { MapContainer, TileLayer, CircleMarker, Marker, useMap, useMapEvents } from "react-leaflet";
import L, { type LatLngBounds, type Map as LeafletMap, type PathOptions } from "leaflet";
import "leaflet/dist/leaflet.css";
import { MapPin, Building2, Calendar, Banknote, Loader2, TriangleAlert, SatelliteDish, X, Crosshair, Search, ChevronDown } from "lucide-react";
import {
  MAP_CENTER,
  MAP_ZOOM,
  MAP_MAX_ZOOM,
  TILE_LAYERS,
  VERIFICATION_COLORS,
  VERIFICATION_LABELS,
  STATUS_COLORS,
  formatPeso,
  formatNumber,
} from "@/lib/constants";
import BeforeAfterSlider from "@/components/satellite/BeforeAfterSlider";
import WaybackComparison, { type WaybackRelease } from "@/components/satellite/WaybackComparison";
import { STRINGS, useLang, type Lang } from "@/lib/lang";
import type { Project, VerificationStatus, VerificationResult } from "@/types/project";
import { withBase } from "@/lib/api";
import { categoryFilters, contextFiles, mapSelection } from "@/lib/map-selection";

type MapStyle = "streets" | "satellite" | "light";

// Tier filter chips. NOT_VISIBLE (red) leads: completed sites with no construction
// visible from space. It describes the imagery, not the project.
function tierFilters(lang: Lang): { label: string; value: VerificationStatus | "ALL" }[] {
  const t = STRINGS[lang];
  return [
    { label: t.tierAll, value: "ALL" },
    { label: t.tierNotVisible, value: "NOT_VISIBLE" },
    { label: t.tierVerified, value: "VERIFIED" },
    { label: t.tierPartial, value: "PARTIAL" },
    { label: t.tierInconclusive, value: "INCONCLUSIVE" },
    { label: lang === "tl" ? "Hindi pa nasusuri" : "Not assessed", value: "UNVERIFIED" },
  ];
}


// Always-on highlight tiers vs. viewport-culled context. The colored verdicts
// (red/green/amber) are the product, so they always render; the faint
// inconclusive + not-assessed backdrop is capped to the current viewport.
const HIGHLIGHT = new Set(["NOT_VISIBLE", "VERIFIED", "PARTIAL"]);
const CONTEXT_CAP = 5000;
const MAX_PINGS = 14; // animated DOM rings only on the largest flagged sites in view

const RED = VERIFICATION_COLORS.NOT_VISIBLE; // #f0533f
const GREEN = VERIFICATION_COLORS.VERIFIED; // #3fb950
const AMBER = VERIFICATION_COLORS.PARTIAL; // #e3b341
const STEEL = VERIFICATION_COLORS.INCONCLUSIVE; // #7aa6c9

// Detail kicks in once you zoom into a locale: target rings + radar pings appear
// and markers grow. At country zoom they stay compact so 480 reds don't overlap
// into solid blobs that over-state a 2.2% rate.
const DETAIL_ZOOM = 9;

// Marker radius (px) for context-only classes; adjustable from the panel.
const CONTEXT_DOT = { min: 2, max: 10, step: 0.5, initial: 4 };

// Markers shrink at country zoom (dense) and grow into full targets up close.
function zoomScale(zoom: number): number {
  if (zoom >= 12) return 1.05;
  if (zoom >= 11) return 1;
  if (zoom >= 10) return 0.9;
  if (zoom >= DETAIL_ZOOM) return 0.8;
  if (zoom >= 8) return 0.7;
  if (zoom >= 7) return 0.62;
  return 0.55;
}

// Marker scale. The red "no construction visible" finding reads largest; amber
// "partial" is held deliberately small so 6.5k partial dots don't drown the
// ~480 red and ~550 green verdicts that are the actual story.
function coreRadius(status: string, amount: number | null, zoom: number): number {
  const a = amount ?? 0;
  const k = zoomScale(zoom);
  let base: number;
  if (status === "NOT_VISIBLE") base = a >= 1e9 ? 9 : a >= 1e8 ? 7 : 5.5;
  else if (status === "VERIFIED") base = a >= 1e8 ? 6 : 4.5;
  else if (status === "PARTIAL") base = a >= 1e8 ? 4.5 : 3.5;
  else if (status === "INCONCLUSIVE") base = 2.6;
  else base = 2;
  return Math.max(1.3, base * k);
}

// A concentric ring sits behind the two lead verdicts — the "acquired target" look.
function haloRadius(status: string, amount: number | null, zoom: number): number {
  return coreRadius(status, amount, zoom) + (status === "NOT_VISIBLE" ? 5 : 3.5);
}

// Filled cores. Light edge on red / dark edge on green+amber for crispness on
// busy satellite imagery; steel + grey recede into a faint context field.
const CORE_STYLE: Record<string, PathOptions> = {
  NOT_VISIBLE: { color: "#ffe2db", weight: 1.1, fillColor: RED, fillOpacity: 0.96 },
  VERIFIED: { color: "#06181a", weight: 1, fillColor: GREEN, fillOpacity: 0.95 },
  PARTIAL: { color: "rgba(11,14,15,0.5)", weight: 0.75, fillColor: AMBER, fillOpacity: 0.64 },
  INCONCLUSIVE: { color: "transparent", weight: 0, fillColor: STEEL, fillOpacity: 0.34 },
  UNVERIFIED: { color: "transparent", weight: 0, fillColor: "#5a6663", fillOpacity: 0.26 },
};

// Stable style callbacks for the imperative layers (module scope so the
// marker-rebuild effect only fires on data/zoom changes, not re-renders).
const contextStyle = (p: Project): PathOptions =>
  CORE_STYLE[p.verification_status] ?? CORE_STYLE.UNVERIFIED;
const partialStyle = (): PathOptions => CORE_STYLE.PARTIAL;
// A context-only class has no verdicts in front of it, so the faint backdrop
// dots would read as an empty map on satellite imagery; draw them legibly.
const contextOnlyStyle = (): PathOptions => ({
  color: "rgba(11,14,15,0.6)",
  weight: 0.6,
  fillColor: "#cfdcd8",
  fillOpacity: 0.72,
});

// Stroke-only target rings (no fill, non-interactive so the core handles clicks).
const HALO_STYLE: Record<string, PathOptions> = {
  NOT_VISIBLE: { color: RED, weight: 1.3, fill: false, opacity: 0.55, interactive: false },
  VERIFIED: { color: GREEN, weight: 1.1, fill: false, opacity: 0.42, interactive: false },
};

// Reports the current viewport bounds so the context layer can cull to it.
function BoundsWatcher({ onChange }: { onChange: (b: LatLngBounds, z: number) => void }) {
  const map = useMapEvents({
    moveend: () => onChange(map.getBounds(), map.getZoom()),
    zoomend: () => onChange(map.getBounds(), map.getZoom()),
  });
  useEffect(() => {
    onChange(map.getBounds(), map.getZoom());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return null;
}

// Renders a marker set straight through Leaflet's canvas renderer, bypassing
// React reconciliation. Re-rendering thousands of <CircleMarker> components on
// every pan/zoom is the map's dominant interaction cost; rebuilding plain
// L.circleMarkers in a layer group is an order of magnitude cheaper.
function ImperativeMarkers({
  points,
  zoom,
  styleFor,
  onSelect,
  radius,
}: {
  points: Project[];
  zoom: number;
  styleFor: (p: Project) => PathOptions;
  onSelect: (p: Project) => void;
  radius?: number;
}) {
  const map = useMap();
  const groupRef = useRef<L.LayerGroup | null>(null);

  useEffect(() => {
    const group = L.layerGroup();
    group.addTo(map);
    groupRef.current = group;
    return () => {
      group.remove();
      groupRef.current = null;
    };
  }, [map]);

  useEffect(() => {
    const group = groupRef.current;
    if (!group) return;
    group.clearLayers();
    for (const p of points) {
      const marker = L.circleMarker([p.lat, p.lng], {
        radius: radius ?? coreRadius(p.verification_status, p.contract_amount, zoom),
        ...styleFor(p),
      });
      marker.on("click", () => onSelect(p));
      group.addLayer(marker);
    }
  }, [points, zoom, styleFor, onSelect, radius]);

  return null;
}

// Even-stride sample so the cap keeps geographic spread instead of whatever
// order the bake emitted (plain slice() biases the cap to the first regions).
function fairCap(points: Project[], cap: number): Project[] {
  if (points.length <= cap) return points;
  const stride = points.length / cap;
  const out: Project[] = [];
  for (let i = 0; i < cap; i++) out.push(points[Math.floor(i * stride)]);
  return out;
}

function featuresToProjects(resp: {
  data?: { features?: { properties: Project; geometry: { coordinates: [number, number] } }[] };
}): Project[] {
  return (resp?.data?.features ?? []).map((f) => ({
    ...f.properties,
    lat: f.geometry.coordinates[1],
    lng: f.geometry.coordinates[0],
  }));
}

export default function ProjectMap() {
  const [highlightProjects, setHighlightProjects] = useState<Project[]>([]);
  const [contextProjects, setContextProjects] = useState<Project[]>([]);
  const [mapFiles, setMapFiles] = useState<Record<string, string[]>>({});
  const [contextDotSize, setContextDotSize] = useState(CONTEXT_DOT.initial);
  const [availableTypes, setAvailableTypes] = useState<string[]>([]);
  const [extraProjects, setExtraProjects] = useState<Record<string, Project[]>>({});
  const pendingFiles = useRef(new Set<string>());
  const [loadingFiles, setLoadingFiles] = useState<string[]>([]);
  const [failedFiles, setFailedFiles] = useState<string[]>([]);
  const [loadError, setLoadError] = useState(false);
  const [loading, setLoading] = useState(true);
  const [contextLoading, setContextLoading] = useState(true);
  const [mapStyle, setMapStyle] = useState<MapStyle>("satellite");
  // Open on the finding, not on the haystack. "ALL" paints 42,305 markers and
  // the 480 red ones vanish into the field, so a first-time visitor sees noise
  // where the page has an answer. The other tiers stay one click away.
  const [tier, setTier] = useState<VerificationStatus | "ALL">("NOT_VISIBLE");
  const [category, setCategory] = useState<string>("FLOOD_CONTROL");
  const [cases, setCases] = useState<VerificationResult[]>([]);
  const [waybackReleases, setWaybackReleases] = useState<WaybackRelease[]>([]);
  const [selected, setSelected] = useState<Project | null>(null);
  const [bounds, setBounds] = useState<LatLngBounds | null>(null);
  const [zoom, setZoom] = useState(MAP_ZOOM);
  const [query, setQuery] = useState("");
  // Collapsed on a phone, always open from the `sm` breakpoint up.
  const [panelOpen, setPanelOpen] = useState(false);
  const mapRef = useRef<LeafletMap | null>(null);
  const [deepLinkDone, setDeepLinkDone] = useState(false);
  const { lang } = useLang();
  const t = STRINGS[lang];

  useEffect(() => {
    setLoading(true);
    // The verdict tiers (red/green/amber, ~7.5k features) paint first; the 5x
    // larger context backdrop streams in behind them, off the critical path.
    fetch(withBase("/data/highlights.json"))
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((resp) => {
        setHighlightProjects(featuresToProjects(resp));
        setLoading(false);
        return fetch(withBase("/data/context.json"));
      })
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((resp) => setContextProjects(featuresToProjects(resp)))
      .catch(() => {
        setLoadError(true);
        setLoading(false);
      })
      .finally(() => setContextLoading(false));

    fetch(withBase("/data/manifest.json"))
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((manifest) => {
        setMapFiles(manifest.map_files ?? {});
        setAvailableTypes(Object.keys(manifest.mapped_categories ?? {}));
      })
      .catch(() => setLoadError(true));

    fetch(withBase("/data/cases.json"))
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((resp) => setCases(resp?.data ?? []))
      .catch(() => setCases([]));

    fetch(withBase("/data/wayback.json"))
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((resp) => setWaybackReleases(resp?.releases ?? []))
      .catch(() => setWaybackReleases([]));
  }, []);

  const projects = useMemo(
    () => [...highlightProjects, ...contextProjects, ...Object.values(extraProjects).flat()],
    [highlightProjects, contextProjects, extraProjects],
  );

  // Load additional source classes only when selected; a deep link can point
  // into any class, so it must also search the remaining partitions.
  const needsAll = category === "ALL" || (typeof window !== "undefined" && new URLSearchParams(window.location.search).has("id") && !deepLinkDone);
  const wantedFiles = useMemo(
    () => contextFiles(mapFiles, needsAll ? "ALL" : category),
    [mapFiles, needsAll, category],
  );
  const categoryLoading = loading || contextLoading || wantedFiles.some((name) => !extraProjects[name] && !failedFiles.includes(name));
  const categoryError = wantedFiles.some((name) => failedFiles.includes(name));

  useEffect(() => {
    for (const name of wantedFiles) {
      if (extraProjects[name] || pendingFiles.current.has(name) || failedFiles.includes(name)) continue;
      pendingFiles.current.add(name);
      setLoadingFiles((files) => [...files, name]);
      fetch(withBase(`/data/${name}`))
        .then((response) => response.ok ? response.json() : Promise.reject())
        .then((doc) => setExtraProjects((files) => ({ ...files, [name]: featuresToProjects(doc) })))
        .catch(() => setFailedFiles((files) => [...files, name]))
        .finally(() => {
          pendingFiles.current.delete(name);
          setLoadingFiles((files) => files.filter((file) => file !== name));
        });
    }
  }, [wantedFiles, extraProjects, failedFiles]);

  const openProject = useCallback((p: Project, fly = false) => {
    setSelected(p);
    if (fly && mapRef.current) {
      mapRef.current.flyTo([p.lat, p.lng], Math.max(mapRef.current.getZoom(), 14), {
        duration: 1.2,
      });
    }
    if (typeof window !== "undefined") {
      const url = new URL(window.location.href);
      url.searchParams.set("id", p.id);
      window.history.replaceState(null, "", url);
    }
  }, []);

  const closeProject = useCallback(() => {
    setSelected(null);
    if (typeof window !== "undefined") {
      const url = new URL(window.location.href);
      url.searchParams.delete("id");
      window.history.replaceState(null, "", url);
    }
  }, []);

  // /map?id=<contractId> deep-links any mapped project: open its modal and fly
  // to it once the dataset containing it has loaded.
  useEffect(() => {
    if (deepLinkDone || typeof window === "undefined") return;
    const id = new URLSearchParams(window.location.search).get("id");
    if (!id) {
      setDeepLinkDone(true);
      return;
    }
    const p = projects.find((proj) => proj.id === id);
    if (p) {
      setDeepLinkDone(true);
      // The map opens on the red tier, so a deep link to an amber or green
      // project drew no marker: the visitor closed the modal and saw bare
      // ground where the project should sit. Switch to the tier being linked.
      setCategory(p.project_type);
      setTier(p.verification_status);
      openProject(p, true);
    } else if (loadError || (Object.keys(mapFiles).length > 0 && !categoryLoading)) {
      // Unknown or stale id: stop forcing every partition to load.
      setDeepLinkDone(true);
    }
  }, [projects, openProject, deepLinkDone, loadError, mapFiles, categoryLoading]);

  const caseLookup = useMemo(() => {
    const m = new Map<string, VerificationResult>();
    for (const c of cases) m.set(c.project_id, c);
    return m;
  }, [cases]);

  const categories = useMemo(() => categoryFilters(projects, availableTypes), [projects, availableTypes]);
  const { byCategory, counts, notAssessed, filtered, assessedCount } = useMemo(
    () => mapSelection(projects, category, tier), [projects, category, tier],
  );

  const flaggedValue = useMemo(
    () =>
      byCategory
        .filter((p) => p.verification_status === "NOT_VISIBLE")
        .reduce((s, p) => s + (p.contract_amount ?? 0), 0),
    [byCategory],
  );

  // Always render highlight tiers; cull the faint context to the viewport.
  const highlight = useMemo(() => filtered.filter((p) => HIGHLIGHT.has(p.verification_status)), [filtered]);
  const context = useMemo(() => {
    const ctx = filtered.filter((p) => !HIGHLIGHT.has(p.verification_status));
    if (!bounds) return fairCap(ctx, CONTEXT_CAP);
    const inView = ctx.filter((p) => bounds.contains([p.lat, p.lng]));
    return fairCap(inView, CONTEXT_CAP);
  }, [filtered, bounds]);

  // Search across every loaded project by title, contractor, location, or id.
  const results = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (q.length < 2) return [];
    const out: Project[] = [];
    for (const p of projects) {
      if (
        p.title.toLowerCase().includes(q) ||
        p.contractor.toLowerCase().includes(q) ||
        p.region.toLowerCase().includes(q) ||
        p.district.toLowerCase().includes(q) ||
        p.id.toLowerCase().includes(q)
      ) {
        out.push(p);
        if (out.length >= 8) break;
      }
    }
    return out;
  }, [projects, query]);

  // Lead verdicts split out so they layer back-to-front: amber under green under
  // red, each with its ring beneath its core.
  // Partial is context-grade (amber, held small). Cull it to the viewport so
  // panning a zoomed-in locale doesn't keep all ~6.5k amber cores mounted.
  const partial = useMemo(() => {
    const all = highlight.filter((p) => p.verification_status === "PARTIAL");
    if (!bounds) return all;
    return all.filter((p) => bounds.contains([p.lat, p.lng]));
  }, [highlight, bounds]);
  const verified = useMemo(() => highlight.filter((p) => p.verification_status === "VERIFIED"), [highlight]);
  const notVisible = useMemo(() => highlight.filter((p) => p.verification_status === "NOT_VISIBLE"), [highlight]);

  // Live radar ping on the biggest flagged sites currently in view — a few moving
  // rings read as a sensor acquiring targets without animating all ~480 reds.
  const detailed = zoom >= DETAIL_ZOOM;
  const redPings = useMemo(() => {
    if (!detailed) return [];
    const inView = bounds ? notVisible.filter((p) => bounds.contains([p.lat, p.lng])) : notVisible;
    return [...inView].sort((a, b) => (b.contract_amount ?? 0) - (a.contract_amount ?? 0)).slice(0, MAX_PINGS);
  }, [notVisible, bounds, detailed]);

  const pingIcon = useMemo(
    () =>
      L.divIcon({
        className: "gw-ping-wrap",
        html: `<span class="gw-ping-host" style="--c:${RED}"><i class="gw-ping"></i><i class="gw-ping gw-ping-2"></i></span>`,
        iconSize: [0, 0],
      }),
    [],
  );

  const tile = TILE_LAYERS[mapStyle];

  return (
    <div className="relative h-full w-full">
      <MapContainer
        center={MAP_CENTER}
        zoom={MAP_ZOOM}
        maxZoom={MAP_MAX_ZOOM}
        className="h-full w-full"
        zoomControl={false}
        preferCanvas={true}
        ref={(m) => {
          mapRef.current = m;
          // Exposed for the demo recorder and browser E2E tests.
          if (typeof window !== "undefined") {
            (window as unknown as { __gwmap?: LeafletMap | null }).__gwmap = m;
          }
        }}
      >
        <TileLayer url={tile.url} attribution={tile.attribution} />
        <BoundsWatcher
          onChange={(b, z) => {
            setBounds(b);
            setZoom(z);
          }}
        />

        {/* Faint context field: inconclusive + not-assessed, culled to viewport.
            Rendered imperatively — thousands of dots bypass React entirely. */}
        <ImperativeMarkers
          points={context}
          zoom={zoom}
          styleFor={notAssessed ? contextOnlyStyle : contextStyle}
          radius={notAssessed ? contextDotSize : undefined}
          onSelect={openProject}
        />

        {/* Partial — quiet amber cores, held low so the red/green verdicts lead */}
        <ImperativeMarkers
          points={partial}
          zoom={zoom}
          styleFor={partialStyle}
          onSelect={openProject}
        />

        {/* Construction visible (green): target ring (up close) then crisp core */}
        {detailed &&
          verified.map((p) => (
            <CircleMarker
              key={`gh-${p.id}`}
              center={[p.lat, p.lng]}
              radius={haloRadius("VERIFIED", p.contract_amount, zoom)}
              pathOptions={HALO_STYLE.VERIFIED}
            />
          ))}
        {verified.map((p) => (
          <CircleMarker
            key={`gc-${p.id}`}
            center={[p.lat, p.lng]}
            radius={coreRadius("VERIFIED", p.contract_amount, zoom)}
            pathOptions={CORE_STYLE.VERIFIED}
            eventHandlers={{ click: () => openProject(p) }}
          />
        ))}

        {/* No construction visible (red) — the finding: ring (up close) + bright core, on top */}
        {detailed &&
          notVisible.map((p) => (
            <CircleMarker
              key={`rh-${p.id}`}
              center={[p.lat, p.lng]}
              radius={haloRadius("NOT_VISIBLE", p.contract_amount, zoom)}
              pathOptions={HALO_STYLE.NOT_VISIBLE}
            />
          ))}
        {notVisible.map((p) => (
          <CircleMarker
            key={`rc-${p.id}`}
            center={[p.lat, p.lng]}
            radius={coreRadius("NOT_VISIBLE", p.contract_amount, zoom)}
            pathOptions={CORE_STYLE.NOT_VISIBLE}
            eventHandlers={{ click: () => openProject(p) }}
          />
        ))}

        {/* Live sensor ping on the largest flagged sites in view */}
        {redPings.map((p) => (
          <Marker
            key={`ping-${p.id}`}
            position={[p.lat, p.lng]}
            icon={pingIcon}
            interactive={false}
            keyboard={false}
          />
        ))}
      </MapContainer>

      {/* Map title + counts (top-left). On a phone the controls collapse behind
          the headline: at 390x844 the open panel covered two thirds of the map,
          so the first thing a mobile visitor saw was a control list. */}
      <div
        className="absolute left-4 right-4 top-4 z-[1000] max-h-[calc(100%-2rem)] w-auto overflow-y-auto rounded p-3 sm:right-auto sm:w-auto"
        style={{ backgroundColor: "var(--glass-bg)", border: "1px solid var(--color-border)" }}
      >
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="instrument-label">{t.mapPanelTitle}</p>
        {!categoryLoading && byCategory.length === 0 ? (
          <p className="mt-2 text-sm" style={{ color: "var(--color-text-muted)" }}>No mapped projects</p>
        ) : notAssessed ? (
          <p className="stat-value mt-1 text-lg" style={{ color: "var(--color-text-primary)" }}>
            {formatNumber(byCategory.length)}
            <span className="ml-1.5 text-[11px] font-normal" style={{ color: "var(--color-text-muted)" }}>
              mapped as context
            </span>
          </p>
        ) : (
          <>
            <p className="stat-value mt-1 text-lg" style={{ color: "var(--color-text-primary)" }}>
              {formatNumber(counts.NOT_VISIBLE ?? 0)}
              <span className="ml-1.5 text-[11px] font-normal" style={{ color: "var(--color-absence)" }}>
                with no construction visible
              </span>
            </p>
            <p className="mt-0.5 text-[11px]" style={{ color: "var(--color-text-muted)" }}>
              {formatPeso(flaggedValue)} across {formatNumber(byCategory.length)} mapped projects
            </p>
            <p className="mt-0.5 text-[11px]" style={{ color: "var(--color-text-muted)" }}>
              {formatNumber(assessedCount)} assessed · {formatNumber(counts.UNVERIFIED ?? 0)} context
            </p>
          </>
        )}
          </div>
          <button
            onClick={() => setPanelOpen((v) => !v)}
            aria-expanded={panelOpen}
            aria-label={panelOpen ? "Hide map filters" : "Show map filters"}
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded sm:hidden"
            style={{ border: "1px solid var(--color-border)", color: "var(--color-text-secondary)" }}
          >
            <ChevronDown
              size={14}
              style={{ transform: panelOpen ? "rotate(180deg)" : "none", transition: "transform 150ms" }}
            />
          </button>
        </div>

        <div className={panelOpen ? "block" : "hidden sm:block"}>
        {/* Search across every mapped project */}
        <div className="relative mt-3">
          <Search
            size={12}
            className="pointer-events-none absolute left-2 top-1/2 -translate-y-1/2"
            style={{ color: "var(--color-text-muted)" }}
          />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={contextLoading || loadingFiles.length > 0 ? t.searchLoading : "Search loaded infrastructure classes"}
            aria-label="Search projects"
            className="w-full rounded py-1.5 pl-7 pr-2 text-[11px] outline-none"
            style={{
              backgroundColor: "var(--color-surface)",
              border: "1px solid var(--color-border)",
              color: "var(--color-text-primary)",
            }}
          />
          {results.length > 0 && (
            <ul
              className="absolute left-0 right-0 top-full z-20 mt-1 max-h-56 overflow-y-auto rounded"
              style={{
                backgroundColor: "var(--glass-bg-elevated)",
                border: "1px solid var(--color-border-strong)",
              }}
            >
              {results.map((p) => (
                <li key={p.id}>
                  <button
                    onClick={() => {
                      setQuery("");
                      // Same reason as the deep link: the map opens on the red
                      // tier, so picking a green result left the modal over
                      // bare ground once it closed.
                      setCategory(p.project_type);
                      setTier(p.verification_status);
                      openProject(p, true);
                    }}
                    className="flex w-full items-start gap-2 px-2 py-1.5 text-left text-[11px] transition-colors hover:bg-[rgba(255,255,255,0.04)]"
                  >
                    <span
                      className="mt-1 h-2 w-2 shrink-0 rounded-full"
                      style={{ backgroundColor: VERIFICATION_COLORS[p.verification_status] ?? "#768d87" }}
                    />
                    <span>
                      <span className="block leading-snug" style={{ color: "var(--color-text-primary)" }}>
                        {p.title.length > 70 ? `${p.title.slice(0, 70)}…` : p.title}
                      </span>
                      <span style={{ color: "var(--color-text-muted)" }}>
                        {p.district ? `${p.district}, ` : ""}
                        {p.region}
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        {/* Category toggle */}
        <div className="mt-3 flex max-w-sm flex-wrap gap-1">
          {categories.map((c) => (
            <button
              key={c.value}
              onClick={() => setCategory(c.value)}
              aria-pressed={category === c.value}
              className="rounded px-2 py-1 font-mono text-[10px] uppercase tracking-wide transition-colors"
              style={{
                backgroundColor: category === c.value ? "var(--color-surface-elevated)" : "transparent",
                border: category === c.value ? "1px solid var(--color-border-strong)" : "1px solid transparent",
                color: category === c.value ? "var(--color-text-primary)" : "var(--color-text-muted)",
              }}
            >
              {c.label}
            </button>
          ))}
        </div>

        {/* Tier chips with counts, or why there are none */}
        {categoryError ? (
          <p className="mt-3 max-w-sm text-[11px]" role="alert">Could not load this infrastructure class. Reload to try again.</p>
        ) : categoryLoading ? (
          <p className="mt-3 text-[11px]" role="status">Loading project locations…</p>
        ) : !categoryLoading && byCategory.length === 0 ? (
          <p className="mt-3 max-w-[210px] text-[11px]" style={{ color: "var(--color-text-muted)" }}>
            No project locations are available in this category.
          </p>
        ) : notAssessed ? (
          <p className="mt-3 max-w-[210px] text-[11px] leading-snug" style={{ color: "var(--color-text-muted)" }}>
            {category === "BRIDGE"
              ? "No satellite classification is available for these bridges. They are mapped as context; open any bridge for Wayback before/after imagery."
              : category === "SEAPORT"
                ? "Ports, wharves, causeways and breakwaters picked from contract descriptions by an unreviewed keyword selector, so a few may be roads or seawalls near a port. No satellite classification yet; mapped as context."
                : "No satellite classification is available for these projects. They are mapped as context."}
          </p>
        ) : null}
        {!categoryError && !categoryLoading && notAssessed && (
          <label className="mt-3 flex max-w-[210px] items-center gap-2 text-[11px]" style={{ color: "var(--color-text-muted)" }}>
            Dot size
            <input
              type="range"
              min={CONTEXT_DOT.min}
              max={CONTEXT_DOT.max}
              step={CONTEXT_DOT.step}
              value={contextDotSize}
              onChange={(e) => setContextDotSize(Number(e.target.value))}
              className="flex-1"
              style={{ accentColor: "var(--color-accent)" }}
            />
          </label>
        )}
        {categoryError || categoryLoading || byCategory.length === 0 || notAssessed ? null : (
          <div className="mt-2 flex flex-col gap-1">
            {tierFilters(lang).map((opt) => {
              const active = tier === opt.value;
              const swatch =
                opt.value === "ALL" ? "var(--color-accent)" : VERIFICATION_COLORS[opt.value] ?? "#768d87";
              return (
                <button
                  key={opt.value}
                  onClick={() => setTier(opt.value)}
                  aria-pressed={active}
                  className="flex min-h-[34px] items-center justify-between gap-3 rounded px-2.5 py-1.5 text-left transition-colors"
                  style={{
                    backgroundColor: active ? "var(--color-surface-elevated)" : "transparent",
                    border: active ? "1px solid var(--color-border-strong)" : "1px solid transparent",
                  }}
                >
                  <span className="flex items-center gap-2">
                    <span className="h-2 w-2 rounded-full" style={{ backgroundColor: swatch }} />
                    <span
                      className="text-[11px]"
                      style={{ color: active ? "var(--color-text-primary)" : "var(--color-text-muted)" }}
                    >
                      {opt.label}
                    </span>
                  </span>
                  <span className="stat-value text-[10px]" style={{ color: "var(--color-text-muted)" }}>
                    {formatNumber(counts[opt.value] ?? 0)}
                  </span>
                </button>
              );
            })}
          </div>
        )}

        <p
          className="mt-3 border-t pt-2 text-[10px] leading-snug sm:max-w-[210px]"
          style={{ color: "var(--color-text-muted)", borderColor: "var(--color-border)" }}
        >
          {notAssessed
            ? "Context markers show project locations without a satellite assessment. Figures from the public DPWH record."
            : "Colors describe imagery signals, not proof a project is missing. Road and bridge observations require a reviewed release. Figures from the public DPWH record."}
        </p>
        </div>
      </div>

      {/* Basemap toggle. Top-right from `sm` up; on a phone the panel spans the
          full width up there, so the toggle drops to the bottom-left instead of
          sitting on top of the panel title. */}
      <div
        role="radiogroup"
        aria-label="Base map style"
        className="absolute bottom-6 left-4 z-[1000] flex rounded p-0.5 sm:bottom-auto sm:left-auto sm:right-4 sm:top-4"
        style={{ backgroundColor: "var(--glass-bg)", border: "1px solid var(--color-border)" }}
      >
        {(["satellite", "streets", "light"] as MapStyle[]).map((s) => (
          <button
            key={s}
            onClick={() => setMapStyle(s)}
            role="radio"
            aria-checked={mapStyle === s}
            className="rounded px-3 py-1.5 font-mono text-[10px] uppercase tracking-wider transition-colors"
            style={{
              backgroundColor: mapStyle === s ? "var(--color-accent)" : "transparent",
              color: mapStyle === s ? "var(--color-text-inverted)" : "var(--color-text-muted)",
            }}
          >
            {s}
          </button>
        ))}
      </div>

      {loading && (
        <div
          className="absolute inset-x-0 bottom-24 z-[1000] mx-auto flex w-fit items-center gap-2 rounded px-4 py-2.5"
          style={{ backgroundColor: "var(--glass-bg)", border: "1px solid var(--color-border)" }}
        >
          <Loader2 size={14} className="animate-spin" style={{ color: "var(--color-accent)" }} />
          <span className="instrument-label !text-[11px]" style={{ color: "var(--color-text-secondary)" }}>
            Loading project record…
          </span>
        </div>
      )}

      {!loading && !loadError && contextLoading && (
        <div
          className="absolute inset-x-0 bottom-24 z-[1000] mx-auto flex w-fit items-center gap-2 rounded px-3 py-1.5"
          style={{ backgroundColor: "var(--glass-bg)", border: "1px solid var(--color-border)" }}
        >
          <Loader2 size={11} className="animate-spin" style={{ color: "var(--color-text-muted)" }} />
          <span className="text-[10px]" style={{ color: "var(--color-text-muted)" }}>
            Loading the full project backdrop…
          </span>
        </div>
      )}

      {!loading && loadError && (
        <div
          className="absolute inset-x-0 bottom-24 z-[1000] mx-auto flex w-fit items-center gap-2 rounded px-4 py-2.5"
          style={{ backgroundColor: "rgba(240,83,63,0.12)", border: "1px solid var(--color-absence)" }}
        >
          <TriangleAlert size={14} style={{ color: "var(--color-absence)" }} />
          <span className="text-[12px]" style={{ color: "var(--color-text-primary)" }}>
            Could not load project data. Reload to retry.
          </span>
        </div>
      )}

      {selected && (
        <SatelliteModal
          project={selected}
          caseData={caseLookup.get(selected.id)}
          waybackReleases={waybackReleases}
          onClose={closeProject}
        />
      )}
    </div>
  );
}

function SatelliteModal({
  project,
  caseData,
  waybackReleases,
  onClose,
}: {
  project: Project;
  caseData?: VerificationResult;
  waybackReleases: WaybackRelease[];
  onClose: () => void;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const flagged = project.verification_status === "NOT_VISIBLE";

  return (
    <div
      className="absolute inset-0 z-[2000] flex items-center justify-center p-4"
      style={{ backgroundColor: "rgba(6,9,10,0.72)" }}
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Satellite check"
    >
      <div
        className="relative flex max-h-full w-full max-w-[460px] flex-col overflow-hidden rounded"
        style={{
          backgroundColor: "var(--glass-bg-elevated)",
          border: flagged ? "1px solid var(--color-absence)" : "1px solid var(--color-border-strong)",
          boxShadow: "var(--glass-shadow-elevated)",
        }}
        onClick={(e) => e.stopPropagation()}
      >
        <div
          className="flex shrink-0 items-center justify-between gap-3 border-b py-1.5 pl-4 pr-2"
          style={{ borderColor: "var(--color-border)" }}
        >
          <span className="instrument-label">Satellite check</span>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close satellite view and return to map"
            title="Return to map"
            className="flex h-11 w-11 shrink-0 items-center justify-center rounded"
            style={{ backgroundColor: "var(--color-surface)", color: "var(--color-text-primary)" }}
          >
            <X size={20} />
          </button>
        </div>

        <div className="min-h-0 overflow-y-auto overscroll-contain">
          {caseData && !project.assessment ? (
            <BeforeAfterSlider
              beforeUrl={caseData.satellite_url_before}
              afterUrl={caseData.satellite_url_after}
              beforeDate={caseData.before_date}
              afterDate={caseData.after_date}
              height={300}
              classification={project.verification_status}
            />
          ) : waybackReleases.length > 1 ? (
            <WaybackComparison lat={project.lat} lng={project.lng} releases={waybackReleases} height={300} />
          ) : (
            <div
              className="flex h-[160px] flex-col items-center justify-center gap-2"
              style={{ backgroundColor: "var(--color-surface)" }}
            >
              <SatelliteDish size={28} style={{ color: "var(--color-text-muted)" }} />
              <span className="instrument-label">No imagery loaded</span>
            </div>
          )}

          <div className="p-4">
            <PopupCard project={project} caseData={caseData} />
          </div>
        </div>
      </div>
    </div>
  );
}

function PopupCard({ project, caseData }: { project: Project; caseData?: VerificationResult }) {
  const vcolor = VERIFICATION_COLORS[project.verification_status] ?? "#768d87";
  const flagged = project.verification_status === "NOT_VISIBLE";
  const { lang } = useLang();
  const t = STRINGS[lang];
  return (
    <div className="w-full" style={{ fontFamily: "var(--font-body-stack)" }}>
      <h3 className="mb-2 pr-6 text-sm font-semibold leading-tight" style={{ color: "var(--color-text-primary)" }}>
        {project.title}
      </h3>
      <div className="mb-2 flex flex-wrap gap-1.5">
        <span className="badge" style={{ color: vcolor }}>
          {VERIFICATION_LABELS[project.verification_status] ?? project.verification_status}
        </span>
        <span className="badge" style={{ color: STATUS_COLORS[project.status] ?? "#768d87" }}>
          {project.status.replace(/_/g, " ")}
        </span>
      </div>

      {/* The satellite read, described plainly as an observation, not a claim */}
      {flagged && (
        <div
          className="mb-3 rounded p-2.5 text-[11px] leading-snug"
          style={{ backgroundColor: "rgba(240,83,63,0.1)", border: "1px solid rgba(240,83,63,0.3)", color: "var(--color-text-secondary)" }}
        >
          <span className="flex items-center gap-1.5 font-semibold" style={{ color: "var(--color-absence)" }}>
            <Crosshair size={12} /> {t.modalFlagTitle}
          </span>
          <p className="mt-1">
            {project.assessment
              ? "Reported complete, but the reviewed imagery does not resolve new construction here"
              : "Reported complete, but 10m Sentinel-2 shows no new built-up here"}
            {typeof project.ndbi_d === "number" ? ` (built-up index change ${project.ndbi_d >= 0 ? "+" : ""}${project.ndbi_d.toFixed(3)})` : ""}.
            That is a prompt to look closer, not proof the project is missing: narrow or small
            structures can be genuinely built yet sit below optical resolution.
          </p>
        </div>
      )}

      <div className="space-y-1.5">
        <Row
          icon={<Banknote size={12} />}
          label="Contract"
          value={project.contract_amount != null ? formatPeso(project.contract_amount) : "Not in record"}
        />
        <Row icon={<Building2 size={12} />} label="Contractor" value={project.contractor} />
        <Row icon={<MapPin size={12} />} label="Location" value={`${project.district}, ${project.region}`} />
        {project.target_completion && (
          <Row icon={<Calendar size={12} />} label="Completion" value={project.target_completion} />
        )}
      </div>
      {project.assessment && (
        <div className="mt-3 space-y-1 border-t pt-2 text-[11px] break-words"
          style={{ borderColor: "var(--color-border)", color: "var(--color-text-secondary)" }}>
          <p className="font-semibold">Reviewed {project.assessment.category === "bridges" ? "crossing" : "new-road"} assessment</p>
          <p>Reviewed {project.assessment.reviewed_at} · imagery through {project.assessment.as_of}</p>
          <p>Before: <EvidenceSource value={project.assessment.before_source} /></p>
          <p>After: <EvidenceSource value={project.assessment.after_source} /></p>
        </div>
      )}
      {caseData && (
        <a
          href={withBase(`/verify/?id=${encodeURIComponent(project.id)}`)}
          className="mt-3 block font-mono text-[11px] font-semibold uppercase tracking-wider"
          style={{ color: "var(--color-accent)" }}
        >
          {project.assessment ? "Open saved imagery case →" : "Open full satellite check →"}
        </a>
      )}
    </div>
  );
}

function EvidenceSource({ value }: { value: string }) {
  return /^https?:\/\/\S+$/i.test(value)
    ? <a href={value} target="_blank" rel="noopener noreferrer" className="underline">{value}</a>
    : <span>{value}</span>;
}

function Row({ icon, label, value }: { icon: React.ReactNode; label: string; value: string }) {
  return (
    <div className="flex items-start gap-2">
      <span style={{ color: "var(--color-text-muted)" }}>{icon}</span>
      <div>
        <span className="instrument-label !text-[9px]">{label}</span>
        <p className="text-xs font-medium" style={{ color: "var(--color-text-primary)" }}>
          {value}
        </p>
      </div>
    </div>
  );
}

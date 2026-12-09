import { useId } from "react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type { QcDetails } from "@/lib/api/types";

type RatioBox = NonNullable<QcDetails["protein_ratio_boxes"]>[number];
type EntityCountPoint = NonNullable<QcDetails["entity_count_series"]>[number];
type Pair = { key: string; label: string; originalLabel: string; dayLabel: string };

const SPECIES = [
  { key: "Homo sapiens", label: "Human", color: "#4f6bed" },
  { key: "Saccharomyces cerevisiae", label: "Yeast", color: "#159d82" },
  { key: "Escherichia coli", label: "E. coli", color: "#dd6475" },
];
const ROLES = [
  { key: "HYEA", label: "A", color: "#4f6bed" },
  { key: "Shared", label: "Shared", color: "#159d82" },
  { key: "HYEB", label: "B", color: "#dd6475" },
] as const;
const INK = "hsl(var(--foreground))";
const MUTED = "hsl(var(--muted-foreground))";
const BORDER = "hsl(var(--border))";

export function HyeAnalyticsCharts({ ratioBoxes, entityCounts }: {
  ratioBoxes: RatioBox[];
  entityCounts: EntityCountPoint[];
}) {
  // Use one identity map so the same pair has the same label on all four charts.
  const pairMap = new Map<string, { label: string; days: string[] }>();
  for (const item of [...entityCounts, ...ratioBoxes]) {
    const previous = pairMap.get(item.pair_key);
    pairMap.set(item.pair_key, {
      label: previous?.label ?? item.pair_label,
      days: [...new Set([...(previous?.days ?? []), ...(item.acquisition_days ?? [])])].sort(),
    });
  }
  const pairs = [...pairMap]
    .sort(([, a], [, b]) => {
      // ISO calendar days sort chronologically; keep undated pairs at the end.
      const dayOrder = (a.days[0] ?? "9999-99-99").localeCompare(b.days[0] ?? "9999-99-99");
      return dayOrder || a.days.join(" / ").localeCompare(b.days.join(" / "));
    })
    .map(([key, value], index) => ({
      key, originalLabel: value.label, label: `QC Pair ${index + 1}`,
      dayLabel: value.days.join(" / ") || "Date not set",
    }));
  return (
    <section className="grid min-w-0 grid-cols-1 gap-6">
      <ProteinRatioBoxplot data={ratioBoxes} pairs={pairs} />
      <ProteinRatioBoxplot data={ratioBoxes} pairs={pairs} groupBySpecies />
      <EntityCountScatter data={entityCounts} pairs={pairs} kind="protein" />
      <EntityCountScatter data={entityCounts} pairs={pairs} kind="peptide" />
    </section>
  );
}

function Legend({ items }: { items: ReadonlyArray<{ label: string; color: string }> }) {
  return <div className="mb-5 flex flex-wrap gap-x-6 gap-y-2 text-sm text-muted-foreground">
    {items.map((item) => <span key={item.label} className="inline-flex items-center gap-2">
      <span className="h-2.5 w-4 rounded-full" style={{ backgroundColor: item.color }} />{item.label}
    </span>)}
  </div>;
}

function AcquisitionDays({ pairs, center, halfWidth, y }: {
  pairs: Pair[]; center: (index: number) => number; halfWidth: number; y: number;
}) {
  const groups: { label: string; first: number; last: number }[] = [];
  pairs.forEach((pair, index) => {
    const previous = groups[groups.length - 1];
    if (previous?.label === pair.dayLabel) previous.last = index;
    else groups.push({ label: pair.dayLabel, first: index, last: index });
  });
  return <g aria-label="Acquisition day">
    {groups.map((group) => <g key={group.first}>
      <line x1={center(group.first) - halfWidth} x2={center(group.last) + halfWidth} y1={y} y2={y} stroke={BORDER} />
      <text x={(center(group.first) + center(group.last)) / 2} y={y + 20} textAnchor="middle" fontSize="11" fill={MUTED}>
        <title>{`Acquisition day: ${group.label}`}</title>
        {group.label.split(" / ").map((day, index) => <tspan key={day} x={(center(group.first) + center(group.last)) / 2} dy={index ? 14 : 0}>{day}</tspan>)}
      </text>
    </g>)}
  </g>;
}

function ProteinRatioBoxplot({ data, pairs, groupBySpecies = false }: {
  data: RatioBox[]; pairs: Pair[]; groupBySpecies?: boolean;
}) {
  const clipId = useId();
  const presentSpecies = SPECIES.filter((species) => data.some((box) => box.organism === species.key));
  const visiblePairs = pairs.filter((pair) => data.some((box) => box.pair_key === pair.key));
  const groups = groupBySpecies ? presentSpecies.map((species) => species.label) : visiblePairs.map((pair) => pair.label);
  const memberCount = groupBySpecies ? visiblePairs.length : presentSpecies.length;
  const width = Math.max(960, groups.length * Math.max(180, memberCount * 84) + 110);
  const height = groupBySpecies ? 550 : 490;
  const left = 76, right = 24, top = 22, plotHeight = 330;
  const plotWidth = width - left - right;
  const step = plotWidth / Math.max(1, groups.length);
  const memberStep = Math.min(84, step * 0.7 / Math.max(1, memberCount));
  const boxWidth = Math.min(32, memberStep * 0.65);
  const y = (value: number) => top + (5 - value) / 10 * plotHeight;
  const ticks = Array.from({ length: 11 }, (_, index) => 5 - index);
  const title = groupBySpecies ? "Protein ratios by species" : "Protein ratios by QC pair";
  return <Card className="min-w-0 overflow-hidden">
    <CardHeader>
      <CardTitle>{title}</CardTitle>
      <CardDescription>Protein log2(A / B) distributions · One box per pair and species</CardDescription>
    </CardHeader>
    <CardContent>
      {data.length ? <>
        <Legend items={presentSpecies} />
        <div className="overflow-x-auto">
          <svg role="img" aria-label={title} width="100%" height={height} style={{ minWidth: width, height: "auto", display: "block" }} viewBox={`0 0 ${width} ${height}`}>
            <defs><clipPath id={clipId}><rect x={left} y={top} width={plotWidth} height={plotHeight} /></clipPath></defs>
            {groups.map((label, index) => <rect key={label + index} x={left + index * step + step * 0.05} y={top} width={step * 0.9} height={plotHeight} rx="10" fill="hsl(var(--muted))" fillOpacity="0.5" />)}
            {ticks.map((tick) => <g key={tick}>
              <line x1={left} x2={width - right} y1={y(tick)} y2={y(tick)} stroke={BORDER} strokeOpacity="0.65" />
              <text x={left - 14} y={y(tick) + 4} textAnchor="end" fontSize="12" fill={MUTED}>{tick}</text>
            </g>)}
            <line x1={left} x2={width - right} y1={y(0)} y2={y(0)} stroke={MUTED} strokeOpacity="0.55" strokeDasharray="5 5" />
            <g clipPath={`url(#${clipId})`}>
              {data.map((box) => {
                const pairIndex = visiblePairs.findIndex((pair) => pair.key === box.pair_key);
                const speciesIndex = presentSpecies.findIndex((species) => species.key === box.organism);
                if (pairIndex < 0 || speciesIndex < 0) return null;
                const groupIndex = groupBySpecies ? speciesIndex : pairIndex;
                const memberIndex = groupBySpecies ? pairIndex : speciesIndex;
                const center = left + (groupIndex + 0.5) * step + (memberIndex - (memberCount - 1) / 2) * memberStep;
                const color = presentSpecies[speciesIndex].color;
                const details = `${visiblePairs[pairIndex].label} · ${box.pair_label} · ${box.organism}: n=${box.n}, median=${box.median.toFixed(3)}`;
                return <g key={`${box.pair_key}-${box.organism}`} tabIndex={0} aria-label={details}>
                  <title>{details}</title>
                  <line x1={center} x2={center} y1={y(box.upper_whisker)} y2={y(box.lower_whisker)} stroke={MUTED} strokeWidth="1.3" />
                  {[box.upper_whisker, box.lower_whisker].map((value, index) => <line key={index} x1={center - boxWidth / 3} x2={center + boxWidth / 3} y1={y(value)} y2={y(value)} stroke={MUTED} strokeWidth="1.3" />)}
                  <rect x={center - boxWidth / 2} y={y(box.q3)} width={boxWidth} height={Math.max(1, y(box.q1) - y(box.q3))} fill={color} fillOpacity="0.8" stroke={color} strokeWidth="1.5" />
                  <line x1={center - boxWidth / 2} x2={center + boxWidth / 2} y1={y(box.median)} y2={y(box.median)} stroke={INK} strokeWidth="2" />
                </g>;
              })}
            </g>
            {groups.map((label, index) => <text key={label + index} x={left + (index + 0.5) * step} y={top + plotHeight + (groupBySpecies ? 150 : 40)} textAnchor="middle" fontSize="14" fontWeight="600" fill={INK}>{label}</text>)}
            {groupBySpecies ? presentSpecies.flatMap((species, groupIndex) => visiblePairs.map((pair, pairIndex) => {
              const center = left + (groupIndex + 0.5) * step + (pairIndex - (memberCount - 1) / 2) * memberStep;
              return <text key={`${species.key}-${pair.key}`} x={center} y={top + plotHeight + 23} transform={`rotate(-35 ${center} ${top + plotHeight + 23})`} textAnchor="end" fontSize="12" fill={MUTED}><title>{pair.originalLabel}</title>{pair.label}</text>;
            })) : null}
            {groupBySpecies ? presentSpecies.map((species, groupIndex) => (
              <AcquisitionDays key={species.key} pairs={visiblePairs}
                center={(index) => left + (groupIndex + 0.5) * step + (index - (memberCount - 1) / 2) * memberStep}
                halfWidth={memberStep * 0.42} y={top + plotHeight + 96} />
            )) : <AcquisitionDays pairs={visiblePairs} center={(index) => left + (index + 0.5) * step}
              halfWidth={step * 0.42} y={top + plotHeight + 65} />}
            <text transform={`translate(20 ${top + plotHeight / 2}) rotate(-90)`} textAnchor="middle" fontSize="13" fill={MUTED}>log2(HYEA/HYEB)</text>
          </svg>
        </div>
      </> : <EmptyChart>No paired protein quantifications are available for this filter.</EmptyChart>}
    </CardContent>
  </Card>;
}

function EntityCountScatter({ data, pairs, kind }: {
  data: EntityCountPoint[]; pairs: Pair[]; kind: "protein" | "peptide";
}) {
  const visiblePairs = pairs.filter((pair) => data.some((point) => point.pair_key === pair.key));
  const width = Math.max(960, visiblePairs.length * 220 + 110);
  const height = 535;
  const left = 86, right = 24, top = 36, plotHeight = 310;
  const plotWidth = width - left - right;
  const step = plotWidth / Math.max(1, visiblePairs.length);
  const offset = Math.min(32, step * 0.095);
  const points = visiblePairs.flatMap((pair, pairIndex) => {
    const point = data.find((item) => item.pair_key === pair.key)!;
    const counts = kind === "protein"
      ? [point.protein_hyea_count, point.protein_shared_count, point.protein_hyeb_count]
      : [point.peptide_hyea_count, point.peptide_shared_count, point.peptide_hyeb_count];
    return ROLES.map((role, roleIndex) => ({ ...role, pair, roleIndex, count: counts[roleIndex], x: left + (pairIndex + 0.5) * step + (roleIndex - 1) * offset }));
  });
  const maxValue = points.reduce((max, point) => Math.max(max, point.count), 1);
  const roughStep = maxValue * 1.2 / 4;
  const magnitude = 10 ** Math.floor(Math.log10(roughStep));
  const tickStep = Math.max(1, Math.ceil(roughStep / magnitude) * magnitude);
  const yMax = tickStep * 4;
  const y = (value: number) => top + (1 - value / yMax) * plotHeight;
  const title = kind === "protein" ? "Protein counts" : "Peptide counts";
  return <Card className="min-w-0 overflow-hidden">
    <CardHeader>
      <CardTitle>{title}</CardTitle>
      <CardDescription>Totals for each QC pair · Shared counts are detected in both A and B</CardDescription>
    </CardHeader>
    <CardContent>
      {points.length ? <>
        <Legend items={ROLES.map((role) => ({ ...role, label: role.key }))} />
        <div className="overflow-x-auto">
          <svg role="img" aria-label={`${title} grouped by QC pair`} width="100%" height={height} style={{ minWidth: width, height: "auto", display: "block" }} viewBox={`0 0 ${width} ${height}`}>
            {visiblePairs.map((pair, index) => <rect key={pair.key} x={left + index * step + step * 0.07} y={top} width={step * 0.86} height={plotHeight} rx="10" fill="hsl(var(--muted))" fillOpacity="0.5" />)}
            {Array.from({ length: 5 }, (_, index) => index * tickStep).map((tick) => <g key={tick}>
              <line x1={left} x2={width - right} y1={y(tick)} y2={y(tick)} stroke={BORDER} strokeOpacity="0.65" />
              <text x={left - 14} y={y(tick) + 4} textAnchor="end" fontSize="12" fill={MUTED}>{tick.toLocaleString()}</text>
            </g>)}
            {points.map((point) => {
              const cx = point.x, cy = y(point.count);
              const details = `${point.pair.label} · ${point.pair.originalLabel} · ${point.key}: ${point.count.toLocaleString()}`;
              return <g key={`${point.pair.key}-${point.key}`} tabIndex={0} aria-label={details}>
                <title>{details}</title>
                {point.key === "HYEA" ? <circle cx={cx} cy={cy} r="6" fill={point.color} stroke="hsl(var(--card))" strokeWidth="2" /> : point.key === "Shared" ? <path d={`M ${cx} ${cy - 8} l 8 8 l -8 8 l -8 -8 Z`} fill={point.color} stroke="hsl(var(--card))" strokeWidth="2" /> : <path d={`M ${cx} ${cy - 8} l 8 14 h -16 Z`} fill={point.color} stroke="hsl(var(--card))" strokeWidth="2" />}
                <text x={cx + (point.roleIndex - 1) * 7} y={cy + (point.key === "Shared" ? 25 : -17)} textAnchor="middle" fontSize="12" fontWeight="600" fill={INK}>{point.count.toLocaleString()}</text>
                <text x={cx} y={top + plotHeight + (point.key === "Shared" ? 48 : 26)} textAnchor="middle" fontSize="12" fill={MUTED}>{point.label}</text>
              </g>;
            })}
            {visiblePairs.map((pair, index) => <text key={pair.key} x={left + (index + 0.5) * step} y={top + plotHeight + 92} textAnchor="middle" fontSize="14" fontWeight="600" fill={INK}><title>{pair.originalLabel}</title>{pair.label}</text>)}
            <AcquisitionDays pairs={visiblePairs} center={(index) => left + (index + 0.5) * step}
              halfWidth={step * 0.42} y={top + plotHeight + 117} />
            <text transform={`translate(20 ${top + plotHeight / 2}) rotate(-90)`} textAnchor="middle" fontSize="13" fill={MUTED}>{kind === "protein" ? "Protein total" : "Peptide total"}</text>
          </svg>
        </div>
      </> : <EmptyChart>No paired run counts are available for this filter.</EmptyChart>}
    </CardContent>
  </Card>;
}

function EmptyChart({ children }: { children: string }) {
  return <div className="flex h-48 items-center justify-center rounded-md border border-dashed p-4 text-center text-sm text-muted-foreground">{children}</div>;
}

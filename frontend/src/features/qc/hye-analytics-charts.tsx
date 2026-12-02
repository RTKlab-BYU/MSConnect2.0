import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type { QcDetails } from "@/lib/api/types";

type RatioBox = NonNullable<QcDetails["protein_ratio_boxes"]>[number];
type EntityCountPoint = NonNullable<QcDetails["entity_count_series"]>[number];

const SPECIES = [
  { key: "Homo sapiens", label: "Human", color: "#4169e1" },
  { key: "Saccharomyces cerevisiae", label: "Yeast", color: "#32a852" },
  { key: "Escherichia coli", label: "E. coli", color: "#dc3545" },
];

export function HyeAnalyticsCharts({
  ratioBoxes,
  entityCounts,
}: {
  ratioBoxes: RatioBox[];
  entityCounts: EntityCountPoint[];
}) {
  return (
    <section className="grid gap-4">
      <ProteinRatioBoxplot data={ratioBoxes} />
      <ProteinRatioBoxplot data={ratioBoxes} groupBySpecies />
      <div className="grid gap-4 xl:grid-cols-2">
        <EntityCountScatter data={entityCounts} kind="protein" />
        <EntityCountScatter data={entityCounts} kind="peptide" />
      </div>
    </section>
  );
}

function ProteinRatioBoxplot({ data, groupBySpecies = false }: { data: RatioBox[]; groupBySpecies?: boolean }) {
  const slotKey = (box: RatioBox) => groupBySpecies ? `${box.organism}:${box.pair_key}` : box.pair_key;
  const displayBoxes = groupBySpecies
    ? SPECIES.flatMap((species) => data.filter((box) => box.organism === species.key))
    : data;
  const labels = [...new Map(displayBoxes.map((box) => [slotKey(box), box.pair_label]))];
  const width = Math.max(760, labels.length * (groupBySpecies ? 74 : 112) + 100);
  const height = 400;
  const left = 58;
  const right = 28;
  const top = groupBySpecies ? 42 : 24;
  const bottom = 132;
  const plotWidth = width - left - right;
  const plotHeight = height - top - bottom;
  const values = displayBoxes.flatMap((box) => [box.lower_whisker, box.upper_whisker]).filter(Number.isFinite);
  let min = values.length ? Math.min(...values) : -1;
  let max = values.length ? Math.max(...values) : 1;
  if (min === max) {
    min -= 1;
    max += 1;
  }
  const padding = (max - min) * 0.08;
  min -= padding;
  max += padding;
  const y = (value: number) => top + ((max - value) / (max - min)) * plotHeight;
  const xStep = labels.length ? plotWidth / labels.length : plotWidth;
  const boxWidth = Math.min(17, xStep / 5);
  const speciesColor = (organism: string) => SPECIES.find((species) => species.key === organism)?.color ?? "#7c3aed";
  const ticks = Array.from({ length: 5 }, (_, index) => max - ((max - min) * index) / 4);

  return (
    <Card>
      <CardHeader>
        <CardTitle>{groupBySpecies ? "Protein ratios by species" : "Protein ratios by HYE pair"}</CardTitle>
        <CardDescription>Per-protein log2(HYEA/HYEB) distributions for proteins quantified in both runs.</CardDescription>
      </CardHeader>
      <CardContent>
        {displayBoxes.length ? <>
          <div className="mb-3 flex flex-wrap gap-x-4 gap-y-2 text-xs text-muted-foreground">
            {SPECIES.map((species) => <span key={species.key} className="inline-flex items-center gap-2"><span className="h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: species.color }} />{species.label}</span>)}
          </div>
          <div className="overflow-x-auto">
            <svg role="img" aria-label="Grouped boxplots of protein log2 ratios by HYE pair and species" width={width} height={height} viewBox={`0 0 ${width} ${height}`}>
              {ticks.map((tick) => <g key={tick}>
                <line x1={left} x2={width - right} y1={y(tick)} y2={y(tick)} stroke="hsl(var(--border))" strokeDasharray="3 4" />
                <text x={left - 9} y={y(tick) + 4} textAnchor="end" fontSize="10" fill="hsl(var(--muted-foreground))">{tick.toFixed(2)}</text>
              </g>)}
              {min <= 0 && max >= 0 ? <line x1={left} x2={width - right} y1={y(0)} y2={y(0)} stroke="hsl(var(--foreground))" strokeOpacity="0.45" /> : null}
              <line x1={left} x2={left} y1={top} y2={top + plotHeight} stroke="hsl(var(--border))" />
              {groupBySpecies ? SPECIES.map((species) => {
                const first = displayBoxes.findIndex((box) => box.organism === species.key);
                if (first === -1) return null;
                const count = displayBoxes.filter((box) => box.organism === species.key).length;
                return <text key={species.key} x={left + (first + count / 2) * xStep} y={top - 14} textAnchor="middle" fontSize="11" fill="hsl(var(--foreground))">{species.label}</text>;
              }) : null}
              {displayBoxes.map((box) => {
                const pairIndex = labels.findIndex(([key]) => key === slotKey(box));
                const speciesIndex = Math.max(0, SPECIES.findIndex((species) => species.key === box.organism));
                const offset = groupBySpecies ? 0 : (speciesIndex - 1) * boxWidth * 1.35;
                const center = left + (pairIndex + 0.5) * xStep + offset;
                const boxTop = y(box.q3);
                const boxBottom = y(box.q1);
                const fill = speciesColor(box.organism);
                return <g key={`${box.pair_key}-${box.organism}`}>
                  <title>{`${box.pair_label} · ${box.organism}: n=${box.n}, median=${box.median.toFixed(3)}`}</title>
                  <line x1={center} x2={center} y1={y(box.upper_whisker)} y2={boxTop} stroke={fill} strokeWidth="1.5" />
                  <line x1={center} x2={center} y1={boxBottom} y2={y(box.lower_whisker)} stroke={fill} strokeWidth="1.5" />
                  <line x1={center - boxWidth / 3} x2={center + boxWidth / 3} y1={y(box.upper_whisker)} y2={y(box.upper_whisker)} stroke={fill} strokeWidth="1.5" />
                  <line x1={center - boxWidth / 3} x2={center + boxWidth / 3} y1={y(box.lower_whisker)} y2={y(box.lower_whisker)} stroke={fill} strokeWidth="1.5" />
                  <rect x={center - boxWidth / 2} y={boxTop} width={boxWidth} height={Math.max(1, boxBottom - boxTop)} fill={fill} fillOpacity="0.62" stroke={fill} />
                  <line x1={center - boxWidth / 2} x2={center + boxWidth / 2} y1={y(box.median)} y2={y(box.median)} stroke="#111827" strokeWidth="2" />
                </g>;
              })}
              {labels.map(([key, label], index) => {
                const center = left + (index + 0.5) * xStep;
                return <text key={key} x={center} y={top + plotHeight + 16} transform={`rotate(-42 ${center} ${top + plotHeight + 16})`} textAnchor="end" fontSize="10" fill="hsl(var(--muted-foreground))">{label}</text>;
              })}
              <text transform={`translate(16 ${top + plotHeight / 2}) rotate(-90)`} textAnchor="middle" fontSize="11" fill="hsl(var(--muted-foreground))">log2(HYEA/HYEB)</text>
            </svg>
          </div>
        </> : <EmptyChart>No paired protein quantifications are available for this filter.</EmptyChart>}
      </CardContent>
    </Card>
  );
}

function EntityCountScatter({ data, kind }: { data: EntityCountPoint[]; kind: "protein" | "peptide" }) {
  const points = data.flatMap((pair, pairIndex) => [
    { x: pairIndex * 3, pair, label: `HYEA · ${pair.pair_label}`, count: kind === "protein" ? pair.protein_hyea_count : pair.peptide_hyea_count, role: "HYEA" as const, color: "#4169e1", shape: "circle" as const },
    { x: pairIndex * 3 + 1, pair, label: `Shared · ${pair.pair_label}`, count: kind === "protein" ? pair.protein_shared_count : pair.peptide_shared_count, role: "Shared" as const, color: "#555555", shape: "diamond" as const },
    { x: pairIndex * 3 + 2, pair, label: `HYEB · ${pair.pair_label}`, count: kind === "protein" ? pair.protein_hyeb_count : pair.peptide_hyeb_count, role: "HYEB" as const, color: "#dc3545", shape: "triangle" as const },
  ]);
  const width = Math.max(700, points.length * 36 + 100);
  const height = 365;
  const left = 56;
  const right = 20;
  const top = 24;
  const bottom = 126;
  const plotWidth = width - left - right;
  const plotHeight = height - top - bottom;
  const maxValue = Math.max(1, ...points.map((point) => point.count));
  const tickStep = Math.max(1, Math.ceil(maxValue / 4));
  const yMax = tickStep * 4;
  const y = (value: number) => top + ((yMax - value) / yMax) * plotHeight;
  const x = (value: number) => left + ((value + 0.5) / Math.max(1, points.length)) * plotWidth;
  const ticks = Array.from({ length: 5 }, (_, index) => index * tickStep);
  const title = kind === "protein" ? "Protein counts by HYE pair" : "Peptide counts by HYE pair";

  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        <CardDescription>Detected in HYEA, shared by both runs, and detected in HYEB.</CardDescription>
      </CardHeader>
      <CardContent>
        {points.length ? <>
          <div className="mb-3 flex flex-wrap gap-x-4 gap-y-2 text-xs text-muted-foreground">
            {[{ label: "HYEA", color: "#4169e1" }, { label: "Shared", color: "#555555" }, { label: "HYEB", color: "#dc3545" }].map((item) => <span key={item.label} className="inline-flex items-center gap-2"><span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: item.color }} />{item.label}</span>)}
          </div>
          <div className="overflow-x-auto">
            <svg role="img" aria-label={title} width={width} height={height} viewBox={`0 0 ${width} ${height}`}>
              {ticks.map((tick) => <g key={tick}>
                <line x1={left} x2={width - right} y1={y(tick)} y2={y(tick)} stroke="hsl(var(--border))" strokeDasharray="3 4" />
                <text x={left - 8} y={y(tick) + 4} textAnchor="end" fontSize="10" fill="hsl(var(--muted-foreground))">{tick}</text>
              </g>)}
              <line x1={left} x2={left} y1={top} y2={top + plotHeight} stroke="hsl(var(--border))" />
              {points.map((point) => {
                const cx = x(point.x);
                const cy = y(point.count);
                return <g key={`${point.pair.pair_key}-${point.role}`}>
                  <title>{`${point.label}: ${point.count.toLocaleString()}`}</title>
                  {point.shape === "circle" ? <circle cx={cx} cy={cy} r="5" fill={point.color} /> : point.shape === "diamond" ? <polygon points={`${cx},${cy - 6} ${cx + 6},${cy} ${cx},${cy + 6} ${cx - 6},${cy}`} fill={point.color} /> : <polygon points={`${cx},${cy - 6} ${cx + 6},${cy + 5} ${cx - 6},${cy + 5}`} fill={point.color} />}
                  <text x={cx} y={top + plotHeight + 14} transform={`rotate(-48 ${cx} ${top + plotHeight + 14})`} textAnchor="end" fontSize="9" fill="hsl(var(--muted-foreground))">{point.label}</text>
                </g>;
              })}
              <text transform={`translate(15 ${top + plotHeight / 2}) rotate(-90)`} textAnchor="middle" fontSize="11" fill="hsl(var(--muted-foreground))">{kind === "protein" ? "Proteins" : "Peptides"}</text>
            </svg>
          </div>
        </> : <EmptyChart>No paired run counts are available for this filter.</EmptyChart>}
      </CardContent>
    </Card>
  );
}

function EmptyChart({ children }: { children: string }) {
  return <div className="flex h-48 items-center justify-center rounded-md border border-dashed text-sm text-muted-foreground">{children}</div>;
}

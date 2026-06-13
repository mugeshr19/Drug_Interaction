/**
 * ConfidenceMeter
 * Props: score — float 0..1
 *
 * Visual representation of how well the knowledge base covers this drug pair.
 * Segments: 0–33% low (red), 34–66% moderate (amber), 67–100% high (green)
 */
export default function ConfidenceMeter({ score = 0 }) {
  const pct   = Math.min(Math.max(score, 0), 1);
  const label = pct >= 0.67 ? "High coverage" : pct >= 0.34 ? "Moderate coverage" : "Low coverage";
  const color = pct >= 0.67
    ? "bg-severity-none"
    : pct >= 0.34
    ? "bg-severity-moderate"
    : "bg-severity-major";

  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between">
        <span className="section-label">Knowledge base coverage</span>
        <span className="text-[11px] font-medium text-clinical-400">
          {(pct * 100).toFixed(0)}% — {label}
        </span>
      </div>
      <div className="h-1.5 w-full overflow-hidden rounded-full bg-navy-700">
        <div
          className={`h-full rounded-full transition-all duration-700 ease-out ${color}`}
          style={{ width: `${pct * 100}%` }}
        />
      </div>
    </div>
  );
}

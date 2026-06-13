import { ArrowRight, Clock, Filter, RotateCcw, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { getHistory } from "../api/client";
import SeverityBadge from "../components/SeverityBadge";

const SEVERITY_FILTERS = [
  { value: null,       label: "All" },
  { value: "MAJOR",    label: "Major" },
  { value: "MODERATE", label: "Moderate" },
  { value: "MINOR",    label: "Minor" },
  { value: "NONE",     label: "None" },
];

const PAGE_SIZE = 20;

// ── Skeleton row ──────────────────────────────────────────────────────────
function SkeletonRow() {
  return (
    <tr className="border-b border-navy-700">
      {[140, 80, 220, 90, 110, 70].map((w, i) => (
        <td key={i} className="px-4 py-3">
          <div
            className="h-3 animate-pulse rounded bg-navy-700"
            style={{ width: `${w}px`, maxWidth: "100%" }}
          />
        </td>
      ))}
    </tr>
  );
}

// ── Table row ─────────────────────────────────────────────────────────────
function HistoryRow({ entry, onRerun }) {
  return (
    <tr className="group border-b border-navy-700 transition-colors hover:bg-navy-800/60">
      <td className="px-4 py-3">
        <span className="font-mono text-sm font-medium text-clinical-white">
          {entry.drug_a}
        </span>
      </td>
      <td className="px-4 py-3 text-clinical-400 text-sm">×</td>
      <td className="px-4 py-3">
        <span className="font-mono text-sm font-medium text-clinical-white">
          {entry.drug_b}
        </span>
      </td>
      <td className="px-4 py-3">
        <SeverityBadge severity={entry.severity} size="sm" />
      </td>
      <td className="hidden px-4 py-3 text-xs text-clinical-400 sm:table-cell">
        {entry.response_time_ms ? `${entry.response_time_ms}ms` : "—"}
      </td>
      <td className="px-4 py-3 text-xs text-clinical-400">
        {new Date(entry.created_at).toLocaleString([], {
          month: "short", day: "numeric",
          hour: "2-digit", minute: "2-digit",
        })}
      </td>
      <td className="px-4 py-3">
        <button
          onClick={() => onRerun(entry)}
          className="flex items-center gap-1 text-[11px] text-clinical-500 opacity-0 transition-opacity group-hover:opacity-100 hover:text-accent"
          title="Re-run this query"
        >
          <RotateCcw size={11} />
          Re-run
        </button>
      </td>
    </tr>
  );
}

export default function History() {
  const navigate = useNavigate();

  const [entries,      setEntries]      = useState([]);
  const [loading,      setLoading]      = useState(true);
  const [error,        setError]        = useState("");
  const [severityFilter, setSeverityFilter] = useState(null);
  const [drugFilter,   setDrugFilter]   = useState("");
  const [page,         setPage]         = useState(0);
  const [hasMore,      setHasMore]      = useState(false);

  const fetchHistory = async (sev, drug, skip) => {
    setLoading(true);
    setError("");
    try {
      const data = await getHistory({
        skip,
        limit: PAGE_SIZE,
        ...(sev  && { severity: sev }),
        ...(drug && { drug }),
      });
      setEntries(data);
      setHasMore(data.length === PAGE_SIZE);
    } catch (err) {
      setError(err.message || "Failed to load history.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setPage(0);
    fetchHistory(severityFilter, drugFilter, 0);
  }, [severityFilter, drugFilter]);

  useEffect(() => {
    fetchHistory(severityFilter, drugFilter, page * PAGE_SIZE);
  }, [page]);

  const handleRerun = ({ drug_a, drug_b }) => {
    navigate(`/?drug_a=${encodeURIComponent(drug_a)}&drug_b=${encodeURIComponent(drug_b)}`);
  };

  return (
    <div className="mx-auto max-w-6xl px-4 py-10">
      {/* ── Header ── */}
      <div className="mb-6 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <Clock size={18} className="text-clinical-400" />
            <h1 className="text-xl font-semibold text-clinical-white">Interaction History</h1>
          </div>
          <p className="mt-1 text-sm text-clinical-500">
            All past drug interaction queries, newest first.
          </p>
        </div>

        {/* Drug search filter */}
        <div className="relative w-full sm:w-56">
          <Search size={13} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-clinical-500" />
          <input
            type="text"
            value={drugFilter}
            onChange={(e) => setDrugFilter(e.target.value)}
            placeholder="Filter by drug name…"
            className="input-base pl-8 text-xs"
          />
        </div>
      </div>

      {/* ── Severity filter chips ── */}
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Filter size={13} className="text-clinical-500" />
        {SEVERITY_FILTERS.map(({ value, label }) => (
          <button
            key={label}
            onClick={() => setSeverityFilter(value)}
            className={`rounded-full px-3 py-1 text-xs font-medium transition-all ${
              severityFilter === value
                ? "bg-accent text-white"
                : "border border-navy-600 bg-navy-800 text-clinical-400 hover:border-navy-500 hover:text-clinical-white"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {/* ── Error ── */}
      {error && (
        <div className="mb-4 rounded-lg border border-severity-majorBorder bg-severity-majorBg px-4 py-3 text-sm text-severity-major">
          {error}
        </div>
      )}

      {/* ── Table ── */}
      <div className="card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left">
            <thead>
              <tr className="border-b border-navy-700 bg-navy-900/50">
                {["Drug A", "", "Drug B", "Severity", "Response", "Date", ""].map((h, i) => (
                  <th
                    key={i}
                    className={`px-4 py-3 text-[11px] font-semibold uppercase tracking-widest text-clinical-500 ${
                      i === 4 ? "hidden sm:table-cell" : ""
                    }`}
                  >
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {loading
                ? Array.from({ length: 8 }).map((_, i) => <SkeletonRow key={i} />)
                : entries.length === 0
                ? (
                  <tr>
                    <td colSpan={7} className="px-4 py-16 text-center">
                      <Clock size={32} className="mx-auto mb-3 text-clinical-600" />
                      <p className="text-sm text-clinical-500">No interaction history found.</p>
                      <p className="mt-1 text-xs text-clinical-600">
                        {severityFilter || drugFilter
                          ? "Try adjusting your filters."
                          : "Run your first query on the Checker page."}
                      </p>
                    </td>
                  </tr>
                )
                : entries.map((e) => (
                    <HistoryRow key={e.id} entry={e} onRerun={handleRerun} />
                  ))}
            </tbody>
          </table>
        </div>

        {/* ── Pagination ── */}
        {!loading && entries.length > 0 && (
          <div className="flex items-center justify-between border-t border-navy-700 px-4 py-3">
            <p className="text-xs text-clinical-500">
              Showing {page * PAGE_SIZE + 1}–{page * PAGE_SIZE + entries.length}
            </p>
            <div className="flex gap-2">
              <button
                disabled={page === 0}
                onClick={() => setPage((p) => p - 1)}
                className="btn-ghost disabled:opacity-30"
              >
                ← Previous
              </button>
              <button
                disabled={!hasMore}
                onClick={() => setPage((p) => p + 1)}
                className="btn-ghost disabled:opacity-30"
              >
                Next <ArrowRight size={12} />
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

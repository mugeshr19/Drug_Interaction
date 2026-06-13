import { Activity, Clock, FlaskConical, Shield } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { checkInteraction } from "../api/client";
import DrugSearchBar from "../components/DrugSearchBar";
import InteractionResult from "../components/InteractionResult";
import SeverityBadge from "../components/SeverityBadge";

const MAX_RECENT = 5;

const FEATURE_PILLS = [
  { Icon: Shield,       text: "Clinical-grade RAG" },
  { Icon: Activity,     text: "Real-time analysis" },
  { Icon: FlaskConical, text: "50+ drug database" },
];

function RecentItem({ entry, onRerun }) {
  return (
    <button
      onClick={() => onRerun(entry)}
      className="group flex w-full items-center justify-between rounded-lg border border-navy-700 bg-navy-800 px-3 py-2.5 text-left transition-all hover:border-navy-600 hover:bg-navy-700"
    >
      <div className="min-w-0">
        <p className="truncate font-mono text-xs font-medium text-clinical-white">
          {entry.drug_a} × {entry.drug_b}
        </p>
        <p className="mt-0.5 text-[10px] text-clinical-500">
          {new Date(entry.ts).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
        </p>
      </div>
      <SeverityBadge severity={entry.severity} size="sm" showIcon={false} />
    </button>
  );
}

export default function Home() {
  const [drugA,   setDrugA]   = useState("");
  const [drugB,   setDrugB]   = useState("");
  const [result,  setResult]  = useState(null);
  const [loading, setLoading] = useState(false);
  const [error,   setError]   = useState("");
  const [recent,  setRecent]  = useState(() => {
    try { return JSON.parse(localStorage.getItem("dc_recent") ?? "[]"); }
    catch { return []; }
  });

  // Persist recent searches
  useEffect(() => {
    localStorage.setItem("dc_recent", JSON.stringify(recent));
  }, [recent]);

  const runCheck = useCallback(async (a, b) => {
    if (!a || !b) return;
    setLoading(true);
    setError("");
    setResult(null);
    try {
      const data = await checkInteraction(a, b);
      setResult(data);
      setRecent((prev) => {
        const entry = { drug_a: a, drug_b: b, severity: data.severity, ts: Date.now() };
        const next = [entry, ...prev.filter((r) => !(r.drug_a === a && r.drug_b === b))];
        return next.slice(0, MAX_RECENT);
      });
    } catch (err) {
      setError(err.message || "Failed to check interaction. Please try again.");
    } finally {
      setLoading(false);
    }
  }, []);

  const handleSubmit = () => runCheck(drugA.trim(), drugB.trim());

  const handleRerun = ({ drug_a, drug_b }) => {
    setDrugA(drug_a);
    setDrugB(drug_b);
    runCheck(drug_a, drug_b);
  };

  return (
    <div className="mx-auto max-w-6xl px-4 py-10">
      {/* ── Hero ── */}
      <div className="mb-8 text-center">
        <div className="mb-3 inline-flex items-center gap-2 rounded-full border border-navy-700 bg-navy-800 px-3 py-1 text-[11px] font-medium text-clinical-400">
          <span className="h-1.5 w-1.5 rounded-full bg-accent" />
          Powered by Amazon Bedrock + RAG
        </div>
        <h1 className="text-3xl font-bold tracking-tight text-clinical-white sm:text-4xl">
          Check Drug Interactions{" "}
          <span className="text-accent">Instantly</span>
        </h1>
        <p className="mx-auto mt-3 max-w-xl text-sm leading-relaxed text-clinical-400">
          AI-powered clinical analysis over peer-reviewed pharmacology literature.
          Get severity ratings, mechanisms, and management guidance in seconds.
        </p>
        <div className="mt-4 flex flex-wrap items-center justify-center gap-3">
          {FEATURE_PILLS.map(({ Icon, text }) => (
            <span key={text} className="flex items-center gap-1.5 text-[11px] text-clinical-500">
              <Icon size={12} className="text-clinical-400" />
              {text}
            </span>
          ))}
        </div>
      </div>

      {/* ── Content grid ── */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[1fr_260px]">
        {/* ── Main column ── */}
        <div>
          {/* Search card */}
          <div className="card p-5">
            <DrugSearchBar
              drugA={drugA}
              drugB={drugB}
              onChangeA={setDrugA}
              onChangeB={setDrugB}
              onSubmit={handleSubmit}
              loading={loading}
            />
          </div>

          {/* Error */}
          {error && (
            <div className="mt-4 flex items-start gap-2 rounded-lg border border-severity-majorBorder bg-severity-majorBg px-4 py-3 text-sm text-severity-major animate-fade-in">
              <span className="mt-0.5 text-base leading-none">⚠</span>
              {error}
            </div>
          )}

          {/* Result */}
          <InteractionResult result={result} />
        </div>

        {/* ── Sidebar ── */}
        <aside className="space-y-4">
          <div className="card p-4">
            <div className="flex items-center justify-between">
              <p className="section-label">Recent searches</p>
              {recent.length > 0 && (
                <Link
                  to="/history"
                  className="text-[10px] text-accent hover:underline"
                >
                  View all
                </Link>
              )}
            </div>

            {recent.length === 0 ? (
              <div className="flex flex-col items-center py-6 text-center text-clinical-500">
                <Clock size={22} className="mb-2 opacity-30" />
                <p className="text-xs">Your recent checks will appear here</p>
              </div>
            ) : (
              <div className="mt-2 space-y-2">
                {recent.map((r, i) => (
                  <RecentItem key={i} entry={r} onRerun={handleRerun} />
                ))}
              </div>
            )}
          </div>

          {/* Severity guide */}
          <div className="card p-4">
            <p className="section-label">Severity guide</p>
            <ul className="mt-2 space-y-2.5">
              {["MAJOR", "MODERATE", "MINOR", "NONE"].map((s) => (
                <li key={s} className="flex items-center gap-2">
                  <SeverityBadge severity={s} size="sm" />
                </li>
              ))}
            </ul>
          </div>
        </aside>
      </div>
    </div>
  );
}

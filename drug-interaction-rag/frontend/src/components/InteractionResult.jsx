import {
  AlertTriangle, BookOpen, CheckCircle, ChevronDown,
  ChevronUp, ClipboardCopy, Download, ExternalLink,
  Lightbulb, Pill, Zap,
} from "lucide-react";
import { useState } from "react";
import ConfidenceMeter from "./ConfidenceMeter";
import SeverityBadge from "./SeverityBadge";

// ── Severity header bg map ────────────────────────────────────────────────
const SEVERITY_HEADER = {
  MAJOR:    "from-severity-majorBg to-white border-b border-severity-majorBorder",
  MODERATE: "from-severity-moderateBg to-white border-b border-severity-moderateBorder",
  MINOR:    "from-severity-minorBg to-white border-b border-severity-minorBorder",
  NONE:     "from-severity-noneBg to-white border-b border-severity-noneBorder",
};

// ── Tab definitions ───────────────────────────────────────────────────────
const TABS = [
  { key: "mechanism",      label: "Mechanism",      Icon: Zap },
  { key: "clinical_effect",label: "Clinical Effect", Icon: Pill },
  { key: "management",     label: "Management",     Icon: Lightbulb },
];

// ── Citation row ──────────────────────────────────────────────────────────
function CitationRow({ citation, index }) {
  const [expanded, setExpanded] = useState(false);

  return (
    <li className="rounded-lg border border-clinical-100 bg-clinical-50 p-3 text-sm">
      <div className="flex items-start justify-between gap-2">
        <div className="flex min-w-0 items-start gap-2">
          <BookOpen size={13} className="mt-0.5 shrink-0 text-clinical-400" />
          <div className="min-w-0">
            <p className="truncate font-medium text-clinical-600" title={citation.title}>
              [{index + 1}] {citation.title}
            </p>
            <div className="mt-0.5 flex items-center gap-2 text-[11px] text-clinical-400">
              {citation.page && <span>p. {citation.page}</span>}
              <span className="font-mono">
                {(citation.relevance_score * 100).toFixed(1)}% match
              </span>
            </div>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {citation.url && (
            <a
              href={citation.url}
              target="_blank"
              rel="noreferrer"
              className="text-accent hover:text-blue-400"
              aria-label="Open source"
            >
              <ExternalLink size={12} />
            </a>
          )}
          {citation.excerpt && (
            <button
              onClick={() => setExpanded((p) => !p)}
              className="text-clinical-400 hover:text-clinical-600"
              aria-label={expanded ? "Collapse" : "Expand excerpt"}
            >
              {expanded ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
            </button>
          )}
        </div>
      </div>
      {expanded && citation.excerpt && (
        <blockquote className="mt-2 border-l-2 border-clinical-200 pl-3 text-[12px] italic leading-relaxed text-clinical-500 animate-fade-in">
          "{citation.excerpt}"
        </blockquote>
      )}
    </li>
  );
}

// ── Main component ────────────────────────────────────────────────────────
export default function InteractionResult({ result }) {
  const [activeTab, setActiveTab] = useState("mechanism");
  const [citationsOpen, setCitationsOpen] = useState(false);
  const [copied, setCopied] = useState(false);

  if (!result) return null;

  const headerClass = SEVERITY_HEADER[result.severity] ?? SEVERITY_HEADER.NONE;
  const citations   = result.source_details?.length ? result.source_details : result.citations ?? [];

  const handleCopy = async () => {
    const text = [
      `Drug Interaction: ${result.drug_a} × ${result.drug_b}`,
      `Severity: ${result.severity}`,
      `Summary: ${result.summary}`,
      `Mechanism: ${result.mechanism}`,
      `Clinical Effect: ${result.clinical_effect}`,
      `Management: ${result.management}`,
      `\n${result.disclaimer}`,
    ].join("\n\n");
    await navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const handleExportPDF = () => {
    const content = `
DrugCheck — Interaction Report
================================
${result.drug_a.toUpperCase()} × ${result.drug_b.toUpperCase()}
Severity: ${result.severity}
Generated: ${new Date().toLocaleString()}

SUMMARY
${result.summary}

MECHANISM
${result.mechanism}

CLINICAL EFFECT
${result.clinical_effect}

MANAGEMENT
${result.management}

RECOMMENDATIONS
${result.recommendations?.map((r, i) => `${i + 1}. ${r}`).join("\n")}

DISCLAIMER
${result.disclaimer}
    `.trim();

    const blob = new Blob([content], { type: "text/plain" });
    const url  = URL.createObjectURL(blob);
    const a    = document.createElement("a");
    a.href     = url;
    a.download = `interaction_${result.drug_a}_${result.drug_b}.txt`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const tabContent = {
    mechanism:      result.mechanism,
    clinical_effect: result.clinical_effect,
    management:      result.management,
  };

  return (
    <div className="card-light mt-6 overflow-hidden animate-fade-up">
      {/* ── Header ── */}
      <div className={`bg-gradient-to-b p-5 ${headerClass}`}>
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-[11px] font-medium uppercase tracking-widest text-clinical-400">
              Interaction Analysis
            </p>
            <h2 className="mt-1 font-mono text-xl font-semibold text-clinical-600">
              {result.drug_a}{" "}
              <span className="font-sans text-clinical-400">×</span>{" "}
              {result.drug_b}
            </h2>
          </div>
          <div className="flex flex-col items-end gap-2">
            <SeverityBadge severity={result.severity} size="lg" />
            <div className="flex items-center gap-1 text-[10px] text-clinical-400">
              {result.cached && <span className="text-accent">⚡ Cached</span>}
              {result.response_time_ms && <span>{result.response_time_ms}ms</span>}
            </div>
          </div>
        </div>

        <p className="mt-3 text-sm leading-relaxed text-clinical-600">{result.summary}</p>
      </div>

      {/* ── Confidence meter ── */}
      <div className="border-b border-clinical-100 px-5 py-3">
        <ConfidenceMeter score={result.confidence_score ?? 0} />
      </div>

      {/* ── Tabs ── */}
      <div className="border-b border-clinical-100">
        <div className="flex">
          {TABS.map(({ key, label, Icon }) => (
            <button
              key={key}
              onClick={() => setActiveTab(key)}
              className={`flex flex-1 items-center justify-center gap-1.5 border-b-2 px-3 py-3 text-xs font-medium transition-colors duration-150 ${
                activeTab === key
                  ? "border-accent text-accent"
                  : "border-transparent text-clinical-400 hover:text-clinical-600"
              }`}
            >
              <Icon size={12} />
              {label}
            </button>
          ))}
        </div>
      </div>

      <div className="px-5 py-4">
        <p className="min-h-[3rem] text-sm leading-relaxed text-clinical-600 animate-fade-in" key={activeTab}>
          {tabContent[activeTab]}
        </p>
      </div>

      {/* ── Recommendations ── */}
      {result.recommendations?.length > 0 && (
        <div className="border-t border-clinical-100 px-5 py-4">
          <p className="section-label text-clinical-500">Recommendations</p>
          <ol className="mt-2 space-y-2">
            {result.recommendations.map((rec, i) => (
              <li key={i} className="flex gap-2.5 text-sm text-clinical-600">
                <CheckCircle size={15} className="mt-0.5 shrink-0 text-severity-none" />
                {rec}
              </li>
            ))}
          </ol>
        </div>
      )}

      {/* ── Citations ── */}
      {citations.length > 0 && (
        <div className="border-t border-clinical-100 px-5 py-4">
          <button
            onClick={() => setCitationsOpen((p) => !p)}
            className="flex w-full items-center justify-between text-left"
          >
            <p className="section-label text-clinical-500">
              Sources ({citations.length})
            </p>
            {citationsOpen ? (
              <ChevronUp size={14} className="text-clinical-400" />
            ) : (
              <ChevronDown size={14} className="text-clinical-400" />
            )}
          </button>
          {citationsOpen && (
            <ul className="mt-2 space-y-2 animate-slide-down">
              {citations.map((c, i) => (
                <CitationRow key={i} citation={c} index={i} />
              ))}
            </ul>
          )}
        </div>
      )}

      {/* ── Action bar ── */}
      <div className="flex items-center justify-between border-t border-clinical-100 px-5 py-3">
        <div className="flex gap-2">
          <button onClick={handleCopy} className="btn-ghost text-clinical-500">
            <ClipboardCopy size={13} />
            {copied ? "Copied!" : "Copy"}
          </button>
          <button onClick={handleExportPDF} className="btn-ghost text-clinical-500">
            <Download size={13} />
            Export
          </button>
        </div>
      </div>

      {/* ── Disclaimer ── */}
      <div className="flex items-start gap-2 border-t border-clinical-100 bg-clinical-50 px-5 py-3">
        <AlertTriangle size={13} className="mt-0.5 shrink-0 text-severity-moderate" />
        <p className="text-[11px] leading-relaxed text-clinical-400">
          {result.disclaimer ??
            "This AI-generated analysis is for informational purposes only. Final clinical decisions require review by a licensed pharmacist or physician."}
        </p>
      </div>
    </div>
  );
}

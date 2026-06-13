import { AlertTriangle, CheckCircle, Info, ShieldAlert } from "lucide-react";

const CONFIG = {
  MAJOR: {
    label:      "Major",
    Icon:       ShieldAlert,
    container:  "bg-severity-majorBg border border-severity-majorBorder text-severity-major",
    dot:        "bg-severity-major animate-pulse-red",
    iconColor:  "text-severity-major",
    pulse:      true,
  },
  MODERATE: {
    label:      "Moderate",
    Icon:       AlertTriangle,
    container:  "bg-severity-moderateBg border border-severity-moderateBorder text-severity-moderate",
    dot:        "bg-severity-moderate",
    iconColor:  "text-severity-moderate",
    pulse:      false,
  },
  MINOR: {
    label:      "Minor",
    Icon:       Info,
    container:  "bg-severity-minorBg border border-severity-minorBorder text-severity-minor",
    dot:        "bg-severity-minor",
    iconColor:  "text-severity-minor",
    pulse:      false,
  },
  NONE: {
    label:      "No Interaction",
    Icon:       CheckCircle,
    container:  "bg-severity-noneBg border border-severity-noneBorder text-severity-none",
    dot:        "bg-severity-none",
    iconColor:  "text-severity-none",
    pulse:      false,
  },
};

const FALLBACK = {
  label:     "Unknown",
  Icon:      Info,
  container: "bg-clinical-50 border border-clinical-200 text-clinical-500",
  dot:       "bg-clinical-400",
  iconColor: "text-clinical-400",
  pulse:     false,
};

/**
 * SeverityBadge
 * Props:
 *   severity  — "MAJOR" | "MODERATE" | "MINOR" | "NONE"
 *   size      — "sm" | "md" | "lg"  (default "md")
 *   showIcon  — boolean (default true)
 */
export default function SeverityBadge({ severity, size = "md", showIcon = true }) {
  const cfg = CONFIG[severity?.toUpperCase()] ?? FALLBACK;
  const { label, Icon, container, dot, iconColor, pulse } = cfg;

  const sizes = {
    sm: { wrap: "px-2 py-0.5 text-[11px] gap-1",   icon: 11, dotSize: "h-1.5 w-1.5" },
    md: { wrap: "px-3 py-1 text-xs gap-1.5",        icon: 13, dotSize: "h-2 w-2" },
    lg: { wrap: "px-4 py-1.5 text-sm gap-2",        icon: 15, dotSize: "h-2.5 w-2.5" },
  }[size];

  return (
    <span className={`inline-flex items-center rounded-full font-semibold ${container} ${sizes.wrap}`}>
      {pulse ? (
        <span className="relative flex shrink-0">
          <span className={`absolute inline-flex h-full w-full rounded-full ${dot} opacity-75 animate-ping`} />
          <span className={`relative inline-flex rounded-full ${sizes.dotSize} ${dot}`} />
        </span>
      ) : showIcon ? (
        <Icon size={sizes.icon} className={`shrink-0 ${iconColor}`} />
      ) : null}
      {label}
    </span>
  );
}

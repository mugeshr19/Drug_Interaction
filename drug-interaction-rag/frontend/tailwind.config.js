/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        navy: {
          950: "#0A0F1E",
          900: "#0F172A",
          800: "#1E2942",
          700: "#263354",
          600: "#2E3F6B",
        },
        clinical: {
          white: "#F8FAFC",
          50:    "#F1F5F9",
          100:   "#E2E8F0",
          200:   "#CBD5E1",
          400:   "#94A3B8",
          500:   "#64748B",
          600:   "#475569",
        },
        severity: {
          major:    "#DC2626",
          majorBg:  "#FEF2F2",
          majorBorder: "#FECACA",
          moderate: "#D97706",
          moderateBg: "#FFFBEB",
          moderateBorder: "#FDE68A",
          minor:    "#CA8A04",
          minorBg:  "#FEFCE8",
          minorBorder: "#FEF08A",
          none:     "#16A34A",
          noneBg:   "#F0FDF4",
          noneBorder: "#BBF7D0",
        },
        accent: "#2563EB",
      },
      fontFamily: {
        sans:  ["Inter", "system-ui", "sans-serif"],
        mono:  ["JetBrains Mono", "Menlo", "monospace"],
      },
      animation: {
        "pulse-red":   "pulseRed 2s cubic-bezier(0.4,0,0.6,1) infinite",
        "fade-up":     "fadeUp 0.35s ease-out forwards",
        "fade-in":     "fadeIn 0.25s ease-out forwards",
        "slide-down":  "slideDown 0.3s ease-out forwards",
        "spin-slow":   "spin 1.5s linear infinite",
      },
      keyframes: {
        pulseRed: {
          "0%, 100%": { boxShadow: "0 0 0 0 rgba(220,38,38,0.4)" },
          "50%":       { boxShadow: "0 0 0 8px rgba(220,38,38,0)" },
        },
        fadeUp: {
          from: { opacity: "0", transform: "translateY(16px)" },
          to:   { opacity: "1", transform: "translateY(0)" },
        },
        fadeIn: {
          from: { opacity: "0" },
          to:   { opacity: "1" },
        },
        slideDown: {
          from: { opacity: "0", transform: "translateY(-8px)" },
          to:   { opacity: "1", transform: "translateY(0)" },
        },
      },
      boxShadow: {
        card:     "0 1px 3px 0 rgba(0,0,0,0.08), 0 1px 2px -1px rgba(0,0,0,0.06)",
        "card-md":"0 4px 6px -1px rgba(0,0,0,0.08), 0 2px 4px -2px rgba(0,0,0,0.05)",
        glow:     "0 0 0 3px rgba(37,99,235,0.15)",
      },
    },
  },
  plugins: [],
};

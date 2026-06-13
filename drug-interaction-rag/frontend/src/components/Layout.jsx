import { Activity, Clock, FlaskConical } from "lucide-react";
import { NavLink, Outlet } from "react-router-dom";

const navLinks = [
  { to: "/",        label: "Checker",  Icon: FlaskConical },
  { to: "/history", label: "History",  Icon: Clock },
];

export default function Layout() {
  return (
    <div className="flex min-h-screen flex-col">
      {/* ── Top nav ── */}
      <header className="sticky top-0 z-50 border-b border-navy-700 bg-navy-900/90 backdrop-blur-sm">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-4">
          {/* Brand */}
          <div className="flex items-center gap-2.5">
            <div className="flex h-7 w-7 items-center justify-center rounded-md bg-accent">
              <Activity size={14} className="text-white" />
            </div>
            <span className="text-sm font-semibold tracking-tight text-clinical-white">
              DrugCheck
              <span className="ml-1.5 rounded bg-navy-700 px-1.5 py-0.5 text-[10px] font-medium text-clinical-400">
                BETA
              </span>
            </span>
          </div>

          {/* Nav */}
          <nav className="flex items-center gap-1">
            {navLinks.map(({ to, label, Icon }) => (
              <NavLink
                key={to}
                to={to}
                end={to === "/"}
                className={({ isActive }) =>
                  `flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors duration-150 ${
                    isActive
                      ? "bg-navy-700 text-clinical-white"
                      : "text-clinical-400 hover:bg-navy-800 hover:text-clinical-white"
                  }`
                }
              >
                <Icon size={13} />
                {label}
              </NavLink>
            ))}
          </nav>
        </div>
      </header>

      {/* ── Page content ── */}
      <main className="flex-1">
        <Outlet />
      </main>

      {/* ── Footer ── */}
      <footer className="border-t border-navy-800 py-4 text-center text-[11px] text-clinical-500">
        DrugCheck is for informational purposes only. Always consult a licensed pharmacist.
      </footer>
    </div>
  );
}

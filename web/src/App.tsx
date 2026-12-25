import { NavLink, Route, Routes } from "react-router-dom";
import { ChatPage } from "./chat/ChatPage";
import { AskPage } from "./pages/AskPage";
import { DesignPage } from "./pages/DesignPage";
import { ExperimentsPage } from "./pages/ExperimentsPage";
import { RunsPage } from "./pages/RunsPage";
import { useTheme } from "./theme";

const NAV: [string, string][] = [
  ["/", "Chat"],
  ["/runs", "Runs"],
  ["/experiments", "Experiments"],
  ["/design", "Design"],
];

export function App() {
  const { theme, toggle } = useTheme();
  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <svg viewBox="0 0 32 32" width="22" height="22" aria-hidden="true">
            <circle cx="16" cy="16" r="13.5" fill="none" stroke="currentColor" strokeWidth="2.5" />
            <path d="M16 6.5l3.6 9.5-3.6 9.5-3.6-9.5z" fill="currentColor" />
          </svg>
          <span>Knowledge Compass</span>
          <span className="brand-sub">MAS 610</span>
        </div>
        <nav className="nav">
          {NAV.map(([to, label]) => (
            <NavLink key={to} to={to} end={to === "/"} className={({ isActive }) => (isActive ? "is-active" : "")}>
              {label}
            </NavLink>
          ))}
          <NavLink to="/demo" className={({ isActive }) => `nav-demo${isActive ? " is-active" : ""}`}>
            Demo
          </NavLink>
        </nav>
        <button type="button" className="theme-toggle" onClick={toggle} aria-label="Switch light or dark mode">
          {theme === "light" ? "☾" : "☀"}
        </button>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<ChatPage />} />
          <Route path="/demo" element={<AskPage demo />} />
          <Route path="/runs" element={<RunsPage />} />
          <Route path="/runs/:id" element={<RunsPage />} />
          <Route path="/experiments" element={<ExperimentsPage />} />
          <Route path="/design" element={<DesignPage />} />
          <Route path="/design/:name" element={<DesignPage />} />
          <Route path="*" element={<ChatPage />} />
        </Routes>
      </main>
    </div>
  );
}

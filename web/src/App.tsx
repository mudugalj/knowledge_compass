import { NavLink, Route, Routes } from "react-router-dom";
import { ChatPage } from "./pages/ChatPage";
import { DataPage } from "./pages/DataPage";
import { GuidePage } from "./pages/GuidePage";
import { RunsPage } from "./pages/RunsPage";
import { useTheme } from "./theme";

const NAV: [string, string][] = [
  ["/", "Chat"],
  ["/data", "Data"],
  ["/runs", "Runs"],
  ["/guide", "Guide"],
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
        </div>
        <nav className="nav">
          {NAV.map(([to, label]) => (
            <NavLink key={to} to={to} end={to === "/"} className={({ isActive }) => (isActive ? "is-active" : "")}>
              {label}
            </NavLink>
          ))}
        </nav>
        <button type="button" className="theme-toggle" onClick={toggle} aria-label="Switch light or dark mode">
          {theme === "light" ? "☾" : "☀"}
        </button>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<ChatPage />} />
          <Route path="/data" element={<DataPage />} />
          <Route path="/runs" element={<RunsPage />} />
          <Route path="/runs/:id" element={<RunsPage />} />
          <Route path="/guide" element={<GuidePage />} />
          <Route path="/guide/:name" element={<GuidePage />} />
          <Route path="*" element={<ChatPage />} />
        </Routes>
      </main>
    </div>
  );
}

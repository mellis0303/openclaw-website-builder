import { NavLink, Route, Routes } from "react-router-dom";
import DashboardPage from "./pages/Dashboard";
import PipelinePage from "./pages/Pipeline";
import BusinessDetailPage from "./pages/BusinessDetail";
import SettingsPage from "./pages/Settings";

export default function App() {
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">OpenClaw Ops</div>
        <nav>
          <NavLink to="/" end>Dashboard</NavLink>
          <NavLink to="/pipeline">Pipeline</NavLink>
          <NavLink to="/settings">Settings</NavLink>
        </nav>
      </aside>
      <main className="main-view">
        <Routes>
          <Route path="/" element={<DashboardPage />} />
          <Route path="/pipeline" element={<PipelinePage />} />
          <Route path="/business/:id" element={<BusinessDetailPage />} />
          <Route path="/settings" element={<SettingsPage />} />
        </Routes>
      </main>
    </div>
  );
}

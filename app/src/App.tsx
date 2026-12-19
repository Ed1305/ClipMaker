import { useEffect, useState } from "react";
import { NavLink, Route, Routes } from "react-router-dom";
import { Home as HomeIcon, CalendarDays, Users, Palette, ChefHat, FolderHeart, Settings as Cog, Loader2, AlertTriangle, Scissors, Radio } from "lucide-react";
import { initEngine, engineState, onEngineChange } from "./api";
import { cx } from "./ui";
import Home from "./pages/Home";
import NewProject from "./pages/NewProject";
import ProjectPage from "./pages/Project";
import Editor from "./pages/Editor";
import Calendar from "./pages/Calendar";
import Accounts from "./pages/Accounts";
import BrandKits from "./pages/BrandKits";
import Recipes from "./pages/Recipes";
import Collections from "./pages/Collections";
import SettingsPage from "./pages/Settings";
import ObsPage from "./pages/Obs";

const NAV = [
  ["/", "Home", HomeIcon],
  ["/obs", "OBS live", Radio],
  ["/calendar", "Calendar", CalendarDays],
  ["/accounts", "Accounts", Users],
  ["/brand", "Brand kits", Palette],
  ["/recipes", "Recipes", ChefHat],
  ["/collections", "Collections", FolderHeart],
  ["/settings", "Settings", Cog],
] as const;

export default function App() {
  const [, force] = useState(0);
  useEffect(() => { const off = onEngineChange(() => force((n) => n + 1)); initEngine(); return off; }, []);

  return (
    <div className="flex h-full">
      <aside className="flex w-60 shrink-0 flex-col border-r border-ink-800 bg-ink-900/60">
        <div className="flex items-center gap-2.5 px-5 py-5">
          <div className="grid h-9 w-9 place-items-center rounded-xl bg-accent text-ink-950"><Scissors className="h-5 w-5" /></div>
          <div><div className="text-[15px] font-bold leading-tight text-white">ClickMaker</div><div className="text-[11px] text-ink-400">long video → viral shorts</div></div>
        </div>
        <nav className="flex-1 space-y-0.5 px-3">
          {NAV.map(([to, label, Icon]) => (
            <NavLink key={to} to={to} end={to === "/"}
              className={({ isActive }) => cx("flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors", isActive ? "bg-ink-800 text-white" : "text-ink-400 hover:bg-ink-850 hover:text-ink-200")}>
              <Icon className="h-4 w-4" />{label}
            </NavLink>
          ))}
        </nav>
        <div className="px-5 py-4 text-[11px] text-ink-500">
          {engineState.ready ? <span className="flex items-center gap-1.5"><span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />Engine running</span>
            : engineState.error ? <span className="flex items-center gap-1.5 text-red-300"><span className="h-1.5 w-1.5 rounded-full bg-red-400" />Engine offline</span>
            : <span className="flex items-center gap-1.5"><Loader2 className="h-3 w-3 animate-spin" />Starting engine…</span>}
        </div>
      </aside>
      <main className="relative flex-1 overflow-y-auto">
        {!engineState.ready ? (
          <div className="grid h-full place-items-center p-10">
            {engineState.error ? (
              <div className="max-w-lg rounded-2xl border border-red-500/30 bg-red-950/30 p-6">
                <div className="mb-2 flex items-center gap-2 font-semibold text-red-200"><AlertTriangle className="h-5 w-5" />The processing engine didn't start</div>
                <p className="text-sm text-red-200/80">{engineState.error}</p>
                <p className="mt-3 text-sm text-ink-300">Run <code className="rounded bg-ink-800 px-1.5 py-0.5">setup.ps1</code> in the ClickMaker folder once, then reopen the app. Details are in <code className="rounded bg-ink-800 px-1.5 py-0.5">%APPDATA%\ClickMaker\engine.log</code>.</p>
              </div>
            ) : <div className="flex items-center gap-3 text-ink-400"><Loader2 className="h-5 w-5 animate-spin" />Starting the engine…</div>}
          </div>
        ) : (
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/new" element={<NewProject />} />
            <Route path="/project/:id" element={<ProjectPage />} />
            <Route path="/edit/:id" element={<Editor />} />
            <Route path="/calendar" element={<Calendar />} />
            <Route path="/accounts" element={<Accounts />} />
            <Route path="/brand" element={<BrandKits />} />
            <Route path="/recipes" element={<Recipes />} />
            <Route path="/collections" element={<Collections />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/obs" element={<ObsPage />} />
          </Routes>
        )}
      </main>
    </div>
  );
}

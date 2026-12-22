import { useEffect, useState } from "react";
import AdminPage from "./pages/AdminPage";
import AgentPage from "./pages/AgentPage";

type Page = "agent" | "admin";
const GRAFANA = "http://localhost:3000/d/cushion-ops";
const PAGES: { id: Page; label: string }[] = [
  { id: "agent", label: "상담원" },
  { id: "admin", label: "관리자 상황판" },
];

// 주소 끝(#agent, #admin)으로 화면을 고른다. 링크라서 새 탭으로도 열 수 있다
const fromHash = (): Page => (PAGES.some((p) => p.id === location.hash.slice(1)) ? (location.hash.slice(1) as Page) : "agent");

export default function App() {
  const [page, setPage] = useState<Page>(fromHash());
  useEffect(() => {
    const on = () => setPage(fromHash());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);

  return (
    <div className="app">
      <header className="topbar">
        <strong translate="no">
          <svg width="28" height="22" viewBox="0 0 48 37" aria-hidden="true">
            <g fill="none" stroke="currentColor" strokeLinecap="round">
              <path d="M6.1 21.5a18.2 18.2 0 0 1 35.8 0" strokeWidth="4.6" />
              <path d="M6.2 24l1 7M41.8 24l-1 7" strokeWidth="6.8" />
            </g>
            <circle cx="24" cy="24" r="9.2" fill="#4a90ff" />
          </svg>
          쿠션
        </strong>
        <nav aria-label="화면">
          {PAGES.map((p) => (
            <a key={p.id} href={`#${p.id}`} aria-current={page === p.id ? "page" : undefined}>{p.label}</a>
          ))}
        </nav>
        <a href={GRAFANA} target="_blank" rel="noreferrer" className="topbar-right">분석(Grafana)</a>
      </header>
      <main className="app-main">
        {page === "agent" && <AgentPage />}
        {page === "admin" && <AdminPage />}
      </main>
    </div>
  );
}

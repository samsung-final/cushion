import { AppShell, Group, SegmentedControl, Text, Anchor } from "@mantine/core";
import { useEffect, useState } from "react";
import AdminPage from "./pages/AdminPage";
import AgentPage from "./pages/AgentPage";
import CalculatorPage from "./pages/CalculatorPage";

type Page = "agent" | "admin" | "calc";
const GRAFANA = "http://localhost:3000/d/cushion-ops";

// 주소 끝(#agent, #admin, #calc)으로 화면을 고른다
const fromHash = (): Page => (["agent", "admin", "calc"].includes(location.hash.slice(1)) ? (location.hash.slice(1) as Page) : "agent");

export default function App() {
  const [page, setPage] = useState<Page>(fromHash());
  useEffect(() => {
    const on = () => setPage(fromHash());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);

  return (
    <AppShell header={{ height: 56 }} padding="md">
      <AppShell.Header px="md">
        <Group h="100%" justify="space-between">
          <Text fw={700} size="lg">
            쿠션
          </Text>
          <Group>
            <SegmentedControl
              value={page}
              onChange={(v) => (location.hash = v)}
              data={[
                { value: "agent", label: "상담원 화면" },
                { value: "admin", label: "관리자 알림·현황" },
                { value: "calc", label: "손익분기 계산기" },
              ]}
            />
            <Anchor href={GRAFANA} target="_blank" size="sm">
              분석 화면(Grafana)
            </Anchor>
          </Group>
        </Group>
      </AppShell.Header>
      <AppShell.Main>
        {page === "agent" && <AgentPage />}
        {page === "admin" && <AdminPage />}
        {page === "calc" && <CalculatorPage />}
      </AppShell.Main>
    </AppShell>
  );
}

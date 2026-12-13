import { Card, NumberInput, SimpleGrid, Stack, Table, Text, Title } from "@mantine/core";
import { useState } from "react";

// 손익분기 계산기: 쿠션 도입 비용을 이직 비용 절감으로 메우려면 이직률이 몇 %p 줄어야 하는가.
//   1명 이직 비용 = 채용·교육비 + 월급 × 숙련 기간(개월) × 숙련 전 생산성 손실 비율
//   연간 필요 절감 = 연간 도입 비용
//   필요한 이직률 감소폭(%p) = 연간 도입 비용 ÷ (상담원 수 × 1명 이직 비용) × 100
// 모든 값은 입력값이다. 기본값은 계산 모양을 보여 주기 위한 예시이며 근거 있는 업계 수치가 아니다.
export default function CalculatorPage() {
  const [v, setV] = useState({
    agents: 100,          // 상담원 수(명)
    turnover: 30,         // 현재 연간 이직률(%)
    salary: 250,          // 월급(만 원)
    hiring: 300,          // 1명 채용·교육비(만 원)
    rampMonths: 3,        // 숙련까지 걸리는 기간(개월)
    rampLoss: 50,         // 숙련 전 생산성 손실(%)
    cost: 3000,           // 연간 도입·운영 비용(만 원)
  });
  const set = (k: keyof typeof v) => (x: string | number) => setV({ ...v, [k]: Number(x) || 0 });

  const perLeaver = v.hiring + v.salary * v.rampMonths * (v.rampLoss / 100);
  const leavers = v.agents * (v.turnover / 100);
  const turnoverCost = leavers * perLeaver;
  const needPp = v.agents > 0 && perLeaver > 0 ? (v.cost / (v.agents * perLeaver)) * 100 : NaN;
  const ok = Number.isFinite(needPp);
  const man = (x: number) => `${Math.round(x).toLocaleString("ko-KR")}만 원`;

  return (
    <Stack maw={900} mx="auto">
      <Title order={3}>손익분기 계산기</Title>
      <Text c="dimmed" size="sm">쿠션 도입 비용을 이직 비용 절감만으로 메우려면 이직률이 얼마나 줄어야 하는지 계산합니다. 모든 값은 회사 실제 값으로 바꿔 넣으세요(기본값은 예시).</Text>
      <SimpleGrid cols={{ base: 1, sm: 2 }}>
        <Card withBorder>
          <Stack>
            <NumberInput label="상담원 수(명)" value={v.agents} onChange={set("agents")} min={1} />
            <NumberInput label="현재 연간 이직률(%)" value={v.turnover} onChange={set("turnover")} min={0} max={100} />
            <NumberInput label="월급(만 원)" value={v.salary} onChange={set("salary")} min={0} />
            <NumberInput label="1명 채용·교육비(만 원)" value={v.hiring} onChange={set("hiring")} min={0} />
            <NumberInput label="숙련까지 걸리는 기간(개월)" value={v.rampMonths} onChange={set("rampMonths")} min={0} decimalScale={1} />
            <NumberInput label="숙련 전 생산성 손실(%)" value={v.rampLoss} onChange={set("rampLoss")} min={0} max={100} />
            <NumberInput label="쿠션 연간 도입·운영 비용(만 원)" value={v.cost} onChange={set("cost")} min={0} />
          </Stack>
        </Card>
        <Card withBorder>
          <Text c="dimmed" size="sm">본전에 필요한 이직률 감소폭</Text>
          <Text fw={800} size="48px" c="teal">{ok ? `${needPp.toFixed(1)}%p` : "-"}</Text>
          <Text size="sm">{ok && `이직률 ${v.turnover}% → ${Math.max(0, v.turnover - needPp).toFixed(1)}% 이하로 줄면 도입 비용 이상을 아낍니다.`}</Text>
          {ok && needPp > v.turnover && <Text size="sm" c="red" mt="xs">현재 이직률보다 큰 감소가 필요해 이직 비용만으로는 본전을 찾을 수 없습니다.</Text>}
          <Table mt="md">
            <Table.Tbody>
              <Table.Tr><Table.Td>1명 이직 비용</Table.Td><Table.Td ta="right">{man(perLeaver)}</Table.Td></Table.Tr>
              <Table.Tr><Table.Td>연간 이직자</Table.Td><Table.Td ta="right">{leavers.toFixed(1)}명</Table.Td></Table.Tr>
              <Table.Tr><Table.Td>연간 이직 비용</Table.Td><Table.Td ta="right">{man(turnoverCost)}</Table.Td></Table.Tr>
              <Table.Tr><Table.Td>이직률 1%p 줄 때 아끼는 돈</Table.Td><Table.Td ta="right">{man(v.agents * 0.01 * perLeaver)}</Table.Td></Table.Tr>
            </Table.Tbody>
          </Table>
          <Text size="xs" c="dimmed" mt="sm">1명 이직 비용 = 채용·교육비 + 월급 × 숙련 기간 × 숙련 전 생산성 손실. 결근·병가·품질 개선 같은 다른 효과는 넣지 않은 보수적인 계산입니다.</Text>
        </Card>
      </SimpleGrid>
    </Stack>
  );
}

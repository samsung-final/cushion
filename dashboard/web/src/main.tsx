import "@mantine/core/styles.css";
import "@mantine/notifications/styles.css";
import "pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css";
import "./styles.css";
import { createTheme, MantineProvider } from "@mantine/core";
import { Notifications } from "@mantine/notifications";
import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";

// 업무용 상담 프로그램 톤: 한국어 서체 Pretendard, 작은 모서리, 파란 실행 색
const theme = createTheme({
  fontFamily: "'Pretendard Variable', Pretendard, 'Noto Sans KR', sans-serif",
  primaryColor: "blue",
  defaultRadius: "xs",
  fontSizes: { xs: "12px", sm: "13px", md: "14px", lg: "16px", xl: "20px" },
  headings: { fontFamily: "'Pretendard Variable', Pretendard, sans-serif", fontWeight: "700" },
});

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <MantineProvider theme={theme} defaultColorScheme="light">
      <Notifications position="bottom-right" limit={5} />
      <App />
    </MantineProvider>
  </React.StrictMode>,
);

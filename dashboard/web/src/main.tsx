import "@mantine/core/styles.css";
import "@mantine/notifications/styles.css";
import { MantineProvider } from "@mantine/core";
import { Notifications } from "@mantine/notifications";
import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <MantineProvider defaultColorScheme="light" theme={{ primaryColor: "teal", fontFamily: "Pretendard, 'Noto Sans KR', sans-serif" }}>
      <Notifications position="top-right" limit={6} />
      <App />
    </MantineProvider>
  </React.StrictMode>,
);

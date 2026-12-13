import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 개발 중에는 npm run dev(5173) → 백엔드(8000)로 넘김. 배포는 npm run build 후 백엔드가 dist를 같이 제공
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": "http://localhost:8000",
      "/ws": { target: "ws://localhost:8000", ws: true },
    },
  },
});

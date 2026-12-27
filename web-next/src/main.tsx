import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles.css";

// 旧前端把 Ctrl+S 等快捷键写在自己的脚本里；新前端由 Settings 页组件挂载时注册。
createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);

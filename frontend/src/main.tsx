import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import { applyAppearance, readAppearance } from "./appearance";
import "@fontsource-variable/golos-text";
import "@fontsource-variable/literata";
import "./styles/index.css";

// До первого кадра: сохранённая тёмная тема не вспыхивает светлым фоном.
applyAppearance(readAppearance());

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);

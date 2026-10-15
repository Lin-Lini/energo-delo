import React from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/golos-text";
import VisualDirections from "./VisualDirections";
import "./directions.css";

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <VisualDirections />
  </React.StrictMode>,
);

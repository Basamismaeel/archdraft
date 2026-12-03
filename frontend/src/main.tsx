import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import DesignStudio from "./DesignStudio";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {import.meta.env.VITE_DEMO === "true" ||
    new URLSearchParams(window.location.search).get("workflow") === "legacy" ? (
      <App />
    ) : (
      <DesignStudio />
    )}
  </StrictMode>,
);

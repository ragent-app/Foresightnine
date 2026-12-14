import "./styles/tokens.css";
import "./styles/platform.css";
import "./styles/index.css";
import "./styles/controls.css";
import "./styles/glass.css";
import "./styles/navigation.css";
import "./styles/composer.css";
import "./styles/surfaces.css";
import "./styles/signin.css";
import "./styles/workspace.css";
import "./styles/research.css";
import "./styles/pickers.css";
import React from "react";
import { createRoot } from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "react-router-dom";
import { queryClient } from "./app/queryClient";
import { router } from "./app/router";
import { watchAndroidInsets } from "./ui/androidInsets";
import { initializeAppearance } from "./ui/Appearance";

// Track the origin of focus across portals, including automatic sheet focus.
document.addEventListener("pointerdown", () => { document.documentElement.dataset.pointer = ""; }, true);
// Escape dismisses a pointer-opened layer without changing the input modality.
document.addEventListener("keydown", event => {
  if (!event.isComposing && /^(Tab|Arrow.*|Home|End|PageUp|PageDown|ContextMenu|F10|Enter| )$/.test(event.key))
    delete document.documentElement.dataset.pointer;
}, true);

initializeAppearance();
watchAndroidInsets();
createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} future={{ v7_startTransition: true }} />
    </QueryClientProvider>
  </React.StrictMode>,
);

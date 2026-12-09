import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { ToastProvider } from "./components/ui";
import "./index.css";
import { MeProvider } from "./lib/me";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ErrorBoundary label="The app">
      <BrowserRouter>
        <ToastProvider>
          <MeProvider>
            <App />
          </MeProvider>
        </ToastProvider>
      </BrowserRouter>
    </ErrorBoundary>
  </StrictMode>,
);

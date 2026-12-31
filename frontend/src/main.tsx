import { MotionConfig } from "motion/react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./index.css";

const dark = matchMedia("(prefers-color-scheme: dark)");
const apply = () => { document.documentElement.dataset.theme = dark.matches ? "dark" : "light"; };
apply();
dark.addEventListener("change", apply);

createRoot(document.getElementById("root")!).render(
  <MotionConfig reducedMotion="user"><App /></MotionConfig>,
);

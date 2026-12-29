import { theme, type ThemeConfig } from "antd";
import { create } from "zustand";
import { persist } from "zustand/middleware";

type Mode = "light" | "dark";

export const useThemeMode = create<{ mode: Mode; toggle: () => void }>()(
  persist(
    (set) => ({
      mode: window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light",
      toggle: () => set((state) => ({ mode: state.mode === "light" ? "dark" : "light" })),
    }),
    { name: "theme" },
  ),
);

/** Chart colours, in fixed order per measure. Checked for colour blindness and contrast. */
export const CHART = {
  light: { cpu: "#257de0", ram: "#f47230", gpu: "#00b894", gpu_memory: "#f2a600" },
  dark: { cpu: "#338ced", ram: "#e76624", gpu: "#00a888", gpu_memory: "#d28e05" },
} as const;

export function themeConfig(mode: Mode): ThemeConfig {
  const dark = mode === "dark";
  return {
    algorithm: dark ? theme.darkAlgorithm : theme.defaultAlgorithm,
    token: {
      colorPrimary: dark ? "#338ced" : "#1757ac",
      colorInfo: dark ? "#338ced" : "#1757ac",
      colorBgLayout: dark ? "#101214" : "#f4f6f8",
      colorBgContainer: dark ? "#191919" : "#ffffff",
      borderRadius: 6,
      fontFamily: 'system-ui, -apple-system, "Segoe UI", Roboto, "Noto Sans", sans-serif',
    },
    components: { Layout: { siderBg: dark ? "#191919" : "#ffffff", headerBg: dark ? "#191919" : "#ffffff" } },
  };
}

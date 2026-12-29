import { Empty, theme } from "antd";
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { SystemData } from "../api/types";
import { CHART, useThemeMode } from "../theme";

const HEIGHT = 240;

function useChart() {
  const { token } = theme.useToken();
  const mode = useThemeMode((state) => state.mode);
  return {
    colors: CHART[mode],
    axis: { stroke: token.colorTextTertiary, tick: { fill: token.colorTextSecondary, fontSize: 12 }, tickLine: false, axisLine: false },
    grid: { stroke: token.colorBorderSecondary, vertical: false },
    tooltip: {
      contentStyle: { background: token.colorBgElevated, border: `1px solid ${token.colorBorder}`, borderRadius: 6 },
      labelStyle: { color: token.colorTextSecondary },
      itemStyle: { color: token.colorText },
      cursor: { stroke: token.colorBorder, fill: token.colorFillTertiary },
      isAnimationActive: false,
    },
    text: token.colorText,
  };
}

const MEASURES = [
  { key: "cpu", label: "CPU" },
  { key: "ram", label: "Memory" },
  { key: "gpu", label: "GPU" },
  { key: "gpu_memory", label: "GPU memory" },
] as const;

const stamp = (value: string | number, long: boolean) =>
  new Date(value).toLocaleString(undefined, long ? { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" } : { timeStyle: "short" });

export function UsageChart(props: { data: SystemData["history"]; withGpu: boolean; long: boolean }) {
  const chart = useChart();
  // A numeric time axis, so a gap in the readings looks like a gap and not like a steady line.
  const data = props.data.map((row) => ({ ...row, at: new Date(row.time).getTime() }));
  return (
    <ResponsiveContainer width="100%" height={HEIGHT}>
      <LineChart data={data} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
        <CartesianGrid {...chart.grid} />
        <XAxis
          dataKey="at"
          type="number"
          scale="time"
          domain={["dataMin", "dataMax"]}
          tickFormatter={(value) => stamp(value, props.long)}
          minTickGap={48}
          {...chart.axis}
        />
        <YAxis domain={[0, 100]} unit="%" {...chart.axis} />
        <Tooltip {...chart.tooltip} labelFormatter={(value) => stamp(value as number, true)} formatter={(value) => `${value}%`} />
        <Legend formatter={(value) => <span style={{ color: chart.text }}>{value}</span>} iconType="plainline" />
        {MEASURES.filter(({ key }) => props.withGpu || !key.startsWith("gpu")).map(({ key, label }) => (
          <Line
            key={key}
            dataKey={key}
            name={label}
            stroke={chart.colors[key]}
            strokeWidth={2}
            dot={data.length < 2}
            isAnimationActive={false}
          />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}

export function RequestsChart(props: { data: { time: string; requests: number }[]; hourly: boolean }) {
  const chart = useChart();
  if (!props.data.length) return <Empty description="No prompts in this period" style={{ height: HEIGHT }} />;
  const label = (value: string) =>
    new Date(value).toLocaleString(undefined, props.hourly ? { hour: "2-digit", minute: "2-digit" } : { month: "short", day: "numeric" });
  return (
    <ResponsiveContainer width="100%" height={HEIGHT}>
      <BarChart data={props.data} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
        <CartesianGrid {...chart.grid} />
        <XAxis dataKey="time" tickFormatter={label} minTickGap={24} {...chart.axis} />
        <YAxis allowDecimals={false} {...chart.axis} />
        <Tooltip {...chart.tooltip} labelFormatter={(value) => label(value as string)} />
        <Bar dataKey="requests" name="Prompts" fill={chart.colors.cpu} radius={[4, 4, 0, 0]} maxBarSize={40} isAnimationActive={false} />
      </BarChart>
    </ResponsiveContainer>
  );
}

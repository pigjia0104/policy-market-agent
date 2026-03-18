import type { ChartEvent } from "../../store";

interface Props {
  charts: ChartEvent[];
}

/**
 * 图表占位组件 — Milestone 3 (#15) 用 ECharts 替换。
 * 当前显示图表类型和数据摘要。
 */
export default function ChartBlock({ charts }: Props) {
  if (!charts || charts.length === 0) return null;

  return (
    <div className="mb-2 space-y-2">
      {charts.map((c, i) => (
        <div
          key={i}
          className="p-3 bg-blue-50 border border-blue-200 rounded-lg text-sm"
        >
          <div className="flex items-center gap-2 mb-1">
            <span className="text-blue-600 font-medium">
              📊 {chartTypeLabel(c.chartType)}
            </span>
          </div>
          <pre className="text-xs text-gray-600 max-h-32 overflow-y-auto whitespace-pre-wrap">
            {JSON.stringify(c.data, null, 2).slice(0, 500)}
          </pre>
        </div>
      ))}
    </div>
  );
}

function chartTypeLabel(type: string): string {
  switch (type) {
    case "kline": return "K 线图";
    case "bar": return "柱状图";
    case "line": return "折线图";
    default: return "图表";
  }
}

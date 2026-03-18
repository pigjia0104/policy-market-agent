import { useState } from "react";
import type { ToolCall } from "../../store";

interface Props {
  toolCalls: ToolCall[];
}

export default function ToolCallCard({ toolCalls }: Props) {
  if (!toolCalls || toolCalls.length === 0) return null;

  return (
    <div className="mb-2 space-y-1">
      {toolCalls.map((tc, i) => (
        <ToolCallItem key={i} toolCall={tc} />
      ))}
    </div>
  );
}

function ToolCallItem({ toolCall }: { toolCall: ToolCall }) {
  const [expanded, setExpanded] = useState(false);
  const isLoading = toolCall.result === undefined;
  const isError = toolCall.success === false;

  return (
    <div className="border border-gray-200 rounded-lg overflow-hidden">
      <button
        onClick={() => setExpanded(!expanded)}
        className="w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-gray-50"
      >
        <span className="text-base">
          {isLoading ? "⏳" : isError ? "❌" : "✅"}
        </span>
        <span className="font-mono text-blue-600">{toolCall.tool}</span>
        <span className="text-gray-400 text-xs">
          ({Object.keys(toolCall.args).join(", ")})
        </span>
        <span className={`ml-auto transition-transform ${expanded ? "rotate-90" : ""}`}>
          ▶
        </span>
      </button>
      {expanded && (
        <div className="px-3 py-2 border-t border-gray-100 bg-gray-50 text-xs">
          <div className="mb-1">
            <span className="text-gray-500">参数：</span>
            <pre className="mt-1 whitespace-pre-wrap text-gray-700">
              {JSON.stringify(toolCall.args, null, 2)}
            </pre>
          </div>
          {toolCall.result !== undefined && (
            <div>
              <span className="text-gray-500">结果：</span>
              <pre className="mt-1 whitespace-pre-wrap text-gray-700 max-h-40 overflow-y-auto">
                {toolCall.result.slice(0, 1000)}
                {toolCall.result.length > 1000 && "..."}
              </pre>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

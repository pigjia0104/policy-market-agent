import { useState } from "react";

interface Props {
  thinking: string;
}

export default function ThinkingBlock({ thinking }: Props) {
  const [expanded, setExpanded] = useState(false);

  if (!thinking) return null;

  return (
    <div className="mb-2">
      <button
        onClick={() => setExpanded(!expanded)}
        className="flex items-center gap-1 text-sm text-gray-500 hover:text-gray-700"
      >
        <span className={`transition-transform ${expanded ? "rotate-90" : ""}`}>▶</span>
        <span>推理过程</span>
      </button>
      {expanded && (
        <div className="mt-1 p-3 bg-gray-50 rounded text-sm text-gray-600 whitespace-pre-wrap max-h-60 overflow-y-auto">
          {thinking}
        </div>
      )}
    </div>
  );
}

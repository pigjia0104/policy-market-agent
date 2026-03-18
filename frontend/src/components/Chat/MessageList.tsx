import { useEffect, useRef } from "react";
import { useChatStore } from "../../store";
import ThinkingBlock from "./ThinkingBlock";
import ToolCallCard from "./ToolCallCard";
import ChartBlock from "./ChartBlock";
import TableBlock from "./TableBlock";

export default function MessageList() {
  const messages = useChatStore((s) => s.messages);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  if (messages.length === 0) {
    return (
      <div className="flex-1 flex items-center justify-center text-gray-400">
        <div className="text-center">
          <p className="text-4xl mb-4">📈</p>
          <p className="text-lg">政策市场分析助手</p>
          <p className="text-sm mt-2">输入政策相关问题，获取量化分析和投资建议</p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex-1 overflow-y-auto px-4 py-6 space-y-4">
      {messages.map((msg) => (
        <div
          key={msg.id}
          className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}
        >
          <div
            className={`max-w-[80%] rounded-lg px-4 py-3 ${
              msg.role === "user"
                ? "bg-blue-600 text-white"
                : "bg-white border border-gray-200 text-gray-800"
            }`}
          >
            {msg.role === "assistant" && (
              <>
                <ThinkingBlock thinking={msg.thinking || ""} />
                <ToolCallCard toolCalls={msg.toolCalls || []} />
                <ChartBlock charts={msg.charts || []} />
                <TableBlock tables={msg.tables || []} />
              </>
            )}
            {msg.content && (
              <div className="whitespace-pre-wrap">{msg.content}</div>
            )}
            {msg.role === "assistant" && !msg.content && (
              <div className="text-gray-400 animate-pulse">分析中...</div>
            )}
          </div>
        </div>
      ))}
      <div ref={bottomRef} />
    </div>
  );
}

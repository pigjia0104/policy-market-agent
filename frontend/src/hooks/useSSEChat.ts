import { useCallback, useRef } from "react";
import { useChatStore, type SSEEvent } from "../store";

const API_URL = import.meta.env.VITE_API_URL + "/api/chat";

/**
 * SSE 流式对话 hook。
 *
 * 使用 fetch + ReadableStream 消费后端 SSE，
 * 逐事件更新 Zustand store。
 */
export function useSSEChat() {
  const store = useChatStore();
  const abortRef = useRef<AbortController | null>(null);

  const sendMessage = useCallback(
    async (content: string) => {
      if (store.isStreaming) return;

      // 添加用户消息
      store.addUserMessage(content);
      store.startAssistantMessage();
      store.setStreaming(true);

      // 获取历史（不含刚添加的 assistant 占位）
      const history = useChatStore
        .getState()
        .messages.filter((m) => m.role === "user" || (m.role === "assistant" && m.content))
        .slice(0, -1) // 去掉空的 assistant 占位
        .map((m) => ({ role: m.role, content: m.content }));

      const controller = new AbortController();
      abortRef.current = controller;

      try {
        const resp = await fetch(API_URL, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ message: content, history }),
          signal: controller.signal,
        });

        if (!resp.ok) {
          store.setError(`HTTP ${resp.status}`);
          return;
        }

        const reader = resp.body?.getReader();
        if (!reader) {
          store.setError("无法读取响应流");
          return;
        }

        const decoder = new TextDecoder();
        let buffer = "";

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });

          // 按行解析 SSE
          const lines = buffer.split("\n");
          buffer = lines.pop() || ""; // 最后一行可能不完整

          let dataLine = "";
          for (const line of lines) {
            if (line.startsWith("data:")) {
              dataLine = line.slice(5).trim();
              if (!dataLine) continue;

              try {
                const event: SSEEvent = JSON.parse(dataLine);
                handleEvent(event, store);
              } catch {
                // 跳过无法解析的行
              }
            }
          }
        }
      } catch (err: unknown) {
        if (err instanceof DOMException && err.name === "AbortError") {
          // 用户主动取消
        } else {
          store.setError(err instanceof Error ? err.message : "未知错误");
        }
      } finally {
        store.finishAssistantMessage();
        abortRef.current = null;
      }
    },
    [store]
  );

  const abort = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  return { sendMessage, abort, isStreaming: store.isStreaming };
}

function handleEvent(
  event: SSEEvent,
  store: ReturnType<typeof useChatStore.getState>
) {
  switch (event.type) {
    case "thinking":
      if (event.content) store.appendThinking(event.content);
      break;
    case "tool_call":
      store.addToolCall(event.tool, event.args);
      break;
    case "tool_result":
      store.updateToolResult(event.tool, event.content, event.success);
      break;
    case "text":
      store.appendText(event.delta);
      break;
    case "meta":
      store.setOutputMode(event.output_mode);
      break;
    case "chart":
      store.addChart(event);
      break;
    case "table":
      store.addTable(event);
      break;
    case "done":
      store.finishAssistantMessage();
      break;
    case "error":
      store.setError(event.message);
      break;
  }
}

import { create } from "zustand";

// ── SSE 事件类型 ──────────────────────────────────

export interface ThinkingEvent {
  type: "thinking";
  content: string;
}

export interface ToolCallEvent {
  type: "tool_call";
  tool: string;
  args: Record<string, unknown>;
}

export interface ToolResultEvent {
  type: "tool_result";
  tool: string;
  content: string;
  success: boolean;
}

export interface TextEvent {
  type: "text";
  delta: string;
}

export interface MetaEvent {
  type: "meta";
  output_mode: "conclusion" | "report" | "asking";
}

export interface ChartEvent {
  type: "chart";
  chartType: "kline" | "bar" | "line";
  data: unknown;
}

export interface TableEvent {
  type: "table";
  columns: string[];
  rows: unknown[][];
}

export interface DoneEvent {
  type: "done";
  message_id: string;
  full_text: string;
}

export interface ErrorEvent {
  type: "error";
  message: string;
}

export type SSEEvent =
  | ThinkingEvent
  | ToolCallEvent
  | ToolResultEvent
  | TextEvent
  | MetaEvent
  | ChartEvent
  | TableEvent
  | DoneEvent
  | ErrorEvent;

// ── 消息模型 ──────────────────────────────────────

export interface ToolCall {
  tool: string;
  args: Record<string, unknown>;
  result?: string;
  success?: boolean;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  thinking?: string;
  toolCalls?: ToolCall[];
  charts?: ChartEvent[];
  tables?: TableEvent[];
  outputMode?: string;
}

// ── Store ─────────────────────────────────────────

interface ChatState {
  messages: ChatMessage[];
  isStreaming: boolean;

  addUserMessage: (content: string) => void;
  startAssistantMessage: () => void;
  appendThinking: (text: string) => void;
  addToolCall: (tool: string, args: Record<string, unknown>) => void;
  updateToolResult: (tool: string, result: string, success: boolean) => void;
  appendText: (delta: string) => void;
  addChart: (event: ChartEvent) => void;
  addTable: (event: TableEvent) => void;
  setOutputMode: (mode: string) => void;
  finishAssistantMessage: () => void;
  setError: (message: string) => void;
  setStreaming: (v: boolean) => void;
  getHistory: () => { role: string; content: string }[];
}

let msgCounter = 0;
const nextId = () => `msg-${++msgCounter}`;

const updateLast = (
  messages: ChatMessage[],
  updater: (msg: ChatMessage) => Partial<ChatMessage>
): ChatMessage[] => {
  if (messages.length === 0) return messages;
  const last = messages[messages.length - 1];
  return [...messages.slice(0, -1), { ...last, ...updater(last) }];
};

export const useChatStore = create<ChatState>((set, get) => ({
  messages: [],
  isStreaming: false,

  addUserMessage: (content) =>
    set((s) => ({
      messages: [...s.messages, { id: nextId(), role: "user", content }],
    })),

  startAssistantMessage: () =>
    set((s) => ({
      messages: [
        ...s.messages,
        {
          id: nextId(),
          role: "assistant",
          content: "",
          thinking: "",
          toolCalls: [],
          charts: [],
          tables: [],
        },
      ],
    })),

  appendThinking: (text) =>
    set((s) => ({
      messages: updateLast(s.messages, (m) => ({
        thinking: (m.thinking || "") + text,
      })),
    })),

  addToolCall: (tool, args) =>
    set((s) => ({
      messages: updateLast(s.messages, (m) => ({
        toolCalls: [...(m.toolCalls || []), { tool, args }],
      })),
    })),

  updateToolResult: (tool, result, success) =>
    set((s) => ({
      messages: updateLast(s.messages, (m) => {
        const calls = [...(m.toolCalls || [])];
        for (let i = calls.length - 1; i >= 0; i--) {
          if (calls[i].tool === tool && calls[i].result === undefined) {
            calls[i] = { ...calls[i], result, success };
            break;
          }
        }
        return { toolCalls: calls };
      }),
    })),

  appendText: (delta) =>
    set((s) => ({
      messages: updateLast(s.messages, (m) => ({
        content: m.content + delta,
      })),
    })),

  addChart: (event) =>
    set((s) => ({
      messages: updateLast(s.messages, (m) => ({
        charts: [...(m.charts || []), event],
      })),
    })),

  addTable: (event) =>
    set((s) => ({
      messages: updateLast(s.messages, (m) => ({
        tables: [...(m.tables || []), event],
      })),
    })),

  setOutputMode: (mode) =>
    set((s) => ({
      messages: updateLast(s.messages, () => ({ outputMode: mode })),
    })),

  finishAssistantMessage: () => set({ isStreaming: false }),

  setError: (message) =>
    set((s) => ({
      isStreaming: false,
      messages: updateLast(s.messages, (m) => ({
        content: m.content || `错误：${message}`,
      })),
    })),

  setStreaming: (v) => set({ isStreaming: v }),

  getHistory: () => {
    const msgs = get().messages;
    return msgs
      .filter((m) => m.content.trim() !== "")
      .map((m) => ({ role: m.role, content: m.content }));
  },
}));

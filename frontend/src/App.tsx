import MessageList from "./components/Chat/MessageList";
import ChatInput from "./components/Chat/ChatInput";
import { useSSEChat } from "./hooks/useSSEChat";

function App() {
  const { sendMessage, isStreaming } = useSSEChat();

  return (
    <div className="h-screen flex flex-col bg-gray-50">
      {/* 顶栏 */}
      <header className="flex items-center px-6 py-3 bg-white border-b border-gray-200 shadow-sm">
        <h1 className="text-lg font-semibold text-gray-800">📈 政策市场分析助手</h1>
      </header>

      {/* 消息列表 */}
      <MessageList />

      {/* 输入框 */}
      <ChatInput onSend={sendMessage} disabled={isStreaming} />
    </div>
  );
}

export default App;

import { SidecarGate } from './components/SidecarGate'
import { ChatApp } from './components/ChatApp'
import { useAgentStore } from './stores/agentStore'

export default function App() {
  return (
    /* .app 两行 grid（layout.css）：行1 = 窗口 chrome 顶条（Task 12 前
       空壳占位，drag 区已生效），行2 = gate/shell3。WindowChrome 挂
       gate 外层（spec §2.2）：sidecar 引导期也保有顶条与拖拽区 */
    <div className="app">
      <div className="window-chrome" />
      <SidecarGate>
        {(port) => <ChatApp store={useAgentStore} port={port} />}
      </SidecarGate>
    </div>
  )
}

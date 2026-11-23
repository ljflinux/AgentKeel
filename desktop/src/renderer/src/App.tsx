import { SidecarGate } from './components/SidecarGate'

export default function App() {
  return (
    <SidecarGate>
      {(port) => <div className="app">AgentKeel :{port}（对话 UI 于下一 chunk 接入）</div>}
    </SidecarGate>
  )
}

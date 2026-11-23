import { SidecarGate } from './components/SidecarGate'
import { ChatApp } from './components/ChatApp'
import { useAgentStore } from './stores/agentStore'

export default function App() {
  return (
    <SidecarGate>
      {(port) => <ChatApp store={useAgentStore} port={port} />}
    </SidecarGate>
  )
}

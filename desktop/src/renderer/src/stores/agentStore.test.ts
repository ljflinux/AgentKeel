import { beforeEach, describe, expect, it } from 'vitest'
import { createAgentStore } from './agentStore'
import { useUiStore } from './uiStore'

describe('agentStore', () => {
  it('初始态：timeline 空、busy false、needsRefresh false、选择器空表', () => {
    const s = createAgentStore().getState()
    expect(s.timeline).toEqual([])
    expect(s.busy).toBe(false)
    expect(s.needsRefresh).toBe(false)
    expect(s.selectorLists).toEqual({ routeModes: [], availableProfiles: [] })
    expect(s.pendingApproval).toBeNull()
  })
})

describe('uiStore', () => {
  // useUiStore 是模块级单例（与 createAgentStore 工厂不同）——用例间
  // 手动复位防串染：上一用例残留会把去重断言搞成假红
  beforeEach(() => {
    useUiStore.setState({
      draft: '',
      attachments: [],
      routeMode: '',
      profile: '',
      followBottom: true,
      sendError: ''
    })
  })

  it('setDraft / setRouteMode / setProfile 原样写入', () => {
    useUiStore.getState().setDraft('你好')
    useUiStore.getState().setRouteMode('plan')
    useUiStore.getState().setProfile('glm')
    expect(useUiStore.getState().draft).toBe('你好')
    expect(useUiStore.getState().routeMode).toBe('plan')
    expect(useUiStore.getState().profile).toBe('glm')
  })

  it('addAttachments 去重并取 basename（正反斜杠都切）', () => {
    useUiStore.getState().addAttachments(['D:\\a\\b.py'])
    useUiStore.getState().addAttachments(['D:\\a\\b.py', '/tmp/note.md'])
    const att = useUiStore.getState().attachments
    expect(att).toHaveLength(2)
    expect(att[0]).toEqual({ path: 'D:\\a\\b.py', name: 'b.py' })
    expect(att[1]).toEqual({ path: '/tmp/note.md', name: 'note.md' })
  })

  it('removeAttachment 按路径删', () => {
    useUiStore.getState().addAttachments(['D:\\a\\b.py'])
    useUiStore.getState().removeAttachment('D:\\a\\b.py')
    expect(useUiStore.getState().attachments).toEqual([])
  })
})

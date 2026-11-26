import { useEffect, useState } from 'react'
import { FileText, Globe, Plug, Plus, Search } from 'lucide-react'

/** 技能与连接器页（spec §3.3 静态壳）：两 tab、Esc/返回回 chat。
 *  不落盘、不依赖任何 store——唯一出口 onBack（零耦合） */
const SKILLS = [
  { name: '网页阅读', tag: '已内置', icon: Globe, tone: 'ok',
    desc: '抓取并解析网页正文（占位文案，后续批次接入真实技能）' },
  { name: '文档解析', tag: '规划中', icon: FileText, tone: 'ok',
    desc: 'PDF/Word 等格式转文本（占位文案）' },
  { name: '代码检索', tag: '规划中', icon: Search, tone: 'ok',
    desc: '工作区内语义搜索（占位文案）' }
]

export function SkillsPage({ onBack }: { onBack: () => void }) {
  const [tab, setTab] = useState<'skills' | 'connectors'>('skills')
  useEffect(() => {
    const onKey = (e: KeyboardEvent): void => {
      if (e.key === 'Escape') onBack()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onBack])
  return (
    <div className="skills-page" data-testid="skills-page">
      <div className="skills-head">
        <button className="back" onClick={onBack}>← 返回对话</button>
        <h2>技能与连接器</h2>
      </div>
      <div className="skills-tabs" role="tablist">
        <button
          role="tab" aria-selected={tab === 'skills'}
          className={tab === 'skills' ? 'tab active' : 'tab'}
          onClick={() => setTab('skills')}
        >
          技能 Skill
        </button>
        <button
          role="tab" aria-selected={tab === 'connectors'}
          className={tab === 'connectors' ? 'tab active' : 'tab'}
          onClick={() => setTab('connectors')}
        >
          连接器
        </button>
      </div>
      {tab === 'skills' ? (
        <div className="skills-grid">
          {SKILLS.map((s) => (
            <div className="skill-card" key={s.name}>
              <span className={`skill-icon ${s.tone}`} aria-hidden>
                <s.icon size={24} strokeWidth={1.75} />
              </span>
              <div className="skill-main">
                <div className="skill-name">
                  {s.name}
                  <span className="skill-tag">{s.tag}</span>
                </div>
                <div className="skill-desc">{s.desc}</div>
              </div>
              <button className="skill-add" aria-label="添加">
                <Plus size={18} strokeWidth={1.75} />
              </button>
            </div>
          ))}
        </div>
      ) : (
        <div className="skill-card" data-testid="connectors-empty">
          <span className="skill-icon warn" aria-hidden>
            <Plug size={24} strokeWidth={1.75} />
          </span>
          <div className="skill-main">
            <div className="skill-name">暂无连接器</div>
            <div className="skill-desc">后续批次接入</div>
          </div>
        </div>
      )}
    </div>
  )
}

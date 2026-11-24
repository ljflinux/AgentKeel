# Desktop M2 Batch (UI 骨架批) Implementation Plan

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** AgentKeel PC Client 从单会话功能脊柱升级为 WorkBuddy 同构三栏骨架：多会话（SessionStore 单通道 + 落盘持久化）、右侧面板（文件活动/文件树/应用内预览）、气泡化，并顺车收口令牌认证、will-navigate file:、WebConfirm 锁等安全/挂账义务。

**Architecture:** 后端把 `AppState` 拆为 SessionRecord × N（新模块 `session_store.py`，dict 持有 + 磁盘镜像）与 turn 通道单份（busy/cancel/pending_confirm 留在进程级 AppState）；16 事件信封 additive 加 `session_id`；渲染端新增 sessions 切片 store + applyEvent 跨会话过滤 + 卡片视图缓存（timeline+tools+plan 整组捆缓存防串线）；主进程 crypto 生成 token 经 env 注入 sidecar，鉴权中间件 + preload IPC 下发。

**Tech Stack:** Python/FastAPI（现有）、Electron + React 19 + TypeScript + Zustand、vitest + @testing-library/react、Playwright Electron。

**Spec:** `docs/superpowers/specs/2026-11-23-desktop-m2-ui-skeleton-design.md`（评审 Approved，5c3e655）

---

## 全局纪律（每个任务都适用）

- **红态先行**：新测试先写、先跑 FAIL 再实现转绿
- **fixture 假值**：`sk-fake-dummy` 同款；绝不读 `.env` 原文、绝不打印 key/base_url/token 值（token 测试用自造值如 `"t" * 64`，断言用 boolean/长度，不 echo）
- **commit**：message 英文，两段 `-m`，尾行 `Co-Authored-By: Claude <noreply@anthropic.com>`；显式 `git add` 文件清单，禁 `git add -A`
- **Python 命令**：一律 `PYTHONUTF8=1` 前缀；Windows bash 环境
- **现有测试零破坏**：后端任务收尾跑 `PYTHONUTF8=1 python -m pytest tests/ -q`（全套 ≥385 绿）；渲染端任务收尾跑 `cd desktop && pnpm test`（vitest ≥80 绿）+ `pnpm typecheck`
- **webapp/CLI 零改动红线**（spec §4.4）：任何后端改动后，`PYTHONUTF8=1 python -m pytest tests/test_v18_web_offline.py tests/test_v18_desktop_api.py -q` 必须绿——它们是无参调用形态的回归哨兵
- WorkBuddy-UI/、.tmp/、scratch 文件永不入库
- **事件载荷事实**（spec §5.4 已钉）：tool_call_started / finished 由内核 `react.py:287/312` 发射，**载荷不同构**——started `{call_index, name, arguments}`（模型原始入参口径），finished `{call_index, name, ok, duration_ms, result}`（**无 arguments**，路径要按 call_index 从 started 帧接力）；`write_file` arguments 为 `{path, content}`（tools.py:535-553），是唯一带路径参数的变更类工具——**WRITE_TOOLS = {"write_file"}**（bash 无路径参数不可归档，不记）
- **审批载荷事实**：approval_requested data = `{req_id, name, arguments, diff_preview, description}`（webserver.py WebConfirm._begin），write_file 的 diff_preview 是 unified diff（tools.py approval_preview:875+）

---

## Chunk 1: 设计基准 + 会话核心（后端先行）

### Task 1: 设计基准提炼（tokens.css + 基准记录）

spec §10：M2 首个任务。从 WorkBuddy-UI/ 六张截图提炼配色/字体层级/间距/圆角，落 CSS 变量；本任务无测试（纯样式资产），验收 = 文件存在 + 现有 vitest/typecheck 不红。

**Files:**
- Create: `desktop/src/renderer/src/tokens.css`
- Create: `docs/superpowers/specs/2026-11-24-desktop-design-baseline.md`（基准记录，短文档）
- Modify: `desktop/src/renderer/src/main.tsx`（import tokens.css，排在 styles.css 之前）

- [ ] **Step 1: 读六张截图，提炼 token**

用 Read 工具逐张读 `WorkBuddy-UI/` 下六张截图（glob `WorkBuddy-UI/*.png` 等），按主页面截图归纳：背景三层色（页面底/卡片底/悬浮底）、前景两级（正文/次要文字）、强调色、语义色（成功/警告/危险）、字号三级（标题/正文/辅助）、间距基数（4 的倍数）、圆角两档（气泡/卡片）、边框色。**保真度口径（spec §10）：结构对齐、风格借鉴，非像素复刻。**

- [ ] **Step 2: 写 tokens.css**

```css
/* 设计基准 tokens（spec §10：M2 首任务提炼；M3 精装一律消费本文件，
   不得散写魔法值。基准来源 WorkBuddy-UI/ 截图，记录见
   docs/superpowers/specs/2026-11-24-desktop-design-baseline.md） */
:root {
  /* 色板：背景三层 */
  --bg-page: #101418;
  --bg-card: #1a2129;
  --bg-raised: #232b33;
  /* 前景两级 */
  --fg-primary: #d7dde3;
  --fg-secondary: #7a828a;
  /* 强调与语义 */
  --accent: #4da3ff;
  --ok: #57b26a;
  --warn: #e2b93b;
  --bad: #e26d5a;
  --border: #2b3540;
  /* 字体层级 */
  --font-size-lg: 16px;
  --font-size-md: 14px;
  --font-size-sm: 12px;
  /* 间距基数（4 的倍数） */
  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-6: 24px;
  /* 圆角两档 */
  --radius-bubble: 12px;
  --radius-card: 8px;
  /* 布局基准（spec §5.1 已定） */
  --width-session-list: 240px;
  --width-right-panel: 300px;
}
```

（以上值是现有 styles.css `:root` 的整理起点——实现者对照截图微调色值，但**变量名钉死**：M2 后续任务与 M3 按这些名字消费。）

- [ ] **Step 3: 写基准记录文档**

`docs/superpowers/specs/2026-11-24-desktop-design-baseline.md`：每张截图一行（文件名 + 它定夺了哪些 token + 明显差异点）；保真度口径一段（照抄 spec §10 末段）；M3 待对表清单（精装修时逐截图再对表一轮）。

- [ ] **Step 4: main.tsx 引入 + 现有样式消费变量**

`main.tsx` import 顺序：`import './tokens.css'` 在 `import './styles.css'` 之前。同时把 `styles.css` 的 `:root` 硬编码值替换为 `var(--token)` 引用（值不变，纯替换）——验证 CSS 变量链路通。现有 `:root` 八个变量到新 token 的映射（一一对应，机械替换）：

| styles.css 现名 | tokens.css 新名 |
|---|---|
| `--bg` | `--bg-page` |
| `--fg` | `--fg-primary` |
| `--dim` | `--fg-secondary` |
| `--card` | `--bg-card` |
| `--accent` / `--ok` / `--warn` / `--bad` | 同名不变 |
| 其余字号/圆角字面量 | 归入 `--font-size-*` / `--radius-*` 对应档位 |

注：styles.css `:root` 里**没有** `--border`——`#2b3540`（`.badge` 边框）与 `#232b33`（`.titlebar` 分隔线）只以内联字面量出现（styles.css :13/:10）。这两处随本步一并换成 token 同值引用：`#2b3540` → `var(--border)`、`#232b33` → `var(--bg-raised)`（Step 2 tokens.css 钉死的值即取自这两个字面量）。其余字面量（用户气泡 `#1d2833`、代码块底 `#0c1116`）本步不动，M3 对表时再定档。

- [ ] **Step 5: 回归 + 提交**

Run: `cd desktop && pnpm test && pnpm typecheck`
Expected: 全绿（样式资产不影响逻辑测试）

```bash
git add desktop/src/renderer/src/tokens.css desktop/src/renderer/src/main.tsx desktop/src/renderer/src/styles.css docs/superpowers/specs/2026-11-24-desktop-design-baseline.md
git commit -m "feat(m2): design tokens extracted from WorkBuddy reference shots" -m "spec section 10 first task: tokens.css with pinned variable names (palette/type/spacing/radius/layout), baseline record doc, styles.css consumes variables.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 2: session_store.py——SessionRecord + 原子落盘

spec §3.1/§3.2。新模块，webserver.py 之外（单一职责：档案模型 + 磁盘镜像；运行时装配留 webserver）。磁盘是镜像、进程内 store 是单一事实源。

**Files:**
- Create: `session_store.py`
- Test: `tests/test_v20_m2_sessions.py`（新文件，本任务建骨架 + Task 2 用例）

- [ ] **Step 1: 创建测试文件骨架（红态）**

`tests/test_v20_m2_sessions.py` 新建。文件头隔离纪律参照 `test_v18_web_offline.py`（本任务只测 session_store 纯逻辑，不需要 web fixture——不碰 provider/全局，只需 tmp_path）：

```python
"""v0.20 M2 批会话核心测试（SessionStore 持久化 + 端点矩阵 + 兼容回归）。

对应 spec docs/superpowers/specs/2026-11-23-desktop-m2-ui-skeleton-design.md
§3/§4/§6。SessionStore 纯逻辑用例不碰 provider/模块级全局，只需 tmp_path；
端点矩阵用例（Task 3 起）需要 web fixture 时参照 test_v18_web_offline.py
的隔离纪律复制其 save/restore 结构。

运行：PYTHONUTF8=1 python -m pytest tests/test_v20_m2_sessions.py -v
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import session_store
from session_store import SessionRecord, SessionStore


def test_roundtrip(tmp_path):
    """to_disk/from_disk 往返一致（spec §3.1 末行：各字段含 file_activity
    均与落盘 JSON 一致）。"""
    store = SessionStore(tmp_path)
    rec = store.create()
    rec.title = "测试会话标题"
    rec.history = [{"role": "user", "content": "你好"},
                   {"role": "assistant", "content": "在"}]
    rec.cum_prompt = 12
    rec.cum_completion = 34
    rec.file_activity = [{"ts": "2026-01-01T00:00:00Z", "name": "write_file",
                          "path": "a.txt", "ok": True, "diff_preview": "--- a"}]
    store.save(rec)

    store2 = SessionStore(tmp_path)
    corrupt = store2.load_all()
    assert corrupt == []
    assert len(store2.records) == 1
    back = store2.records[rec.session_id]
    assert back.title == "测试会话标题"
    assert back.history == rec.history
    assert back.cum_prompt == 12 and back.cum_completion == 34
    assert back.file_activity == rec.file_activity
    assert back.created_at == rec.created_at


def test_atomic_write_no_tmp_left_and_survives_kill(tmp_path):
    """原子写（spec §3.2）：唯一 tmp 名 + os.replace；写后无 *.tmp 残留。"""
    store = SessionStore(tmp_path)
    rec = store.create()
    store.save(rec)
    assert list(tmp_path.rglob("*.tmp")) == []
    assert (tmp_path / ".agentkeel" / "sessions" / f"{rec.session_id}.json").exists()


def test_load_all_cleans_tmp_and_skips_corrupt(tmp_path, capsys):
    """启动加载（spec §3.2）：残留 *.tmp 清扫；损坏单文件跳过 + stderr
    警告，不炸启动（返回值供断言，警告打 stderr）。"""
    good = SessionStore(tmp_path)
    r1 = good.create()
    good.save(r1)
    sdir = tmp_path / ".agentkeel" / "sessions"
    (sdir / "stale.uuid1234.tmp").write_text("{}" * 100, encoding="utf-8")
    (sdir / "badfile.json").write_text("{not json", encoding="utf-8")

    store = SessionStore(tmp_path)
    corrupt = store.load_all()
    assert corrupt == ["badfile.json"]
    assert r1.session_id in store.records
    assert list(sdir.glob("*.tmp")) == []          # 清扫生效
    err = capsys.readouterr().err
    assert "badfile.json" in err and "损坏" in err


def test_load_all_missing_dir_returns_empty(tmp_path):
    store = SessionStore(tmp_path / "nonexistent")
    assert store.load_all() == []
    assert store.records == {}


def test_latest_orders_by_updated_at(tmp_path):
    store = SessionStore(tmp_path)
    a = store.create(); b = store.create()
    b.updated_at = "2099-01-01T00:00:00.000Z"      # 人为推新
    a.updated_at = "2001-01-01T00:00:00.000Z"
    assert store.latest() is b


def test_delete_removes_record_and_file(tmp_path):
    store = SessionStore(tmp_path)
    rec = store.create()
    store.save(rec)
    f = tmp_path / ".agentkeel" / "sessions" / f"{rec.session_id}.json"
    assert f.exists()
    store.delete(rec.session_id)
    assert rec.session_id not in store.records
    assert not f.exists()


def test_title_defaults_and_create_persists(tmp_path):
    store = SessionStore(tmp_path)
    rec = store.create()
    assert rec.title == "新会话"                    # spec §4.2 空会话显示
    assert (tmp_path / ".agentkeel" / "sessions" /
            f"{rec.session_id}.json").exists()      # create 即落盘
```

- [ ] **Step 2: 跑测试确认 FAIL**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v20_m2_sessions.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'session_store'`

- [ ] **Step 3: 实现 session_store.py**

```python
"""会话档案与落盘持久化（M2 spec §3.1/§3.2）。

SessionRecord = 每会话一份的可持久化档案；SessionStore = 进程内单一
事实源（records dict + 落盘镜像）。磁盘是镜像——写入时机钉死在
turn 收尾 / 切换 / 新建 / 删除（spec §3.2），其余时刻不写盘。

原子写（Windows 主场钉死）：唯一 tmp 名（同目录 + uuid 后缀）+ os.replace
——Windows 上 os.rename 目标存在即抛 FileExistsError，必须用 replace。
双线程交错（turn 收尾 worker 线程 vs 切换/新建/删除端点线程）下唯一
tmp 名使双写互不踩档，最后 replace 者胜（整档快照语义，无需文件锁）。
"""
import json
import os
import sys
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1
MAX_FILE_ACTIVITY = 100          # spec §5.4：append-only，超出丢最旧


def now_iso() -> str:
    """UTC ISO 毫秒（updated_at 字典序 = 时间序，latest() 依赖）。公开名：
    webserver 落盘时间戳跨模块复用，不从本模块取私名。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


@dataclass
class SessionRecord:
    """每会话档案（spec §3.1 左列）。**不含任何 turn 通道字段**——
    busy/cancel/pending_confirm 是进程级单份（spec §3.1 右列），复制进来
    就是并发感染点；review 红线。"""
    session_id: str
    title: str = "新会话"
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)
    history: list = field(default_factory=list)
    cum_prompt: int = 0
    cum_completion: int = 0
    file_activity: list = field(default_factory=list)

    def to_disk(self) -> dict:
        return {"version": SCHEMA_VERSION,
                "session_id": self.session_id, "title": self.title,
                "created_at": self.created_at, "updated_at": self.updated_at,
                "history": self.history,
                "cum_prompt": self.cum_prompt,
                "cum_completion": self.cum_completion,
                "file_activity": self.file_activity}

    @classmethod
    def from_disk(cls, d: dict) -> "SessionRecord":
        # 容错读取：缺键走默认（版本演进只增不删的前提取）；version 不符
        # 不炸——镜像语义下旧档照读，写入时以当前 SCHEMA_VERSION 覆写
        return cls(session_id=str(d["session_id"]),
                   title=str(d.get("title", "新会话")),
                   created_at=str(d.get("created_at") or now_iso()),
                   updated_at=str(d.get("updated_at") or now_iso()),
                   history=list(d.get("history") or []),
                   cum_prompt=int(d.get("cum_prompt") or 0),
                   cum_completion=int(d.get("cum_completion") or 0),
                   file_activity=list(d.get("file_activity") or []))

    def record_activity(self, entry: dict) -> None:
        """append-only 文件活动，超出上限丢最旧（spec §5.4）。"""
        self.file_activity.append(entry)
        if len(self.file_activity) > MAX_FILE_ACTIVITY:
            del self.file_activity[:len(self.file_activity) - MAX_FILE_ACTIVITY]


class SessionStore:
    def __init__(self, workspace: Path):
        self.dir = Path(workspace) / ".agentkeel" / "sessions"
        self.records: dict[str, SessionRecord] = {}

    def load_all(self) -> list[str]:
        """启动加载：损坏单文件跳过 + stderr 警告，不炸启动；顺手清扫
        残留 *.tmp（原子写中断产物）。返回损坏文件名清单（供测试断言）。"""
        if not self.dir.exists():
            return []
        for p in self.dir.glob("*.tmp"):
            try:
                p.unlink()
            except OSError:
                pass                      # 清扫尽力而为，不因它炸启动
        corrupt: list[str] = []
        for p in sorted(self.dir.glob("*.json")):
            try:
                rec = SessionRecord.from_disk(
                    json.loads(p.read_text(encoding="utf-8")))
                self.records[rec.session_id] = rec
            except Exception as e:
                corrupt.append(p.name)
                print(f"[警告] 会话档 {p.name} 损坏已跳过（{e}）",
                      file=sys.stderr)
        return corrupt

    def create(self, title: str = "新会话") -> SessionRecord:
        rec = SessionRecord(session_id=uuid.uuid4().hex[:8], title=title)
        self.records[rec.session_id] = rec
        self.save(rec)                    # create 即落盘（写入时机：新建）
        return rec

    def save(self, rec: SessionRecord) -> None:
        """原子落盘（唯一 tmp 名 + os.replace，见模块 docstring）。"""
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.dir / f"{rec.session_id}.{uuid.uuid4().hex[:8]}.tmp"
        tmp.write_text(json.dumps(rec.to_disk(), ensure_ascii=False),
                       encoding="utf-8")
        os.replace(tmp, self.dir / f"{rec.session_id}.json")

    def delete(self, sid: str) -> None:
        """删内存档案 + 删落盘文件（spec §3.2 写入时机：删除）。文件已
        不存在不算错（幂等）。"""
        self.records.pop(sid, None)
        f = self.dir / f"{sid}.json"
        try:
            f.unlink()
        except FileNotFoundError:
            pass

    def latest(self) -> SessionRecord | None:
        """updated_at 最新者（启动恢复活跃会话的依据，spec §3.2）。"""
        if not self.records:
            return None
        return max(self.records.values(), key=lambda r: r.updated_at)

    def touch(self, rec: SessionRecord) -> None:
        rec.updated_at = now_iso()
```

- [ ] **Step 4: 跑测试确认 PASS**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v20_m2_sessions.py -v`
Expected: 7 passed

- [ ] **Step 5: 全量回归 + 提交**

Run: `PYTHONUTF8=1 python -m pytest tests/ -q`
Expected: ≥392 passed（385 + 新 7），零失败

```bash
git add session_store.py tests/test_v20_m2_sessions.py
git commit -m "feat(m2): session store with atomic disk persistence" -m "SessionRecord per-session durable archive + SessionStore (in-process source of truth, disk as mirror). Atomic write: unique tmp name with uuid suffix + os.replace (Windows FileExistsError), startup tmp cleanup, corrupt-file skip with stderr warning. Turn-channel fields deliberately excluded from the record.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 3: webserver.py 会话化重构（AppState 拆两半 + 信封 session_id + 归属路由）

spec §3.1/§3.3/§4.1（state/turn 两行）/§4.2。本任务是全批风险最高的一步——**向后兼容是红线**：改完 `test_v18_web_offline.py` + `test_v18_desktop_api.py` 必须原样全绿（它们是无参调用形态的哨兵）。

**Files:**
- Modify: `webserver.py`（AppState/build_state/_worker/create_app 的 api_state/api_turn）
- Test: `tests/test_v20_m2_sessions.py`（追加）
- Test: `tests/test_v18_web_offline.py` / `tests/test_v18_desktop_api.py`（仅文件末尾各追加 autouse 隔离 fixture，既有用例零改动）

**设计要点（实现者必读）：**

1. `AppState` 保留 turn 通道字段（busy/busy_lock/cancel_flag/pending_confirm/current_emit **平铺在 AppState 上**）——AppState 本身就是进程级单份对象，它承载通道字段即「TurnChannel 单份」语义；**绝不可**把这些字段搬进 SessionRecord。新增 `owner_session_id` 标注当前 turn 归属。
2. 旧测试读 `state.history`/`state.session_id`/`state.cum_*`——用 **@property 兼容面**委托到活跃会话档案，测试零改动；`_worker` 内部写 `rec.history`（捕获的 owner 档案引用），不走兼容面。
3. emit 闭包注入 `session_id`（与 turn_id 同法，spec §3.3）；file_activity 在 emit 内从 write_file 的 tool_call_finished 推导（WRITE_TOOLS = {"write_file"}）。**finished 载荷不带 arguments**（react.py:312-318 实测只带 call_index/name/ok/duration_ms/result）——路径按 call_index 从 tool_call_started 载荷接力（started 载荷 react.py:287-289 含原始 arguments；工具面路径键统一为 `"path"`，tools.py write_file/read_file schema required 均钉此键，spec §5.4「计划期钉死不猜」即钉此）。diff_preview 从 approval_requested 暂存。
4. api_turn 准入时在 busy_lock 内**重绑 subagent.set_context 的 session_id**（spec §4.2 turn 归属的内核侧表达：否则切换后新 turn 的 subagent 档案仍标启动时会话 id）。

- [ ] **Step 1: 追加红态测试**

`tests/test_v20_m2_sessions.py` 追加。**隔离前置（重要）**：`build_state` 尾部将按 `AGENT_WORKSPACE` 解析会话落盘根（Step 3(d) 实现），而机器 `.env` 可能把它指向真实工作区（含历史会话档——哨兵读到外来 history 即假红，且测试产生的档不得写进真实目录）。本任务同时给 `tests/test_v18_web_offline.py` 与 `tests/test_v18_desktop_api.py` **文件末尾各追加**一个 autouse fixture（追加节，不动既有用例任何一行）：

```python
# ── M2 批追加：会话落盘隔离（autouse，作用于本文件全部用例）────────
@pytest.fixture(autouse=True)
def _isolated_agent_workspace(tmp_path, monkeypatch):
    """M2 起 build_state 尾部按 AGENT_WORKSPACE 解析会话落盘根。机器 .env
    可能把它指向真实工作区（含历史会话档），哨兵用例读到外来 history
    即假红；且测试产生的会话档不得写进真实目录。monkeypatch.setenv 先于
    fixture 内 build_state 执行，load_dotenv(override=False) 不会覆盖。"""
    monkeypatch.setenv("AGENT_WORKSPACE", str(tmp_path))
```

新文件追加块（import 区补齐 + fixture + helper + 用例；fixture/helper 复制 test_v18_web_offline.py 实证形态——`_restore` 全部 save/restore 与 try/yield/except 结构逐行保留，`_collect_events`/`_wait_subscribed` 同款）：

```python
# ── Task 3：AppState 重构 + 信封 session_id + 归属路由 ──────────────
import threading
import time

import compaction
import console
import provider
import subagent
import tools
import webserver

fastapi = pytest.importorskip("fastapi")     # 先挡 fastapi 缺失，再 import webserver
from fastapi.testclient import TestClient


@pytest.fixture()
def web(monkeypatch, tmp_path):
    """装配好的 AppState + TestClient（不含 uvicorn）。test_v18_web_offline
    同款隔离纪律，另 AGENT_WORKSPACE 指向 tmp_path（会话落盘隔离）。
    yield 三元组 (state, client, tmp_path)。"""
    import mcp, extensions, commands
    monkeypatch.setattr(mcp, "load_tools", lambda: [])
    monkeypatch.setattr(extensions, "load_all", lambda **k: None)
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("LLM_MODEL", "fake")
    # 置空而非 delenv（v18 同款注释）：init_profiles 内部 load_dotenv(override=False)，
    # delenv 后 .env 的 LLM_PROFILES 被灌回走多档案路径；setenv("") 顶得住
    monkeypatch.setenv("LLM_PROFILES", "")
    monkeypatch.setenv("AGENT_WORKSPACE", str(tmp_path))   # 会话落盘隔离（M2）
    saved_confirm = tools._interactive_confirm
    saved_override = tools._approve_override
    saved_hk = (compaction._hk_client, compaction._hk_cfg)
    saved_profiles = (provider._PROFILES, provider._CURRENT)
    saved_ctx = (subagent._client, subagent._cfg,
                 subagent._max_iterations, subagent._session_id)

    def _restore():
        """全部手工还原收拢一处：setup 段抛异常也要跑（v18 同款）。"""
        console.set_spinner_enabled(True)
        tools.set_interactive_confirm(saved_confirm)
        tools._approve_override = saved_override
        assert (tools._interactive_confirm is None
                and tools._approve_override is None)
        compaction._hk_client, compaction._hk_cfg = saved_hk
        provider._PROFILES, provider._CURRENT = saved_profiles
        subagent._client, subagent._cfg, subagent._max_iterations, subagent._session_id = saved_ctx

    try:
        state = webserver.build_state()
        assert provider.current_profile() == "default"   # 隔离保证自我执法
        app = webserver.create_app(state)
        client = TestClient(app)
    except BaseException:
        _restore()
        raise
    yield state, client, tmp_path
    _restore()


def _wait_subscribed(state, timeout=5.0):
    """确定性等 SSE 订阅注册（bus._subscribers 非空），替代 sleep 猜测。"""
    deadline = time.time() + timeout
    while not state.bus._subscribers and time.time() < deadline:
        time.sleep(0.01)


def _collect_events(client, state, headers=None):
    """后台线程 GET /api/events 全量缓冲（TestClient 传输层本来就缓冲）；
    主线程确定性等订阅注册，返回 (got 列表, 线程)。用法：触发完事件后
    主线程对 state.bus._subscribers 逐个 close() 哨兵收尾，再 t.join(5.0)
    后解析 got（v18 同款形态）。"""
    got = []
    def run():
        r = client.get("/api/events", headers=headers)
        for line in r.text.split("\n"):
            if line.startswith("data: "):
                got.append(json.loads(line[len("data: "):]))
    t = threading.Thread(target=run, daemon=True)
    t.start()
    _wait_subscribed(state)
    return got, t


def _wait_turn_over(state):
    """确定性等 worker 收尾（busy 回 False = 事件已全部入队，v18 同款）。"""
    deadline = time.time() + 2
    while state.busy and time.time() < deadline:
        time.sleep(0.02)
    assert state.busy is False


def test_state_project_session_id_and_active(web):
    state, client, _tmp = web
    r = client.get("/api/state")
    assert r.status_code == 200
    body = r.json()
    assert body["session_id"] == state.active_id          # 十键：+session_id
    assert body["busy"] is False
    assert body["file_activity"] == []                    # +file_activity
    assert "history" in body                              # 原九键全保留


def test_envelope_injects_session_id(web, monkeypatch):
    """16 事件信封统一带 session_id（spec §3.3，与 turn_id 同法）。"""
    state, client, _tmp = web
    def fake_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                      emitter=None, cancel_check=None, on_fail=None, **kwargs):
        emitter("message_delta", {"text": "你"})
        emitter("message_done", {"text": "你好"})
        return "你好", hist
    monkeypatch.setattr(webserver.kernel, "run_turn", fake_run_turn)
    got, t = _collect_events(client, state)
    r = client.post("/api/turn", json={"message": "你好"})
    assert r.status_code == 202
    _wait_turn_over(state)
    for s in list(state.bus._subscribers):
        s.close()
    t.join(5.0)
    live = [e for e in got if e["type"] != "resync"]
    assert live, "应收到 turn 事件流"
    for e in live:
        assert e["data"]["session_id"] == state.active_id
        assert e["data"]["turn_id"]                       # v0.19 语义不回归


def test_turn_routes_to_requested_session(web, monkeypatch):
    """POST /api/turn 带 session_id → turn 写入该会话档案（spec §4.2
    turn 归属）；无参缺省=活跃（webapp 兼容形态）。判别力：活跃是 A、
    请求指定 B——写入必须落 B 且 A 不动（请求 B 与缺省活跃同向则无判别）。"""
    state, client, _tmp = web
    rec_a = state.active
    rec_b = state.store.create()
    assert state.active_id == rec_a.session_id            # 前置：活跃仍是 A
    def fake_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                      emitter=None, cancel_check=None, on_fail=None, **kwargs):
        return "reply-for-" + sid, hist
    monkeypatch.setattr(webserver.kernel, "run_turn", fake_run_turn)
    r = client.post("/api/turn", json={"message": "你好",
                                       "session_id": rec_b.session_id})
    assert r.status_code == 202
    _wait_turn_over(state)
    assert rec_b.history == [
        {"role": "user", "content": "你好"},
        {"role": "assistant", "content": "reply-for-" + rec_b.session_id}]
    assert rec_a.history == []                            # A 未被污染


def test_turn_unknown_session_404(web):
    state, client, _tmp = web
    r = client.post("/api/turn", json={"message": "x", "session_id": "nope"})
    assert r.status_code == 404


def test_state_unknown_session_404(web):
    state, client, _tmp = web
    assert client.get("/api/state?session_id=nope").status_code == 404


def test_file_activity_recorded_on_write_file_finish(web, monkeypatch):
    """write_file 收尾 → file_activity 追加（spec §5.4：只记 write_file；
    ok=False 的 deny 也记「试图变更」）。路径从 started 载荷按 call_index
    接力——finished 载荷不带 arguments（react.py:312-318 实测）。"""
    state, client, _tmp = web
    def fake_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                      emitter=None, cancel_check=None, on_fail=None, **kwargs):
        emitter("tool_call_started", {"call_index": 1, "name": "write_file",
                                      "arguments": {"path": "a.txt", "content": "x"}})
        emitter("tool_call_finished", {"call_index": 1, "name": "write_file",
                                       "ok": False, "duration_ms": 3,
                                       "result": "用户拒绝"})
        return "被拒", hist
    monkeypatch.setattr(webserver.kernel, "run_turn", fake_run_turn)
    r = client.post("/api/turn", json={"message": "写个文件"})
    assert r.status_code == 202
    _wait_turn_over(state)
    acts = state.active.file_activity
    assert len(acts) == 1
    assert acts[0]["name"] == "write_file"
    assert acts[0]["path"] == "a.txt"                     # started 接力而来
    assert acts[0]["ok"] is False                         # deny 也记


def test_file_activity_diff_preview_stashed(web, monkeypatch):
    """approval_requested 暂存 diff_preview → 同名 write_file 收尾条目
    携带快照（spec §5.4「审批时 diff_preview 快照」）；read_file 收尾
    不入档（WRITE_TOOLS 只含 write_file）。"""
    state, client, _tmp = web
    def fake_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                      emitter=None, cancel_check=None, on_fail=None, **kwargs):
        emitter("approval_requested", {"req_id": "r1", "name": "write_file",
                                       "arguments": {"path": "a.txt"},
                                       "diff_preview": "--- a/x",
                                       "description": "写文件"})
        emitter("tool_call_started", {"call_index": 1, "name": "write_file",
                                      "arguments": {"path": "a.txt", "content": "x"}})
        emitter("tool_call_finished", {"call_index": 1, "name": "write_file",
                                       "ok": True, "duration_ms": 3,
                                       "result": "写入成功"})
        emitter("tool_call_started", {"call_index": 2, "name": "read_file",
                                      "arguments": {"path": "a.txt"}})
        emitter("tool_call_finished", {"call_index": 2, "name": "read_file",
                                       "ok": True, "duration_ms": 1,
                                       "result": "文件内容……"})
        return "完成", hist
    monkeypatch.setattr(webserver.kernel, "run_turn", fake_run_turn)
    r = client.post("/api/turn", json={"message": "改完再读"})
    assert r.status_code == 202
    _wait_turn_over(state)
    acts = state.active.file_activity
    assert len(acts) == 1                                 # read_file 不入档
    assert acts[0]["diff_preview"] == "--- a/x"           # 暂存取走


def test_backward_compat_no_param_unchanged(web, monkeypatch):
    """无参形态与 v0.19 逐项一致（spec §4.4 红线）。run_turn 照例
    monkeypatch（套件纪律：client/cfg 永不被真调用）。"""
    state, client, _tmp = web
    def fake_run_turn(user_input, cli, cfg, sid, hist, max_iter,
                      emitter=None, cancel_check=None, on_fail=None, **kwargs):
        return "ok", hist
    monkeypatch.setattr(webserver.kernel, "run_turn", fake_run_turn)
    r = client.get("/api/state")
    assert r.status_code == 200
    body = r.json()
    for key in ("busy", "pending_approval", "history", "route_mode",
                "profile", "cum_prompt", "cum_completion",
                "route_modes", "available_profiles"):
        assert key in body
    r2 = client.post("/api/turn", json={"message": "hi"})   # 无 session_id
    assert r2.status_code == 202
```

（本任务新增用例共 8 个：上列 8 个 `def test_`；Task 2 的 7 个纯逻辑用例不受影响——它们显式传 tmp_path 构造 SessionStore，不经 build_state，天然隔离。）

- [ ] **Step 2: 跑确认 FAIL**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v20_m2_sessions.py -v`
Expected: 新用例 FAIL（`state` 无 `store` 属性 / body 无 `session_id` 键）

- [ ] **Step 3: 实现 webserver.py 重构**

`webserver.py` 逐处改动（行号对照当前 397 行版）：

**(a) import 区**（:9-32）：
```python
import sys
from session_store import SessionRecord, SessionStore, now_iso
```

（`from pathlib import Path` **已存在**于 :32——merge 到现有 import，勿重复添加。）

**(b) 模块常量**（WEB_HOST 之后）：
```python
# spec §5.4：文件活动只记变更类工具。write_file 是唯一带路径参数的
# 变更类工具（tools.py 工具面实测；bash 无路径参数不可归档）
WRITE_TOOLS = {"write_file"}
TITLE_MAX_CHARS = 24               # spec §4.2：首条用户消息前 24 字符
```

**(c) AppState 重构**（:52-67 替换）：
```python
@dataclass
class AppState:
    """web 进程运行态（M2 spec §3.1）：SessionRecord × N + turn 通道单份。

    busy/busy_lock/cancel_flag/pending_confirm/current_emit 平铺在本对象
    上——AppState 是进程级单份，它承载通道字段即「TurnChannel 单份」语义
    （spec §3.1 右列）；绝不可复制进 SessionRecord（并发感染点）。
    owner_session_id 标注当前 turn 归属会话（409 文案/列表徽章/信封注入）。"""
    bus: EventBus
    client: object = None
    cfg: object = None
    max_iter: int = 20
    store: SessionStore = None          # SessionRecord × N + 落盘镜像
    active_id: str = ""                 # 活跃会话指针（切换=换指针）
    workspace: Path | None = None       # 会话落盘与 workspace 端点的根（Task 5 用）
    busy: bool = False
    busy_lock: threading.Lock = field(default_factory=threading.Lock)
    cancel_flag: threading.Event = field(default_factory=threading.Event)
    pending_confirm: object = None     # WebConfirm | None（审批单 pending）
    current_emit: object = None        # 当前 turn 的 emit 闭包（WebConfirm 用）
    owner_session_id: str = ""         # 当前 turn 归属会话 id

    # ── v0.18/v0.19 兼容面：旧测试读单会话字段 → 委托活跃档案 ──
    @property
    def active(self) -> SessionRecord:
        return self.store.records[self.active_id]

    @property
    def session_id(self) -> str:
        return self.active_id

    @property
    def history(self) -> list:
        return self.active.history

    @property
    def cum_prompt(self) -> int:
        return self.active.cum_prompt

    @property
    def cum_completion(self) -> int:
        return self.active.cum_completion
```

**(d) build_state**（:129-165 的尾部装配段替换——`:145-146` 的 session_id/set_context 与 `:162-163` 的 AppState 构造。**`:147-161` 的 env-override 块（AGENTKEEL_EXTENSIONS_DIR / AGENTKEEL_MCP_CONFIG 两个 if/else）必须逐字保留**——test_v18_desktop_api.py 的 test_build_state_assembly_env_overrides 钉着它；零上下文实现者若整段替换 145-165 会把它删掉）：
```python
    workspace = Path(os.getenv("AGENT_WORKSPACE")
                     or Path(os.path.expanduser("~")))
    store = SessionStore(workspace)
    store.load_all()
    active = store.latest() or store.create()   # 无档→首个空会话；有档→最新
    state = AppState(bus=EventBus(), client=client, cfg=cfg, max_iter=max_iter,
                     store=store, active_id=active.session_id,
                     workspace=workspace)
    subagent.set_context(client, cfg, max_iter,
                         session_id=active.session_id)   # 启动时归属=活跃会话
    tools.set_interactive_confirm(WebConfirm(state))   # 审批模态注册进确认缝（spec §5.2）
    return state
```

**(e) _worker**（:168-219 替换签名与档案触点——`state.session_id`→`rec.session_id`、`state.history`→读写 `rec.history`）：
```python
def _worker(state: AppState, rec: SessionRecord, message: str, turn_id: str,
            emit, route_mode: str | None = None,
            profile: str | None = None) -> None:
    """turn 生命周期（spec §3.2）：started/interrupted/error/done 归本层。
    rec 是准入时捕获的 owner 档案引用——写入直接落档案（不走兼容面），
    UI 切换只动指针不影响本 turn 的归属。"""
    failed = []
    seen = []
    def on_fail(reason):
        failed.append(reason)
        emit("turn_error", {"reason": reason})
    def emit_tracked(type_, data):
        if type_ == "message_done":
            seen.append(True)
        emit(type_, data)
    try:
        emit("turn_started", {"message": message})
        client, cfg = state.client, state.cfg
        if profile is not None:
            client, cfg = provider.profile_client_cfg(profile)
            print(f"[turn {turn_id}] profile={profile}(override)")
        answer, new_history = kernel.run_turn(
            message, client, cfg, rec.session_id,
            rec.history, state.max_iter,
            emitter=emit_tracked, cancel_check=state.cancel_flag.is_set,
            on_fail=on_fail, route_mode_override=route_mode)
        rec.history = new_history + ([
            {"role": "user", "content": message},
            {"role": "assistant", "content": answer}] if answer is not None else [])
        if state.cancel_flag.is_set():
            emit("turn_interrupted", {})
        elif answer is None and not failed:
            emit("turn_error", {"reason": "内核返回空结果（未归类失败）"})
        else:
            if answer is not None and not seen:
                emit("message_done", {"text": answer})
            emit("turn_done", {})
    except Exception as e:
        emit("turn_error", {"reason": f"{type(e).__name__}: {e}"})
    finally:
        # 顺序纪律（v0.19 原注释保留）：先清 current_emit 再落 busy
        state.current_emit = None
        state.busy = False
        # turn 收尾落盘（spec §3.2 写入时机）。防御性 try：磁盘故障不得
        # 把通道卡在 busy（busy 已清，档案下次收尾再补写）
        rec.updated_at = now_iso()
        try:
            state.store.save(rec)
        except OSError as e:
            print(f"[警告] 会话档落盘失败（{e}）", file=sys.stderr)
```

**(f) api_state**（:245-258 替换）：
```python
    @app.get("/api/state")
    def api_state(session_id: str | None = None):
        rec = (state.store.records.get(session_id)
               if session_id else state.active)
        if rec is None:
            raise HTTPException(404, "没有这个会话")
        c = state.pending_confirm      # 先取引用再判空（v0.18 原注释保留）
        # 审批单是全局单份。无参形态（webapp 兼容面）保持 v0.19 语义：
        # pending_confirm 在即投影——v0.18 哨兵 test_approval_state_
        # reprojection 在 busy==False 时直接经确认缝触发审批并断言投影
        # 非空，busy/owner 门只用于 per-session 视图（其余会话视图
        # busy=False 且无审批单，后台会话语义 spec §5.3）
        mine = state.busy and state.owner_session_id == rec.session_id
        pending = c.snapshot() if (c is not None
                                   and (session_id is None or mine)) else None
        mode, _source, _warn = router.effective_route_mode()
        return {"busy": mine,
                "pending_approval": pending,
                "history": list(rec.history),
                "route_mode": mode,
                "profile": provider.current_profile(),
                "cum_prompt": rec.cum_prompt,
                "cum_completion": rec.cum_completion,
                "route_modes": list(router.ROUTE_MODES),
                "available_profiles": provider.profile_names(),
                "session_id": rec.session_id,
                "file_activity": list(rec.file_activity)}
```

> 注：无参形态下 `state.active` 就是 webapp 的唯一会话，`mine` 恒等于 `state.busy`（owner 恒为 active——webapp 不切换），九键值与 v0.19 逐键相同；pending 投影走 `session_id is None` 分支无条件投影（v0.19 语义），test_v18_web_offline.py 哨兵不红——含 test_approval_state_reprojection 的 busy==False 审批投影用例。

**(g) TurnRequest + api_turn**（:306-346 替换）：
```python
    class TurnRequest(BaseModel):
        message: str
        attachments: list[str] = []
        route_mode: str | None = None    # per-turn override（spec §4.2）
        profile: str | None = None       # per-turn override（spec §4.2）
        session_id: str | None = None    # M2：缺省=活跃会话（webapp 兼容）

    @app.post("/api/turn", status_code=202)
    def api_turn(req: TurnRequest):
        if req.message.startswith("/"):
            raise HTTPException(422, "web 输入暂不支持斜杠命令（挂账 M3）")
        if req.route_mode is not None and req.route_mode not in router.ROUTE_MODES:
            raise HTTPException(422, f"route_mode 只许 {'/'.join(router.ROUTE_MODES)}，收到 '{req.route_mode}'")
        if req.profile is not None and req.profile not in provider.profile_names():
            raise HTTPException(422, f"未知档案 '{req.profile}'（.env 的 LLM_PROFILES）")
        rec = (state.store.records.get(req.session_id)
               if req.session_id else state.active)
        if rec is None:
            raise HTTPException(404, "没有这个会话")
        with state.busy_lock:
            if state.busy:
                owner = state.store.records.get(state.owner_session_id, rec)
                raise HTTPException(
                    409, f"会话「{owner.title}」有任务在执行")   # spec §5.3 文案
            state.busy = True
            state.owner_session_id = rec.session_id
            # busy 与新旗同拍原子（v0.19 原注释保留：旗若跨 turn 存活会毒化）
            state.cancel_flag = threading.Event()
            # 内核侧归属绑定（spec §4.2）：subagent 档案/压缩 housekeeping
            # 是模块级全局，单通道串行下按 turn 重绑 session_id 是安全且
            # 必要的（否则切换后新 turn 的 subagent 档案仍标启动时会话）
            subagent.set_context(state.client, state.cfg, state.max_iter,
                                 session_id=rec.session_id)
        # 标题生成（spec §4.2）：首条用户消息前 24 字符；「新会话」占位
        # 才生成（改名归 M3，此后不覆盖）
        if rec.title == "新会话" and req.message:
            rec.title = req.message[:TITLE_MAX_CHARS]
        turn_id = uuid.uuid4().hex[:8]

        # diff_preview 暂存（spec §5.4）：approval_requested 到 tool_call_
        # finished 之间按工具名挂快照；收尾条目取走即清
        pending_previews: dict[str, str] = {}
        # started 参数接力（react.py:312-318 实测：finished 载荷不带
        # arguments，路径只能从 started 载荷按 call_index 取回）
        started_args: dict[int, dict] = {}

        def emit(type_, data):
            if type_ == "budget_update":   # 累计投影：写入 owner 档案
                owner = state.store.records.get(state.owner_session_id)
                if owner is not None:
                    owner.cum_prompt += data.get("prompt") or 0
                    owner.cum_completion += data.get("completion") or 0
            elif type_ == "approval_requested":
                pending_previews[str(data.get("name"))] = \
                    str(data.get("diff_preview") or "")
            elif type_ == "tool_call_started":
                started_args[int(data.get("call_index") or 0)] = \
                    dict(data.get("arguments") or {})
            elif type_ == "tool_call_finished":
                name = str(data.get("name"))
                if name in WRITE_TOOLS:
                    owner = state.store.records.get(state.owner_session_id)
                    if owner is not None:
                        args = started_args.pop(
                            int(data.get("call_index") or 0), {})
                        owner.record_activity({
                            "ts": now_iso(), "name": name,
                            "path": str(args.get("path", "")),
                            "ok": bool(data.get("ok")),
                            "diff_preview": pending_previews.pop(name, "")})
            state.bus.publish(type_, {**data, "turn_id": turn_id,
                                      "session_id": state.owner_session_id})

        state.current_emit = emit
        message = format_message_with_attachments(req.message, req.attachments)
        worker = threading.Thread(target=_worker, daemon=True,
                                  args=(state, rec, message, turn_id, emit,
                                        req.route_mode, req.profile))
        worker.start()
        return {"turn_id": turn_id, "session_id": rec.session_id}
```

> 注 1：斜杠文案 `挂账 M2` → `挂账 M3`（spec §8.2 文档性顺车，本行顺带完成）。
> 注 2：`state.owner_session_id` 在锁内写定，emit 闭包读它——闭包捕获的是 state 引用，事件全带归属 id（spec §4.2「即使 UI 已切走，事件仍流向原会话」）。
> 注 3：tool_call_finished 实发载荷**不含** arguments（react.py:312-318 只带 call_index/name/ok/duration_ms/result）——路径按 call_index 从 tool_call_started 载荷接力（started 含原始 arguments，react.py:287-289）；路径键钉 `"path"`（tools.py write_file/read_file schema required）。

**(h) api_approve / api_cancel**：零改动（pending_confirm 全局单份语义不变；取消本就按 deny 决议全局审批单）。

- [ ] **Step 4: 跑新用例确认 PASS**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v20_m2_sessions.py -v`
Expected: 全 passed

- [ ] **Step 5: 兼容哨兵 + 全量回归**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v18_web_offline.py tests/test_v18_desktop_api.py -q`
Expected: 全绿（既有用例零改动；两文件仅追加 autouse 隔离 fixture——@property 兼容面生效 + 会话落盘指到 tmp_path）

Run: `PYTHONUTF8=1 python -m pytest tests/ -q`
Expected: ≥392+新增全绿

- [ ] **Step 6: 提交**

```bash
git add webserver.py tests/test_v20_m2_sessions.py tests/test_v18_web_offline.py tests/test_v18_desktop_api.py
git commit -m "feat(m2): split AppState into session records + single turn channel" -m "SessionStore wiring (startup load, latest as active), envelope session_id injection via emit closure, per-turn subagent context rebinding inside busy_lock, file_activity derivation from write_file finishes with stashed diff previews, busy 409 names the owning session, slash-command note deferred to M3. Legacy single-session reads served by compat properties - v0.18/v0.19 sentinels green with only an appended autouse workspace-isolation fixture, existing cases untouched.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## Chunk 2: sessions 端点矩阵 + workspace 只读端点 + 令牌鉴权 + WebConfirm 锁

### Task 4: sessions 端点（list / create / activate / delete）

spec §4.1（sessions 四行）+ §4.2（生命周期语义）。全部追加在 `create_app` 内（与现有端点同风格）。busy 语义钉死：**POST sessions 与 activate 均放行**（不碰 turn 通道，后台任务继续跑——spec §4.2「切换不断 turn」）；仅 DELETE 命中 owner 时 409。

**Files:**
- Modify: `webserver.py`（create_app 内追加四端点 + 模块级 helper）
- Test: `tests/test_v20_m2_sessions.py`（追加）

- [ ] **Step 1: 追加红态测试**

`tests/test_v20_m2_sessions.py` 追加：

```python
# ── Task 4：sessions 端点矩阵 ──────────────────────────────────────

def test_sessions_list_sorted_and_busy_marked(web):
    """GET /api/sessions（spec §4.1）：updated_at 降序；busy 只标 owner。"""
    state, client, _tmp = web
    rec_b = state.store.create()
    rec_b.title = "会话 B"
    state.store.touch(rec_b)
    state.store.save(rec_b)
    state.active_id = rec_b.session_id
    state.busy = True
    state.owner_session_id = state.active_id        # B 在跑
    r = client.get("/api/sessions")
    assert r.status_code == 200
    body = r.json()
    assert body["active_id"] == rec_b.session_id
    ids = [s["session_id"] for s in body["sessions"]]
    assert ids[0] == rec_b.session_id               # touched → 降序首位
    busy_flags = {s["session_id"]: s["busy"] for s in body["sessions"]}
    assert busy_flags[rec_b.session_id] is True
    assert all(v is False for k, v in busy_flags.items()
               if k != rec_b.session_id)
    # 摘要字段齐（spec §4.1 SessionSummary）
    for s in body["sessions"]:
        assert set(s) >= {"session_id", "title", "created_at",
                          "updated_at", "busy"}


def test_create_session_switches_active_even_when_busy(web):
    """POST /api/sessions（spec §4.1）：busy 放行（后台任务继续跑）；
    新会话即活跃；空档案 title=新会话。"""
    state, client, _tmp = web
    state.busy = True
    state.owner_session_id = state.active_id
    r = client.post("/api/sessions")
    assert r.status_code == 201
    body = r.json()
    assert body["session_id"] == state.active_id    # 已切换
    assert body["title"] == "新会话"


def test_activate_switches_and_persists(web):
    """POST /api/sessions/{sid}/activate（spec §3.2 写入时机：切换）。"""
    state, client, tmp = web
    rec_a_id = state.active_id
    rec_b = state.store.create()
    # create 即落盘（Task 2 语义），先删档再切换——否则存在性断言测不出
    # 「切换时 flush」这件事本身
    f = Path(tmp) / ".agentkeel" / "sessions" / f"{rec_a_id}.json"
    f.unlink()
    assert not f.exists()
    r = client.post(f"/api/sessions/{rec_b.session_id}/activate")
    assert r.status_code == 200
    assert state.active_id == rec_b.session_id
    assert f.exists()                               # 切换把原活跃 flush 回盘


def test_activate_unknown_404(web):
    state, client, _tmp = web
    assert client.post("/api/sessions/nope/activate").status_code == 404


def test_delete_active_falls_back_to_latest_or_new(web):
    """DELETE 活跃会话 → 回落最新余档；无余档则新建空会话（spec §4.2）。"""
    state, client, _tmp = web
    rec_b = state.store.create()
    rec_b.updated_at = "2099-01-01T00:00:00.000Z"   # 比 A 新
    r = client.delete(f"/api/sessions/{state.active_id}")
    assert r.status_code == 200
    assert state.active_id == rec_b.session_id
    # 再删到只剩一个、删光
    r = client.delete(f"/api/sessions/{rec_b.session_id}")
    assert r.status_code == 200
    assert state.active_id in state.store.records   # 新建空会话顶上
    assert len(state.store.records) == 1


def test_delete_busy_owner_409_but_other_ok(web):
    """DELETE owner==busy → 409（spec §4.1）；DELETE 非 owner 放行。"""
    state, client, _tmp = web
    busy_id = state.active_id
    other = state.store.create()
    state.busy = True
    state.owner_session_id = busy_id
    assert client.delete(f"/api/sessions/{busy_id}").status_code == 409
    assert client.delete(f"/api/sessions/{other.session_id}").status_code == 200


def test_delete_unknown_404(web):
    state, client, _tmp = web
    assert client.delete("/api/sessions/nope").status_code == 404
```

- [ ] **Step 2: 跑确认 FAIL**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v20_m2_sessions.py -v -k "sessions or delete or activate"`
Expected: FAIL（404/405——端点不存在）

- [ ] **Step 3: 实现**

`webserver.py` 模块级（AppState 类之后、build_state 之前）加 helper：

```python
def _switch_active(state: AppState, sid: str) -> None:
    """切换活跃指针（spec §3.2 写入时机：切换）。原活跃 flush + 新活跃
    touch（updated_at 推新 →「最近使用」排列表首），双写各自防御 try——
    磁盘故障不得阻断切换。"""
    old = state.store.records.get(state.active_id)
    if old is not None and old.session_id != sid:
        try:
            state.store.save(old)
        except OSError as e:
            print(f"[警告] 会话档落盘失败（{e}）", file=sys.stderr)
    new = state.store.records[sid]
    state.store.touch(new)
    state.active_id = sid
    try:
        state.store.save(new)
    except OSError as e:
        print(f"[警告] 会话档落盘失败（{e}）", file=sys.stderr)


def _session_summary(state: AppState, rec: SessionRecord) -> dict:
    return {"session_id": rec.session_id, "title": rec.title,
            "created_at": rec.created_at, "updated_at": rec.updated_at,
            "busy": state.busy and state.owner_session_id == rec.session_id}
```

`create_app` 内追加（api_turn 之后任意位置）：

```python
    @app.get("/api/sessions")
    def api_sessions():
        items = [_session_summary(state, rec) for rec in
                 sorted(state.store.records.values(),
                        key=lambda r: r.updated_at, reverse=True)]
        return {"sessions": items, "active_id": state.active_id}

    @app.post("/api/sessions", status_code=201)
    def api_sessions_create():
        # busy 放行（spec §4.1）：新建不碰 turn 通道，后台任务继续跑
        rec = state.store.create()
        _switch_active(state, rec.session_id)
        return _session_summary(state, rec)

    @app.post("/api/sessions/{sid}/activate")
    def api_sessions_activate(sid: str):
        if sid not in state.store.records:
            raise HTTPException(404, "没有这个会话")
        _switch_active(state, sid)
        return {"session_id": sid}

    @app.delete("/api/sessions/{sid}")
    def api_sessions_delete(sid: str):
        if sid not in state.store.records:
            raise HTTPException(404, "没有这个会话")
        if state.busy and state.owner_session_id == sid:
            raise HTTPException(409, "会话有任务在执行，先取消再删除")
        state.store.delete(sid)
        if state.active_id == sid:
            nxt = state.store.latest() or state.store.create()
            state.active_id = nxt.session_id
        return {"ok": True}
```

- [ ] **Step 4: 跑新用例确认 PASS**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v20_m2_sessions.py -v`
Expected: 全 passed

- [ ] **Step 5: 全量回归 + 提交**

Run: `PYTHONUTF8=1 python -m pytest tests/ -q`
Expected: 全绿零失败

```bash
git add webserver.py tests/test_v20_m2_sessions.py
git commit -m "feat(m2): sessions endpoint matrix (list/create/activate/delete)" -m "Per spec 4.1/4.2: list sorted by updated_at desc with owner-only busy flag, create and activate allowed while busy (turn keeps running in background), delete of busy owner 409s, active deletion falls back to latest remaining or a fresh empty session. Switch persists both sides of the pointer (flush old, touch new).

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 5: workspace 只读端点（tree / file + 防穿越）

spec §4.1（workspace 两行）+ §4.3。数据源 = AppState.workspace（Task 3 已装配）。

> **对 spec §4.1 的三点显式契约修订**（评审确认的计划期决定，非 silent drift；spec §8.2 台账 §㊺-52 落档时一并记录）：
> ① tree 端点为**全树一次拉取**（无 `?path=` 逐目录展开）——human-scale 工作空间下整树渲染更简单，渲染端 RightPanel 一次 fetch 全量建树，点文件直接取 `node.path` 回传；② 防巨树手段改为**节点预算 500 + 深度 6 + truncated 标记**（替代 spec 的逐目录 cap 200）；③ file 端点防穿越返回 **404**（替代 spec 的 422 越界/404 不存在二分——422/404 分叉本身就泄露 workspace 边界存在性，统一 404 + 统一 detail 更安全），预览上限对齐 spec **256KB**，二进制（NUL 字节）**422**。

**Files:**
- Modify: `webserver.py`（模块常量 + create_app 内两端点）
- Test: `tests/test_v20_m2_sessions.py`（追加）

- [ ] **Step 1: 追加红态测试**

```python
# ── Task 5：workspace tree / file + 防穿越 ─────────────────────────

def test_workspace_tree_lists_and_skips_agentkeel(web):
    state, client, tmp = web
    ws = Path(tmp)
    (ws / "src").mkdir(exist_ok=True)
    (ws / "src" / "a.py").write_text("x=1", encoding="utf-8")
    (ws / "b.txt").write_text("hi", encoding="utf-8")
    (ws / ".agentkeel" / "sessions").mkdir(parents=True, exist_ok=True)
    (ws / ".agentkeel" / "sessions" / "secret.json").write_text("{}", encoding="utf-8")
    r = client.get("/api/workspace/tree")
    assert r.status_code == 200
    body = r.json()
    paths = []
    def walk(nodes):
        for n in nodes:
            paths.append(n["path"])
            walk(n.get("children") or [])
    walk(body["nodes"])
    assert "b.txt" in paths and "src/a.py" in paths
    assert not any(".agentkeel" in p for p in paths)   # 私档不入树
    assert body["truncated"] is False


def test_workspace_tree_dirs_before_files_and_truncated(web, monkeypatch):
    """排序：目录优先、各自字母序；节点预算触顶 truncated=True。
    预算 4：aa_dir + zz_dir + inner（zz_dir 的子节点）+ a_file.txt 恰好
    用完，z_file.txt 被跳过——同时钉「文件在列时目录必在前」与「触顶
    截断」两件事（单文件布局下文件恒为被跳项，两者不可兼得）。"""
    import webserver as ws_mod
    monkeypatch.setattr(ws_mod, "WORKSPACE_TREE_MAX_NODES", 4)
    state, client, tmp = web
    ws = Path(tmp)
    (ws / "zz_dir" / "inner").mkdir(parents=True, exist_ok=True)
    (ws / "aa_dir").mkdir(exist_ok=True)
    (ws / "a_file.txt").write_text("x", encoding="utf-8")
    (ws / "z_file.txt").write_text("y", encoding="utf-8")
    r = client.get("/api/workspace/tree")
    body = r.json()
    names = [n["name"] for n in body["nodes"]]
    assert names.index("zz_dir") < names.index("a_file.txt")   # 目录在前
    assert "a_file.txt" in names
    assert "z_file.txt" not in names                           # 预算触顶被跳
    assert body["truncated"] is True


def test_workspace_file_preview_ok_and_missing(web):
    state, client, tmp = web
    (Path(tmp) / "note.md").write_text("# 标题\n正文", encoding="utf-8")
    r = client.get("/api/workspace/file", params={"path": "note.md"})
    assert r.status_code == 200
    body = r.json()
    assert body["content"].startswith("# 标题")
    assert body["truncated"] is False
    assert client.get("/api/workspace/file",
                      params={"path": "ghost.md"}).status_code == 404


def test_workspace_file_blocks_traversal_and_escape(web):
    """防穿越（spec §4.3）：../ 越界与外部绝对路径一律 404（不泄露
    存在性差异）。先在 workspace 外放一个真实文件，证明拒绝的是
    「越界」而非「不存在」。"""
    state, client, tmp = web
    outside = Path(tmp).parent / "outside_secret.txt"
    outside.write_text("TOP SECRET", encoding="utf-8")
    try:
        (Path(tmp) / "sub").mkdir(exist_ok=True)
        (Path(tmp) / "sub" / "f.txt").write_text("ok", encoding="utf-8")
        # ../ 越界（拼到 workspace 外）
        assert client.get("/api/workspace/file",
                          params={"path": "sub/../../outside_secret.txt"}
                          ).status_code == 404
        # 外部绝对路径
        assert client.get("/api/workspace/file",
                          params={"path": str(outside)}).status_code == 404
        # 合法相对路径不受影响
        assert client.get("/api/workspace/file",
                          params={"path": "sub/f.txt"}).status_code == 200
    finally:
        outside.unlink(missing_ok=True)


def test_workspace_file_blocks_symlink_escape(web):
    """symlink 指向 workspace 外 → 404（resolve 解引用，spec §7 测试清单
    「symlink」项；越界/不存在统一 404 统一 detail）。Windows 无特权建
    symlink 会 OSError——平台/权限不支持则 skip。"""
    state, client, tmp = web
    outside = Path(tmp).parent / "outside_link_target.txt"
    outside.write_text("TOP SECRET", encoding="utf-8")
    link = Path(tmp) / "evil.lnk"
    try:
        link.symlink_to(outside)
        assert client.get("/api/workspace/file",
                          params={"path": "evil.lnk"}).status_code == 404
        r_ok = client.get("/api/workspace/file",
                          params={"path": "evil.lnk"})
        assert "TOP SECRET" not in (r_ok.text or "")
    except OSError:
        pytest.skip("当前平台/权限不支持 symlink")
    finally:
        outside.unlink(missing_ok=True)


def test_workspace_file_binary_422_and_truncation(web):
    """二进制（NUL 字节）→ 422 不给文本预览（spec §4.1/§7「二进制 422」）；
    >256KB 截断标记 truncated=True（spec §9「截断与二进制态」）。"""
    state, client, tmp = web
    (Path(tmp) / "img.bin").write_bytes(b"\x00\x01binary")
    assert client.get("/api/workspace/file",
                      params={"path": "img.bin"}).status_code == 422
    big = "x" * (256 * 1024 + 10)                    # ASCII：字节=字符
    (Path(tmp) / "big.txt").write_text(big, encoding="utf-8")
    r = client.get("/api/workspace/file", params={"path": "big.txt"})
    assert r.status_code == 200
    body = r.json()
    assert body["truncated"] is True
    assert len(body["content"]) == 256 * 1024        # 只预览前 256KB
```

- [ ] **Step 2: 跑确认 FAIL**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v20_m2_sessions.py -v -k workspace`
Expected: FAIL（404——端点不存在）

- [ ] **Step 3: 实现**

`webserver.py` 模块常量区（WRITE_TOOLS 旁）追加：

```python
# spec §4.1/§4.3（含三点契约修订，见任务头声明）：workspace 只读面。
# 私档目录不入树；节点预算防巨树拖垮渲染端；预览截断 256KB（truncated
# 标记，不静默丢）
WORKSPACE_TREE_SKIP_DIRS = {".agentkeel", ".git", "node_modules",
                            "__pycache__"}
WORKSPACE_TREE_MAX_NODES = 500
WORKSPACE_TREE_MAX_DEPTH = 6
WORKSPACE_PREVIEW_MAX_BYTES = 256 * 1024
```

`create_app` 内追加：

```python
    @app.get("/api/workspace/tree")
    def api_workspace_tree():
        budget = WORKSPACE_TREE_MAX_NODES

        def build(d: Path, rel: str, depth: int) -> tuple[list, bool]:
            nonlocal budget
            if depth > WORKSPACE_TREE_MAX_DEPTH:
                return [], False
            try:
                entries = sorted(d.iterdir(),
                                 key=lambda p: (p.is_file(), p.name.lower()))
            except OSError:
                return [], False
            out: list = []
            truncated = False
            for p in entries:
                if budget <= 0:
                    truncated = True
                    break
                # path 全程携带相对 workspace 的路径（src、src/a.py）——
                # 渲染端点击回传 file 端点的就是它
                child_rel = f"{rel}/{p.name}" if rel else p.name
                if p.is_dir():
                    if p.name in WORKSPACE_TREE_SKIP_DIRS:
                        continue
                    budget -= 1
                    kids, kid_trunc = build(p, child_rel, depth + 1)
                    out.append({"name": p.name, "path": child_rel,
                                "type": "dir", "children": kids})
                    truncated = truncated or kid_trunc
                else:
                    budget -= 1
                    out.append({"name": p.name, "path": child_rel,
                                "type": "file"})
            return out, truncated

        nodes, truncated = build(state.workspace, "", 0)
        return {"root": str(state.workspace), "nodes": nodes,
                "truncated": truncated}

    @app.get("/api/workspace/file")
    def api_workspace_file(path: str):
        root = Path(state.workspace).resolve()
        target = (root / path).resolve()
        # 防穿越（spec §4.3）：resolve 后必须仍落 workspace 内（resolve
        # 解引用 symlink，逃逸链接同被挡）。越界与不存在统一 404 + 统一
        # detail——分叉本身就泄露 workspace 边界存在性（契约修订 ③）
        no_such = "没有这个文件"
        if target != root and root not in target.parents:
            raise HTTPException(404, no_such)
        if not target.is_file():
            raise HTTPException(404, no_such)
        try:
            size = target.stat().st_size
            with target.open("rb") as fh:
                data = fh.read(WORKSPACE_PREVIEW_MAX_BYTES)
        except OSError as e:
            raise HTTPException(400, f"读取失败：{e}")
        if b"\x00" in data:
            # 二进制（NUL 字节）不给文本预览（spec §4.1；按已读前缀判定，
            # 与截断语义一致）
            raise HTTPException(422, "二进制文件不支持文本预览")
        return {"path": path,
                "content": data.decode("utf-8", errors="replace"),
                "truncated": size > WORKSPACE_PREVIEW_MAX_BYTES}
```

> 注：tree 节点的 `path` 字段用**相对 workspace 的路径**（`src`、`src/a.py`；顶层文件直接文件名）——渲染端点击回传 `GET /api/workspace/file?path=<相对路径>`，全程不出 root。目录路径对 file 端点 `is_file()` 为 False → 404，天然只响应文件。

- [ ] **Step 4: 跑新用例确认 PASS**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v20_m2_sessions.py -v -k workspace`
Expected: 全 passed

- [ ] **Step 5: 全量回归 + 提交**

Run: `PYTHONUTF8=1 python -m pytest tests/ -q`
Expected: 全绿零失败

```bash
git add webserver.py tests/test_v20_m2_sessions.py
git commit -m "feat(m2): read-only workspace tree and file preview endpoints" -m "Per spec 4.1/4.3 with three pinned contract amendments (whole-tree fetch with node budget instead of per-directory paging, uniform 404 on escape/missing, 256KB cap): recursive tree with dir-first ordering, relative paths carried down recursion, truncation flag, private dirs excluded; file preview resolves under workspace root, 422s on NUL-byte binaries, and 404s on any escape without leaking existence differences.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 6: 令牌鉴权中间件 + WebConfirm 竞态小锁

spec §6.1 + §2.1 第 5 项。两个独立关注点合一个任务（同一文件、同一提交粒度）。

**Files:**
- Modify: `webserver.py`（create_app 签名 + 中间件 + WebConfirm 锁 + serve()）
- Test: `tests/test_v20_m2_sessions.py`（追加）

**鉴权设计要点（实现者必读）：**
1. `create_app(state, token=None)`——token=None 完全不装中间件（webapp `create_app(state)` 零影响）；token 来自主进程 spawn env `AGENTKEEL_TOKEN`，serve() 读取。
2. **纯 ASGI 中间件**（不用 `@app.middleware("http")`/BaseHTTPMiddleware——SSE StreamingResponse 经 BaseHTTPMiddleware 有缓冲风险，纯 ASGI 原样透传零影响）。
3. **安装顺序钉死：token 中间件先 add、CORS 后 add**（Starlette 后 add 者在外层 → preflight OPTIONS 由 CORS 直接应答不经 401；401 响应穿出时带上 CORS 头）。
4. Bearer header 优先、`?token=` query 兜底（EventSource 无法设 header）；`hmac.compare_digest` 恒时比较；仅拦 `/api/*`（GET / 的 webapp 页面与静态资源不拦）。
5. **绝不 echo token**：失败响应固定 `{"detail": "unauthorized"}`，不回显提供值。

- [ ] **Step 1: 追加红态测试**

```python
# ── Task 6a：令牌鉴权 ──────────────────────────────────────────────
# web_token fixture：与 web fixture 同隔离纪律，差异仅一处——
# create_app(state, token=TEST_TOKEN)。模块顶定义：
TEST_TOKEN = "t" * 64            # 自造测试值，非真实凭据（可入库存）


def test_token_missing_or_wrong_rejected(web_token):
    _state, client, _tmp = web_token
    assert client.get("/api/state").status_code == 401
    assert client.get("/api/state",
                      params={"token": "x" * 64}).status_code == 401
    r = client.get("/api/state", headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 401
    assert r.json() == {"detail": "unauthorized"}   # 不 echo 提供值


def test_token_bearer_header_and_query_accepted(web_token):
    _state, client, _tmp = web_token
    r = client.get("/api/state",
                   headers={"Authorization": f"Bearer {TEST_TOKEN}"})
    assert r.status_code == 200
    r2 = client.get("/api/state", params={"token": TEST_TOKEN})   # SSE 兜底
    assert r2.status_code == 200


def test_token_non_api_paths_open_and_no_token_app_unaffected(web_token, web):
    """仅 /api/* 拦截；无 token 形态（webapp create_app(state)）零影响。"""
    _state, client_t, _tmp = web_token
    assert client_t.get("/").status_code == 200     # 页面不拦
    _s, client_plain, _t = web
    assert client_plain.get("/api/state").status_code == 200   # 无 token 全放行


def test_token_preflight_options_bypasses_auth(web_token):
    """CORS 外层（spec §6.1 安装顺序）：preflight OPTIONS 不带凭据也 200；
    401 响应带 CORS 放行头。"""
    _state, client, _tmp = web_token
    pre = client.options("/api/state", headers={
        "Origin": "null",
        "Access-Control-Request-Method": "GET"})
    assert pre.status_code == 200
    denied = client.get("/api/state", headers={"Origin": "null"})
    assert denied.status_code == 401
    assert denied.headers.get("access-control-allow-origin") is not None
```

（`web_token` fixture 落在 Task 3 的 `web` fixture 旁，结构同款。零上下文实现者直接照抄下方完整代码——与 `web` 的差异仅两处：模块级 `TEST_TOKEN = "t" * 64` 常量、`create_app(state, token=TEST_TOKEN)`；save/restore 与 try/yield/except 结构逐行同款，此处不再重复。注意：v20 新文件**没有** autouse 隔离 fixture（autouse 只追加在 v0.18 两个哨兵文件里，Chunk 1 Task 3 Step 1）——`web_token` 里的 `monkeypatch.setenv("AGENT_WORKSPACE", str(tmp_path))` 是承重行：没有它 build_state 会落到用户主目录，会话档读写真实 `~/.agentkeel/sessions`。勿删。）

```python
@pytest.fixture()
def web_token(monkeypatch, tmp_path):
    """web 同款 + create_app 携带 token（鉴权矩阵用例）。yield
    (state, client, tmp_path)。"""
    import mcp, extensions, commands
    monkeypatch.setattr(mcp, "load_tools", lambda: [])
    monkeypatch.setattr(extensions, "load_all", lambda **k: None)
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("LLM_MODEL", "fake")
    monkeypatch.setenv("LLM_PROFILES", "")
    monkeypatch.setenv("AGENT_WORKSPACE", str(tmp_path))
    saved_confirm = tools._interactive_confirm
    saved_override = tools._approve_override
    saved_hk = (compaction._hk_client, compaction._hk_cfg)
    saved_profiles = (provider._PROFILES, provider._CURRENT)
    saved_ctx = (subagent._client, subagent._cfg,
                 subagent._max_iterations, subagent._session_id)

    def _restore():
        console.set_spinner_enabled(True)
        tools.set_interactive_confirm(saved_confirm)
        tools._approve_override = saved_override
        assert (tools._interactive_confirm is None
                and tools._approve_override is None)
        compaction._hk_client, compaction._hk_cfg = saved_hk
        provider._PROFILES, provider._CURRENT = saved_profiles
        subagent._client, subagent._cfg, subagent._max_iterations, subagent._session_id = saved_ctx

    try:
        state = webserver.build_state()
        assert provider.current_profile() == "default"
        app = webserver.create_app(state, token=TEST_TOKEN)
        client = TestClient(app)
    except BaseException:
        _restore()
        raise
    yield state, client, tmp_path
    _restore()
```

- [ ] **Step 2: 追加 WebConfirm 锁的红态测试**

```python
# ── Task 6b：WebConfirm 竞态锁（spec §2.1 第 5 项「彻底关窗」）──────

def test_webconfirm_resolve_wins_over_timeout(web):
    """行为探针（主窗口）：resolve() 完整落地后，无论 wait 返回什么，
    __call__ 返回 resolve 裁决——超时路径让位。resolve 必须落在 patched
    wait 内部：__call__ 一进来就 _begin（重置 _decision=None + clear event），
    事前 resolve 的裁决会被 _begin 抹掉，测的就不是目标窗口了。「wait
    返回 False、resolve 恰在返回与检查之间落地」正是注释描述的竞态窗。"""
    state, client, _tmp = web
    from webserver import WebConfirm
    confirm = WebConfirm(state)
    state.pending_confirm = confirm
    state.current_emit = lambda t, d: None
    def fake_wait(timeout=None):
        confirm.resolve("allow")                       # wait 假超时前裁决落地
        return False
    confirm._event.wait = fake_wait
    got = confirm("写文件", "write_file", {"path": "a.txt", "content": "x"})
    assert got is True
    assert confirm._decision == "allow"


def test_webconfirm_timeout_judgement_and_resolve_share_lock(web):
    """结构探针（残余窗口的载体）：超时判定段与 resolve 段都在同一把
    _lock 临界区内。行为探针只能钉「resolve 先落地」的主窗口；is_set()
    检查与赋值之间的纳秒级交错无法行为级决定性复现，靠锁的结构串行
    关闭——本探针锁死实现载体（回退即红）。"""
    state, client, _tmp = web
    import webserver as ws_mod
    confirm = ws_mod.WebConfirm(state)
    state.pending_confirm = confirm
    state.current_emit = lambda t, d: None

    real_lock = confirm._lock
    seq: list[str] = []

    class SpyLock:
        def __enter__(self):
            seq.append("acquire")
            return real_lock.__enter__()

        def __exit__(self, *a):
            seq.append("release")
            return real_lock.__exit__(*a)

    confirm._event.wait = lambda timeout=None: False
    confirm._lock = SpyLock()
    confirm("写文件", "write_file", {"path": "a.txt"})
    assert "acquire" in seq and seq.count("acquire") == seq.count("release")

    seq.clear()
    confirm._lock = SpyLock()
    confirm.resolve("deny")
    assert seq == ["acquire", "release"]
```

- [ ] **Step 3: 跑确认 FAIL**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v20_m2_sessions.py -v -k "token or webconfirm"`
Expected: token 用例 FAIL（`create_app` 无 token 参数 → TypeError）+ 结构探针 FAIL（WebConfirm 无 `_lock` 属性）

- [ ] **Step 4: 实现——WebConfirm 锁**

`WebConfirm.__init__`（:78-83 处）追加一行：

```python
        self._lock = threading.Lock()
```

`resolve`（:116-118）改为锁内赋值+置位（**先赋值后置位**——`__call__` 锁内见 is_set() 为 True 时 `_decision` 必已是 resolve 值）：

```python
    def resolve(self, decision: str) -> None:
        with self._lock:                # 与超时判定同锁串行（spec §2.1 第 5 项）
            self._decision = decision
            self._event.set()
```

`__call__` 的 :107-108（复查段）改为锁内 check-then-assign（**只动判定与赋值两行**；:109 起的置 None / emit approval_resolved / return 原样保留；:102-106 竞态注释改写为「已用 _lock 彻底关窗（M2 落地）」）：

```python
        decided = self._event.wait(timeout=self._timeout_s)
        # spec §2.1 第 5 项（M2 落地）：resolve 与超时判定共用 _lock，
        # check-then-assign 串行化——resolve 在锁内先赋值再置位，本段锁内
        # 见 is_set() 为 True 即让位，纳秒级交错窗口彻底关闭
        with self._lock:
            if not decided and not self._event.is_set():
                self._decision = "timeout"
```

- [ ] **Step 5: 实现——鉴权中间件**

**(a) import 区**（:28-30 附近）追加：

```python
import hmac
import urllib.parse
from fastapi.responses import JSONResponse
```

**(b) 模块级中间件类**（create_app 之前）：

```python
class TokenAuthMiddleware:
    """纯 ASGI 鉴权（spec §6.1）。不用 BaseHTTPMiddleware——SSE 流式
    响应经它有缓冲风险，纯 ASGI 原样透传。仅拦 /api/*；Bearer header
    优先、?token= query 兜底（EventSource 无自定义 header）；恒时比较；
    失败响应不回显提供值。"""

    def __init__(self, app, token: str):
        self.app = app
        self._token = token.encode("utf-8")

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        supplied = None
        for k, v in scope.get("headers", []):
            if k == b"authorization":
                supplied = v.decode("latin-1")
                break
        if supplied is None:
            qs = urllib.parse.parse_qs(
                scope.get("query_string", b"").decode("latin-1"))
            supplied = (qs.get("token") or [None])[0]
        ok = False
        if supplied is not None:
            cand = (supplied[7:] if supplied[:7].lower() == "bearer "
                    else supplied)
            ok = hmac.compare_digest(cand.encode("utf-8"), self._token)
        if ok:
            await self.app(scope, receive, send)
            return
        resp = JSONResponse({"detail": "unauthorized"}, status_code=401)
        await resp(scope, receive, send)
```

**(c) create_app 签名与安装顺序**（:222-239）：签名改 `def create_app(state: AppState, token: str | None = None) -> FastAPI:`；**在现有 `app.add_middleware(CORSMiddleware, ...)` 之前**插入（先 add → 内层；CORS 后 add → 外层包住它）。原 CORS 调用（:233-239 全部参数 + 注释）原样保留：

```python
    if token:
        # 先 add → 内层：CORS（后 add → 外层）先应答 preflight OPTIONS，
        # 401 响应穿出时由 CORS 补放行头（spec §6.1 安装顺序）
        app.add_middleware(TokenAuthMiddleware, token=token)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["null", "http://localhost:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
        allow_private_network=True,
    )
```

**(d) serve() 读 env**（serve 现状在 :387-397——:380-386 是 api_cancel 尾部与 `return app`，不在本步范围。仅动 create_app 调用处，保持现有「先 build_state 后 create_app」两步形态）：

```python
    token = os.getenv("AGENTKEEL_TOKEN") or None   # 未设 = 不启用（webapp 兼容）
    state = build_state()
    app = create_app(state, token=token)
```

- [ ] **Step 6: 跑新用例确认 PASS**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v20_m2_sessions.py -v -k "token or webconfirm"`
Expected: 全 passed

- [ ] **Step 7: 全量回归 + 提交**

Run: `PYTHONUTF8=1 python -m pytest tests/test_v18_web_offline.py tests/test_v18_desktop_api.py -q && PYTHONUTF8=1 python -m pytest tests/ -q`
Expected: 哨兵全绿 + 全量全绿

```bash
git add webserver.py tests/test_v20_m2_sessions.py
git commit -m "feat(m2): bearer token auth middleware and WebConfirm race lock" -m "Pure-ASGI token middleware (Bearer header first, query fallback for SSE, hmac.compare_digest, /api/* only, no echo on failure) installed inner to CORS so preflight bypasses auth and 401s carry CORS headers; disabled entirely when token absent (webapp unaffected). WebConfirm timeout judgement and resolve now share a lock - check-then-assign serialized, nanosecond interleaving window closed per spec 2.1 item 5, with behavioral and structural probe tests.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## Chunk 3: 主进程安全链路（token 全链路 + will-navigate 收窄 + void 收口）

### Task 7: token 生成与全链路注入（主进程 → preload → 渲染端）

spec §6.1 渲染端/主进程侧。链路：`token.ts` 生成（crypto.randomBytes(32).hex）→ index.ts 模块顶层持有 → `new SidecarManager({..., token})` 经构造 options 注入（该类 options 全在构造期定形、`start()` 无参——sidecar.ts:55-63 逐字段拷入私有 readonly）→ spawn env `AGENTKEEL_TOKEN`（服务端 Task 6 已接）→ waitReady 探测带 Bearer header → IPC `auth:token:get` 下发渲染端 → client.ts fetch 带 Bearer、sse.ts EventSource 拼 `?token=`。

**Files:**
- Create: `desktop/src/main/token.ts`
- Test: `desktop/tests/token.test.ts`
- Modify: `desktop/src/main/sidecar.ts`（SidecarOptions.token + spawn env + waitReady header）
- Test: `desktop/tests/sidecar.test.ts`（追加 2 用例）
- Modify: `desktop/src/main/index.ts`（生成 token + 传入 start + ipcMain.handle）
- Modify: `desktop/src/shared/types.ts`（DesktopApi.getToken）
- Modify: `desktop/src/preload/index.ts`
- Modify: `desktop/src/renderer/src/api/client.ts`（setAuthToken/authHeaders 注入 4 处 fetch）
- Modify: `desktop/src/renderer/src/api/client.test.ts`（cancelTurn 精确断言放宽 + Bearer 用例 + afterEach token 复位）
- Modify: `desktop/src/renderer/src/api/sse.ts`（EventSource 拼 ?token=）
- Modify: `desktop/src/renderer/src/api/sse.test.ts`（?token= 用例 + afterEach token 复位）
- Modify: `desktop/src/renderer/src/components/ChatApp.tsx`（mount effect 异步化：token 先落再建连接）
- Modify: `desktop/src/renderer/src/components/Composer.test.tsx`、`desktop/src/renderer/src/components/SidecarGate.test.tsx`（window.api mock 补 getToken——两处 mock 都以 `as DesktopApi` 收口，DesktopApi 增必选成员后缺员即 TS2352，typecheck 红）
- Modify: `desktop/src/renderer/src/components/ChatApp.test.tsx`（补 window.api 全量 mock + FakeEventSource 记 url + 三处 waitFor 守卫 + 新 token 接线用例——现文件无任何 window.api mock，异步化后同步断言全红）

- [ ] **Step 1: 红态——五处测试先行（token / sidecar / client / sse / ChatApp）**

`desktop/tests/token.test.ts` 新建：

```typescript
// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { generateToken } from '../src/main/token'

describe('generateToken（spec §6.1）', () => {
  it('返回 64 个十六进制字符（32 字节随机）', () => {
    expect(generateToken()).toMatch(/^[0-9a-f]{64}$/)
  })

  it('两次调用不重复（随机性）', () => {
    expect(generateToken()).not.toBe(generateToken())
  })
})
```

`desktop/tests/sidecar.test.ts` 追加（进 describe 块内，与现有用例同风格；`stubHappyPath()` / `baseOpts` 是该文件既有助手，beforeEach 已默认 stub fetch 全通过）：

```typescript
  it('waitReady 就绪探测携带 Bearer token（spec §6.1：无 header 则被 401 挡死）', async () => {
    stubHappyPath()
    const fetchMock = vi.fn(async () => ({ ok: true, status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    const m = new SidecarManager({ ...baseOpts, token: 'a'.repeat(64) })
    await expect(m.start()).resolves.toBe(49152)
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit | undefined
    const headers = init?.headers as Record<string, string> | undefined
    expect(headers?.Authorization).toBe(`Bearer ${'a'.repeat(64)}`)
  })

  it('无 token：探测请求不带 Authorization 头（手动启动形态兼容）', async () => {
    stubHappyPath()
    const fetchMock = vi.fn(async () => ({ ok: true, status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    const m = new SidecarManager({ ...baseOpts })
    await expect(m.start()).resolves.toBe(49152)
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit | undefined
    const headers = init?.headers as Record<string, string> | undefined
    expect(headers?.Authorization).toBeUndefined()
  })
```

`desktop/src/renderer/src/api/client.test.ts` 三处：

1. import 区（现 :2-8）改带 `setAuthToken`：

```typescript
import {
  approve,
  cancelTurn,
  getState,
  postTurn,
  setAuthToken,
  setSidecarPort
} from './client'
```

2. 顶部 `afterEach`（现 :10）加 token 复位——`authToken` 是模块级单例，不复位会串染后续用例：

```typescript
afterEach(() => {
  setAuthToken('')
  vi.unstubAllGlobals()
})
```

3. 「approve 序列化 decision；cancelTurn POST 空 body」用例内（现 :76-79）cancelTurn 的精确相等断言放宽——下文 Step 3(f) 合并 authHeaders 后 init 多出 `headers` 键（空 token 时值为 `{}`），`toHaveBeenCalledWith` 全量深比对必红：

```typescript
    await cancelTurn()
    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:49152/api/cancel',
      expect.objectContaining({ method: 'POST' })
    )
```

describe 块内追加 Bearer 用例（假 token 纪律：`'t'.repeat(64)` 是测试专用合成值，与 Composer.test 的 getToken mock 同口径，绝不写真 token）：

```typescript
  it('setAuthToken 后 fetch 带 Authorization Bearer（spec §6.1）', async () => {
    setSidecarPort(49152)
    setAuthToken('t'.repeat(64))
    const fetchMock = vi.fn(async () => new Response(null, { status: 202 }))
    vi.stubGlobal('fetch', fetchMock)
    await postTurn({ message: 'x' })
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit
    expect((init.headers as Record<string, string>).Authorization).toBe(
      `Bearer ${'t'.repeat(64)}`
    )
  })
```

`desktop/src/renderer/src/api/sse.test.ts` 两处：

1. import 区改带 `setAuthToken`（现 :3 `import { setSidecarPort } from './client'`）；顶部 `afterEach`（现 :37）同款加 `setAuthToken('')`。

2. describe 块内追加：

```typescript
  it('setAuthToken 后 EventSource URL 拼 ?token=（原生 ES 不能设 header）', () => {
    setSidecarPort(49152)
    setAuthToken('t'.repeat(64))
    vi.stubGlobal('EventSource', FakeEventSource)
    connectEvents(() => {}, () => {})
    expect(FakeEventSource.last!.url).toBe(
      `http://127.0.0.1:49152/api/events?token=${'t'.repeat(64)}`
    )
  })
```

`desktop/src/renderer/src/components/ChatApp.test.tsx` 四处：

1. import 区补类型（现 :3 是 `import type { EventEnvelope } from '../../../shared/types'`，合并）：

```typescript
import type { DesktopApi, EventEnvelope, SidecarStatus } from '../../../shared/types'
```

describe 体内顶部加 window.api 全量 mock（现文件无任何 window.api mock——(h) 异步 effect 首行就是 `window.api.getToken()`，不补则挂载即 TypeError 全红）；顶层 `afterEach`（现 :45-48）追加一行 `delete (window as { api?: unknown }).api`：

```typescript
  beforeEach(() => {
    window.api = {
      pickFiles: vi.fn(async () => []),
      getStatus: vi.fn(async () => null),
      // 契约要求返回退订函数——桩给 no-op（同 Composer.test 口径）
      onSidecar: (_cb: (s: SidecarStatus) => void): (() => void) => () => {},
      retrySidecar: vi.fn(async () => {}),
      getToken: vi.fn(async () => '')
    } as DesktopApi
  })
```

空串 token → `setAuthToken('')` → 既有用例的 fetch/SSE 断言形状完全不变。

2. FakeEventSource 记 url（现 `constructor(_url: string)` 丢弃参数——新用例要断言 URL）：

```typescript
  constructor(public url: string) {
    FakeEventSource.last = this
  }
```

3. 三处同步断言加 waitFor 守卫——(h) 把 mount effect 异步化后，EventSource 要等 getToken resolve 才构造，`FakeEventSource.last` 初值 null，同步读 `.closed` 直接炸。红态阶段先落守卫无害（同步 effect 下 last 立即赋值，waitFor 立即通过）：

- 「mount：setSidecarPort 生效…」用例（现 :58 render 之后）：加 `await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())` 再断言 `.closed`（EventSource 构造与首次 fetch 在同一同步续体内，waitFor 通过时 fetch 必已被调）；
- 「SSE 接线：message_delta…」用例（现 :74 render 与 :77 act 之间）：加同款 waitFor——否则 `FakeEventSource.last!` 为 null，emit 抛错；
- 「unmount：EventSource close」用例（现 :138 render 与 :139 unmount 之间）：加同款 waitFor——否则连接尚未建立，断言 `closed` 无判别力。

4. describe 块**末尾**追加 token 接线用例（本任务核心红测——钉「token 先于 connectEvents」；放末尾：authToken 是模块单例，本用例跑完把它留在合成值上，后续用例各自的 waitFor/findByText 前置会再经 mock 复位——末尾放置免去这个顺序考量）：

```typescript
  it('getToken 非空 → EventSource URL 带 ?token=（token 先于连接）', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify(SNAP1), { status: 200 }))
    )
    vi.mocked(window.api.getToken).mockResolvedValue('t'.repeat(64))
    render(<ChatApp store={createAgentStore()} port={49152} />)
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    expect(FakeEventSource.last!.url).toContain(`?token=${'t'.repeat(64)}`)
  })
```

红态机理：现实现是同步 effect——mount 即以空 token 构造 EventSource，url 恒无 `?token=`，断言确定性失败；mock 存在但旧 effect 不读它，无异常噪声，红得干净。

- [ ] **Step 2: 跑确认 FAIL**

Run: `cd desktop && pnpm test`
Expected: token.test FAIL（模块不存在）；sidecar 新用例 FAIL（测试 1 断言 spawn env 带 Authorization header，现实现 headers 为 undefined）；client/sse 新用例所在文件 FAIL（setAuthToken 未导出 → import 失败，整文件红）；ChatApp token 用例 FAIL（url 无 `?token=`），同文件既有用例仍绿。注：vitest 经 esbuild 转译**不做类型检查**——SidecarOptions 缺 token 字段的类型错误要到 Step 5 typecheck 才暴露，红态以运行时断言为准

- [ ] **Step 3: 实现**

**(a)** `desktop/src/main/token.ts` 新建：

```typescript
import { randomBytes } from 'node:crypto'

/** Sidecar 会话令牌（spec §6.1）：32 字节随机 → 64 hex 字符。
 *  spawn 时注入 AGENTKEEL_TOKEN env，渲染端经 IPC 取同一值。 */
export function generateToken(): string {
  return randomBytes(32).toString('hex')
}
```

**(b)** `desktop/src/main/sidecar.ts` 四处（该类 options 全在构造期定形——构造函数 :55-63 逐字段拷入私有 readonly，`start()` 无参，token 不走 start 参数）：

- `SidecarOptions` 接口（:5-13）增：

```typescript
  token?: string // spec §6.1：空/缺省=不注入 env、探测不带 header（手动启动形态兼容）
```

- 类私有字段区（:47-53，与 command/args 等并排）增 `private readonly token?: string`；构造函数（:55-63）增 `this.token = opts.token`（其余行不动）
- spawn env 段（:113-123）条件注入：

```typescript
    // env 只覆盖两到三键、其余继承——PATH 必须继承，否则 Windows 找不到 python
    const child = spawn(this.command, this.args, {
      cwd: this.cwd,
      env: {
        ...process.env,
        WEB_PORT: String(port),
        AGENT_WORKSPACE: this.workspace,
        ...(this.token ? { AGENTKEEL_TOKEN: this.token } : {})
      },
      stdio: 'inherit', // dev 期 sidecar 日志直通终端；打包后无控制台静默无害
      windowsHide: true
    })
```

（以现状为基线只增 token 一行 + :113 注释改口，不重排其余键——既有「spawn 带 WEB_PORT / AGENT_WORKSPACE env」用例是无 token 形态，条件展开零键时 env 对象逐键不变，断言不受扰。）
- `waitReady`（:216-236）：fetch 真实形状是 `await fetch(url, { signal: AbortSignal.timeout(2000) })`（:226，I1 单请求硬超时）——headers 并入同一 options 对象，token 从 `this.token` 读，方法签名不动：

```typescript
        // I1：单请求 2s 硬超时——单个挂死请求不再击穿整体 deadline
        const r = await fetch(url, {
          signal: AbortSignal.timeout(2000),
          headers: this.token
            ? { Authorization: `Bearer ${this.token}` }
            : undefined
        })
```

（500ms 轮询 / deadline / cancelled 谓词结构全部原样。）

**(c)** `desktop/src/main/index.ts` 三处：
- import 区（:4 旁）增 `import { generateToken } from './token'`
- 模块顶层（:9 `DEV_URL` 之后）生成一次：

```typescript
const sessionToken = generateToken() // spec §6.1：spawn env 与 IPC 下发同源
```

`SidecarManager` 构造处（:107-111 的 options 对象）增 `token: sessionToken`——`manager.start()`（:145-149）无参不动。
- ipcMain.handle 区（:115-143 既有 handle 旁）增：

```typescript
  ipcMain.handle('auth:token:get', () => sessionToken)
```

（渲染端拿不到时返回空串不如直接让 IPC 抛错——token 是必发件，不设降级。）

**(d)** `desktop/src/shared/types.ts` DesktopApi 增：

```typescript
  /** 取 sidecar 会话令牌（spec §6.1）。fetch 带 Bearer、EventSource 带
   *  ?token=。主进程 spawn 前生成，IPC 下发同一值 */
  getToken(): Promise<string>
```

**(e)** `desktop/src/preload/index.ts` api 对象增：

```typescript
  getToken: (): Promise<string> => ipcRenderer.invoke('auth:token:get')
```

**(f)** `desktop/src/renderer/src/api/client.ts`：

```typescript
let authToken = ''

/** ChatApp mount 时经 IPC 注入（spec §6.1）。空串 = 无令牌形态，全部
 *  fetch 不带 Authorization（手动启动 sidecar 的调试形态） */
export function setAuthToken(t: string): void {
  authToken = t
}

/** sse.ts 拼 EventSource query 用（EventSource 无法设自定义 header） */
export function getAuthToken(): string {
  return authToken
}

function authHeaders(): Record<string, string> {
  return authToken ? { Authorization: `Bearer ${authToken}` } : {}
}
```

四处 fetch 全部合并 authHeaders()：postTurn/getState/approve/cancelTurn 的 headers 改 `headers: { ...authHeaders(), 'Content-Type': 'application/json' }`（cancelTurn 无 Content-Type，只 `{ ...authHeaders() }`；getState 只 `{ headers: authHeaders() }`）。

（client.test.ts 无需在本步再动——:76-79 的 cancelTurn 断言放宽与 Bearer 用例已在 Step 1 红态节落位，随本步转绿。）

**(g)** `desktop/src/renderer/src/api/sse.ts`（:34 EventSource 构造）：

```typescript
import { getBaseUrl, getAuthToken } from './client'
// ...
  const tokenQs = getAuthToken()
    ? `?token=${encodeURIComponent(getAuthToken())}`
    : ''
  const source = new EventSource(`${getBaseUrl()}/api/events${tokenQs}`)
```

**(h)** `desktop/src/renderer/src/components/ChatApp.tsx`——mount effect 异步化（评审致命项：若按「`getToken().then(setAuthToken)` 独立 effect」实现，effect 按声明序执行，SSE effect 在前——EventSource 构造时 `getAuthToken()` 恒为空串；鉴权开启即 401，且原生 EventSource 对 401 不重试，SSE 死锁。token 必须先落位再建连接，两件事合并进同一 effect 的同一 async 续体）。现 :57-73 整段替换为：

```tsx
  // SSE 接线：mount 一次；token 先经 IPC 落位再建连接（同一 async 续体
  // 保证 EventSource 构造时 authToken 已就绪）；端口流动（重试换端口）
  // 时重建连接
  useEffect(() => {
    let conn: EventsConnection | null = null
    let disposed = false
    void (async () => {
      try {
        const t = await window.api.getToken()
        if (!disposed) setAuthToken(t)
      } catch {
        if (!disposed) setAuthToken('') // IPC 失败按无令牌形态走，不炸装配
      }
      if (disposed) return
      setSidecarPort(port)
      conn = connectEvents(
        (e) => {
          // turn_error 不走 refreshState 链（applyEvent 不置 needsRefresh，M1
          // 同水位）——但「本轮」标注随本轮终局归零是统一不变量：成功轮/
          // 中断轮经 refreshState 归零，失败轮在此特判（评审 I-1：否则
          // turnOverride 残留，徽章（本轮）标注跨轮说谎）
          if (e.type === 'turn_error') store.setState({ turnOverride: null })
          applyEvent(store, e)
        },
        (connected) => store.setState({ connected })
      )
      void refreshState() // 初次：历史重放 + 徽章 + 选择器列表
    })()
    return () => {
      disposed = true
      conn?.close()
    }
  }, [port, store])
```

（import 两处合并：:7 行改 `import { approve, getState, setSidecarPort, setAuthToken } from '../api/client'`；:9 行改 `import { connectEvents, type EventsConnection } from '../api/sse'`。disposed 守卫处理「getToken 在飞时卸载」——conn 保持 null，清理无操作。refreshState 本体 :33-55 与 needsRefresh effect :76-78 一字不动。）

**(i)** `Composer.test.tsx` / `SidecarGate.test.tsx` 的 window.api mock 各补一行——两处都以 `as DesktopApi` 收口（Composer beforeEach :31-37、SidecarGate stubApi :14-23），DesktopApi 增必选成员后对象字面量缺员即 TS2352（两类型互不可赋值，`as` 直接红），typecheck 关口必炸——补齐：

```typescript
  getToken: vi.fn(async () => 't'.repeat(64)),
```

（Composer.test 加在 :36 `retrySidecar` 行后；SidecarGate 的 stubApi 返回对象里同样加，该文件 vi 已在 import 区。ChatApp.test.tsx 的 beforeEach mock 与守卫已在 Step 1 落位，本步不再动。三处口径统一：合成值 `'t'.repeat(64)`，绝不写真 token——与 Chunk 5 各组件测试的 window.api mock 同一规则。）

- [ ] **Step 4: 跑全部确认 PASS**

Run: `cd desktop && pnpm test && pnpm typecheck`
Expected: 全绿（vitest 现有 ≥80 + 新 7：token 2 + sidecar 2 + client 1 + sse 1 + ChatApp 1；typecheck 零错——Composer/SidecarGate mock 已补齐 DesktopApi 形状）

- [ ] **Step 5: 提交**

```bash
git add desktop/src/main/token.ts desktop/tests/token.test.ts desktop/src/main/sidecar.ts desktop/tests/sidecar.test.ts desktop/src/main/index.ts desktop/src/shared/types.ts desktop/src/preload/index.ts desktop/src/renderer/src/api/client.ts desktop/src/renderer/src/api/client.test.ts desktop/src/renderer/src/api/sse.ts desktop/src/renderer/src/api/sse.test.ts desktop/src/renderer/src/components/ChatApp.tsx desktop/src/renderer/src/components/ChatApp.test.tsx desktop/src/renderer/src/components/Composer.test.tsx desktop/src/renderer/src/components/SidecarGate.test.tsx
git commit -m "feat(m2): sidecar session token end-to-end" -m "crypto.randomBytes(32).hex generated in main, injected via SidecarManager constructor options as AGENTKEEL_TOKEN spawn env (server-side middleware from previous task), waitReady probe carries Bearer header, token delivered to renderer over auth:token:get IPC. ChatApp mount effect goes async: getToken resolves before setSidecarPort + connectEvents so EventSource (no custom headers possible, appends ?token=) never races the token - a then()-style side effect loses to the synchronous connect and deadlocks on 401. Absent token = plain mode with no header, manual-start compatible.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 8: will-navigate 收窄 + void 双落点收口 + .gitignore

spec §6.2 + §2.1 第 6 项（㊵ ㉗ 挂账）。三件独立小改同一提交。

**Files:**
- Modify: `desktop/src/main/url-gate.ts`（增 isSelfPageUrl 纯函数；**isLocalUrl 一字不动**——钉死语义）
- Test: `desktop/tests/url-gate.test.ts`（追加 describe）
- Modify: `desktop/src/main/index.ts:50-55`（will-navigate 分支）
- Modify: `desktop/src/renderer/src/api/client.ts`（approve/cancelTurn 返回 TurnResult）
- Modify: `desktop/src/renderer/src/components/ChatApp.tsx`（approve 消费返回值——Task 7 已重排 mount effect 致行号漂移，按内容定位：ApprovalModal 的 `onApprove={(reqId, d: ApprovalDecision) => void approve(reqId, d)}` 行）
- Modify: `desktop/src/renderer/src/components/Composer.tsx:114`（cancelTurn 消费返回值）
- Modify: `desktop/src/renderer/src/components/Composer.test.tsx`（cancelTurn mock 补返回值 + 新用例）
- （`desktop/src/renderer/src/api/client.test.ts` 本任务零改动——cancelTurn 断言放宽与 Bearer 用例已随 Task 7 的 authHeaders 合并在其 Step 1 落位）
- Modify: `desktop/.gitignore`（增 test-results/）

- [ ] **Step 1: 红态——url-gate.test.ts 追加**

```typescript
// M2 will-navigate 收窄（spec §6.2，挂账 52）：prod 态只放行自身页面。
// isLocalUrl 对 file: 恒 true 的语义不变（那是给 setWindowOpenHandler
// 和 dev 态用的）——收窄靠新函数，不动旧函数
describe('isSelfPageUrl', () => {
  const cur = 'file:///D:/repo/out/renderer/index.html'

  it('放行自身页面：同 file: + 同 pathname + 同 search（hash 变化也放行）', () => {
    expect(isSelfPageUrl(cur, cur)).toBe(true)
    expect(isSelfPageUrl(cur + '#hash', cur)).toBe(true)
    expect(isSelfPageUrl(cur + '?x=1', cur)).toBe(false) // search 不同即拦
  })

  it('拦截同协议不同路径的本地 file:（挂账 52 主场景）', () => {
    expect(isSelfPageUrl('file:///C:/Windows/notepad.exe', cur)).toBe(false)
    expect(isSelfPageUrl('file:///D:/repo/other.html', cur)).toBe(false)
  })

  it('拦截远程 http(s)', () => {
    expect(isSelfPageUrl('https://example.com/', cur)).toBe(false)
  })

  it('当前 URL 不可解析（初载前 getURL()==""）一律拦截（fail-closed）', () => {
    expect(isSelfPageUrl(cur, '')).toBe(false)
  })

  it('畸形 URL 返回 false（catch 兜底，不抛）', () => {
    expect(isSelfPageUrl('not a url', cur)).toBe(false)
  })
})
```

（import 行增补 isSelfPageUrl——现 :2 是 `import { externalOpenable, isLocalUrl } from '../src/main/url-gate'`。）

- [ ] **Step 2: 跑确认 FAIL**

Run: `cd desktop && pnpm test -- url-gate`
Expected: FAIL（isSelfPageUrl 未导出）

- [ ] **Step 3: 实现**

**(a)** `desktop/src/main/url-gate.ts` 追加：

```typescript
/** M2 will-navigate 收窄（spec §6.2，挂账 52）：prod 态只放行应用自身
 *  页面——file: 协议且 pathname+search 与当前页一致（hash 变化放行）。
 *  isLocalUrl 不动（setWindowOpenHandler 与 dev 态仍用，语义钉死）。 */
export function isSelfPageUrl(url: string, currentUrl: string): boolean {
  try {
    const next = new URL(url)
    const cur = new URL(currentUrl)
    return (
      next.protocol === 'file:' &&
      cur.protocol === 'file:' &&
      next.pathname === cur.pathname &&
      next.search === cur.search
    )
  } catch {
    return false
  }
}
```

**(b)** `desktop/src/main/index.ts` :50-55 will-navigate 替换（import 行现 :5 已是 `import { externalOpenable, isLocalUrl } from './url-gate'`——externalOpenable 已在，仅增补 isSelfPageUrl）：

```typescript
  w.webContents.on('will-navigate', (e, url) => {
    // M2 收窄（spec §6.2，挂账 52）：prod 态（file: 加载）只放行自身页面
    // ——同页 hash 变化/程序性 reload 放行，其余一律 preventDefault；
    // 可外抛的（http/https）交系统浏览器，file: 等不可外抛的直接拦死。
    // dev 态（5173 HMR reload）行为不变：isLocalUrl 判本地
    if (isDev && DEV_URL) {
      if (!isLocalUrl(url)) {
        e.preventDefault()
        openExternally(url)
      }
      return
    }
    if (!isSelfPageUrl(url, w.webContents.getURL())) {
      e.preventDefault()
      if (externalOpenable(url)) openExternally(url)
    }
  })
```

（setWindowOpenHandler :46-49 一字不动。）

**(c)** `desktop/src/renderer/src/api/client.ts`——approve/cancelTurn 签名收口为 TurnResult（㉗；fetch reject 映射进联合，与 postTurn 同法）：

```typescript
/** POST 审批决策；网络层错误与非 2xx 一律映射进联合（调用方消费
 *  res.ok，失败置 sendError——㉗ 收口，不再裸 void 丢错） */
export async function approve(
  reqId: string,
  decision: ApprovalDecision
): Promise<TurnResult> {
  let r: Response
  try {
    r = await fetch(`${baseUrl}/api/approve/${reqId}`, {
      method: 'POST',
      headers: { ...authHeaders(), 'Content-Type': 'application/json' },
      body: JSON.stringify({ decision })
    })
  } catch {
    return { ok: false, code: 0, detail: '无法连接 sidecar（可能正在重启）' }
  }
  if (r.ok) return { ok: true }
  return { ok: false, code: r.status, detail: await readDetail(r, `HTTP ${r.status}`) }
}

/** POST /api/cancel 空 body；收口同 approve（㉗） */
export async function cancelTurn(): Promise<TurnResult> {
  let r: Response
  try {
    r = await fetch(`${baseUrl}/api/cancel`, {
      method: 'POST',
      headers: { ...authHeaders() }
    })
  } catch {
    return { ok: false, code: 0, detail: '无法连接 sidecar（可能正在重启）' }
  }
  if (r.ok) return { ok: true }
  return { ok: false, code: r.status, detail: await readDetail(r, `HTTP ${r.status}`) }
}
```

**(d)** ChatApp.tsx 的 ApprovalModal onApprove 消费（Task 7 重排过 mount effect，行号以内容定位）：

```tsx
          onApprove={(reqId, d: ApprovalDecision) => {
            void approve(reqId, d).then((res) => {
              if (!res.ok) {
                useUiStore.getState().setSendError(`审批提交失败：${res.detail}`)
              }
            })
          }}
```

（ChatApp 若未 import useUiStore 则补 `import { useUiStore } from '../stores/uiStore'`。）

**(e)** `Composer.tsx:114` 消费（Composer 已 import useUiStore）：

```tsx
          <button
            className="danger"
            onClick={() => {
              void cancelTurn().then((res) => {
                if (!res.ok) {
                  useUiStore.getState().setSendError(`取消失败：${res.detail}`)
                }
              })
            }}
          >
```

**(f)** `Composer.test.tsx`：beforeEach 里 `cancelTurnMock.mockReset()` 后补 `cancelTurnMock.mockResolvedValue({ ok: true })`；追加一用例（渲染前置同「busy 态发送键变停止」用例——busy 置位 + 停止键点击；断言走 findByText 异步落盘，风格同文件既有 `.toBeTruthy()`，不用 jest-dom 匹配器）：

```typescript
  it('cancelTurn 失败 → sendError 显示 detail（㉗ 收口）', async () => {
    const store = createAgentStore()
    store.setState({ busy: true })
    cancelTurnMock.mockResolvedValue({ ok: false, code: 0, detail: 'boom' })
    const user = userEvent.setup()
    render(<Composer store={store} />)
    await user.click(screen.getByRole('button', { name: '停止' }))
    expect(await screen.findByText(/取消失败：boom/)).toBeTruthy()
  })
```

**(g)** `desktop/.gitignore` 追加一行（㊵；已核：playwright.config.ts 未设 outputDir → 默认 `test-results/`（config 目录相对），reporter 是 line 不产 playwright-report/——只补这一行即可）：

```
test-results/
```

- [ ] **Step 4: 跑全部确认 PASS**

Run: `cd desktop && pnpm test && pnpm typecheck`
Expected: 全绿（新增 url-gate 5 + composer 1；既有用例零回归——approve/cancelTurn 的 mock 形状已同步）

- [ ] **Step 5: 提交**

```bash
git add desktop/src/main/url-gate.ts desktop/tests/url-gate.test.ts desktop/src/main/index.ts desktop/src/renderer/src/api/client.ts desktop/src/renderer/src/components/ChatApp.tsx desktop/src/renderer/src/components/Composer.tsx desktop/src/renderer/src/components/Composer.test.tsx desktop/.gitignore
git commit -m "feat(m2): will-navigate narrowed to self page, void call sites closed" -m "Per spec 6.2: prod navigation gate switches from isLocalUrl (which admits any file: URL) to isSelfPageUrl - same protocol, pathname and search only, hash allowed, fail-closed on unparseable current URL; dev HMR path keeps isLocalUrl. approve/cancelTurn now return TurnResult with fetch-reject mapped into the union; Composer and ChatApp consume res.ok into sendError instead of bare void (ledger 27). desktop/.gitignore gains test-results/ (ledger 40).

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## Chunk 4: 渲染端会话数据层（types/client 扩展 → sessionStore + 跨会话过滤）

### Task 9: shared types 扩展 + client sessions/workspace API

spec §4.1 端点面在渲染端的镜像。types 是三端单一事实源（main/preload/renderer 仅 import type）。

**Files:**
- Modify: `desktop/src/shared/types.ts`
- Modify: `desktop/src/renderer/src/api/client.ts`
- Test: `desktop/src/renderer/src/api/client.test.ts`（追加）

- [ ] **Step 1: 红态——client.test.ts 追加**

```typescript
  // ── M2 sessions/workspace（spec §4.1） ──────────────────────────
  it('getSessions/createSession/activateSession/deleteSession 端点与载荷', async () => {
    setSidecarPort(49152)
    const snap = { sessions: [{ session_id: 'a', title: 'A', created_at: '',
      updated_at: '', busy: false }], active_id: 'a' }
    const fetchMock = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const u = String(url)
      if (u.endsWith('/api/sessions') && init?.method === 'POST')
        return new Response(JSON.stringify({ session_id: 'b', title: '新会话',
          created_at: '', updated_at: '', busy: false }), { status: 201 })
      return new Response(JSON.stringify(snap), { status: 200 })
    })
    vi.stubGlobal('fetch', fetchMock)
    expect(await getSessions()).toEqual(snap)
    expect(await createSession()).toMatchObject({ session_id: 'b' })
    await activateSession('b')
    await deleteSession('b')
    const calls = fetchMock.mock.calls.map((c) => `${c[1]?.method ?? 'GET'} ${c[0]}`)
    expect(calls).toContain('POST http://127.0.0.1:49152/api/sessions')
    expect(calls).toContain('POST http://127.0.0.1:49152/api/sessions/b/activate')
    expect(calls).toContain('DELETE http://127.0.0.1:49152/api/sessions/b')
  })

  it('getState 可带 session_id；getWorkspaceTree/file 参数与类型', async () => {
    setSidecarPort(49152)
    const fetchMock = vi.fn(async (url: RequestInfo | URL) =>
      new Response(JSON.stringify(
        String(url).includes('workspace/file')
          ? { path: 'a.md', content: 'x', truncated: false }
          : String(url).includes('workspace/tree')
            ? { root: '/', nodes: [], truncated: false }
            : { busy: false, history: [], route_mode: 'auto', profile: 'p',
                cum_prompt: 0, cum_completion: 0, route_modes: [],
                available_profiles: [], pending_approval: null,
                session_id: 'a', file_activity: [] }),
        { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    await getState('a')
    await getWorkspaceTree()
    const fp = await getWorkspaceFile('a.md')
    expect(fp).toEqual({ path: 'a.md', content: 'x', truncated: false })
    expect(String(fetchMock.mock.calls[0]?.[0])).toContain('session_id=a')
  })

  it('鉴权：getSessions 携 Bearer header（setAuthToken 注入）', async () => {
    setSidecarPort(49152)
    setAuthToken('t'.repeat(64))
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify({ sessions: [], active_id: '' }), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    await getSessions()
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit
    expect((init.headers as Record<string, string>).Authorization)
      .toBe(`Bearer ${'t'.repeat(64)}`)
  })
```

（文件头 import 补 getSessions/createSession/activateSession/deleteSession/getWorkspaceTree/getWorkspaceFile/setAuthToken。token 复位不在用例内手写——Task 7 Step 1 已给本文件的 afterEach 加 `setAuthToken('')` 全局复位，风格对齐。）

- [ ] **Step 2: 跑确认 FAIL**

Run: `cd desktop && pnpm test -- client`
Expected: FAIL（getSessions 未导出——import 报 undefined 调用即抛）

- [ ] **Step 3: 实现**

**(a)** `desktop/src/shared/types.ts` 追加（StateSnapshot 之前）：

```typescript
// ── M2 会话与工作空间（spec §4.1） ────────────────────────────────
export interface SessionSummary {
  session_id: string
  title: string
  created_at: string
  updated_at: string
  busy: boolean
}

export interface SessionsSnapshot {
  sessions: SessionSummary[]
  active_id: string
}

export interface TreeNode {
  name: string
  path: string
  type: 'file' | 'dir'
  children?: TreeNode[]
}

export interface TreeResponse {
  root: string
  nodes: TreeNode[]
  truncated: boolean
}

export interface FilePreviewResponse {
  path: string
  content: string
  truncated: boolean
}

/** 文件活动条目（服务端从 write_file 收尾推导，spec §5.4） */
export interface FileActivityEntry {
  ts: string
  name: string
  path: string
  ok: boolean
  diff_preview: string
}
```

`StateSnapshot` 增两键：

```typescript
  session_id: string
  file_activity: FileActivityEntry[]
```

（`TurnRequestPayload` 不在 types.ts——它定义在 client.ts:16-21，随 (b) 一起改。）

**(b)** `desktop/src/renderer/src/api/client.ts` 追加六函数（全部带 authHeaders，非 200 抛 Error 由调用方 catch 提示）；另给 `TurnRequestPayload`（:16-21）增可选键：

```typescript
  session_id?: string
```

import 区并入现 :1 行（该行现是 `import type { StateSnapshot } from '../../../shared/types'`，合并后为——四名来自 (a) 追加到 shared/types.ts 的导出）：

```typescript
import type {
  StateSnapshot, SessionsSnapshot, SessionSummary,
  TreeResponse, FilePreviewResponse
} from '../../../shared/types'
```

/** GET /api/sessions（spec §4.1：updated_at 降序 + active_id） */
export async function getSessions(): Promise<SessionsSnapshot> {
  const r = await fetch(`${baseUrl}/api/sessions`, { headers: authHeaders() })
  if (!r.ok) throw new Error(`GET /api/sessions -> ${r.status}`)
  return (await r.json()) as SessionsSnapshot
}

/** POST /api/sessions：新建并切换活跃（busy 放行，spec §4.1） */
export async function createSession(): Promise<SessionSummary> {
  const r = await fetch(`${baseUrl}/api/sessions`, {
    method: 'POST', headers: { ...authHeaders() }
  })
  if (!r.ok) throw new Error(`POST /api/sessions -> ${r.status}`)
  return (await r.json()) as SessionSummary
}

/** POST /api/sessions/{sid}/activate（切换不断 turn，spec §4.2） */
export async function activateSession(sid: string): Promise<void> {
  const r = await fetch(`${baseUrl}/api/sessions/${sid}/activate`, {
    method: 'POST', headers: { ...authHeaders() }
  })
  if (!r.ok) throw new Error(`POST activate(${sid}) -> ${r.status}`)
}

/** DELETE /api/sessions/{sid}（busy owner 409 由调用方 catch 提示） */
export async function deleteSession(sid: string): Promise<void> {
  const r = await fetch(`${baseUrl}/api/sessions/${sid}`, {
    method: 'DELETE', headers: { ...authHeaders() }
  })
  if (!r.ok) throw new Error(`DELETE ${sid} -> ${r.status}`)
}

export async function getWorkspaceTree(): Promise<TreeResponse> {
  const r = await fetch(`${baseUrl}/api/workspace/tree`, { headers: authHeaders() })
  if (!r.ok) throw new Error(`GET /api/workspace/tree -> ${r.status}`)
  return (await r.json()) as TreeResponse
}

export async function getWorkspaceFile(path: string): Promise<FilePreviewResponse> {
  const r = await fetch(
    `${baseUrl}/api/workspace/file?path=${encodeURIComponent(path)}`,
    { headers: authHeaders() }
  )
  if (!r.ok) throw new Error(`GET /api/workspace/file -> ${r.status}`)
  return (await r.json()) as FilePreviewResponse
}
```

`getState` 增可选参会话（headers 保持 Task 7 的 authHeaders 形态）：

```typescript
export async function getState(sessionId?: string): Promise<StateSnapshot> {
  const q = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : ''
  const r = await fetch(`${baseUrl}/api/state${q}`, { headers: authHeaders() })
  if (!r.ok) throw new Error(`GET /api/state -> ${r.status}`)
  return (await r.json()) as StateSnapshot
}
```

- [ ] **Step 4: 跑确认 PASS**

Run: `cd desktop && pnpm test -- client && pnpm typecheck`
Expected: 新 3 用例绿 + typecheck 绿。说明：既有测试里 StateSnapshot 形状的 mock（如 ChatApp.test.tsx 的 SNAP1）缺新两键**不会**触发类型错——client 侧 `as StateSnapshot` 断言不吃 mock 形状检查；运行时消费（`snap.file_activity`）发生在 Task 11 的 ChatApp 重构，届时随 mockFetch 改造一并补键。

- [ ] **Step 5: 提交**

```bash
git add desktop/src/shared/types.ts desktop/src/renderer/src/api/client.ts desktop/src/renderer/src/api/client.test.ts
git commit -m "feat(m2): renderer client gains sessions and workspace APIs" -m "Types mirror spec 4.1 (SessionSummary/SessionsSnapshot/TreeNode/TreeResponse/FilePreviewResponse/FileActivityEntry), StateSnapshot grows session_id and file_activity, TurnRequestPayload grows optional session_id, six client functions all merging authHeaders, getState takes an optional session id. Cast-based response parsing keeps existing snapshot mocks green until Task 11 rewires ChatApp tests.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 10: sessionStore 切片（缓存/草稿/标记）+ applyEvent 跨会话过滤

spec §5.2 + §5.3。**卡片视图缓存整组捆**（spec 评审 Round 2 钉死）：timeline 只携带 callIndex 引用，tools 载荷与 plan 是 agentStore 全局单份——只缓存 timeline 会让非 dirty 切回渲染**其他会话同名 call_index 载荷**（串线比丢卡更糟）。LRU 不设：human-scale 会话数，全量常驻接受。

**Files:**
- Modify: `desktop/src/renderer/src/stores/agentStore.ts`（导出 ToolMap 类型）
- Create: `desktop/src/renderer/src/stores/sessionStore.ts`
- Test: `desktop/src/renderer/src/stores/sessionStore.test.ts`（新建）
- Modify: `desktop/src/renderer/src/events/applyEvent.ts`（第三参 opts）
- Test: `desktop/src/renderer/src/events/applyEvent.test.ts`（追加）

- [ ] **Step 1: 红态——sessionStore.test.ts 新建 + applyEvent.test.ts 追加**

`desktop/src/renderer/src/stores/sessionStore.test.ts`：

```typescript
import { beforeEach, describe, expect, it } from 'vitest'
import { createSessionStore, type CachedView } from './sessionStore'
import type { SessionSummary } from '../../../shared/types'

function sum(sid: string, busy = false): SessionSummary {
  return { session_id: sid, title: `T-${sid}`, created_at: '',
           updated_at: sid, busy }
}

const viewA: CachedView = {
  timeline: [{ kind: 'tool', callIndex: 1 }],
  tools: { 1: { call_index: 1, name: 'write_file',
                arguments: { path: 'a.txt', content: 'x' }, status: 'done' } },
  plan: [{ id: 'p1', task: '做事', status: 'done' }]
}

describe('sessionStore', () => {
  let st: ReturnType<typeof createSessionStore>
  beforeEach(() => { st = createSessionStore() })

  it('setSessions 落快照并同步 busy 标记（两级 busy 的快照级）', () => {
    st.getState().setSessions({ sessions: [sum('a', true), sum('b')],
                                active_id: 'a' })
    const s = st.getState()
    expect(s.sessions).toHaveLength(2)
    expect(s.activeId).toBe('a')
    expect(s.marks.a?.busy).toBe(true)
    expect(s.marks.b?.busy).toBe(false)
  })

  it('草稿按会话隔离，缺省空串', () => {
    st.getState().setDraft('a', 'A 的草稿')
    st.getState().setDraft('b', 'B 的草稿')
    expect(st.getState().getDraft('a')).toBe('A 的草稿')
    expect(st.getState().getDraft('c')).toBe('')
  })

  it('setMark 合并 patch（busy/dirty 互不覆盖）', () => {
    st.getState().setMark('a', { dirty: true })
    st.getState().setMark('a', { busy: true })
    expect(st.getState().marks.a).toEqual({ busy: true, dirty: true })
  })

  it('卡片视图缓存整组捆：stow/peek 往返带 tools 载荷与 plan（串线防线）', () => {
    st.getState().stow('a', viewA)
    const back = st.getState().peek('a')
    expect(back?.tools[1]?.name).toBe('write_file')   // 载荷随行
    expect(back?.plan).toEqual(viewA.plan)
    expect(back?.timeline).toEqual(viewA.timeline)
    expect(st.getState().peek('ghost')).toBeUndefined()
  })

  it('setActivity 按 session_id 分键', () => {
    st.getState().setActivity('a', [{ ts: '', name: 'write_file',
      path: 'a.txt', ok: true, diff_preview: '' }])
    expect(st.getState().activityBySession.a).toHaveLength(1)
  })
})
```

`desktop/src/renderer/src/events/applyEvent.test.ts` 追加（文件尾部）：

```typescript
// ── M2 跨会话过滤（spec §5.3） ──────────────────────────────────
describe('applyEvent 跨会话过滤', () => {
  it('非活跃会话事件转 onBackground，store 零变更', () => {
    const st = createAgentStore()
    const bg: string[] = []
    applyEvent(st, env('message_delta', { text: 'x', session_id: 'B' }),
      { activeId: 'A', onBackground: (e) => bg.push(e.type) })
    const s = st.getState()
    expect(s.timeline).toHaveLength(0)
    expect(bg).toEqual(['message_delta'])
  })

  it('活跃会话事件照常进 store（session_id 匹配）', () => {
    const st = createAgentStore()
    applyEvent(st, env('turn_started', { session_id: 'A' }),
      { activeId: 'A' })
    expect(st.getState().busy).toBe(true)
    expect(st.getState().timeline).toHaveLength(1)
  })

  it('无 session_id 的事件（resync 哨兵等）按活跃处理不过滤', () => {
    const st = createAgentStore()
    applyEvent(st, env('resync'), { activeId: 'A', onBackground: () => {
      throw new Error('不该进背景路径')
    } })
    expect(st.getState().needsRefresh).toBe(true)
  })
})
```

（沿用该文件现有 `env`/`createAgentStore` helpers；若 `resync` 用例与现有 resync 断言字段有出入，以现有 resync 用例断言的 store 变化为准调整最后一行。）

- [ ] **Step 2: 跑确认 FAIL**

Run: `cd desktop && pnpm test -- sessionStore applyEvent`
Expected: FAIL（createSessionStore 未导出 + 非活跃事件仍进 store：timeline 长度 1 ≠ 0——applyEvent 运行时忽略多余第三参，不会抛错，红点在断言）

- [ ] **Step 3: 实现**

**(a)** `desktop/src/renderer/src/stores/agentStore.ts`：`ToolItem` 定义旁导出工具映射类型，`AgentState.tools` 字段类型同步替换（同型，零行为差）：

```typescript
export type ToolMap = Record<number, ToolCallPayload & { status: 'running' | 'done' }>
```

**(b)** `desktop/src/renderer/src/stores/sessionStore.ts` 新建（import 来源实证：`PlanStep` 定义在 shared/types.ts:41，agentStore.ts:2-7 只 import 不 re-export——故 PlanStep 从 `'../../../shared/types'` 取；`TimelineItem` 在 agentStore.ts:30、`ToolMap` 是本任务 (a) 新导出，两者从 `'./agentStore'` 取）：

```typescript
import { create } from 'zustand'
import type {
  FileActivityEntry, PlanStep, SessionSummary
} from '../../../shared/types'
import type { TimelineItem, ToolMap } from './agentStore'

/** 卡片视图缓存整组捆（spec §5.2）：timeline 只携带 callIndex 引用，
 *  tools 载荷与 plan 是 agentStore 全局单份——缓存必须三件一起走，
 *  否则非 dirty 切回会拿别的会话同名 call_index 载荷渲染（串线）。 */
export interface CachedView {
  timeline: TimelineItem[]
  tools: ToolMap
  plan: PlanStep[] | null
}

export interface SessionMarks {
  busy: boolean
  /** 后台会话有未读终局（三事件置位，spec §5.3），切回时强制重刷 */
  dirty: boolean
}

export interface SessionState {
  sessions: SessionSummary[]
  activeId: string
  marks: Record<string, SessionMarks>
  /** 每会话输入草稿（text-only，spec §5.2 YAGNI：附件暂全局） */
  drafts: Record<string, string>
  cache: Record<string, CachedView>
  activityBySession: Record<string, FileActivityEntry[]>
  setSessions(snap: { sessions: SessionSummary[]; active_id: string }): void
  setActive(id: string): void
  setDraft(sid: string, text: string): void
  getDraft(sid: string): string
  setMark(sid: string, patch: Partial<SessionMarks>): void
  stow(sid: string, view: CachedView): void
  /** 读不清（缓存常驻，LRU 不设——human-scale 接受，spec §5.2） */
  peek(sid: string): CachedView | undefined
  setActivity(sid: string, items: FileActivityEntry[]): void
}

export function createSessionStore() {
  return create<SessionState>((set, get) => ({
    sessions: [],
    activeId: '',
    marks: {},
    drafts: {},
    cache: {},
    activityBySession: {},
    setSessions: (snap) =>
      set((s) => {
        const marks = { ...s.marks }
        for (const it of snap.sessions) {
          marks[it.session_id] = {
            ...marks[it.session_id],
            busy: it.busy || marks[it.session_id]?.busy === true,
            dirty: marks[it.session_id]?.dirty ?? false
          }
        }
        return { sessions: snap.sessions, activeId: snap.active_id, marks }
      }),
    setActive: (id) => set({ activeId: id }),
    setDraft: (sid, text) =>
      set((s) => ({ drafts: { ...s.drafts, [sid]: text } })),
    getDraft: (sid) => get().drafts[sid] ?? '',
    setMark: (sid, patch) =>
      set((s) => ({
        marks: {
          ...s.marks,
          [sid]: {
            busy: s.marks[sid]?.busy ?? false,
            dirty: s.marks[sid]?.dirty ?? false,
            ...patch
          }
        }
      })),
    stow: (sid, view) => set((s) => ({ cache: { ...s.cache, [sid]: view } })),
    peek: (sid) => get().cache[sid],
    setActivity: (sid, items) =>
      set((s) => ({ activityBySession: { ...s.activityBySession, [sid]: items } }))
  }))
}

/** 应用单例（工厂同理由：测试自建实例防串染） */
export const useSessionStore = createSessionStore()
```

> setSessions 的 busy 合并语义：快照 busy 与事件级 busy 取 OR——快照刷新间隙事件侧刚置 true 不被覆盖回 false。dirty 只增不减（切回时由 ChatApp 显式清）。

**(c)** `desktop/src/renderer/src/events/applyEvent.ts`：签名与入口加第三参（switch 主体原样不动；现 :65 的 `const s = store.getState()` **保留原地**——位于 sid 守卫之后、switch 之前，不前移不删除，守卫只在它上方插一段）：

```typescript
export interface ApplyOpts {
  /** 当前活跃会话 id——env.data.session_id 与它不同的事件转 onBackground */
  activeId: string
  onBackground?: (env: EventEnvelope) => void
}

export function applyEvent(store: Store, env: EventEnvelope,
                           opts?: ApplyOpts): void {
  // 服务端 emit 闭包统一注入 session_id（spec §3.3）；resync 哨兵由
  // bus 层直发不经 emit，无 session_id——按活跃处理（全清语义本就全局）
  const sid = (env.data as { session_id?: string }).session_id
  if (opts && sid && sid !== opts.activeId) {
    opts.onBackground?.(env)
    return
  }
  const s = store.getState()   // ← 现 :65 原行，位置不动
  // ……原 switch 全体原样
}
```

- [ ] **Step 4: 跑确认 PASS**

Run: `cd desktop && pnpm test -- sessionStore applyEvent agentStore && pnpm typecheck`
Expected: 全绿（applyEvent 现有用例不带 opts → 走原路径零回归）

- [ ] **Step 5: 提交**

```bash
git add desktop/src/renderer/src/stores/sessionStore.ts desktop/src/renderer/src/stores/sessionStore.test.ts desktop/src/renderer/src/stores/agentStore.ts desktop/src/renderer/src/events/applyEvent.ts desktop/src/renderer/src/events/applyEvent.test.ts
git commit -m "feat(m2): session store slice and cross-session event filtering" -m "Per-session marks (two-level busy OR-merged, sticky dirty), text-only drafts, card-view cache stowed as one bundle (timeline + tool payloads + plan - caching timeline alone would cross-wire call_index payloads across sessions), per-session file activity projection. applyEvent gains optional ApplyOpts - events whose session_id differs from activeId divert to onBackground, sid-less envelopes (resync sentinel) keep active-session semantics.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

## Chunk 5: 三栏装配（SessionList + ChatApp 重构 + 气泡化 + 标题）

### Task 11: 三栏装配（SessionList + ChatApp 重构 + 气泡化 + 标题）

spec §5.1/§5.5。ChatApp 从单列升级为三栏 shell；切换逻辑（缓存/恢复/dirty 强刷）落在本任务——渲染端核心装配点。右面板本任务只占位（Task 12 落组件）。

**ChatApp.test.tsx 现有 5 用例必须同步改造**：M2 后 mount 会同时打 `/api/state` 与 `/api/sessions`，现 fetch mock 全端点同响应会把 SessionsSnapshot 形状灌进 setSessions（sessions undefined → SessionList 渲染崩）。改造方案 = URL 分流 helper + SNAP 补两键 + 每 render 注入新 sessionStore（隔离 marks/cache 串染）。

> **对 spec §5.1/§5.2 的三点显式偏离（M2 骨架 YAGNI，落 §8.2 台账）**：①列表条目不显示 updated_at（骨架期只标题+徽章，时间戳归 M3 打磨）；②左栏底部「⚙ 设置入口」占位不落（spec 图示本就标注 M3 占位，本批不建空壳）；③会话删除 UI 不落——Task 9 的 deleteSession client API 已就位，但列表无删除按钮（删除交互含确认流程与 busy owner 冲突提示，归 M3；挂账 §8.2）。
>
> 又及（批内过渡期注）：switchTo/handleNew 里 `pendingApproval: null` 的置空与 spec §5.3「审批模态进程级全局」存在批内过渡期分歧——由 Task 13（Chunk 6 审批全局化）收口，本任务**勿就地改**。

**Files:**
- Create: `desktop/src/renderer/src/components/SessionList.tsx`
- Test: `desktop/src/renderer/src/components/SessionList.test.tsx`（新建）
- Modify: `desktop/src/renderer/src/components/ChatApp.tsx`（三栏 + switchTo + onBackground + refreshSessions）
- Test: `desktop/src/renderer/src/components/ChatApp.test.tsx`（mockFetch 改造 + 追加 A/B 切换用例）
- Modify: `desktop/src/renderer/src/components/TitleBar.tsx`（当前会话标题）
- Modify: `desktop/src/renderer/src/components/components.test.tsx`（TitleBar 两处渲染补 sessionStore prop——prop 收严后缺员即 TS2322）
- Modify: `desktop/src/renderer/src/styles.css`（三栏 + 气泡 + tokens 消费）

- [ ] **Step 1: 红态——SessionList.test.tsx 新建 + ChatApp.test.tsx 追加 M2 用例**

`desktop/src/renderer/src/components/SessionList.test.tsx` 新建：

```tsx
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { createSessionStore } from '../stores/sessionStore'
import { SessionList } from './SessionList'

let st: ReturnType<typeof createSessionStore>

beforeEach(() => { st = createSessionStore() })

function mount(onSwitch = vi.fn(), onNew = vi.fn()) {
  return render(<SessionList store={st} onSwitch={onSwitch} onNew={onNew} />)
}

describe('SessionList', () => {
  it('渲染会话标题，active 高亮', () => {
    st.getState().setSessions({ sessions: [
      { session_id: 'a', title: '会话 A', created_at: '', updated_at: '', busy: false },
      { session_id: 'b', title: '会话 B', created_at: '', updated_at: '', busy: false }
    ], active_id: 'a' })
    mount()
    const a = screen.getByText('会话 A').closest('button')
    expect(a?.className).toContain('active')
    expect(screen.getByText('会话 B').closest('button')?.className).not.toContain('active')
  })

  it('点击回调 onSwitch(sid)', () => {
    st.getState().setSessions({ sessions: [
      { session_id: 'b', title: '会话 B', created_at: '', updated_at: '', busy: false }
    ], active_id: '' })
    const onSwitch = vi.fn()
    mount(onSwitch)
    fireEvent.click(screen.getByText('会话 B'))
    expect(onSwitch).toHaveBeenCalledWith('b')
  })

  it('busy 与 dirty 徽章', () => {
    st.getState().setSessions({ sessions: [
      { session_id: 'a', title: '会话 A', created_at: '', updated_at: '', busy: false }
    ], active_id: 'a' })
    st.getState().setMark('a', { dirty: true, busy: true })
    mount()
    expect(screen.getByTitle('运行中')).toBeInTheDocument()
    expect(screen.getByTitle('有未读更新')).toBeInTheDocument()
  })

  it('新建按钮回调 onNew', () => {
    const onNew = vi.fn()
    mount(vi.fn(), onNew)
    fireEvent.click(screen.getByText('＋ 新会话'))
    expect(onNew).toHaveBeenCalledTimes(1)
  })
})
```

`ChatApp.test.tsx` 追加（describe 体内；import 行补 `act, fireEvent, within`——act 是 @testing-library/react 的 re-export——与 `createSessionStore`）：

```tsx
  it('M2 切换：A 切 B 切 A，卡片视图整组恢复（timeline+tools+plan 同行）', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    const stateA = { ...SNAP1, session_id: 'sA', file_activity: [] }
    const stateB = { ...SNAP1, session_id: 'sB', file_activity: [] }
    const sessionsSnap = {
      sessions: [
        { session_id: 'sA', title: '会话 A', created_at: '', updated_at: '', busy: false },
        { session_id: 'sB', title: '会话 B', created_at: '', updated_at: '', busy: false }
      ],
      active_id: 'sA'
    }
    const fetchMock = vi.fn(async (url: RequestInfo | URL) => {
      const u = String(url)
      if (u.endsWith('/api/sessions'))
        return new Response(JSON.stringify(sessionsSnap), { status: 200 })
      if (u.includes('/activate')) return new Response(null, { status: 204 })
      if (u.includes('session_id=sB'))
        return new Response(JSON.stringify(stateB), { status: 200 })
      return new Response(JSON.stringify(stateA), { status: 200 })
    })
    vi.stubGlobal('fetch', fetchMock)
    const store = createAgentStore()
    render(<ChatApp store={store} sessionStore={createSessionStore()}
                    port={49152} />)
    // sessions 快照已落地。within(nav) 窄化必选：'会话 A' 同时出现在左栏
    // 列表与 TitleBar 会话标题两处——裸 findByText 多命中直接抛错
    await within(screen.getByRole('navigation')).findByText('会话 A')

    // A 活跃态推一帧工具事件（带 session_id，活跃 → 进时间线）
    act(() => {
      FakeEventSource.last!.emit('tool_call_started', {
        type: 'tool_call_started', seq: 1, ts: '',
        data: { call_index: 1, name: 'write_file',
                arguments: { path: 'a.txt' }, session_id: 'sA' }
      })
    })
    expect(store.getState().timeline.some((t) => t.kind === 'tool')).toBe(true)

    // 切到 B：A 视图 stow → activate → refreshState(B)
    fireEvent.click(
      within(screen.getByRole('navigation')).getByText('会话 B'))
    await vi.waitFor(() => {
      expect(store.getState().timeline.some((t) => t.kind === 'tool'))
        .toBe(false)
    })

    // 切回 A：缓存命中且不脏 → 整组灌回，工具卡载荷同行（串线钉死断言）
    fireEvent.click(
      within(screen.getByRole('navigation')).getByText('会话 A'))
    await vi.waitFor(() => {
      expect(store.getState().timeline.some((t) => t.kind === 'tool'))
        .toBe(true)
    })
    const tool = store.getState().timeline.find((t) => t.kind === 'tool')
    const idx = tool && 'callIndex' in tool ? tool.callIndex : -1
    expect(store.getState().tools[idx]?.name).toBe('write_file')
  })
```

- [ ] **Step 2: 跑确认 FAIL**

Run: `cd desktop && pnpm test -- SessionList ChatApp`
Expected: FAIL——SessionList 用例红在组件不存在（import 失败）；ChatApp 的 M2 用例红得更早：`getByRole('navigation')` 抛错（nav 节点尚无人渲染）；即便补上导航结构，仍会红在「切到 B 后 timeline 仍有 tool」（现 ChatApp 无过滤逻辑）。注：sessionStore prop 缺员是类型错误——vitest 经 esbuild 不做类型检查，归 Step 4 typecheck 暴露，红态不计入

- [ ] **Step 3: 实现**

**(a)** `desktop/src/renderer/src/components/SessionList.tsx` 新建：

```tsx
import { useStore } from 'zustand'
import type { StoreApi } from 'zustand'
import type { SessionMarks, SessionState } from '../stores/sessionStore'

/** 左栏会话列表（spec §5.1）。store 经 props 注入（测试自建实例隔离） */
export function SessionList({
  store,
  onSwitch,
  onNew
}: {
  store: StoreApi<SessionState>
  onSwitch: (sid: string) => void
  onNew: () => void
}) {
  const sessions = useStore(store, (s) => s.sessions)
  const activeId = useStore(store, (s) => s.activeId)
  const marks = useStore(store, (s) => s.marks)
  return (
    <nav className="session-list" aria-label="会话列表">
      <button className="new-session" onClick={onNew}>＋ 新会话</button>
      <ul>
        {sessions.map((s) => {
          const m: SessionMarks | undefined = marks[s.session_id]
          const busy = m?.busy || s.busy
          const dirty = m?.dirty ?? false
          return (
            <li key={s.session_id}>
              <button
                className={s.session_id === activeId ? 's-item active' : 's-item'}
                onClick={() => onSwitch(s.session_id)}
                title={s.title}
              >
                <span className="s-title">{s.title}</span>
                {busy && <span className="dot busy" title="运行中" />}
                {dirty && <span className="dirty-mark" title="有未读更新">●</span>}
              </button>
            </li>
          )
        })}
      </ul>
    </nav>
  )
}
```

**(b)** `ChatApp.tsx` 重构为三栏装配（完整目标态；审批段保持原接线，仅按 Task 8 的 TurnResult 加 res.ok 处理）：

```tsx
import { useEffect } from 'react'
import { useStore } from 'zustand'
import type { StoreApi } from 'zustand'
import type { AgentState } from '../stores/agentStore'
import { historyToTimeline } from '../stores/agentStore'
import { useSessionStore } from '../stores/sessionStore'
import type { SessionState } from '../stores/sessionStore'
import { applyEvent } from '../events/applyEvent'
import {
  approve, getState, getSessions, createSession, activateSession,
  setSidecarPort, setAuthToken
} from '../api/client'
import { connectEvents, type EventsConnection } from '../api/sse'
import { useUiStore } from '../stores/uiStore'
import { TitleBar } from './TitleBar'
import { ConversationView } from './ConversationView'
import { ApprovalModal } from './ApprovalModal'
import { Composer } from './Composer'
import { SessionList } from './SessionList'

/** 装配层（M2 三栏，spec §5.1）：SSE 帧 → applyEvent（跨会话过滤）→
 *  store → 各组件纯消费。switchTo 是会话切换唯一入口：当前视图整组
 *  stow → activate → 目标缓存命中且不脏则灌回，否则全量重建（dirty
 *  强刷，spec §5.3）。背景会话事件置 busy 翻转 + 终局 dirty（spec §5.2
 *  两级 busy 的事件级）。 */
export function ChatApp({
  store,
  sessionStore = useSessionStore,
  port
}: {
  store: StoreApi<AgentState>
  /** 注入点（测试隔离）；缺省应用单例 */
  sessionStore?: StoreApi<SessionState>
  port: number
}) {
  const pendingApproval = useStore(store, (s) => s.pendingApproval)
  const needsRefresh = useStore(store, (s) => s.needsRefresh)

  const refreshState = async (): Promise<void> => {
    const sid = sessionStore.getState().activeId
    const snap = await getState(sid || undefined)
    if (sid) sessionStore.getState().setActivity(sid, snap.file_activity) // 无活跃会话（初装）不写 activity 键
    store.setState({
      busy: snap.busy,
      badge: { routeMode: snap.route_mode, profile: snap.profile,
               cumPrompt: snap.cum_prompt, cumCompletion: snap.cum_completion,
               est: false },
      selectorLists: { routeModes: snap.route_modes,
                       availableProfiles: snap.available_profiles },
      pendingApproval: snap.pending_approval,
      timeline: historyToTimeline(snap.history),
      tools: {},
      plan: null,
      needsRefresh: false,
      turnOverride: null
    })
  }

  const refreshSessions = async (): Promise<void> => {
    sessionStore.getState().setSessions(await getSessions())
  }

  /** 视图整组打捞（切换/新建共用）——三件同行，见 sessionStore.CachedView */
  const stowCurrent = (sid: string): void => {
    const v = store.getState()
    sessionStore.getState().stow(sid, {
      timeline: v.timeline, tools: v.tools, plan: v.plan
    })
  }

  const switchTo = async (sid: string): Promise<void> => {
    const ss = sessionStore.getState()
    if (sid === ss.activeId) return
    stowCurrent(ss.activeId)
    try {
      await activateSession(sid)
    } catch (e) {
      useUiStore.getState().setSendError(`切换失败：${String(e)}`)
      return
    }
    ss.setActive(sid)
    const cached = ss.peek(sid)
    const dirty = ss.marks[sid]?.dirty ?? false
    if (cached && !dirty) {
      // 缓存整组灌回（Round 2 钉死：timeline+tools+plan 同行）
      store.setState({ timeline: cached.timeline, tools: cached.tools,
                       plan: cached.plan, busy: ss.marks[sid]?.busy ?? false,
                       pendingApproval: null, needsRefresh: false,
                       turnOverride: null })
      ss.setMark(sid, { dirty: false })
    } else {
      await refreshState()
      // 重刷即消费 dirty：不清零则该会话此后每次切回都走全量重建，缓存永久失效
      ss.setMark(sid, { dirty: false })
    }
    void refreshSessions()
  }

  const handleNew = async (): Promise<void> => {
    try {
      const rec = await createSession()
      const ss = sessionStore.getState()
      if (ss.activeId) stowCurrent(ss.activeId)
      ss.setActive(rec.session_id)
      // 新会话 marks 显式清零：防 refreshSessions 网络回包窗口期内残键带脏徽章
      ss.setMark(rec.session_id, { busy: false, dirty: false })
      store.setState({ timeline: [], tools: {}, plan: null, busy: false,
                       pendingApproval: null, needsRefresh: false,
                       turnOverride: null })
      void refreshSessions()
    } catch (e) {
      useUiStore.getState().setSendError(`新建会话失败：${String(e)}`)
    }
  }

  // SSE 接线（M2：跨会话过滤 + 背景标记 + 双初载）。Task 7 (h) 异步续体
  // 的直接扩展——token 先落位再建连接；端口流动时重建
  useEffect(() => {
    let conn: EventsConnection | null = null
    let disposed = false
    void (async () => {
      try {
        const t = await window.api.getToken()
        if (!disposed) setAuthToken(t)
      } catch {
        if (!disposed) setAuthToken('')
      }
      if (disposed) return
      setSidecarPort(port)
      conn = connectEvents(
        (e) => {
          const sid = (e.data as { session_id?: string }).session_id
          // 「本轮」标注只随活跃会话的失败轮归零（sid 缺席=resync 帧按
          // 活跃算）——后台会话失败轮不得清掉用户当前看着的标注
          if (e.type === 'turn_error' &&
              (!sid || sid === sessionStore.getState().activeId)) {
            store.setState({ turnOverride: null })
          }
          applyEvent(store, e, {
            activeId: sessionStore.getState().activeId,
            onBackground: (bg) => {
              const bgSid = (bg.data as { session_id?: string }).session_id
              if (!bgSid) return
              const terminal =
                bg.type === 'turn_done' || bg.type === 'turn_error' ||
                bg.type === 'turn_interrupted'
              // dirty 只认三终态（spec §5.3）：无条件 dirty 会让 switchTo
              // 缓存命中分支永不触发，整组捆缓存死掉
              sessionStore.getState().setMark(bgSid, {
                busy: !terminal,
                dirty: terminal
              })
            }
          })
        },
        (connected) => store.setState({ connected })
      )
      void refreshState()      // 初次：活跃会话历史重放 + 徽章
      void refreshSessions()   // 初次：会话列表
    })()
    return () => {
      disposed = true
      conn?.close()
    }
  }, [port, store, sessionStore])

  useEffect(() => {
    if (needsRefresh) void refreshState()
  }, [needsRefresh])

  return (
    <div className="app shell3">
      <SessionList store={sessionStore} onSwitch={(sid) => void switchTo(sid)}
                   onNew={() => void handleNew()} />
      <div className="chat-col">
        <TitleBar store={store} sessionStore={sessionStore} />
        <ConversationView store={store} />
        {pendingApproval && (
          <ApprovalModal
            payload={pendingApproval}
            onApprove={(reqId, d) => {
              // 组件契约（components.test.tsx 钉死）：onApprove(req_id, decision) 双参
              void approve(reqId, d).then((res) => {
                if (!res.ok) {
                  useUiStore.getState().setSendError(
                    `审批提交失败：${res.detail}`)
                }
              })
            }}
          />
        )}
        <Composer store={store} />
      </div>
      <aside className="right-panel">
        {/* Task 12 落 RightPanel；本任务占位 */}
      </aside>
    </div>
  )
}
```

> 注：上方 SSE effect 是 Task 7 (h) 异步形态（getToken → setAuthToken → setSidecarPort → connectEvents 同一 async 续体）的直接扩展，**不要回退成同步形态**——同步 `.then()` 会输给 EventSource 构造（Chunk 3 (h) 评审致命项同源：401 后原生 EventSource 不重试，SSE 死锁）。依赖数组从 Task 7 的 `[port, store]` 扩为 `[port, store, sessionStore]`；dispose 语义同款（getToken 在飞时卸载 → conn 保持 null，清理无操作）。

**(c)** `ChatApp.test.tsx` 改造：

1. SNAP1/SNAP2 补两键（运行时 refreshState 现在消费 `snap.file_activity`）：

```typescript
const SNAP1 = {
  busy: false,
  history: [ /* …原样… */ ],
  route_mode: 'auto',
  profile: 'glm',
  cum_prompt: 5,
  cum_completion: 7,
  route_modes: ['auto', 'react', 'plan'],
  available_profiles: ['glm'],
  pending_approval: null,
  session_id: 's1',
  file_activity: []
}
```

2. 加 URL 分流 helper 与会话快照 fixture（SNAP1 定义之后）：

```typescript
const SESSIONS1 = {
  sessions: [
    { session_id: 's1', title: '会话 1', created_at: '', updated_at: '', busy: false }
  ],
  active_id: 's1'
}

/** M2 mount 同时打 /api/state 与 /api/sessions——按 URL 分流，
 *  防止 SNAP 形状灌进 setSessions 崩掉 SessionList */
function mockFetch(snap = SNAP1, sessions = SESSIONS1) {
  return vi.fn(async (url: RequestInfo | URL) => {
    const u = String(url)
    if (u.endsWith('/api/sessions'))
      return new Response(JSON.stringify(sessions), { status: 200 })
    return new Response(JSON.stringify(snap), { status: 200 })
  })
}
```

3. **六个**既有用例统一改造（Task 7 新落的 token 接线用例也算——它的 fetch mock 是「所有 URL 一律回 SNAP1」形态，本任务 mount 会打 `/api/sessions`，SNAP1 灌进 setSessions 即 TypeError（`snap.sessions` undefined → Chunk 4 的 `for (const it of snap.sessions)` 抛错 → unhandled rejection 判红），本 chunk Step 4 关口过不去）：`vi.stubGlobal('fetch', …)` 换 `vi.stubGlobal('fetch', mockFetch())`（turn_done 用例除外，见 4）；每个 `render(<ChatApp store={createAgentStore()} port={49152} />)` 增 `sessionStore={createSessionStore()}`（隔离 marks/cache 串染——**token 用例的 render 同改**，勿落模块单例；其 `?token=` 断言在异步续体下依然成立，断言本身零改动）。turn_done 用例的 fetch mock 改为 /api/state 调用计数分流：

```typescript
    let stateCalls = 0
    const fetchMock = vi.fn(async (url: RequestInfo | URL) => {
      const u = String(url)
      if (u.endsWith('/api/sessions'))
        return new Response(JSON.stringify(SESSIONS1), { status: 200 })
      stateCalls += 1
      return new Response(
        JSON.stringify(stateCalls === 1 ? SNAP1 : SNAP2), { status: 200 })
    })
    vi.stubGlobal('fetch', fetchMock)
    // ……中段原样……
    await vi.waitFor(() => expect(stateCalls).toBe(2))
```

（原「fetchMock 被调 2 次」断言换成 stateCalls 计数——mount 现在打 2 个端点，总调用数不再是判别信号。）

**(d)** `TitleBar.tsx` 增当前会话标题（props 增 sessionStore；现有 badge/mark/dot JSX 原样保留）：

```tsx
export function TitleBar({ store, sessionStore }: {
  store: StoreApi<AgentState>
  sessionStore: StoreApi<SessionState>
}) {
  const { badge, connected, turnOverride } = useStore(store)
  const sessions = useStore(sessionStore, (s) => s.sessions)
  const activeId = useStore(sessionStore, (s) => s.activeId)
  const title = sessions.find((x) => x.session_id === activeId)?.title ?? ''
  // …header JSX 首行增：
  //   {title && <span className="session-title">{title}</span>}
```

（import 行补 StoreApi/SessionState；ChatApp 传参处同步。）

**连锁：`components.test.tsx` 两处 `<TitleBar store={st} />` 渲染补 prop**（现 :26 与 :39——TitleBar 增必选 prop 后对象字面量缺员即 TS2322，typecheck 关口必炸）：

```tsx
import { createSessionStore } from '../stores/sessionStore'
// 两处渲染改：
render(<TitleBar store={st} sessionStore={createSessionStore()} />)
```

（空 sessionStore 时 title 为空串，`{title && …}` 不渲染该 span——既有 badge/mark/dot 断言零扰动；每用例 `createSessionStore()` 新建，marks/cache 不串染。）

**(e)** `styles.css` 追加（tokens.css 已在 Task 1 落变量；现有 `.feed` 的 `padding: 16px 20%` 改 `padding: var(--space-4) var(--space-6)`——20% 在三栏下过宽。注：20% → 固定 24px 是 M2 骨架的保守取值，窄列下两侧留白观感会比 WorkBuddy 参考略宽，M3 精装对表时校准）：

```css
/* ── M2 三栏骨架（spec §5.1） ─────────────────────────────────── */
.shell3 {
  display: grid;
  grid-template-columns: var(--width-session-list) 1fr var(--width-right-panel);
  height: 100vh;
}

.chat-col {
  display: flex;
  flex-direction: column;
  min-width: 0;
  border-left: 1px solid var(--border);
  border-right: 1px solid var(--border);
}

.right-panel {
  overflow-y: auto;
  padding: var(--space-3);
}

/* 窄窗兜底（spec §5.1 A 方案：<1100px 右栏自动隐藏） */
@media (max-width: 1100px) {
  .shell3 { grid-template-columns: var(--width-session-list) 1fr; }
  .right-panel { display: none; }
}

.session-list {
  display: flex;
  flex-direction: column;
  padding: var(--space-2);
  overflow-y: auto;
}
.session-list .new-session {
  margin-bottom: var(--space-2);
  padding: var(--space-2);
  border: 1px dashed var(--border);
  border-radius: var(--radius-card);
  background: transparent;
  color: var(--fg-primary);
  cursor: pointer;
}
.session-list ul { list-style: none; margin: 0; padding: 0; }
.s-item {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
  padding: var(--space-2);
  border: none;
  border-radius: var(--radius-card);
  background: transparent;
  color: var(--fg-secondary);
  cursor: pointer;
  text-align: left;
}
.s-item.active { background: var(--bg-raised); color: var(--fg-primary); }
.s-title {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dirty-mark { color: var(--warn); }
.dot.busy { background: var(--ok); }

/* ── 气泡化（spec §5.5：用户右/助手左；现有 .msg 已带 user/assistant 类） */
.msg {
  display: flex;
  flex-direction: column;
  margin-bottom: var(--space-2);
}
.msg.user { align-items: flex-end; }
.msg.assistant { align-items: flex-start; }
.msg .bubble {
  max-width: 80%;
  border-radius: var(--radius-bubble);
  padding: var(--space-2) var(--space-3);
  background: var(--bg-card);
}
.msg.user .bubble { background: var(--bg-raised); }
.session-title {
  color: var(--fg-secondary);
  min-width: 0;   /* flex 子项省略号截断的前提 */
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
```

> 气泡 CSS 与现有 `.msg`/`.bubble` 规则如有冲突，**以本块为准合并**——现规则里 `.bubble` 的 radius/padding 硬编码值删除换 token 引用；其余选择器不动。

- [ ] **Step 4: 跑确认 PASS**

Run: `cd desktop && pnpm test && pnpm typecheck`
Expected: 全绿（SessionList 4 + ChatApp 既有 6 改造 + 新 1 = 7；既有组件用例零回归）

- [ ] **Step 5: 提交**

```bash
git add desktop/src/renderer/src/components/SessionList.tsx desktop/src/renderer/src/components/SessionList.test.tsx desktop/src/renderer/src/components/ChatApp.tsx desktop/src/renderer/src/components/ChatApp.test.tsx desktop/src/renderer/src/components/TitleBar.tsx desktop/src/renderer/src/components/components.test.tsx desktop/src/renderer/src/styles.css
git commit -m "feat(m2): three-pane shell with session switching and bubbles" -m "Per spec 5.1/5.5: SessionList (active highlight, busy dot, sticky dirty mark, new-session button), ChatApp refactored to grid shell with switchTo (stow whole current view, activate, hydrate cache when clean else full rebuild - dirty forces refresh), background-session events flip busy and set dirty on terminal events only, bubbles via CSS (user right / assistant left), narrow-window fallback hides right panel under 1100px, TitleBar shows current session title (components.test renders pass a fresh sessionStore). ChatApp tests move to a URL-routing fetch mock - mount now hits both /api/state and /api/sessions, and one shared response shape would crash setSessions. SSE wiring extends the Task 7 async continuation (token before connect, disposed guard) - never regress to sync .then() token fetch.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## Chunk 6: 右面板三区 + 审批全局化与草稿迁移

### Task 12: RightPanel（文件活动 / 工作空间树 / 应用内预览）

spec §5.4。数据源两路：文件活动 = sessionStore.activityBySession（Task 10 分键，Task 3 服务端推导）；文件树/预览 = Task 9 的 getWorkspaceTree/getWorkspaceFile。树与预览用组件内 useState（页面级临时态，不进全局 store——YAGNI）。交互：点活动条目直接展示 diff_preview（免 fetch）；点树文件 fetch 全文预览；预览态覆盖面板，返回钮退出。

> **与 spec §5.4 原文的三点偏离**（口径随 Task 5 的 spec 修订声明，§8.2 台账同源）：①树**不做懒展开**——Task 5 已把端点定为全树一次返回（500 节点 + 深度 6 + truncated 标志取代逐目录懒拉取），前端整树渲染与该端点配套；②预览退出仅**返回钮**，spec 组件清单里 FilePreview 的「Esc/返回退出」其 Esc 键盘退出归 M3；③spec 组件清单的 WorkspaceTree/FilePreview 两文件在本任务并入 RightPanel.tsx 单文件（M2 骨架规模小拆分收益低，M3 精装组件膨胀时再拆）。

**Files:**
- Create: `desktop/src/renderer/src/components/RightPanel.tsx`
- Test: `desktop/src/renderer/src/components/RightPanel.test.tsx`（新建）
- Modify: `desktop/src/renderer/src/components/ChatApp.tsx`（aside 占位换组件，一行）
- Modify: `desktop/src/renderer/src/styles.css`（右面板内部样式）

- [ ] **Step 1: 红态——RightPanel.test.tsx 新建**

```tsx
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createSessionStore } from '../stores/sessionStore'
import { RightPanel } from './RightPanel'

const TREE = {
  root: '/',
  nodes: [
    { name: 'src', path: 'src', type: 'dir', children: [
      { name: 'main.py', path: 'src/main.py', type: 'file' }
    ] },
    // 树文件取名 tree-a.md（不与活动时间线的 a.md 同文案）：getByText/
    // findByText 多命中直接抛错，fixture 两个来源必须文案可区分
    { name: 'tree-a.md', path: 'tree-a.md', type: 'file' }
  ],
  truncated: false
}

function stubFetch(opts?: { content?: string; truncated?: boolean }): void {
  vi.stubGlobal('fetch', vi.fn(async (url: RequestInfo | URL) =>
    new Response(JSON.stringify(
      String(url).includes('workspace/file')
        ? { path: 'tree-a.md', content: opts?.content ?? '# 标题',
            truncated: opts?.truncated ?? false }
        : TREE),
      { status: 200 })))
}

beforeEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function mount() {
  const st = createSessionStore()
  st.getState().setActive('s1')
  st.getState().setActivity('s1', [
    { ts: 't1', name: 'write_file', path: 'a.md', ok: true,
      diff_preview: '--- a\n+++ b\n+hello' },
    { ts: 't2', name: 'write_file', path: 'b.txt', ok: false, diff_preview: '' }
  ])
  return render(<RightPanel sessionStore={st} />)
}

describe('RightPanel', () => {
  it('文件活动时间线：条目 name/path + 失败红标', async () => {
    stubFetch()
    mount()
    expect(await screen.findByText('a.md')).toBeTruthy()
    expect(screen.getByText(/b\.txt/)).toBeTruthy()
    expect(screen.getByTitle('执行失败')).toBeTruthy()
  })

  it('点活动条目 → diff_preview 上屏（免 fetch）', async () => {
    stubFetch()
    const fetchMock = vi.stubGlobal('fetch', vi.fn(async () =>
      new Response(JSON.stringify(TREE), { status: 200 }))) as never
    mount()
    fireEvent.click(await screen.findByText('a.md'))
    expect(screen.getByText(/\+hello/)).toBeTruthy()
    expect((fetchMock as ReturnType<typeof vi.fn>).mock.calls)
      .toHaveLength(1)   // 只有 mount 的 tree 请求
  })

  it('点树文件 → fetch 全文预览 + truncated 标注 + 返回钮', async () => {
    stubFetch({ content: '正文', truncated: true })
    mount()
    fireEvent.click(await screen.findByText('tree-a.md'))
    expect(await screen.findByText('正文')).toBeTruthy()
    expect(screen.getByText(/已截断/)).toBeTruthy()
    fireEvent.click(screen.getByText('← 返回'))
    expect(screen.getByText(/文件活动/)).toBeTruthy()   // 回列表视图
  })
})
```

> 用例 2 的 stub 写法别扭（既要 tree mock 又数调用）——实现时可合并为用例 1/2 共用一个带调用计数的 fetchMock，断言语义不变：**点活动条目后 fetch 总调用数不增加**。

- [ ] **Step 2: 跑确认 FAIL**

Run: `cd desktop && pnpm test -- RightPanel`
Expected: FAIL（组件不存在）

- [ ] **Step 3: 实现**

**(a)** `desktop/src/renderer/src/components/RightPanel.tsx` 新建：

```tsx
import { useEffect, useRef, useState } from 'react'
import { useStore } from 'zustand'
import type { StoreApi } from 'zustand'
import type {
  FileActivityEntry, FilePreviewResponse, TreeNode, TreeResponse
} from '../../../shared/types'
import { getWorkspaceFile, getWorkspaceTree } from '../api/client'
import type { SessionState } from '../stores/sessionStore'

/** 预览两态：活动条目直接带 diff_preview（免 fetch）；树文件走全文 fetch */
type Preview =
  | { kind: 'activity'; entry: FileActivityEntry }
  | { kind: 'file'; path: string; content: string; truncated: boolean }
  | { kind: 'loading'; path: string }

function TreeView({ nodes, onOpen }: {
  nodes: TreeNode[]
  onOpen: (p: string) => void
}) {
  return (
    <ul className="tree">
      {nodes.map((n) =>
        n.type === 'dir' ? (
          <li key={n.path} className="tree-dir">📁 {n.name}
            {n.children && <TreeView nodes={n.children} onOpen={onOpen} />}
          </li>
        ) : (
          <li key={n.path}>
            <button className="tree-file" onClick={() => onOpen(n.path)}>
              {n.name}
            </button>
          </li>
        )
      )}
    </ul>
  )
}

/** 右面板三区（spec §5.4）。activityBySession selector 返回 undefined 时
 *  组件内兜底 []——不能用 `?? []` 写进 selector（每次新引用 → 重渲染循环） */
export function RightPanel({ sessionStore }: {
  sessionStore: StoreApi<SessionState>
}) {
  const activeId = useStore(sessionStore, (s) => s.activeId)
  const activity = useStore(sessionStore, (s) => s.activityBySession[s.activeId])
  const items = activity ?? []
  const [tree, setTree] = useState<TreeResponse | null>(null)
  const [preview, setPreview] = useState<Preview | null>(null)
  const reqSeq = useRef(0)

  useEffect(() => {
    let alive = true
    getWorkspaceTree()
      .then((t) => { if (alive) setTree(t) })
      .catch(() => { if (alive) setTree(null) })
    return () => { alive = false }
  }, [])

  const openFile = (path: string): void => {
    setPreview({ kind: 'loading', path })
    const seq = ++reqSeq.current   // staleness 序号：连点两文件时旧回包不得覆盖新预览
    getWorkspaceFile(path)
      .then((r: FilePreviewResponse) => {
        if (seq !== reqSeq.current) return
        setPreview({ kind: 'file', path: r.path, content: r.content,
                     truncated: r.truncated })
      })
      .catch(() => { if (seq === reqSeq.current) setPreview(null) })
  }

  return (
    <div className="right-inner">
      {preview ? (
        <div className="preview">
          <button className="back" onClick={() => setPreview(null)}>← 返回</button>
          {preview.kind === 'activity' && (
            <>
              <h4>{preview.entry.name} · {preview.entry.path}</h4>
              {!preview.entry.ok && <span className="bad-badge">执行失败</span>}
              <pre className="diff">{preview.entry.diff_preview || '（无预览）'}</pre>
            </>
          )}
          {preview.kind === 'file' && (
            <>
              <h4>{preview.path}</h4>
              {preview.truncated && <span className="warn-badge">已截断</span>}
              <pre>{preview.content}</pre>
            </>
          )}
          {preview.kind === 'loading' && <p>加载中…</p>}
        </div>
      ) : (
        <>
          <section className="ra-section">
            <h4>文件活动</h4>
            <ul className="file-activity">
              {items.length === 0 && <li className="muted">本会话尚无文件变更</li>}
              {items.map((it, i) => (
                <li key={`${it.ts}-${i}`}>
                  <button
                    className="fa-item"
                    onClick={() => setPreview({ kind: 'activity', entry: it })}
                  >
                    <span className="fa-name">{it.name}</span>
                    <span className="fa-path">{it.path}</span>
                    {!it.ok && <span className="bad-badge" title="执行失败">✕</span>}
                  </button>
                </li>
              ))}
            </ul>
          </section>
          <section className="ra-section">
            <h4>工作空间文件树</h4>
            {tree
              ? <TreeView nodes={tree.nodes} onOpen={openFile} />
              : <p className="muted">工作空间不可用</p>}
            {tree?.truncated && <p className="muted">（列表已截断）</p>}
          </section>
        </>
      )}
    </div>
  )
}
```

**(b)** `ChatApp.tsx` render 段：`<aside className="right-panel">` 的占位注释替换为 `<RightPanel sessionStore={sessionStore} />`（import 行补）。

**(c)** `styles.css` 追加：

```css
/* ── 右面板三区（spec §5.4） ─────────────────────────────────── */
.right-inner { display: flex; flex-direction: column; gap: var(--space-4); }
.ra-section h4 {
  margin: 0 0 var(--space-2);
  border-bottom: 1px solid var(--border);
  padding-bottom: var(--space-1);
}
.file-activity, .tree { list-style: none; margin: 0; padding: 0; }
.fa-item {
  display: flex;
  gap: var(--space-2);
  width: 100%;
  padding: var(--space-1) var(--space-2);
  border: none;
  background: transparent;
  color: var(--fg-primary);
  cursor: pointer;
  text-align: left;
  font-size: var(--font-size-sm);
}
.fa-item:hover { background: var(--bg-raised); }
.fa-path { color: var(--fg-secondary); flex: 1; overflow: hidden;
  text-overflow: ellipsis; white-space: nowrap; }
.bad-badge { color: var(--bad); }
.warn-badge { color: var(--warn); font-size: var(--font-size-sm); }
.muted { color: var(--fg-secondary); font-size: var(--font-size-sm); }
.tree-file {
  border: none;
  background: transparent;
  color: var(--fg-primary);
  cursor: pointer;
  padding: var(--space-1) var(--space-2);
  font-size: var(--font-size-sm);
  text-align: left;
}
.tree-file:hover { background: var(--bg-raised); }
.tree-dir { color: var(--fg-secondary); font-size: var(--font-size-sm); }
.preview pre {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius-card);
  padding: var(--space-2);
  overflow: auto;
  font-size: var(--font-size-sm);
  white-space: pre-wrap;
}
.preview .back {
  border: none;
  background: transparent;
  color: var(--accent);
  cursor: pointer;
  padding: 0 0 var(--space-2);
}
```

- [ ] **Step 4: 跑确认 PASS**

Run: `cd desktop && pnpm test -- RightPanel && pnpm typecheck`
Expected: 3 用例绿；typecheck 绿

- [ ] **Step 5: 提交**

```bash
git add desktop/src/renderer/src/components/RightPanel.tsx desktop/src/renderer/src/components/RightPanel.test.tsx desktop/src/renderer/src/components/ChatApp.tsx desktop/src/renderer/src/styles.css
git commit -m "feat(m2): right panel with file activity, workspace tree, in-app preview" -m "Per spec 5.4: activity entries from the server-derived per-session projection (failed runs badged), tree files open a read-only preview via the traversal-guarded endpoint, activity entries show the stashed diff_preview without a fetch, preview overlays the panel with a back button, tree state stays component-local (page-level transient, not store material).

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 13: 审批全局化（来源标注）+ 草稿迁移 + turn 收尾刷列表

spec §5.3 两件收尾：①审批态从 agentStore 迁 sessionStore——模态全局弹出并注明来源会话（服务端 WebConfirm 单份 ⇒ 同一时刻至多一个 pending，迁移是纯换址）；②草稿从 uiStore 单值迁 sessionStore.drafts map（每会话独立）。顺车一行：needsRefresh 消费后补 refreshSessions（turn 收尾刷新列表标题，E2E Task 14 依赖）。

**Files:**
- Modify: `desktop/src/renderer/src/stores/sessionStore.ts`（pending 三件）
- Test: `desktop/src/renderer/src/stores/sessionStore.test.ts`（追加）
- Modify: `desktop/src/renderer/src/stores/agentStore.ts`（删 pendingApproval）
- Test: `desktop/src/renderer/src/stores/agentStore.test.ts`（删快照断言行 + uiStore draft 断言迁出）
- Modify: `desktop/src/renderer/src/events/applyEvent.ts`（删 approval 两 case）
- Test: `desktop/src/renderer/src/events/applyEvent.test.ts`（删审批用例）
- Modify: `desktop/src/renderer/src/components/ChatApp.tsx`（SSE 特判 + refreshState 改 + render 改读 sessionStore + needsRefresh 补刷）
- Test: `desktop/src/renderer/src/components/ChatApp.test.tsx`（追加审批用例）
- Modify: `desktop/src/renderer/src/components/ApprovalModal.tsx`（fromTitle 标注）
- Test: `desktop/src/renderer/src/components/components.test.tsx`（追加 fromTitle 用例）
- Modify: `desktop/src/renderer/src/components/Composer.tsx`（draft 迁 sessionStore）
- Test: `desktop/src/renderer/src/components/Composer.test.tsx`（改造）
- Modify: `desktop/src/renderer/src/stores/uiStore.ts`（删 draft/setDraft）
- Modify: `desktop/src/renderer/src/styles.css`（.from-session）

- [ ] **Step 1: 红态**

**(a)** `sessionStore.test.ts` 追加：

```typescript
  it('pending 审批态：setPending 落 sid+payload，clearPending 清空', () => {
    st.getState().setPending('a', { req_id: 'r1', name: 'write_file',
                                    diff_preview: '--- a' })
    expect(st.getState().pending?.sid).toBe('a')
    expect(st.getState().pending?.payload.req_id).toBe('r1')
    st.getState().clearPending()
    expect(st.getState().pending).toBeNull()
  })
```

（import 行补 `import type { ApprovalPayload } from '../../../shared/types'` 如 TS 要求显式；fixture 形状以 shared/types ApprovalPayload 为准。）

**(b)** `components.test.tsx` 的 ApprovalModal describe 追加：

```tsx
  it('fromTitle 有值时显示来源会话标注', () => {
    render(<ApprovalModal payload={{
      req_id: 'r1', name: 'write_file', diff_preview: 'd'
    }} onApprove={vi.fn()} fromTitle="会话 B" />)
    expect(screen.getByText(/来自会话：会话 B/)).toBeTruthy()
  })
```

**(c)** `ChatApp.test.tsx` 追加（describe 体内；mock 形态同 Task 11 的 M2 用例；import 无新增——`act` 已随 Task 11 的 M2 用例补进）：

```tsx
  it('M2 审批全局化：背景会话审批帧 → 模态弹出 + 来源标注；resolved 关闭', async () => {
    vi.stubGlobal('EventSource', FakeEventSource)
    const stateA = { ...SNAP1, session_id: 'sA', file_activity: [],
                     pending_approval: null }
    const sessionsSnap = {
      sessions: [
        { session_id: 'sA', title: '会话 A', created_at: '', updated_at: '', busy: false },
        { session_id: 'sB', title: '会话 B', created_at: '', updated_at: '', busy: false }
      ],
      active_id: 'sA'
    }
    vi.stubGlobal('fetch', vi.fn(async (url: RequestInfo | URL) =>
      new Response(JSON.stringify(
        String(url).endsWith('/api/sessions') ? sessionsSnap : stateA),
        { status: 200 })))
    render(<ChatApp store={createAgentStore()} sessionStore={createSessionStore()}
                    port={49152} />)
    await screen.findByText('会话 A')
    act(() => {
      FakeEventSource.last!.emit('approval_requested', {
        type: 'approval_requested', seq: 1, ts: '',
        data: { req_id: 'r1', name: 'write_file', diff_preview: '--- a',
                session_id: 'sB' }
      })
    })
    expect(await screen.findByText(/来自会话：会话 B/)).toBeTruthy()
    act(() => {
      FakeEventSource.last!.emit('approval_resolved', {
        type: 'approval_resolved', seq: 2, ts: '', data: { session_id: 'sB' }
      })
    })
    expect(screen.queryByText(/来自会话：会话 B/)).toBeNull()
  })
```

- [ ] **Step 2: 跑确认 FAIL**

Run: `cd desktop && pnpm test -- sessionStore components ChatApp`
Expected: FAIL（setPending 不存在；fromTitle 不渲染；背景审批帧经 applyEvent 被过滤丢弃——模态不弹出）

- [ ] **Step 3: 实现**

**(a)** `sessionStore.ts`：SessionState 增三件（import type ApprovalPayload）：

```typescript
import type {
  ApprovalPayload, FileActivityEntry, SessionSummary
} from '../../../shared/types'
// ...
  /** 全局审批（服务端 WebConfirm 单份 ⇒ 同一时刻至多一个，spec §5.3） */
  pending: { sid: string; payload: ApprovalPayload } | null
  setPending(sid: string, payload: ApprovalPayload): void
  clearPending(): void
```

工厂体：

```typescript
    pending: null,
    setPending: (sid, payload) => set({ pending: { sid, payload } }),
    clearPending: () => set({ pending: null }),
```

**(b)** `agentStore.ts`：删 `pendingApproval: ApprovalPayload | null` 字段（:49）与初值（:64）；ApprovalPayload import 若无他用一并删。

**(c)** `applyEvent.ts`：删 approval_requested / approval_resolved 两 case（:231-236）与 ApprovalPayload import（审批迁 ChatApp SSE 特判层处理）。

**(d)** `ApprovalModal.tsx`：props 增 `fromTitle?: string`，card 内 h3 之下渲染：

```tsx
      {fromTitle && <p className="from-session">来自会话：{fromTitle}</p>}
```

**(e)** `ChatApp.tsx` 四处：

1. SSE 回调在 `turn_error` 特判旁增审批特判（applyEvent 之前短路——审批是全局事件，不经会话过滤）：

```typescript
      (e) => {
        if (e.type === 'approval_requested') {
          // 无 session_id 的帧兜底活跃会话（emit 注入保证有，防御性）
          const sid = (e.data as { session_id?: string }).session_id ??
            sessionStore.getState().activeId
          sessionStore.getState().setPending(
            sid, e.data as unknown as ApprovalPayload)
          return
        }
        if (e.type === 'approval_resolved') {
          sessionStore.getState().clearPending()
          return
        }
        if (e.type === 'turn_error') store.setState({ turnOverride: null })
        // ……applyEvent 原样……
```

（import 补 `import type { ApprovalPayload } from '../../../shared/types'`。）

2. refreshState：删 `pendingApproval: snap.pending_approval,` 行，改为 store.setState 之前：

```typescript
    if (snap.pending_approval) {
      sessionStore.getState().setPending(sid, snap.pending_approval)
    } else {
      sessionStore.getState().clearPending()
    }
```

3. needsRefresh effect 补刷列表（turn 收尾刷新标题——E2E Task 14 依赖）：

```typescript
  useEffect(() => {
    if (needsRefresh) {
      void refreshState().then(() => void refreshSessions())
    }
  }, [needsRefresh])
```

4. render 段：`const pendingApproval = useStore(store, (s) => s.pendingApproval)` 改为 `const pending = useStore(sessionStore, (s) => s.pending)`；挂载段：

```tsx
        {pending && (
          <ApprovalModal
            payload={pending.payload}
            fromTitle={
              sessionStore.getState().sessions.find(
                (x) => x.session_id === pending.sid)?.title
            }
            onApprove={(reqId, d) => {
              void approve(reqId, d).then((res) => {
                if (!res.ok) {
                  useUiStore.getState().setSendError(
                    `审批提交失败：${res.detail}`)
                }
              })
            }}
          />
        )}
```

> fromTitle 经 getState() 读取而非订阅——sessions 变化时模态标注不实时更新可接受（模态生命周期短）；订阅 sessions 会让整个 ChatApp 因列表刷新重渲染，不值当。

**(f)** `Composer.tsx`：props 增 `sessionStore`（默认 `useSessionStore`，与 ChatApp 注入模式一致）：

```typescript
import type { SessionState } from '../stores/sessionStore'
import { useSessionStore } from '../stores/sessionStore'

export function Composer({ store, sessionStore = useSessionStore }: {
  store: StoreApi<AgentState>
  sessionStore?: StoreApi<SessionState>
}) {
  const busy = useStore(store, (s) => s.busy)
  const selectorLists = useStore(store, (s) => s.selectorLists)
  const activeId = useStore(sessionStore, (s) => s.activeId)
  const draft = useStore(sessionStore, (s) => s.drafts[s.activeId] ?? '')
  const { attachments, routeMode, profile, sendError } = useUiStore()
```

四处读写替换：`:47` `useUiStore.setState({ draft: '', attachments: [] })` → `sessionStore.getState().setDraft(activeId, ''); useUiStore.setState({ attachments: [] })`；`:87` onChange → `sessionStore.getState().setDraft(activeId, e.target.value)`。其余（attachments/routeMode/profile/sendError）不动。

> draft selector 返回 `?? ''` 兜底值是字符串字面量——与 undefined 不同，空串恒等稳定，无重渲染循环风险（RightPanel 的数组不能这么写，字符串可以）。

**(g)** `uiStore.ts`：删 `draft: string` 字段、`draft: ''` 初值、`setDraft` 动作。

**(h)** 三个既有测试文件改造：

1. `agentStore.test.ts:12` 删 `expect(s.pendingApproval).toBeNull()` 行；`uiStore` describe（:16）：beforeEach 复位对象删 `draft: ''` 键（:21），用例 1（:30 题「setDraft / setRouteMode / setProfile 原样写入」）删 setDraft 调用行（:31）与 draft 断言行（:34）并**同步改题**为「setRouteMode / setProfile 原样写入」——删行留旧题是题不符实；草稿语义已由 sessionStore.test 盖住。

2. `applyEvent.test.ts:202-210` 删审批用例（该行为迁 ChatApp.test 的 SSE 特判用例盖住）。

3. `Composer.test.tsx`：beforeEach 的 `useUiStore.setState({...})` 删 `draft: ''` 键；describe 顶层 `let ss: ReturnType<typeof createSessionStore>`，beforeEach 里 `ss = createSessionStore(); ss.getState().setActive('s1')`（每用例新建档，marks/drafts 不跨用例串染——与 ChatApp.test 同纪律）；每次 render 增 `sessionStore={ss}`（六个 render 全改）；`window.api` mock **勿动**：Task 7 (i) 已给本文件 beforeEach 补过 `getToken: vi.fn(async () => 't'.repeat(64))`——勿重复添加同名键（对象字面量重复键即语法错误），也不要改值；`:105` `expect(useUiStore.getState().draft).toBe('')` → `expect(ss.getState().getDraft('s1')).toBe('')`；import 补 createSessionStore。

**(i)** `styles.css` 追加：

```css
.from-session { color: var(--fg-secondary); font-size: var(--font-size-sm); }
```

- [ ] **Step 4: 跑确认 PASS**

Run: `cd desktop && pnpm test && pnpm typecheck`
Expected: 全绿（sessionStore +1、components +1、ChatApp +1；删改用例后既有矩阵零红）

- [ ] **Step 5: 提交**

```bash
git add desktop/src/renderer/src/stores/sessionStore.ts desktop/src/renderer/src/stores/sessionStore.test.ts desktop/src/renderer/src/stores/agentStore.ts desktop/src/renderer/src/stores/agentStore.test.ts desktop/src/renderer/src/stores/uiStore.ts desktop/src/renderer/src/events/applyEvent.ts desktop/src/renderer/src/events/applyEvent.test.ts desktop/src/renderer/src/components/ChatApp.tsx desktop/src/renderer/src/components/ChatApp.test.tsx desktop/src/renderer/src/components/ApprovalModal.tsx desktop/src/renderer/src/components/components.test.tsx desktop/src/renderer/src/components/Composer.tsx desktop/src/renderer/src/components/Composer.test.tsx desktop/src/renderer/src/styles.css
git commit -m "feat(m2): global approval modal with source-session label, per-session drafts" -m "Per spec 5.3: approval state moves from agentStore to sessionStore ({sid, payload}) - approval frames short-circuit before the cross-session filter since the server WebConfirm is a single slot, the modal renders regardless of active session and labels its source, resolved clears it. Drafts move from the single uiStore value to the per-session map. needsRefresh now also refreshes the session list so turn titles land without a manual switch (E2E task depends on it).

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## Chunk 7: E2E 串线验证 + 版本收口与台账落档

### Task 14: E2E 第 2 条——A/B 会话互不串线

spec §7 E2E 2 条的第 2 条。基座全复用 smoke.e2e.spec.ts 的 beforeAll（假 LLM + 目录启动 + env 四道防线），同文件追加 test——Playwright 同文件顺序执行，第 1 条已让会话 1（标题「你好」）完成一轮对话，第 2 条在其上开 B 会话。

**Files:**
- Modify: `desktop/tests/e2e/smoke.e2e.spec.ts`（追加）

- [ ] **Step 1: 红态——追加用例**

文件尾部追加（注意：此刻右面板/列表尚在生产代码里的话此用例直接超时红——本任务排在 Chunk 6 之后，装配已就位；红态验证点 = 断言语义尚未被串线回归打破，即用例本身新写时应为绿，若红则说明 Chunk 4/5/6 有真实缺陷（过滤/装配/审批草稿迁移任一环），先修后行）：

```typescript
test('M2 多会话：A/B 互不串线（切换后各见各的对话）', async () => {
  if (!page) throw new Error('page 未初始化')
  const nav = page.locator('.session-list')
  // 第 1 条已让会话 1 完成一轮：列表出现其标题（=message[:24]）
  await expect(nav.getByText('你好')).toBeVisible({ timeout: 15_000 })

  // 新建会话 B 并对话一轮
  await page.getByRole('button', { name: '＋ 新会话' }).click()
  await page.getByRole('textbox').fill('消息B')
  await page.getByRole('textbox').press('Enter')
  await expect(
    page.getByRole('button', { name: '发送' })
  ).toBeVisible({ timeout: 30_000 })
  // turn 收尾补刷列表（Task 13）后 B 标题从「新会话」变「消息B」
  await expect(nav.getByText('消息B')).toBeVisible({ timeout: 15_000 })

  // 切回 A：feed 限定断言（TitleBar 也显示标题，page 级查询会双命中）
  await nav.getByText('你好').click()
  const feed = page.locator('.feed')
  await expect(feed.getByText('你好')).toBeVisible({ timeout: 15_000 })
  await expect(feed.getByText('链路全通')).toBeVisible()
  await expect(feed.getByText('消息B')).toHaveCount(0)

  // 切到 B：只见 B 的内容，A 的不串入
  await nav.getByText('消息B').click()
  await expect(feed.getByText('消息B')).toBeVisible({ timeout: 15_000 })
  await expect(feed.getByText('链路全通')).toBeVisible()   // B 也有（固定回复）
  await expect(feed.getByText('你好')).toHaveCount(0)
})
```

- [ ] **Step 2: 跑确认结果**

Run: `cd desktop && pnpm exec playwright test`
Expected: **2 passed**。若第 2 条红：逐点排查——①「＋ 新会话」按钮可见性（左栏渲染）；②B 标题滞留「新会话」（Task 13 的 needsRefresh 补刷缺失，Chunk 6）；③串线断言红（缓存整组灌回或跨会话过滤缺陷，回 Chunk 4 修；审批模态/草稿回归则回 Chunk 6）。

- [ ] **Step 3: 提交**

```bash
git add desktop/tests/e2e/smoke.e2e.spec.ts
git commit -m "test(m2): E2E cross-session isolation - A/B views never bleed" -m "Second Playwright scenario on the shared smoke base: create session B, converse in both, switch back and forth, assert within .feed that each session shows only its own user message and history replay. Requires the turn-end session-list refresh from the approval/drafts task - B's title must land as the message prefix without a manual switch.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

### Task 15: 版本收口（v0.20 三源）+ 全量回归 + 挂账台账落档

spec §2.1 第 6/7 项 + §8.2 全表。同首批 Task 19 先例：三套回归 + 零改动证明 + 台账落档。

**Files:**
- Modify: `commands.py:43`（VERSION）
- Modify: `mcp.py:36`（CLIENT_INFO）
- Modify: `desktop/package.json`（version）
- Modify: `tests/test_v17_offline.py:218-223`（版本钉子）
- Modify: `docs/superpowers/plans/2026-11-24-desktop-m2-ui-skeleton.md`（末尾台账节）
- Modify: `.gitignore`（根——追加 `.agentkeel/` 会话档目录）
- Modify: ㊺-51 修正触及的文档（以 `.tmp/v019_ledger.md` 记录为准）

- [ ] **Step 1: 版本 bump 三源 + 钉子同步**

```python
# commands.py:43
VERSION = "v0.20"
```
```python
# mcp.py:36
CLIENT_INFO = {"name": "agentkeel", "version": "0.20"}    # 版本与 commands.VERSION 双源维护：升版时一并更新（v0.15.1 起 VERSION 在 commands）
```
```json
// desktop/package.json
"version": "0.20.0",
```

`tests/test_v17_offline.py:218-223` 钉子同步——**三条断言全保留**（现状 :218-223 是函数名 + docstring + 三条断言，替换后为）：

```python
def test_version_dual_source_v020():
    """版本双源钉值（v15_2 一致性测试管相等，本用例管值）：commands 与
    mcp.CLIENT_INFO 同步升 0.20——静态 pin 变更 = 显式契约事件。"""
    assert commands.VERSION == "v0.20", commands.VERSION
    assert mcp.CLIENT_INFO["version"] == "0.20", mcp.CLIENT_INFO
    assert mcp.CLIENT_INFO["name"] == "agentkeel"
```

（函数名 `test_version_dual_source_v018` → `test_version_dual_source_v020`——名内嵌版本号，不同步改会留下说谎的名字。）

> 号段说明（写进 commit body）：v0.19 批纯桌面未升双源（desktop 包 0.19.0 已占用 0.19），本批动 Python 内核（SessionStore/webserver/鉴权），双源直接对齐批号跳至 0.20。`test_v15_2_offline.py:171-174` 断言双源一致性不硬编码，无需改。

Run: `PYTHONUTF8=1 python -m pytest tests/test_v15_2_offline.py tests/test_v17_offline.py -q`
Expected: 全绿

- [ ] **Step 2: Python 全套回归**

Run（仓库根）: `PYTHONUTF8=1 python -m pytest tests/ -q`
Expected: 全绿；总用例数 = v0.18 基线 385 + M2 新增（session_store 7 + webserver 会话化/sessions/workspace/鉴权锁 ≈27 ≈ **34**，执行期修正口径——计划预估 ±5 内即认）。

- [ ] **Step 3: 渲染端全套**

Run: `cd desktop && pnpm test && pnpm typecheck`
Expected: 全绿（vitest v0.19 基线 ≥80 + M2 新增 ≈32 → 总 ≈108-112 + 既有矩阵零红。新增口径 = 各任务红态阶段新落用例合计：主进程 token/url-gate/sidecar、client/sse、ChatApp 改造 + M2 切换 + M2 审批、SessionList、RightPanel、sessionStore/applyEvent、Composer/TitleBar——执行期以实际计数为准，偏差 ±5 内即认）

- [ ] **Step 4: E2E**

Run: `cd desktop && pnpm exec playwright test`
Expected: 2 passed

- [ ] **Step 5: webapp / CLI 零改动证明（红线，两批累计）**

Run（仓库根）: `git diff --stat 84e6800..HEAD -- webapp/ console.py`
Expected: **空输出**（84e6800 = v0.18 收尾 commit；v0.19 + M2 两批累计对 webapp 与 CLI 入口零触碰）

再补工作树形式（`..HEAD` 只覆盖已提交区间，防未提交改动漏网）：
Run（仓库根）: `git diff --stat 84e6800 -- webapp/ console.py`
Expected: **空输出**（无范围形式，含工作树未提交改动一并计入）

- [ ] **Step 6: 挂账台账落档 + ㊺-51 文档性修正**

1. 读 `.tmp/v019_ledger.md`（本地未入库文件，v0.19 批挂账唯一载体）。**读不到即停**——不自行重建、不凭记忆誊抄；唯一载体缺失 = 历史信息不可恢复，停下向控制者说明。
2. 逐条执行 ㊺-51 的文档性修正（含 ㊳ 状态错置、标题混用、指针失准等）——以台账记录的精确位置与改法为准，内容锚点式 Edit。其中 webserver.py:315 斜杠文案「挂账 M2」→「M3」已在 Task 3 顺车落地，本步仅验证（`grep -n "挂账 M2" webserver.py` 应无命中——模式含空格，必须带引号）。
3. 计划文档末尾追加「附录：挂账台账 ㊺-52 全集落档」节：台账全集誊抄入库 + 每条标注处置状态（本批销账 → 销账 commit 指针；维持挂账 → 标注 M3+ 或「维持」）。§8.2 全表 **10 行**逐行对账（⑤一行拆 desktop+webapp 两个处置，共 **11 处置**）：52 / ㊵ / ㉗ / ⑤(desktop) / WebConfirm 锁 = 本批销账；⑤(webapp) / 工具卡不入 history / 斜杠 web 支持 / 其余 advisory = 维持或 M3。
4. 根 `.gitignore` 追加 `.agentkeel/`（新注释节「会话档（M2）」）——会话档落 `{workspace}/.agentkeel/sessions`，开发时 workspace 即仓库根，桌面端跑起来就会在仓库根生成该目录，不挡会话档入库（Chunk 1 复审建议）。
5. `.tmp/v019_ledger.md` 完成历史使命——**删除动作移到 Step 7 commit 成功之后**（顺序钉死：先提交附录、后删临时档；反向则在提交前误删时台账无载体可恢复）。

- [ ] **Step 7: 提交**

```bash
git add commands.py mcp.py desktop/package.json tests/test_v17_offline.py .gitignore docs/superpowers/plans/2026-11-24-desktop-m2-ui-skeleton.md
git add <㊺-51 修正触及的文档，逐个显式列出——禁 git add -A / 目录通配>
git commit -m "chore(v0.20): version bump to 0.20 across three sources, ledger archived" -m "VERSION/CLIENT_INFO/package.json aligned to the batch number (0.19 was taken by the desktop-only batch, so the dual Python sources jump 0.18 -> 0.20; v17 pin updated in lockstep). Full regression green (pytest/vitest/typecheck/e2e), webapp and CLI untouched since v0.18 end (git diff empty, commit-range and working-tree forms both). Ledger items 45-51 doc fixes applied per the archive, full 45-52 ledger now lives in this plan's appendix. Touched docs: <逐个回显上一步 git add 列出的文档路径>. Repo .gitignore now covers .agentkeel/ session files; the tmp-only ledger copy is retired AFTER this commit lands (delete it next, never before).

Co-Authored-By: Claude <noreply@anthropic.com>"
```

- [ ] **Step 8: 执行终检（向控制者汇报）**

汇报清单：三套回归数字（pytest 总数 / vitest 总数 / e2e 2 条）、零改动证明两式输出（区间式 + 工作树式）、台账落档条数与销账/维持分布、三源版本值、`.tmp/v019_ledger.md` 删除确认（commit 成功后执行）。任何一项与预期偏差 → 停下说明，不自行放宽。

---

## 附录：挂账台账落档（Task 15 执行兑现）

> 本节 = `.tmp/v019_ledger.md`（v0.19 PC Client 批挂账唯一载体，永不入库）全集
> 誊抄入库 + M2 批执行期新增挂账。临时载体在本 commit 落地后退役（Step 7 成功
> 后删除），此后本节是 ①-52 全集与 M2 新增挂账的入库载体。
> 处置标记：**[本批销账]**=M2 批已修（附 commit 指针）/ [维持]=原样挂账 /
> [M3]=顺延下一批 / [钉死]=文档化决策不再动 / [观察]=live 验收留意 /
> [done]=v0.19 批内已销账。（三）条目尾缀的「M3 顺手 / 备查 / 拆分评估」
> 为该节处置细分标记，出自（三），不属本图例各族。

### （一）§8.2 全表 10 行逐行对账（⑤一行拆 desktop+webapp，共 11 处置）

| §8.2 行 | 处置 | 兑现指针 |
|---|---|---|
| 52 will-navigate file: 窗口替换混淆面 | **本批销账** | T8：will-navigate 收窄为仅本应用自身页（94e4dc1）+ isSelfPageUrl host 比对收严（f9d67e9）+ sidecar 会话 token 端到端双保险（88dcb2d） |
| ㊵ test-results/ 未 gitignore | **本批销账** | T8：desktop/.gitignore 增 `test-results/`（94e4dc1） |
| ㉗ void 双落点 unhandled rejection | **本批销账** | T8：client 层收口 A/B 同形机制一并修（94e4dc1） |
| ⑤ thinking-hint 残留（desktop 侧） | **本批销账** | T1：tokens.css 设计基准吸收（c5adb94） |
| ⑤ thinking-hint 残留（webapp 侧） | 维持 → M3 | 复现台加 seq 断言收口；本批 webapp 零改动（红线） |
| WebConfirm 竞态小锁 | **本批销账** | T6：小锁包住检查+赋值（a7e5d8f） |
| 首批 §5.5 工具卡不入 history | 维持 → M3 | 本批缓解=卡片视图缓存（非 dirty 切回保卡片） |
| 文档性顺车：㊺-51 台账修正 | **本批销账** | 本 commit：v0.19 计划文档七处内容锚点修正（2026-11-20-desktop-dialog-loop.md） |
| 文档性顺车：webserver.py:315 斜杠文案「挂账 M2」→「M3」 | **本批销账** | Task 3 顺车落地，Task 15 复验（grep「挂账 M2」无命中） |
| ㊺-52 挂账全集落档入库 | **本批销账** | 本附录即兑现 |
| 其余 advisory（probeRuntime 超时、崩溃感知、单实例锁等） | 维持挂账 | M3 视需要 |

### （二）v0.19 批挂账全集 ①-52 誊抄 + 处置标注

#### Chunk 1-3（v0.18 遗留 + v0.19 批 Chunk 1-3）

- ① [open] design-doc §3.3 补沙箱 iframe 向量 → **维持（M3，文档缺口）**
- ② [done] 行档案归因 → **done（v0.19 批已销）**
- ③ [done] dev server host 验证 → **done（v0.19 批已销）**
- ④ [open] Chunk 5 E2E 应投 marker extension 实证 env 缝（现 smoke 走
  fake_llm_server.py 直连，未过 marker extension 路径）→ **维持**（M2 E2E
  同走 fake_llm_server 直连，未变）
- ⑤ [open] M2 thinking-hint 残留 → **本批销账（desktop 侧，T1 c5adb94）/
  webapp 侧维持（M3，见 §8.2 对账行）**
- ⑥ [open] v0.17 fetch MCP 冷启动超时 → **维持**
- ⑦ [观察] T8 spec 边缘备注 ×2：localhost DNS 异常、5173 被占 +1 → live 留意
  → **维持观察**（已并入 v0.19 计划 live 清单第 7 条，本批 ㊻ 补齐现象表现）
- ⑧ [done] dev CSP 空窗——T10 落地时销账 → **done（v0.19 批已销）**
- ⑨ [done] T8→Task 14 api 层：base URL 127.0.0.1 字面 + ws:// 约束——围栏已
  验证遵守 → **done（v0.19 批已销）**
- ⑩ [open] vitest configLoader ESM/CJS 警告（Vite configLoader native 对
  vitest.config.ts 按 CJS 加载的告警，功能无损）→ **维持**
- ⑪ [open] T9 顺延 Minors：restart 组合测试 / probeRuntime 无超时 / types 判别
  联合 → **维持（M3）**（probeRuntime 无超时=节三 advisory 1 同指一事，
  ㊺ 交叉引用已补）
- ⑫ [open] T10 M3：dev CSP 硬编码 5173 → **维持（M3）**
- ⑬ [open] T10 可选 userinfo 测试变体（http://localhost:5173@evil.example）→
  **维持**
- ⑭ [钉死] file://evil-host/share UNC 窗内放行是文档化决策 → **钉死不变**
- ⑮ [open] RTL cleanup 全局方案：Composer.test.tsx 已用 suite 本地 cleanup
  （Task 16）；components.test.tsx 仍无（文本唯一性设计）——全局
  setupFiles/globals:true 决策留后续裁决 → **维持**
- ⑯ [open] T11 Minors：A ready-无-port 防御分支注释 / B void 补 .catch / C
  重试空窗无反馈+双击闪烁 / D 退订断言补测 / E as DesktopApi→satisfies /
  F error 屏 role="alert" → **维持**（B 与 ㉗ 同族，client 层收口后窗口收窄）
- ⑰ [open] T12 Minors：initialAgentState 工厂化 / addAttachments 批内去重 Set
  播种 / `?? p` 死分支注释+尾分隔符空名 / uiStore 复位快照+replace /
  historyToTimeline+工厂隔离性补测 → **维持**
- ⑱ [open] T13 Minors：M2 turn_error 无槽分支用例 / M3 env.data ?? {} 入口归一
  / M5 防御分支覆盖三缺口 / M6 message_done 双扫描微效率 / M7 plan:[] vs null
  下游区分（消费方实锤 ConversationView.tsx:64）→ **维持**（M2 渲染端
  ConversationView 同构继承该水位）
- ⑲ [open] T14 Minors：M1 EVENT_TYPES 16 名遍历用例 / M2 getBaseUrl 空串
  fail-fast / M3 approve 非 2xx「不抛」契约用例 / M4 onerror 重连抖动同值
  re-render / M5 同机信任不做运行时形状校验显式钉一处 / M6 approve/cancelTurn
  JSDoc 措辞修正 → **维持**

#### Task 15（对话流组件五件，commit 0b07129）

- ⑳ [open] T15 M-b：ConversationView useEffect 跟随分支无测试 → **维持**
- ㉑ [open] T15 M-c：useEffect → useLayoutEffect（理论性）→ **维持**
- ㉒ [open] T15 M-d：ApprovalModal 决议期可重复点击（后端 409 幂等兜底）→
  **维持**（M2 T13 审批全局化沿用同水位）
- ㉓ [open] T15 S-a：ToolCard open 混合模式「勿改受控 onToggle」注释 → **维持**
- ㉔ [open] T15 S-b：索引 key append-only 前提注释 → **维持**

#### Task 16（Composer 三件套，commit 95f516c）

- ㉕ [done] T16 评审 I-1：turn_error 后 turnOverride 残留——已修并销账 →
  **done（v0.19 批已销）**
- ㉖ [观察] T16 M-1：turn_done → refreshState 在飞窗口内徽章短暂残留 →
  **维持观察**
- ㉗ [open] void 调用 fetch reject 双落点（A=Composer void cancelTurn；
  B=ChatApp void approve）→ **本批销账**（T8 94e4dc1：client 层
  safePost 形状映射收口，A/B 同形机制一并修）
- ㉘ [open] T16 M-3：Composer pickFiles().then(...) 无 .catch → **维持**
- ㉙ [open] T16 M-4：半 override 无用例钉住 → **维持**
- ㉚ [open] T16 M-5：停止键连点无防抖（409 幂等兜底）→ **维持**
- ㉛ [open] T16 S-1：Composer 按字段选择器订阅 uiStore → **维持**
- ㉜ [open] T16 S-2：Composer 双重判断冗余 + 值域注解 → **维持**

#### Task 17（ChatApp 装配+styles，commit 04f6e94）

- ㉝ [open] T17 M-1：needsRefresh 布尔信号可被在飞 refreshState 吞掉（修法=
  代数计数）→ **维持（M3）**
- ㉞ [open] T17 M-2：ChatApp.tsx:18 注释「M1 同构」不准 → **维持**
- ㉟ [open] T17 M-3：初次/消费 refreshState 均无失败处理且首连失败无自愈 →
  **维持（M3）**
- ㊱ [open] T17 S-1：ChatApp.test T1 URL 断言可一字符强化 → **维持**
- ㊲ [open] T17 S-2：port 变化重建分支无测试 → **维持**
- ㊳ [观察] T17 S-3：port 变化瞬间 connected 假绿（纯理论记录即可）→
  **观察**（状态错置已修：原误标 [open]，本批 ㊽ 改 [观察]）
- ㊴ [观察] T18 环境注记：electron postinstall 被 pnpm 审批跳过，E2E 是首个真
  启动时刻 → **维持观察**（本批 51 恢复一行式补齐命令 + PowerShell 形态）

#### Task 18（E2E 冒烟，commit f2f7040 + 修复 882ad0f）

- ㊵ [open] T18：test-results/ 不在 desktop/.gitignore → **本批销账**（T8
  94e4dc1 增 `test-results/`）
- ㊶ [open] T18 M-1：fakeLlm.on('error') 监听器 throw 归宿与注释不符 →
  **维持**（M2 T14 沿用原形态，未触）
- ㊷ [open] T18 M-2：probe fetch 无单次超时 → **维持**（同 ㊺/节三 advisory 1
  同形机制家族）
- ㊸ [open] T18 S-1：可补 turn_error 收尾 ❌ count 断言 → **维持**
- ㊹ [open] T18 S-2：fake_llm_server.py wfile 写循环显式化早断 → **维持**

#### Task 19（收尾落档，commit 3c3ae61）

- ㊺ [open] T19 M-1：probeRuntime 无超时双归档无交叉引用 → **本批销账**（
  v0.19 计划节三 advisory 1 补「=⑪ 内 probeRuntime 无超时」）
- ㊻ [open] T19 S-1：live 清单第 7 条⑦部分无现象表现描述 → **本批销账**（
  两种异常各补一句现象表现）
- ㊼ [open] T19 S-2：live 清单第 5 条正向检查降级为括号来源注 → **本批销账**（
  「关窗前先确认子进程可见」提为半句执行步骤，一增一灭完整对照）
- ㊽ [open] T19 S-3：落档㊳ 状态错置（[open] 应为 [观察]）→ **本批销账**（
  ㊳ 已改 [观察]）
- ㊾ [open] T19 S-4：节三「（第二批）」vs 节四「M2 批」标题混用 → **本批销账**（
  节四标题改「M2 批（=第二批）」）
- ㊿ [open] T19 S-5：M2 批清单指针「spec §7」部分准确 → **本批销账**（改
  「spec §2.2 + §7」）
- 51 [open] T19 S-6：㊴ 补齐命令拆成叙述形态且 bash 前缀 cmd 不可用 →
  **本批销账**（恢复一行式可复制 + 注明需 bash + 补 PowerShell 形态）

#### 全批终审（APPROVED）

- 52 [open] 终审 S-1：file: 导航窗口替换混淆面（will-navigate 对 file: 放行，
  Origin "null" 在 CORS 白名单内）→ **本批销账**（T8：token 端到端 88dcb2d +
  will-navigate 收窄仅本应用自身页 94e4dc1 + isSelfPageUrl host 比对收严
  f9d67e9；⑭ 钉死语义未动，isLocalUrl 纯函数不变）

> 载体其余小节（「批终态 2026-11-23」「派单注意」）为批次状态与派单执行注记、
> 非开放挂账：批终态已被 M2 批交付取代；派单注意的 ⑮ cleanup 警告、⑦/㉟
> live 留意项、关账纪律已分别由上文对应条目与本批执行吸收，不再单列。

### （三）M2 批执行期新增挂账（本批评审产出，格式：来源任务｜条目｜处置）

- T5｜①worker 守卫纳秒窗｜M3
- T5｜②webserver.py/测试文件规模预警｜M3 拆分评估
- T5｜③sid 碰撞/save tmp 语义｜M3
- T5｜④三点契约修订｜已落档
- T5｜⑤SKIP_DIRS 仅匹配目录名｜维持
- T5｜⑥symlink 冗余断言｜已落
- T5｜⑦file 端点 TOCTOU 读 MAX+1 判定｜M3
- T5｜⑧tree symlink 目录名入树泄露｜M3
- T5｜⑨session_store 模块 docstring 锁职责未同步｜M3 顺手
- T5｜⑩load_all 无锁豁免注释｜M3 顺手
- T6｜①WS 端点鉴权前瞻｜M3
- T6｜②/docs openapi 未鉴权｜M3
- T6｜③web_token/web fixture 重复｜维持
- T7｜①IPC handle 注册挪 createWindow 前｜M3 顺手
- T7｜②types.ts getToken docstring 中文｜M3 顺手
- T7｜③主/渲染降级分工注释｜M3
- T7｜④StrictMode 双 IPC｜维持备查
- T9｜①readDetail 六 throw 并入+双模型约定注释｜M3 顺手
- T9｜②getWorkspaceTree 端点断言补｜M3
- T9｜③英文 docstring 统一｜M3
- T9｜④sid 编码/错误串形状｜M3
- T9｜⑤无合并展开统一｜M3
- T10｜①forget(sid) evict+SessionMarks.dirty 责任 docstring｜M3
- T10｜②resync 对账 marks busy｜M3（消费面已由 T12 cache-hit busy 双源 + T13
  审批兜底大幅收窄）
- T10｜③OR-sticky 反向测试｜M3
- T10｜④CachedView 只读契约 docstring｜M3
- T10｜⑤ApplyOpts activeId='' 语义 docstring｜M3
- T11｜Minor 1 busy 双源｜**销账**（fee18eb）
- T11｜disposed guard｜**销账**（ef39621）
- T11｜CachedView 不含 pendingApproval｜**销账**（架构性解决：T13 363a2a9
  审批全局化，pending 不再随切换灌回）
- T12｜①preview 失败静默踢回列表｜M3（错误呈现收尾）
- T12｜②树静态快照无重拉｜M3
- T12｜③preview 缺 alive 式卸载守卫｜M3 顺手
- T12｜④RightPanel.test beforeEach/afterEach 口径统一｜M3 顺手
- T13｜①needsRefresh .then 补 .catch 一行收口｜M3 顺手
- T13｜②drafts[''] 翻正迁移｜M3（'' 键残留归 T10 forget 家族）
- T13｜③textAtSend 比对守卫｜M3（既有水位延续）
- T14｜①playwright.config workers:1 补 why 注释｜M3 顺手
- T14｜②B 轮 turn_error 归因点｜M3
- T14｜候选升级：fake LLM 回显模式→三向互斥｜M3
- T15｜E2E 首轮冷启动偶发红：A/B 用例 ：122 B 标题翻正断言超时（首轮全负载
  19.1s，复跑三轮 3.6-3.7s 全绿）——turn 收尾单发刷新竞态窗口，与 ㉟/T13①/
  T10② 同族｜维持（不新增修法，M3 刷新竞态家族一并看）
- 终审｜M-1 Composer 发送不携带 session_id，turn 归属依赖「前端活跃=服务端
  活跃」RTT 窗口（Composer.tsx:34 payload = { message }；服务端 per-session
  路由 webserver.py:475-479 已就位前端未用）｜归 M3，`payload.session_id =
  activeId` 一行修
- 终审｜M-2 styles.css 残留 6 处散写色值未消费 tokens（:31,32,42,58,88,92；
  spec §10 要求 M2 UI 一律消费 tokens）｜归 M3 精装按截图对表时收编进
  tokens.css
- 终审｜复核观察（非阻塞）：I-1 修复引入的 owner 匹配清分支
  （`pending?.sid === sid → clearPending`，ChatApp.tsx:61-65）无专属测试——
  现有用例清零路径全走 SSE approval_resolved 短路，该分支将来被写反不会红；
  风险场景（决议帧丢失 + 切回 owner）另有 resync 兜底｜归 M3 顺手

> **全批终审结果（唯一载体）**：整批终审裁定 NEEDS_WORK，唯一 Important =
> I-1——refreshState 无条件 clearPending() 误清跨会话全局审批模态（切到
> 无缓存会话时 /api/state 投影 pending_approval 为 None → 清掉其他会话的
> 挂起审批；切回 owner 会话走缓存命中分支不恢复，turn 卡到 600s 超时从严
> deny）。已修复：清零收窄为「pending 属于当前刷新会话」才清（3a038f3）+
> 1 条回归测试（切走模态保留 / resolved 仍可清）；修复后复核全绿即收口。
> 终审时点红线全绿：pytest 428 passed / 1 skipped、vitest 119 passed /
> 14 files、typecheck 零错、E2E 2 passed、零改动双式空；修复后基线
> vitest 120（（四）已同步）。

#### live 验收（v0.20）

验收结论：检查 2/5/6/8/9 过；④② 缺陷已修复（447c836）；①③⑦ 见下各行处置
（均为设计现状与用户期望的落差，非回归缺陷）。

- live｜④流式回答跑到用户问题上面、答完跳回下面（turn_started SSE 帧先于
  202 回包落位：Composer.tsx:48-59 乐观插入无条件追加末尾，用户气泡排到流式
  槽之后；turn_done → refreshState 整包重建再「自愈」跳回——可见跳变）｜
  **已修**（447c836：乐观插入改「插到末尾流式槽之前」，复用 applyEvent 导出的
  lastStreamingIndex 保插入点单一事实源；+1 竞态回归测试，还原实验实证判别力）
- live｜②长对话后输入框被推出视野、整页滚动而非三栏各自滚动（styles.css
  .shell3 只声明 columns 未声明 grid-template-rows：单一隐式行按 auto 随内容
  撑高 + grid item 默认 min-height:auto → .chat-col 撑破 100vh，三栏
  overflow-y 的高度链断裂）｜**已修**（447c836：.shell3 加
  grid-template-rows: minmax(0,1fr) + 三 grid item min-height:0。jsdom 不做
  布局，此缺陷无自动化覆盖——验证=CSS 机制推理 + 下轮 live 实测）
- live｜①版本显示未实现｜M3 需求
- live｜③会话切换后列表顺序跳变（有意设计：webserver.py:179「最近使用排列
  表首」+ :192 activate touch；另 :315 turn 收尾 updated_at 刷新同样致跳变；
  用户反馈切换不应换序）｜M3 重审改稳定排序
- live｜⑦html 面板内为文本预览（spec §5.4 设计）+ 聊天链接外抛系统浏览器
  （spec §3.3 安全设计），用户期望渲染式预览｜M3 需求

### （四）执行期口径记录（固化，防后续批次误读）

- E2E 统一口径：`cd desktop && pnpm run e2e`（= electron-vite build +
  playwright test）。本计划 Task 14 Step 2 写的 `pnpm exec playwright test`
  是文本缺口——裸 playwright 会用旧 `out/` 构建产物，改代码后跑必红；以本条
  口径为准，不改原文。
- T12 三处计划外改动裁定记录（spec 评审定性正当）：setSidecarPort 移 render
  体=真实首载 bug 修复（还原实验实证）、disposed guard、ChatApp.test 进
  commit=计划遗漏项。
- T15 执行期连带：tests/test_v15_1_offline.py 横幅钉子同步
  （`[AgentKeel v0.18 — Prompts]` → `[AgentKeel v0.20 — Prompts]`）——计划
  Step 1 只核查了 test_v15_2 不硬编码版本串，漏了 v15_1 横幅测试同样硬编码；
  属升版的必要连带，随主 commit 一并提交。
- 数字基线：本批收尾实测 pytest 428 passed / 1 skipped、vitest 119 passed /
  14 files、E2E 2 passed（计划预估总数已过时，红线=全绿，以实际为准）；
  终审 I-1 修复后基线 vitest 120 passed / 14 files（+1 回归测试，typecheck
  零错、E2E 2 passed 不变）；live 验收 ④ 竞态修复后再 +1 → 基线 vitest
  121 passed / 14 files（typecheck 零错、E2E 2 passed 不变，447c836）。

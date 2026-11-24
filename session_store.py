"""会话档案与落盘持久化（M2 spec §3.1/§3.2）。

SessionRecord = 每会话一份的可持久化档案；SessionStore = 进程内单一
事实源（records dict + 落盘镜像）。磁盘是镜像——写入时机钉死在
turn 收尾 / 切换 / 新建 / 删除（spec §3.2），其余时刻不写盘。

原子写（Windows 主场钉死）：唯一 tmp 名（同目录 + uuid 后缀）+ os.replace
——Windows 上 os.rename 目标存在即抛 FileExistsError，必须用 replace。
双线程交错（turn 收尾 worker 线程 vs 切换/新建/删除端点线程）下唯一
tmp 名使双写互不踩档（整档快照语义，无需文件锁）。进程内锁绑
dump-replace 临界区（SessionStore._lock）——无锁时 A:dump→B:dump→
B:replace→A:replace 交错会让旧快照最终落盘（新鲜度倒挂）；持锁后
后进者胜 = 后写者胜。
"""
import json
import os
import re
import sys
import threading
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
        # 不炸——镜像语义下旧档照读，写入时以当前 SCHEMA_VERSION 覆写。
        # list 字段 isinstance 收窄：类型漂移回退默认空列表，而非 list(str)
        # 静默碎裂成字符清单。session_id 钉死 8 位 hex（与 create 的
        # uuid4().hex[:8] 零冲突）——crafted 档（如 "C:/foo"）借 pathlib
        # 右操作数整体替换语义可致 save/delete 落/删目录外文件，不匹配
        # 抛 ValueError 按损坏处理（load_all 捕住入 corrupt + stderr 警告）
        sid = d["session_id"]
        if not isinstance(sid, str) or not re.fullmatch(r"[0-9a-f]{8}", sid):
            raise ValueError(f"bad session_id: {sid!r}")
        v = d.get("history")
        history = list(v) if isinstance(v, list) else []
        v = d.get("file_activity")
        file_activity = list(v) if isinstance(v, list) else []
        return cls(session_id=sid,
                   title=str(d.get("title", "新会话")),
                   created_at=str(d.get("created_at") or now_iso()),
                   updated_at=str(d.get("updated_at") or now_iso()),
                   history=history,
                   cum_prompt=int(d.get("cum_prompt") or 0),
                   cum_completion=int(d.get("cum_completion") or 0),
                   file_activity=file_activity)

    def record_activity(self, entry: dict) -> None:
        """append-only 文件活动，超出上限丢最旧（spec §5.4）。"""
        self.file_activity.append(entry)
        if len(self.file_activity) > MAX_FILE_ACTIVITY:
            del self.file_activity[:len(self.file_activity) - MAX_FILE_ACTIVITY]


class SessionStore:
    def __init__(self, workspace: Path):
        self.dir = Path(workspace) / ".agentkeel" / "sessions"
        self.records: dict[str, SessionRecord] = {}
        self._lock = threading.Lock()     # 绑 dump-replace 临界区（见 save）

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
        with self._lock:                  # dict 变更与读侧（snapshot/latest）同锁
            self.records[rec.session_id] = rec
        # save 不进锁：threading.Lock 非重入，save() 内部持同一把锁，
        # 裹进来即自死锁；锁只包 dict 变更。
        self.save(rec)                    # create 即落盘（写入时机：新建）
        return rec

    def save(self, rec: SessionRecord) -> None:
        """原子落盘（唯一 tmp 名 + os.replace，见模块 docstring）。进程内
        锁绑 dump-replace 临界区，后进者胜 = 后写者胜。"""
        with self._lock:
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self.dir / f"{rec.session_id}.{uuid.uuid4().hex[:8]}.tmp"
            tmp.write_text(json.dumps(rec.to_disk(), ensure_ascii=False),
                           encoding="utf-8")
            os.replace(tmp, self.dir / f"{rec.session_id}.json")

    def delete(self, sid: str) -> None:
        """删内存档案 + 删落盘文件（spec §3.2 写入时机：删除）。文件已
        不存在不算错（幂等）；OSError 口径与 load_all 的 tmp 清扫一致
        （Windows 下 AV/备份瞬时持锁致 PermissionError 是现实事件）。"""
        with self._lock:                  # dict 变更同锁；unlink 留锁外
            self.records.pop(sid, None)
        f = self.dir / f"{sid}.json"
        try:
            f.unlink()
        except OSError:
            pass

    def snapshot(self) -> list:
        """锁内快照（端点遍历用）：锁把迭代窗口收窄到副本拷贝——迭代
        本身跑在稳定副本上；写侧（create/delete）同锁配合后，迭代与
        增删完整串行化。"""
        with self._lock:
            return list(self.records.values())

    def latest(self) -> SessionRecord | None:
        """updated_at 最新者（启动恢复活跃会话的依据，spec §3.2）。
        锁内快照再 max：与 snapshot 同理，副本拷贝窗口与增删串行化。"""
        with self._lock:
            values = list(self.records.values())
        return max(values, key=lambda r: r.updated_at) if values else None

    def touch(self, rec: SessionRecord) -> None:
        rec.updated_at = now_iso()

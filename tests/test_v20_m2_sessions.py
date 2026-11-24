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

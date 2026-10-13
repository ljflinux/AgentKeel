"""v0.13.1 起的测试级状态隔离。

tools 新增两个模块级可变状态——写前冲突检测快照（_READ_SNAPSHOT）与
连续拒绝熔断计数（_CONSECUTIVE_DENIALS）。跨用例残留会让"精确断言拒绝
文案"的用例随用例顺序漂移（前面累计 3 次拒绝，后面的单次拒绝也带熔断
提示）。autouse 夹具每条用例前后清零——与既有用例各自保存/恢复
AUTO_APPROVE、_approve_override 的手工纪律同一目的，集中到一处。

v0.13.2 追加记忆库隔离：AGENT_MEMORY_DB 每条用例指到 pytest 临时目录。
教训是自己用血换来的——v13_2 套件有个用例忘了包自己的 _memdb 夹具，
db_path() 落回默认路径，测试 fixture 直接写进了真实 data/agentkeel.db。
各套件自带的"保存/恢复环境变量"纪律不变，这层是兜底：任何用例漏包，
最坏也只写到临时目录。
"""
import os

import pytest

import tools


@pytest.fixture(autouse=True)
def _isolated_memory_db(tmp_path):
    saved = os.environ.get("AGENT_MEMORY_DB")
    os.environ["AGENT_MEMORY_DB"] = str(tmp_path / "test.db")
    yield
    if saved is None:
        os.environ.pop("AGENT_MEMORY_DB", None)
    else:
        os.environ["AGENT_MEMORY_DB"] = saved


@pytest.fixture(autouse=True)
def _reset_tools_session_state():
    tools._CONSECUTIVE_DENIALS = 0
    tools._READ_SNAPSHOT.clear()
    yield
    tools._CONSECUTIVE_DENIALS = 0
    tools._READ_SNAPSHOT.clear()

"""v0.13.1 起的测试级状态隔离。

tools 新增两个模块级可变状态——写前冲突检测快照（_READ_SNAPSHOT）与
连续拒绝熔断计数（_CONSECUTIVE_DENIALS）。跨用例残留会让"精确断言拒绝
文案"的用例随用例顺序漂移（前面累计 3 次拒绝，后面的单次拒绝也带熔断
提示）。autouse 夹具每条用例前后清零——与既有用例各自保存/恢复
AUTO_APPROVE、_approve_override 的手工纪律同一目的，集中到一处。
"""
import pytest

import tools


@pytest.fixture(autouse=True)
def _reset_tools_session_state():
    tools._CONSECUTIVE_DENIALS = 0
    tools._READ_SNAPSHOT.clear()
    yield
    tools._CONSECUTIVE_DENIALS = 0
    tools._READ_SNAPSHOT.clear()

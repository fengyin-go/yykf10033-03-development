"""催收管理领域服务：审核催收、确认回收，并核对承诺回写后再结案。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService


class CollectionService(BaseModuleService):
    MODULE = "collection"
    ENTITY = "催收单"
    OPERATION_TERM = "审核催收"
    LIST_FIELDS = ["关联合同", "逾期金额", "逾期天数", "催收方式", "催收日期", "催收结果", "催收人员", "备注说明"]
    REQUIRED_FIELDS = ["关联合同", "逾期金额", "逾期天数"]
    STATUS_ORDER = ["草稿", "待审核", "催收中", "已回收"]
    ACTION_RULES = {"审核催收": "催收中", "升级措施": "待审核", "确认回收": "已回收"}
    NEGATIVE_ACTIONS = []

    def list_entries(self, **kwargs: Any):
        """列表顺带带上承诺回写字段，催收管理接手时不用再跳转就能核对余额。"""
        from app.services import promise_follow

        items, total = super().list_entries(**kwargs)
        enriched = []
        for item in items:
            row = dict(item)
            promise = promise_follow.promise_for_collection(int(item.get("id", 0)))
            row.update({
                "承诺编号": promise.get("id"),
                "承诺金额": promise.get("承诺金额", 0),
                "已冲抵金额": promise.get("已冲抵金额", 0),
                "未兑现余额": promise.get("未兑现余额", 0),
                "承诺还款日": promise.get("承诺还款日", ""),
                "承诺经办人": promise.get("当前经办人", ""),
                "承诺状态": promise.get("状态", "未登记承诺"),
                "催收待办": item.get("催收待办", ""),
            })
            enriched.append(row)
        return enriched, total

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"催收单 {entry_id} 不存在或已归档"

        if action == "确认回收":
            # 催收管理接手结案前，先按回单流水核对实际冲抵金额和剩余余额；
            # 未兑现余额还没归零时不能直接确认回收。
            from app.services import promise_follow

            root_id = promise_follow._latest_root_for_collection(entry_id)
            if root_id is not None:
                applied = promise_follow._applied(root_id)
                remaining = promise_follow._remaining(root_id)
                stored_applied = round(float(entry.get("已冲抵金额", 0) or 0), 2)
                stored_remaining = round(float(entry.get("未兑现余额", 0) or 0), 2)
                if (
                    abs(stored_applied - applied) > 0.005
                    or abs(stored_remaining - remaining) > 0.005
                ):
                    return None, (
                        f"回写金额与回单流水不一致：待办记录已冲抵{stored_applied:g}元/"
                        f"未兑现{stored_remaining:g}元，回单实际为{applied:g}元/{remaining:g}元，"
                        "请先核对后再确认回收"
                    )
                if remaining > 0:
                    return None, (
                        f"承诺仍有未兑现余额{remaining:g}元，不能确认回收；"
                        "请继续催办或办理延期/接手"
                    )

        return super().run_action(entry_id, action)

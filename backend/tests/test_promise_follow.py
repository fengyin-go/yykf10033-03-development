"""还款承诺跟进回归测试：覆盖 800 元承诺、500 元到账、延期、接手核对场景。"""
from __future__ import annotations

import importlib
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import app.seed as seed_mod
import app.store as store_mod


def _reload_store():
    importlib.reload(seed_mod)
    importlib.reload(store_mod)
    from app.store import store
    return store


def _add_collection(store, collection_id=901):
    store.rows("collection").append({
        "id": collection_id,
        "status": "催收中",
        "pending": True,
        "abnormal": False,
        "关联合同": "CONT-0901",
        "逾期金额": 800.0,
        "逾期天数": "3",
        "催收方式": "电话催收",
        "催收日期": "2026-11-29",
        "催收结果": "联系中",
        "催收人员": "催收专员A",
        "备注说明": "承诺跟进测试",
    })
    return collection_id


def _run_tests():
    results = {"pass": 0, "fail": 0, "errors": []}

    def check(condition, msg):
        if condition:
            results["pass"] += 1
        else:
            results["fail"] += 1
            results["errors"].append(msg)
            print(f"  FAIL: {msg}")

    store = _reload_store()
    from app.services import promise_follow as pf

    collection_id = _add_collection(store)

    print("\n=== 承诺登记 ===")
    promise, msg = pf.create_promise({
        "collection_id": collection_id,
        "amount": 800,
        "promised_date": "2026-12-04",
        "handler": "催收专员A",
    })
    check(promise is not None, f"应能登记800元承诺 (msg={msg})")
    check(promise["承诺金额"] == 800.0, "承诺金额应为800")
    check(promise["未兑现余额"] == 800.0, "初始未兑现余额应为800")
    check(promise["承诺还款日"] == "2026-12-04", "承诺还款日应为周五")
    check(promise["当前经办人"] == "催收专员A", "当前经办应为催收专员A")
    check(promise["当前有效"] is True, "新承诺应为当前有效")
    check(promise["允许催办余额"] == 800.0, "当前经办允许催办余额应为800")
    root_id = promise["root_id"]

    # 同一余额不能由第二名经办同时登记承诺
    blocked, blocked_msg = pf.create_promise({
        "collection_id": collection_id,
        "amount": 800,
        "promised_date": "2026-12-05",
        "handler": "催收专员B",
    })
    check(blocked is None, "同一余额不应允许第二人再登记承诺")
    check("已有有效承诺" in blocked_msg, f"应提示已有有效承诺 (got {blocked_msg})")

    # 催收待办回写
    todo = pf.collection_todo(collection_id, "催收专员A")
    check(todo["承诺金额"] == 800.0, "催收待办应回写承诺金额")
    check(todo["未兑现余额"] == 800.0, "催收待办应回写未兑现余额")
    check(todo["是否当前经办"] is True, "催收待办应给出当前经办归属")

    print("\n=== 500元到账与回单幂等 ===")
    payment, pay_msg = pf.record_receipt(root_id, {
        "amount": 500,
        "received_date": "2026-12-03",
        "receipt_no": "BANK-500-001",
        "handler": "催收专员A",
    })
    check(payment is not None, f"500元到账应成功 (msg={pay_msg})")
    check(payment["冲抵金额"] == 500.0, "500元应全部冲抵")
    check(payment["未兑现余额"] == 300.0, "冲抵后未兑现余额应为300")

    duplicate, dup_msg = pf.record_receipt(root_id, {
        "amount": 500,
        "received_date": "2026-12-03",
        "receipt_no": "BANK-500-001",
        "handler": "催收专员A",
    })
    check(duplicate is None, "同一回单重复提交应被拒绝")
    check("已冲抵过" in dup_msg, f"应提示回单已冲抵 (got {dup_msg})")
    check(pf.get_promise(root_id)["未兑现余额"] == 300.0, "重复回单不得再次冲抵")
    check(len(pf.promise_history(root_id)["payments"]) == 1, "只应有一条冲抵流水")

    # 400元回单对300余额只能冲抵300，余额不为负
    overflow, overflow_msg = pf.record_receipt(root_id, {
        "amount": 400,
        "received_date": "2026-12-03",
        "receipt_no": "BANK-400-002",
        "handler": "催收专员A",
    })
    check(overflow is not None, f"超额回单应被受理但不超额冲抵 (msg={overflow_msg})")
    check(overflow["冲抵金额"] == 300.0, "超额回单最多冲抵剩余300")
    check(overflow["未冲抵金额"] == 100.0, "超出部分应记为未冲抵")
    check(pf.get_promise(root_id)["未兑现余额"] == 0.0, "未兑现余额不得为负数")
    check(pf.get_promise(root_id)["状态"] == "已履行", "余额为0时状态应为已履行")

    print("\n=== 延期保留原承诺 ===")
    store2 = _reload_store()
    collection2 = _add_collection(store2, 902)
    first, _ = pf.create_promise({
        "collection_id": collection2,
        "amount": 800,
        "promised_date": "2026-12-04",
        "handler": "催收专员A",
    })
    pf.record_receipt(first["root_id"], {
        "amount": 500,
        "received_date": "2026-12-03",
        "receipt_no": "BANK-500-101",
        "handler": "催收专员A",
    })
    extended, ext_msg = pf.extend_promise(first["root_id"], {
        "new_date": "2026-12-08",
        "reason": "客户申请更正还款日期",
        "handler": "催收专员A",
    })
    check(extended is not None, f"延期应成功 (msg={ext_msg})")
    check(extended["承诺还款日"] == "2026-12-08", "延期后承诺还款日应更新")
    check(extended["未兑现余额"] == 300.0, "延期不应改变未兑现余额")
    history = pf.promise_history(first["root_id"])
    check(len(history["versions"]) == 2, "延期应形成两个版本")
    check(history["versions"][0]["承诺金额"] == 800, "第一版承诺金额应保留")
    check(history["versions"][0]["承诺还款日"] == "2026-12-04", "第一版承诺日期应保留")
    check(history["versions"][0]["经办人"] == "催收专员A", "第一版经办人应保留")
    check(extended["首次承诺日期"] == "2026-12-04", "当前记录应能追溯到首次承诺日期")
    check(history["first_promise"]["id"] == first["id"], "应能按原记录查到第一次承诺")

    print("\n=== 接手核对 ===")
    # 核对金额不一致时拒绝接手
    bad, bad_msg = pf.takeover_promise(first["root_id"], {
        "handler": "催收专员B",
        "核对已冲抵金额": 800,
        "核对未兑现余额": 0,
    })
    check(bad is None, "核对金额不一致时不应接手")
    check("核对不通过" in bad_msg, f"应提示核对不通过 (got {bad_msg})")

    taken, take_msg = pf.takeover_promise(first["root_id"], {
        "handler": "催收专员B",
        "核对已冲抵金额": 500,
        "核对未兑现余额": 300,
        "reason": "当班接手",
    })
    check(taken is not None, f"核对一致后应接手成功 (msg={take_msg})")
    check(taken["当前经办人"] == "催收专员B", "接手后当前经办应为B")
    check(taken["未兑现余额"] == 300.0, "接手后未兑现余额应仍为300")
    check(taken["原经办人"] == "催收专员A", "接手记录应保留原经办")
    check(taken["首次承诺金额"] == 800.0, "接手后仍能查到首次承诺金额")

    todo_a = pf.collection_todo(collection2, "催收专员A")
    todo_b = pf.collection_todo(collection2, "催收专员B")
    check(todo_a["未兑现余额"] == 300.0, "原经办看到余额仍为300")
    check(todo_b["未兑现余额"] == 300.0, "接手经办看到余额为300")
    check(todo_a["是否当前经办"] is False, "原经办不再是当前经办")
    check(todo_a["允许催办余额"] == 0.0, "原经办不应再有允许催办余额")
    check(todo_b["是否当前经办"] is True, "接手经办应为当前经办")
    check(todo_b["允许催办余额"] == 300.0, "接手经办允许催办余额应为300")
    check(todo_a["首次承诺日期"] == "2026-12-04", "原经办待办可查首次承诺日期")
    check(todo_b["首次承诺经办人"] == "催收专员A", "接手经办待办可查首次承诺经办人")

    # 接手后原经办不能延期，新经办可以继续催办
    denied, denied_msg = pf.extend_promise(first["root_id"], {
        "new_date": "2026-12-10",
        "handler": "催收专员A",
    })
    check(denied is None, "非当前经办不能延期")
    check("不能直接延期" in denied_msg, f"应提示先接手 (got {denied_msg})")

    follow, follow_msg = pf.follow_up_promise(first["root_id"], {
        "handler": "催收专员B",
        "remark": "电话催办，客户确认12月8日前归还",
    })
    check(follow is not None, f"当前经办应可催办 (msg={follow_msg})")
    check(follow["允许催办余额"] == 300.0, "催办结果应返回允许催办余额")
    check(follow["催办次数"] == 1, "催办次数应累计")
    denied_follow, _ = pf.follow_up_promise(first["root_id"], {"handler": "催收专员A"})
    check(denied_follow is None, "非当前经办不能催办")

    print("\n=== 汇总 ===")
    print(f"测试结果: {results['pass']} 通过, {results['fail']} 失败")
    return results


if __name__ == "__main__":
    results = _run_tests()
    if results["fail"]:
        sys.exit(1)
    print("所有承诺跟进测试通过！")

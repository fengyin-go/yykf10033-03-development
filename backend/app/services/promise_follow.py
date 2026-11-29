"""还款承诺跟进领域服务。

催收管理里的“联系结果”只记录一次沟通，口头还款承诺还需要交给还款经办核对。
本模块把承诺做成不可覆盖的版本链：

* 每次登记、延期、接手都会追加一个新版本，旧版本的承诺金额、承诺日期和
  经办人保持原样，可以按原记录追溯；
* 回单按回单号幂等，同一张回单只冲抵一次；
* 冲抵金额按承诺余额封顶，未兑现余额永远不小于 0；
* 同一催收余额只允许一个当前有效承诺，接手时先核对回单实际冲抵金额和
  剩余余额，核对通过后才转移办理归属；
* 每次到账都会回写到催收待办，催收管理可以直接看到承诺金额、已冲抵金额
  和未兑现余额。

金额统一保留两位小数，所有写操作串行执行，避免同一回单在并发请求下被
重复冲抵。
"""
from __future__ import annotations

import datetime as _dt
import re
import threading
from typing import Any

import app.store as _store_mod

PROMISE_MODULE = "promise"
PAYMENT_MODULE = "promise_payment"

TERMINAL_PROMISE_STATUSES = {"已履行", "已失效", "已转办"}

_LOCK = threading.RLock()
_EPSILON = 0.005


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def _store():
    import app.store as _sm
    return _sm.store


def _rows(module: str) -> list[dict[str, Any]]:
    return _store().rows(module)


def _today() -> str:
    return _dt.date.today().isoformat()


def _now() -> str:
    return _dt.datetime.now().replace(microsecond=0).isoformat(sep=" ")


def _next_id(module: str) -> int:
    return max((int(row.get("id", 0)) for row in _rows(module)), default=0) + 1


def _merge_payload(values: dict[str, Any] | None) -> dict[str, Any]:
    """兼容前端扁平提交和通用接口的 {values: {...}} 提交。"""
    payload: dict[str, Any] = {}
    if not isinstance(values, dict):
        return payload
    nested = values.get("values")
    if isinstance(nested, dict):
        payload.update(nested)
    payload.update({key: value for key, value in values.items() if key != "values"})
    return payload


def _first(payload: dict[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        if key in payload and payload[key] not in (None, ""):
            return payload[key]
    return default


def _as_amount(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field}必须是数字")
    if isinstance(value, (int, float)):
        amount = float(value)
    else:
        text = str(value or "").strip().replace(",", "").replace("，", "")
        text = text.replace("￥", "").replace("¥", "").replace("元", "")
        try:
            amount = float(text)
        except (TypeError, ValueError):
            raise ValueError(f"{field}必须是数字") from None
    if amount <= 0:
        raise ValueError(f"{field}必须大于 0")
    return round(amount, 2)


def _as_date(value: Any, field: str) -> str:
    if isinstance(value, _dt.datetime):
        return value.date().isoformat()
    if isinstance(value, _dt.date):
        return value.isoformat()
    text = str(value or "").strip()
    text = text.replace("年", "-").replace("月", "-").replace("日", "")
    match = re.search(r"\d{4}-\d{1,2}-\d{1,2}", text)
    if not match:
        raise ValueError(f"{field}必须是 YYYY-MM-DD 格式")
    year, month, day = match.group(0).split("-")
    normalized = f"{year}-{int(month):02d}-{int(day):02d}"
    try:
        return _dt.date.fromisoformat(normalized).isoformat()
    except ValueError:
        raise ValueError(f"{field}不是有效日期") from None


def _parse_id(value: Any) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, int):
        return value
    match = re.search(r"\d+", str(value))
    return int(match.group(0)) if match else None


def _find_collection(payload: dict[str, Any]) -> dict[str, Any] | None:
    raw = _first(
        payload,
        "collection_id", "collectionId", "催收单ID", "催收单编号", "催收ID",
        "催收单", "关联催收单",
    )
    contract = _first(payload, "contract", "关联合同", "合同编号")
    collections = _rows("collection")

    collection_id = _parse_id(raw)
    if collection_id is not None:
        for row in collections:
            if int(row.get("id", 0)) == collection_id:
                return row
    if raw:
        text = str(raw).strip()
        for row in collections:
            if str(row.get("关联合同", "")).strip() == text:
                return row
    if contract:
        text = str(contract).strip()
        for row in collections:
            if str(row.get("关联合同", "")).strip() == text:
                return row
        # 允许直接按合同编号定位（催收单的关联合同字段通常就是合同编号）
        for row in collections:
            if text and text in str(row.get("关联合同", "")):
                return row
    return None


def _versions(root_id: int) -> list[dict[str, Any]]:
    rows = [
        row for row in _rows(PROMISE_MODULE)
        if int(row.get("root_id", row.get("id", 0))) == root_id
    ]
    return sorted(rows, key=lambda row: (int(row.get("version", 1)), int(row.get("id", 0))))


def _root_of(promise_id: int) -> int | None:
    for row in _rows(PROMISE_MODULE):
        if int(row.get("id", 0)) == int(promise_id):
            return int(row.get("root_id", row.get("id", 0)))
    return None


def _current_version(root_id: int) -> dict[str, Any] | None:
    versions = _versions(root_id)
    if not versions:
        return None
    for row in reversed(versions):
        if row.get("当前有效"):
            return row
    return versions[-1]


def _origin_version(root_id: int) -> dict[str, Any] | None:
    versions = _versions(root_id)
    return versions[0] if versions else None


def _payments(root_id: int) -> list[dict[str, Any]]:
    return [
        row for row in _rows(PAYMENT_MODULE)
        if int(row.get("root_id", 0)) == root_id
    ]


def _follow_ups(root_id: int) -> list[dict[str, Any]]:
    return [
        row for row in _rows("promise_follow_up")
        if int(row.get("root_id", 0)) == root_id
    ]


def _applied(root_id: int) -> float:
    return round(sum(float(row.get("冲抵金额", 0) or 0) for row in _payments(root_id)), 2)


def _remaining(root_id: int, amount: float | None = None) -> float:
    current = _current_version(root_id)
    committed = float(amount if amount is not None else (current or {}).get("承诺金额", 0))
    return round(max(0.0, committed - _applied(root_id)), 2)


def _collection_root_ids(collection_id: int) -> list[int]:
    roots: list[int] = []
    for row in _rows(PROMISE_MODULE):
        if int(row.get("collection_id", 0)) != int(collection_id):
            continue
        root_id = int(row.get("root_id", row.get("id", 0)))
        if root_id not in roots:
            roots.append(root_id)
    return roots


def _latest_root_for_collection(collection_id: int) -> int | None:
    roots = _collection_root_ids(collection_id)
    if not roots:
        return None
    roots.sort(key=lambda root_id: int((_current_version(root_id) or {}).get("id", 0)))
    return roots[-1]


def _active_promise_for_collection(collection_id: int) -> dict[str, Any] | None:
    """同一催收余额当前有效的承诺（返回版本行）。"""
    active: list[dict[str, Any]] = []
    for root_id in _collection_root_ids(collection_id):
        current = _current_version(root_id)
        if current is None:
            continue
        if current.get("当前有效") and current.get("状态") not in TERMINAL_PROMISE_STATUSES:
            if _remaining(root_id) > 0:
                active.append(current)
    active.sort(key=lambda row: int(row.get("id", 0)))
    return active[-1] if active else None


def _effective_status(current: dict[str, Any], remaining: float) -> str:
    if remaining <= 0:
        return "已履行"
    stored = str(current.get("状态") or "待履行")
    if stored in TERMINAL_PROMISE_STATUSES and current.get("当前有效"):
        stored = "待履行"
    return stored


def _decorate_row(version: dict[str, Any], viewer: str | None = None) -> dict[str, Any]:
    """把一个承诺版本渲染成对外结构；历史版本保留当时的金额/日期/经办人。"""
    root_id = int(version.get("root_id", version.get("id", 0)))
    current = _current_version(root_id)
    origin = _origin_version(root_id)
    applied = _applied(root_id)
    amount = round(float(version.get("承诺金额", 0) or 0), 2)
    remaining = round(max(0.0, amount - applied), 2)
    handler = str(version.get("经办人") or "")
    viewer_text = str(viewer).strip() if viewer else ""
    is_current_handler = (not viewer_text) or (handler == viewer_text)
    is_current = bool(version.get("当前有效")) and current is not None \
        and int(current.get("id", 0)) == int(version.get("id", 0))
    is_owned = is_current and str(version.get("状态")) not in TERMINAL_PROMISE_STATUSES
    promised_date = str(version.get("承诺还款日") or "")
    can_follow_up = bool(remaining > 0 and is_owned and promised_date <= _today())
    allowed_balance = remaining if (is_owned and is_current_handler and remaining > 0) else 0.0
    can_continue = bool(is_owned and is_current_handler and remaining > 0)
    if is_owned and remaining <= 0:
        cannot_reason = "承诺已履行完毕"
    elif not is_current:
        cannot_reason = f"承诺已由{str((current or {}).get('经办人') or '')}接手，当前版本不再有效"
    elif not is_current_handler:
        cannot_reason = f"当前有效承诺由{handler}办理，{viewer_text}不能同时催办"
    elif remaining <= 0:
        cannot_reason = "未兑现余额为 0"
    else:
        cannot_reason = ""

    if is_current:
        applied_for_row = applied
        remaining_for_row = round(max(0.0, amount - applied), 2)
    else:
        # 历史版本使用被替换时固化的快照，避免后续到账改写“按原记录查阅”的结果
        applied_for_row = round(float(version.get("已冲抵金额", amount - remaining) or 0), 2)
        remaining_for_row = round(float(version.get("未兑现余额", remaining) or 0), 2)
        remaining = remaining_for_row

    origin_amount = round(float((origin or {}).get("承诺金额", amount) or 0), 2)
    origin_date = str((origin or {}).get("承诺还款日") or promised_date)
    origin_handler = str((origin or {}).get("经办人") or handler)
    participants: list[str] = []
    for item in _versions(root_id):
        name = str(item.get("经办人") or "")
        if name and name not in participants:
            participants.append(name)

    status = _effective_status(version, remaining)
    return {
        # 英文键与中文键同时给出，页面和接口调用方都不用再做字段映射
        "id": int(version.get("id", 0)),
        "root_id": root_id,
        "promise_id": int(version.get("id", 0)),
        "version": int(version.get("version", 1)),
        "collection_id": int(version.get("collection_id", 0)),
        "催收单ID": int(version.get("collection_id", 0)),
        "contract": version.get("关联合同", ""),
        "关联合同": version.get("关联合同", ""),
        "amount": amount,
        "承诺金额": amount,
        "applied_amount": applied_for_row,
        "已冲抵金额": applied_for_row,
        "remaining_amount": remaining_for_row,
        "未兑现余额": remaining_for_row,
        "allowed_balance": allowed_balance,
        "允许催办余额": allowed_balance,
        "can_continue": can_continue,
        "可继续办理": can_continue,
        "cannot_continue_reason": cannot_reason,
        "promised_date": promised_date,
        "承诺还款日": promised_date,
        "next_follow_up_date": promised_date,
        "可再次催办日期": promised_date,
        "can_follow_up": can_follow_up,
        "可再次催办": can_follow_up,
        "handler": handler,
        "经办人": handler,
        "当前经办人": handler,
        "is_current_handler": is_current_handler,
        "是否当前经办": is_current_handler,
        "status": status,
        "状态": status,
        "当前有效": is_current,
        "变更类型": version.get("变更类型", "登记"),
        "变更原因": version.get("变更原因", ""),
        "原承诺还款日": version.get("原承诺还款日", ""),
        "原经办人": version.get("原经办人", ""),
        "first_promise_id": int((origin or {}).get("id", 0)),
        "first_amount": origin_amount,
        "首次承诺金额": origin_amount,
        "first_promised_date": origin_date,
        "首次承诺日期": origin_date,
        "first_handler": origin_handler,
        "首次承诺经办人": origin_handler,
        "history_count": len(_versions(root_id)),
        "participants": participants,
        "创建时间": version.get("创建时间", ""),
        "备注说明": version.get("备注说明", ""),
    }


def _decorate(root_id: int, viewer: str | None = None) -> dict[str, Any]:
    current = _current_version(root_id)
    if current is None:
        return {}
    return _decorate_row(current, viewer)


def _writeback(collection_id: int, root_id: int) -> dict[str, Any] | None:
    """把承诺执行情况回写到催收待办。"""
    collection = None
    for row in _rows("collection"):
        if int(row.get("id", 0)) == int(collection_id):
            collection = row
            break
    if collection is None:
        return None

    current = _current_version(root_id)
    if current is None:
        return collection
    applied = _applied(root_id)
    amount = round(float(current.get("承诺金额", 0) or 0), 2)
    remaining = round(max(0.0, amount - applied), 2)
    status = _effective_status(current, remaining)
    latest_payment = None
    for payment in _payments(root_id):
        if latest_payment is None or int(payment.get("id", 0)) > int(latest_payment.get("id", 0)):
            latest_payment = payment

    collection["承诺编号"] = int(current.get("id", 0))
    collection["承诺根编号"] = root_id
    collection["承诺版本"] = int(current.get("version", 1))
    collection["承诺金额"] = amount
    collection["已冲抵金额"] = applied
    collection["未兑现余额"] = remaining
    collection["承诺还款日"] = current.get("承诺还款日", "")
    collection["承诺经办人"] = current.get("经办人", "")
    collection["可再次催办日期"] = current.get("承诺还款日", "")
    collection["承诺状态"] = status
    collection["待核对"] = False
    collection["承诺历史版本数"] = len(_versions(root_id))
    if latest_payment:
        collection["最近回单号"] = latest_payment.get("回单号", "")
        collection["最近到账金额"] = latest_payment.get("到账金额", 0)
        collection["最近到账日期"] = latest_payment.get("到账日期", "")
    collection["催收待办"] = (
        f"承诺{amount:g}元，已冲抵{applied:g}元，"
        f"未兑现{remaining:g}元，{current.get('承诺还款日', '')}前归还，"
        f"经办{current.get('经办人', '')}"
    )
    if remaining <= 0:
        collection["催收结果"] = "承诺已兑现"
    elif applied > 0:
        collection["催收结果"] = f"部分到账，剩余{remaining:g}元待跟进"
    else:
        collection["催收结果"] = "待承诺还款"
    return collection


# ---------------------------------------------------------------------------
# 登记、查询
# ---------------------------------------------------------------------------
def create_promise(values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    payload = _merge_payload(values)
    with _LOCK:
        collection = _find_collection(payload)
        if collection is None:
            return None, "找不到对应催收单，请先登记催收待办"
        try:
            amount = _as_amount(_first(payload, "amount", "承诺金额", "金额"), "承诺金额")
            promised_date = _as_date(
                _first(payload, "promised_date", "承诺还款日", "承诺日期", "还款日期", "date"),
                "承诺还款日",
            )
        except ValueError as exc:
            return None, str(exc)
        handler = str(_first(
            payload, "handler", "经办人", "承诺经办人", "催收人员", "owner", default="",
        ) or "").strip()
        if not handler:
            return None, "缺少必填字段：承诺经办人"
        collection_id = int(collection.get("id", 0))

        existing = _active_promise_for_collection(collection_id)
        if existing is not None:
            existing_handler = str(existing.get("经办人") or "")
            if existing_handler != handler:
                return None, (
                    f"同一催收余额已有有效承诺#{existing.get('id')}由{existing_handler}办理，"
                    f"{handler}不能同时催办；请先办理接手"
                )
            return None, (
                f"该催收单已有有效承诺#{existing.get('id')}，"
                "如需变更还款日期或经办人，请使用延期/接手"
            )
        # 同一余额上一笔承诺已经结清（例如已履行、已失效）后允许重新登记，
        # 但原承诺记录仍按 root_id 保留，可以追溯。

        root_id = _next_id(PROMISE_MODULE)
        record = {
            "id": root_id,
            "root_id": root_id,
            "version": 1,
            "previous_id": None,
            "collection_id": collection_id,
            "关联合同": collection.get("关联合同", ""),
            "承诺金额": amount,
            "承诺还款日": promised_date,
            "经办人": handler,
            "状态": "待履行",
            "当前有效": True,
            "变更类型": "登记",
            "变更原因": str(_first(payload, "remark", "备注说明", "原因", default="") or ""),
            "原承诺还款日": "",
            "原经办人": "",
            "已认领": True,
            "待核对": False,
            "创建时间": _now(),
            "创建日期": _today(),
            "备注说明": str(_first(payload, "remark", "备注说明", "原因", default="") or ""),
        }
        _rows(PROMISE_MODULE).append(record)
        # 先把首次承诺的已冲抵/未兑现字段落到记录上，随后写入催收待办
        _refresh(root_id)
        _writeback(collection_id, root_id)
        return _decorate(root_id), f"已登记{amount:g}元还款承诺"


def claim_promise(promise_id: int, values: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str]:
    payload = _merge_payload(values)
    with _LOCK:
        root_id = _root_of(promise_id)
        if root_id is None:
            return None, f"承诺 {promise_id} 不存在"
        current = _current_version(root_id)
        if current is None:
            return None, "承诺记录为空"
        handler = str(_first(payload, "handler", "经办人", default="") or "").strip()
        if not handler:
            return None, "缺少必填字段：经办人"
        owner = str(current.get("经办人") or "")
        if owner and owner != handler:
            return None, f"该承诺已由{owner}认领，不能由{handler}同时催办"
        if not owner:
            current["经办人"] = handler
            current["已认领"] = True
        _writeback(int(current.get("collection_id", 0)), root_id)
        return _decorate(root_id), f"承诺已由{handler}认领"


def _matches_handler(root_id: int, handler: str) -> bool:
    return any(str(row.get("经办人") or "") == handler for row in _versions(root_id))


def list_promises(
    *,
    handler: str | None = None,
    status: str | None = None,
    collection_id: int | None = None,
    include_history: bool = False,
    page: int = 1,
    size: int = 20,
) -> dict[str, Any]:
    rows = _rows(PROMISE_MODULE)
    root_ids: list[int] = []
    for row in rows:
        root_id = int(row.get("root_id", row.get("id", 0)))
        if root_id not in root_ids:
            root_ids.append(root_id)

    items: list[dict[str, Any]] = []
    for root_id in root_ids:
        current = _current_version(root_id)
        if current is None:
            continue
        if collection_id is not None and int(current.get("collection_id", 0)) != int(collection_id):
            continue
        if handler and not _matches_handler(root_id, handler):
            continue
        for version in reversed(_versions(root_id)):
            if not include_history and not version.get("当前有效"):
                continue
            decorated = _decorate_row(version, viewer=handler)
            if status and decorated.get("状态") != status:
                continue
            items.append(decorated)

    items.sort(key=lambda item: (int(item.get("collection_id", 0)), int(item.get("id", 0))))
    total = len(items)
    start = max(0, page - 1) * size
    return {
        "items": items[start:start + size],
        "total": total,
        "page": page,
        "size": size,
    }


def get_promise(promise_id: int, handler: str | None = None) -> dict[str, Any] | None:
    root_id = _root_of(promise_id)
    if root_id is None:
        return None
    return _decorate(root_id, viewer=handler)


def promise_history(promise_id: int) -> dict[str, Any] | None:
    root_id = _root_of(promise_id)
    if root_id is None:
        return None
    versions = []
    for row in _versions(root_id):
        versions.append({
            "id": int(row.get("id", 0)),
            "root_id": root_id,
            "version": int(row.get("version", 1)),
            "previous_id": row.get("previous_id"),
            "promise_id": int(row.get("id", 0)),
            "承诺金额": row.get("承诺金额", 0),
            "amount": row.get("承诺金额", 0),
            "承诺还款日": row.get("承诺还款日", ""),
            "promised_date": row.get("承诺还款日", ""),
            "经办人": row.get("经办人", ""),
            "handler": row.get("经办人", ""),
            "状态": row.get("状态", ""),
            "status": row.get("状态", ""),
            "当前有效": bool(row.get("当前有效")),
            "变更类型": row.get("变更类型", "登记"),
            "变更原因": row.get("变更原因", ""),
            "原承诺还款日": row.get("原承诺还款日", ""),
            "原经办人": row.get("原经办人", ""),
            "已冲抵金额": row.get("已冲抵金额", 0),
            "未兑现余额": row.get("未兑现余额", 0),
            "创建时间": row.get("创建时间", ""),
        })
    return {
        "promise": _decorate(root_id),
        "versions": versions,
        "items": versions,
        "payments": [dict(payment) for payment in _payments(root_id)],
        "follow_ups": [dict(row) for row in _follow_ups(root_id)],
        "first_promise": versions[0] if versions else None,
    }


# ---------------------------------------------------------------------------
# 到账回单
# ---------------------------------------------------------------------------
def _receipt_key(payload: dict[str, Any], collection_id: int, amount: float, received_date: str) -> str:
    raw = _first(
        payload, "receipt_no", "receiptNo", "回单号", "回单编号", "流水号",
        "凭证号", "银行流水号", "transaction_id",
    )
    if raw not in (None, ""):
        return "NO:" + str(raw).strip()
    # 没有回单号时按“催收单 + 金额 + 到账日期”做防重指纹，避免同一份回单反复冲抵
    return f"FP:{collection_id}:{amount:.2f}:{received_date}"


def record_receipt(promise_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    payload = _merge_payload(values)
    with _LOCK:
        root_id = _root_of(promise_id)
        if root_id is None:
            return None, f"承诺 {promise_id} 不存在"
        current = _current_version(root_id)
        if current is None:
            return None, "承诺记录为空"
        try:
            amount = _as_amount(
                _first(payload, "amount", "到账金额", "实还金额", "回单金额", "金额"),
                "到账金额",
            )
            received_date = _as_date(
                _first(
                    payload, "received_date", "到账日期", "实还日期",
                    "回单日期", "日期", "date", default=_today(),
                ),
                "到账日期",
            )
        except ValueError as exc:
            return None, str(exc)
        collection_id = int(current.get("collection_id", 0))
        receipt_key = _receipt_key(payload, collection_id, amount, received_date)

        for payment in _rows(PAYMENT_MODULE):
            if str(payment.get("回单键", "")) == receipt_key:
                return None, (
                    f"回单{str(payment.get('回单号') or receipt_key)}已冲抵过，"
                    "本次未重复记账"
                )

        remaining = _remaining(root_id)
        if remaining <= 0:
            return None, "该承诺已履行完毕，未兑现余额为 0，无需再冲抵"

        applied = round(min(amount, remaining), 2)
        excess = round(amount - applied, 2)
        handler = str(_first(
            payload, "handler", "经办人", "到账经办人", "确认人", default="",
        ) or "").strip()
        receipt_no = str(_first(
            payload, "receipt_no", "receiptNo", "回单号", "回单编号", "流水号",
            "凭证号", "银行流水号", "transaction_id", default="",
        ) or "").strip()
        payment = {
            "id": _next_id(PAYMENT_MODULE),
            "root_id": root_id,
            "promise_id": int(current.get("id", 0)),
            "collection_id": collection_id,
            "关联合同": current.get("关联合同", ""),
            "回单键": receipt_key,
            "回单号": receipt_no or receipt_key,
            "到账金额": amount,
            "冲抵金额": applied,
            "未冲抵金额": excess,
            "到账日期": received_date,
            "经办人": handler,
            "创建时间": _now(),
        }
        _rows(PAYMENT_MODULE).append(payment)
        _refresh(root_id)
        _writeback(collection_id, root_id)
        decorated = _decorate(root_id)
        entry = {
            **payment,
            "promise": decorated,
            "承诺金额": decorated["承诺金额"],
            "已冲抵金额": decorated["已冲抵金额"],
            "未兑现余额": decorated["未兑现余额"],
            "允许催办余额": decorated["允许催办余额"],
            "可再次催办日期": decorated["可再次催办日期"],
        }
        message = f"回单已冲抵{applied:g}元，未兑现余额{decorated['未兑现余额']:g}元"
        if excess > 0:
            message += f"；超出部分{excess:g}元未冲抵，余额不会为负数"
        return entry, message


def record_receipt_by_collection(
    collection_id: int,
    values: dict[str, Any],
) -> tuple[dict[str, Any] | None, str]:
    with _LOCK:
        collection = None
        for row in _rows("collection"):
            if int(row.get("id", 0)) == int(collection_id):
                collection = row
                break
        if collection is None:
            return None, f"催收单 {collection_id} 不存在"
        existing = _active_promise_for_collection(collection_id)
        if existing is None:
            return None, "该催收单没有当前有效承诺，不能登记到账冲抵"
        return record_receipt(int(existing.get("id", 0)), values)


# ---------------------------------------------------------------------------
# 延期 / 更正还款日期
# ---------------------------------------------------------------------------
def extend_promise(promise_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    payload = _merge_payload(values)
    with _LOCK:
        root_id = _root_of(promise_id)
        if root_id is None:
            return None, f"承诺 {promise_id} 不存在"
        current = _current_version(root_id)
        if current is None or not current.get("当前有效"):
            return None, "该承诺已不再有效，不能申请延期"
        if _remaining(root_id) <= 0:
            return None, "该承诺已履行完毕，不能申请延期"
        try:
            new_date = _as_date(
                _first(
                    payload, "new_date", "promised_date", "承诺还款日", "更正还款日期",
                    "新还款日期", "延期至", "date",
                ),
                "新的承诺还款日",
            )
        except ValueError as exc:
            return None, str(exc)
        handler = str(_first(payload, "handler", "经办人", default="") or "").strip()
        owner = str(current.get("经办人") or "")
        if handler and owner and handler != owner:
            return None, (
                f"该承诺当前由{owner}办理，{handler}不能直接延期；"
                "请先办理接手，再以新经办身份延期"
            )
        reason = str(_first(
            payload, "reason", "变更原因", "备注说明", "remark", default="客户申请更正还款日期",
        ) or "").strip()
        old_id = int(current.get("id", 0))
        version_no = int(current.get("version", 1)) + 1
        record = {
            "id": _next_id(PROMISE_MODULE),
            "root_id": root_id,
            "version": version_no,
            "previous_id": old_id,
            "collection_id": int(current.get("collection_id", 0)),
            "关联合同": current.get("关联合同", ""),
            "承诺金额": float(current.get("承诺金额", 0) or 0),
            "承诺还款日": new_date,
            "经办人": owner,
            "状态": "待履行",
            "当前有效": True,
            "变更类型": "延期",
            "变更原因": reason,
            "原承诺还款日": current.get("承诺还款日", ""),
            "原经办人": owner,
            "已认领": True,
            "待核对": False,
            "创建时间": _now(),
            "创建日期": _today(),
            "备注说明": reason,
        }
        current["当前有效"] = False
        current["状态"] = "已延期"
        _snapshot(current, root_id)
        _rows(PROMISE_MODULE).append(record)
        _refresh(root_id)
        _writeback(int(record["collection_id"]), root_id)
        return _decorate(root_id), (
            f"承诺已延期至{new_date}，原承诺{current.get('承诺金额', 0):g}元/ "
            f"{current.get('承诺还款日', '')}/{owner}仍可按原记录查阅"
        )


# ---------------------------------------------------------------------------
# 接手核对
# ---------------------------------------------------------------------------
def takeover_promise(promise_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    payload = _merge_payload(values)
    with _LOCK:
        root_id = _root_of(promise_id)
        if root_id is None:
            return None, f"承诺 {promise_id} 不存在"
        current = _current_version(root_id)
        if current is None or not current.get("当前有效"):
            return None, "该承诺已不再有效，不能接手"
        new_handler = str(_first(
            payload, "handler", "接手经办人", "新经办人", "经办人", default="",
        ) or "").strip()
        if not new_handler:
            return None, "缺少必填字段：接手经办人"
        current_handler = str(current.get("经办人") or "")
        if new_handler == current_handler:
            return None, f"该承诺当前已由{current_handler}办理，无需接手"

        amount = round(float(current.get("承诺金额", 0) or 0), 2)
        actual_applied = _applied(root_id)
        actual_remaining = round(max(0.0, amount - actual_applied), 2)

        expected_applied_raw = _first(
            payload, "核对已冲抵金额", "expected_applied", "actual_applied",
        )
        expected_remaining_raw = _first(
            payload, "核对未兑现余额", "expected_remaining", "remaining_amount",
        )
        try:
            expected_applied = (
                None if expected_applied_raw in (None, "")
                else round(float(str(expected_applied_raw).replace("元", "").strip()), 2)
            )
            expected_remaining = (
                None if expected_remaining_raw in (None, "")
                else round(float(str(expected_remaining_raw).replace("元", "").strip()), 2)
            )
        except (TypeError, ValueError):
            return None, "核对的冲抵金额或剩余余额不是有效数字"
        if expected_applied is not None and abs(expected_applied - actual_applied) > _EPSILON:
            return None, (
                f"接手核对不通过：回单实际已冲抵{actual_applied:g}元，"
                f"不是{expected_applied:g}元"
            )
        if expected_remaining is not None and abs(expected_remaining - actual_remaining) > _EPSILON:
            return None, (
                f"接手核对不通过：实际未兑现余额为{actual_remaining:g}元，"
                f"不是{expected_remaining:g}元"
            )

        collection_id = int(current.get("collection_id", 0))
        collection = None
        for row in _rows("collection"):
            if int(row.get("id", 0)) == collection_id:
                collection = row
                break
        if collection is not None:
            stored_applied = round(float(collection.get("已冲抵金额", 0) or 0), 2)
            stored_remaining = round(float(collection.get("未兑现余额", 0) or 0), 2)
            if (
                abs(stored_applied - actual_applied) > _EPSILON
                or abs(stored_remaining - actual_remaining) > _EPSILON
            ):
                forced = str(_first(payload, "force", "纠正", default="") or "").lower()
                if forced not in {"1", "true", "yes", "是"}:
                    return None, (
                        "接手核对不通过：催收待办记录的已冲抵金额"
                        f"{stored_applied:g}元/未兑现余额{stored_remaining:g}元"
                        f"与回单实际的{actual_applied:g}元/{actual_remaining:g}元不一致，"
                        "请先核对后再接手"
                    )

        reason = str(_first(
            payload, "reason", "变更原因", "备注说明", "remark", default="当班接手",
        ) or "").strip()
        old_id = int(current.get("id", 0))
        record = {
            "id": _next_id(PROMISE_MODULE),
            "root_id": root_id,
            "version": int(current.get("version", 1)) + 1,
            "previous_id": old_id,
            "collection_id": collection_id,
            "关联合同": current.get("关联合同", ""),
            "承诺金额": amount,
            "承诺还款日": current.get("承诺还款日", ""),
            "经办人": new_handler,
            "状态": "待履行" if actual_remaining > 0 else "已履行",
            "当前有效": actual_remaining > 0,
            "变更类型": "接手",
            "变更原因": reason,
            "原承诺还款日": current.get("承诺还款日", ""),
            "原经办人": current_handler,
            "已认领": True,
            "待核对": False,
            "创建时间": _now(),
            "创建日期": _today(),
            "备注说明": reason,
        }
        current["当前有效"] = False
        current["状态"] = "已转办"
        _snapshot(current, root_id)
        _rows(PROMISE_MODULE).append(record)
        _refresh(root_id)
        _writeback(collection_id, root_id)
        decorated = _decorate(root_id)
        decorated["核对已冲抵金额"] = actual_applied
        decorated["核对未兑现余额"] = actual_remaining
        decorated["核对结果"] = "一致，已接手"
        decorated["原经办人"] = current_handler
        return decorated, (
            f"已核对实际冲抵{actual_applied:g}元、剩余{actual_remaining:g}元，"
            f"承诺由{current_handler}转交{new_handler}办理"
        )


# ---------------------------------------------------------------------------
# 催收待办
# ---------------------------------------------------------------------------
def _collection_todo_item(collection: dict[str, Any], handler: str | None) -> dict[str, Any]:
    collection_id = int(collection.get("id", 0))
    roots = _collection_root_ids(collection_id)

    chosen_root: int | None = None
    for root_id in roots:
        if handler and not _matches_handler(root_id, handler):
            continue
        current = _current_version(root_id)
        if current is None:
            continue
        if chosen_root is None:
            chosen_root = root_id
        elif current.get("当前有效"):
            chosen_root = root_id

    promise = _decorate(chosen_root, viewer=handler) if chosen_root is not None else {}
    item = dict(collection)
    item.update({
        "collection_id": collection_id,
        "催收单ID": collection_id,
        "id": collection_id,
        "关联合同": collection.get("关联合同", ""),
        "逾期金额": collection.get("逾期金额", 0),
        "逾期天数": collection.get("逾期天数", ""),
        "催收结果": collection.get("催收结果", ""),
        "承诺编号": promise.get("id"),
        "承诺金额": promise.get("承诺金额", 0),
        "已冲抵金额": promise.get("已冲抵金额", 0),
        "未兑现余额": promise.get("未兑现余额", 0),
        "允许催办余额": promise.get("允许催办余额", 0),
        "承诺还款日": promise.get("承诺还款日", ""),
        "可再次催办日期": promise.get("可再次催办日期", ""),
        "可再次催办": promise.get("可再次催办", False),
        "承诺经办人": promise.get("当前经办人", ""),
        "是否当前经办": promise.get("是否当前经办", False),
        "承诺状态": promise.get("状态", ""),
        "待核对": bool(collection.get("待核对")),
        "首次承诺金额": promise.get("首次承诺金额"),
        "首次承诺日期": promise.get("首次承诺日期", ""),
        "首次承诺经办人": promise.get("首次承诺经办人", ""),
        "promise": promise,
    })
    if not promise:
        item.update({
            "承诺编号": None,
            "承诺金额": 0,
            "已冲抵金额": 0,
            "未兑现余额": 0,
            "允许催办余额": 0,
            "承诺还款日": "",
            "可再次催办日期": "",
            "承诺经办人": "",
            "是否当前经办": False,
            "承诺状态": "未登记承诺",
        })
    return item


def list_todos(*, handler: str | None = None, page: int = 1, size: int = 50) -> dict[str, Any]:
    handler_text = str(handler).strip() if handler else ""
    items: list[dict[str, Any]] = []
    for collection in _rows("collection"):
        item = _collection_todo_item(collection, handler_text or None)
        if handler_text:
            # 经办打开待办时，只要他参与过这个余额（原经办或当前经办）就展示，
            # 但只有当前经办才拿到允许催办余额。
            if not item.get("promise") and str(collection.get("催收人员") or "") != handler_text:
                continue
            if item.get("promise") and handler_text not in item["promise"].get("participants", []):
                continue
        items.append(item)
    items.sort(key=lambda item: int(item.get("collection_id", 0)))
    total = len(items)
    start = max(0, page - 1) * size
    return {"items": items[start:start + size], "total": total, "page": page, "size": size}


def collection_todo(collection_id: int, handler: str | None = None) -> dict[str, Any] | None:
    for collection in _rows("collection"):
        if int(collection.get("id", 0)) == int(collection_id):
            return _collection_todo_item(collection, handler)
    return None


def promise_for_collection(collection_id: int, handler: str | None = None) -> dict[str, Any]:
    """催收单当前有效承诺（没有则返回空字典），供催收管理列表直接展示。"""
    roots = _collection_root_ids(collection_id)
    if not roots:
        return {}
    chosen_root = roots[-1]
    for root_id in roots:
        current = _current_version(root_id)
        if current is not None and current.get("当前有效"):
            chosen_root = root_id
    return _decorate(chosen_root, viewer=handler)


def verify_collection(collection_id: int) -> dict[str, Any] | None:
    """核对催收待办记录的冲抵金额与回单流水是否一致。"""
    collection = None
    for row in _rows("collection"):
        if int(row.get("id", 0)) == int(collection_id):
            collection = row
            break
    if collection is None:
        return None
    promise = _active_promise_for_collection(collection_id)
    if promise is None:
        return {
            "collection_id": collection_id,
            "has_active_promise": False,
            "actual_applied": 0.0,
            "actual_remaining": 0.0,
            "consistent": True,
        }
    root_id = int(promise.get("root_id", promise.get("id", 0)))
    actual_applied = _applied(root_id)
    amount = round(float(promise.get("承诺金额", 0) or 0), 2)
    actual_remaining = round(max(0.0, amount - actual_applied), 2)
    stored_applied = round(float(collection.get("已冲抵金额", 0) or 0), 2)
    stored_remaining = round(float(collection.get("未兑现余额", 0) or 0), 2)
    return {
        "collection_id": collection_id,
        "has_active_promise": True,
        "promise_id": int(promise.get("id", 0)),
        "promise_amount": amount,
        "actual_applied": actual_applied,
        "actual_remaining": actual_remaining,
        "stored_applied": stored_applied,
        "stored_remaining": stored_remaining,
        "consistent": (
            abs(stored_applied - actual_applied) <= _EPSILON
            and abs(stored_remaining - actual_remaining) <= _EPSILON
        ),
    }


# ---------------------------------------------------------------------------
# 再次催办
# ---------------------------------------------------------------------------
def follow_up_promise(promise_id: int, values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    payload = _merge_payload(values)
    with _LOCK:
        root_id = _root_of(promise_id)
        if root_id is None:
            return None, f"承诺 {promise_id} 不存在"
        current = _current_version(root_id)
        if current is None or not current.get("当前有效"):
            return None, "该承诺已不再有效，不能催办"
        handler = str(_first(
            payload, "handler", "经办人", "催收人员", "owner", default="",
        ) or "").strip()
        if not handler:
            return None, "缺少必填字段：催办经办人"
        owner = str(current.get("经办人") or "")
        if owner and owner != handler:
            return None, (
                f"该承诺当前由{owner}办理，{handler}不能催办；"
                "请先办理接手，拿到有效的办理归属"
            )
        remaining = _remaining(root_id)
        if remaining <= 0:
            return None, "该承诺已履行完毕，未兑现余额为 0，没有可催办余额"

        remark = str(_first(
            payload, "remark", "备注说明", "催办记录", "reason", default="",
        ) or "").strip()
        promised_date = str(current.get("承诺还款日") or "")
        log = {
            "id": _next_id("promise_follow_up"),
            "root_id": root_id,
            "promise_id": int(current.get("id", 0)),
            "collection_id": int(current.get("collection_id", 0)),
            "经办人": handler,
            "催办日期": _today(),
            "催办时间": _now(),
            "允许催办余额": remaining,
            "承诺还款日": promised_date,
            "备注说明": remark,
        }
        _rows("promise_follow_up").append(log)
        current["催办次数"] = int(current.get("催办次数", 0) or 0) + 1
        current["最近催办日期"] = log["催办日期"]
        current["最近催办备注"] = remark
        _writeback(int(current.get("collection_id", 0)), root_id)
        decorated = _decorate(root_id)
        decorated["催办次数"] = current["催办次数"]
        decorated["最近催办日期"] = log["催办日期"]
        message = f"已记录{handler}的催办，当前允许催办余额{remaining:g}元"
        if promised_date > _today():
            message += f"；承诺还款日为{promised_date}，到期前请勿重复打扰"
        return decorated, message


# ---------------------------------------------------------------------------
# 内部派生字段刷新
# ---------------------------------------------------------------------------
def _refresh(root_id: int) -> None:
    """只刷新当前版本；历史版本在变更瞬间已快照，不再被后续到账改写。"""
    current = _current_version(root_id)
    if current is None:
        return
    applied = _applied(root_id)
    amount = round(float(current.get("承诺金额", 0) or 0), 2)
    remaining = round(max(0.0, amount - applied), 2)

    current["已冲抵金额"] = applied
    current["累计冲抵金额"] = applied
    current["未兑现余额"] = remaining
    current["可再次催办日期"] = current.get("承诺还款日", "")

    if current.get("当前有效"):
        if remaining <= 0:
            current["状态"] = "已履行"
        elif current.get("状态") in {"待履行", "待确认", "已延期"} and applied > 0:
            current["状态"] = "部分到账"


def _snapshot(version: dict[str, Any], root_id: int) -> None:
    """把版本被替换时的冲抵/剩余余额固化下来，供按原记录查阅。"""
    applied = _applied(root_id)
    amount = round(float(version.get("承诺金额", 0) or 0), 2)
    version["已冲抵金额"] = applied
    version["累计冲抵金额"] = applied
    version["未兑现余额"] = round(max(0.0, amount - applied), 2)
    version["可再次催办日期"] = version.get("承诺还款日", "")


def verify_receipt_replay(promise_id: int, values: dict[str, Any]) -> dict[str, Any] | None:
    """只读检查回单是否已经冲抵，供界面提前提示（不落库）。"""
    root_id = _root_of(promise_id)
    if root_id is None:
        return None
    current = _current_version(root_id)
    if current is None:
        return None
    payload = _merge_payload(values)
    try:
        amount = _as_amount(
            _first(payload, "amount", "到账金额", "实还金额", "回单金额", "金额"),
            "到账金额",
        )
        received_date = _as_date(
            _first(payload, "received_date", "到账日期", "实还日期", "回单日期", "日期", default=_today()),
            "到账日期",
        )
    except ValueError:
        return None
    key = _receipt_key(payload, int(current.get("collection_id", 0)), amount, received_date)
    for payment in _rows(PAYMENT_MODULE):
        if str(payment.get("回单键", "")) == key:
            return {"duplicate": True, "payment": dict(payment)}
    return {"duplicate": False, "payment": None}

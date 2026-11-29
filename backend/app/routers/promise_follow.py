"""还款承诺跟进接口：登记承诺、到账冲抵、延期、接手和催收待办核对。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request

from app.services import promise_follow

router = APIRouter(prefix="/api/promise_follow", tags=["还款承诺跟进"])


def _ok(message: str, entry: Any = None) -> dict[str, Any]:
    return {"ok": True, "message": message, "entry": entry}


def _fail(message: str) -> dict[str, Any]:
    return {"ok": False, "message": message, "entry": None}


def _handler(request: Request, payload: dict[str, Any] | None = None) -> str | None:
    for key in ("handler", "经办人", "接手经办人", "承诺经办人"):
        value = request.query_params.get(key)
        if value:
            return value.strip()
        if payload and payload.get(key) not in (None, ""):
            return str(payload[key]).strip()
    return None


@router.get("/promises")
def list_promises(
    request: Request,
    handler: str | None = Query(default=None),
    status: str | None = Query(default=None),
    collection_id: int | None = Query(default=None),
    include_history: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> dict[str, Any]:
    payload = promise_follow.list_promises(
        handler=handler,
        status=status,
        collection_id=collection_id,
        include_history=include_history,
        page=page,
        size=size,
    )
    return {**payload, "ok": True}


@router.post("/promises")
def create_promise(payload: dict[str, Any]) -> dict[str, Any]:
    entry, message = promise_follow.create_promise(payload)
    return _ok(message, entry) if entry is not None else _fail(message)


@router.get("/promises/{promise_id}")
def get_promise(promise_id: int, handler: str | None = Query(default=None)) -> dict[str, Any]:
    entry = promise_follow.get_promise(promise_id, handler=handler)
    if entry is None:
        return _fail(f"承诺 {promise_id} 不存在")
    return {**_ok("承诺读取成功", entry), **entry}


@router.get("/promises/{promise_id}/history")
def promise_history(promise_id: int) -> dict[str, Any]:
    result = promise_follow.promise_history(promise_id)
    if result is None:
        return _fail(f"承诺 {promise_id} 不存在")
    return {"ok": True, "message": "承诺历史读取成功", **result}


@router.post("/promises/{promise_id}/claim")
def claim_promise(promise_id: int, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    entry, message = promise_follow.claim_promise(promise_id, payload or {})
    return _ok(message, entry) if entry is not None else _fail(message)


@router.post("/promises/{promise_id}/receipts")
def record_receipt(promise_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    entry, message = promise_follow.record_receipt(promise_id, payload)
    return _ok(message, entry) if entry is not None else _fail(message)


@router.post("/promises/{promise_id}/extend")
def extend_promise(promise_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    entry, message = promise_follow.extend_promise(promise_id, payload)
    return _ok(message, entry) if entry is not None else _fail(message)


@router.post("/promises/{promise_id}/takeover")
def takeover_promise(promise_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    entry, message = promise_follow.takeover_promise(promise_id, payload)
    return _ok(message, entry) if entry is not None else _fail(message)


@router.post("/promises/{promise_id}/follow-ups")
def follow_up_promise(promise_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    entry, message = promise_follow.follow_up_promise(promise_id, payload)
    return _ok(message, entry) if entry is not None else _fail(message)


@router.get("/todos")
def list_todos(
    request: Request,
    handler: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    return {
        "ok": True,
        **promise_follow.list_todos(handler=handler or _handler(request), page=page, size=size),
    }


@router.get("/collections/{collection_id}/todo")
def collection_todo(collection_id: int, handler: str | None = Query(default=None)) -> dict[str, Any]:
    entry = promise_follow.collection_todo(collection_id, handler=handler)
    if entry is None:
        return _fail(f"催收单 {collection_id} 不存在")
    return {**_ok("催收待办读取成功", entry), **entry}


@router.post("/collections/{collection_id}/receipts")
def record_receipt_by_collection(collection_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    entry, message = promise_follow.record_receipt_by_collection(collection_id, payload)
    return _ok(message, entry) if entry is not None else _fail(message)


@router.get("/collections/{collection_id}/verify")
def verify_collection(collection_id: int) -> dict[str, Any]:
    result = promise_follow.verify_collection(collection_id)
    if result is None:
        return _fail(f"催收单 {collection_id} 不存在")
    return {"ok": True, **result}


@router.get("/receipts/check")
def check_receipt(
    promise_id: int = Query(...),
    amount: float = Query(...),
    received_date: str | None = Query(default=None),
    receipt_no: str | None = Query(default=None),
) -> dict[str, Any]:
    payload: dict[str, Any] = {"amount": amount}
    if received_date:
        payload["received_date"] = received_date
    if receipt_no:
        payload["receipt_no"] = receipt_no
    result = promise_follow.verify_receipt_replay(promise_id, payload)
    if result is None:
        return _fail(f"承诺 {promise_id} 不存在或参数无效")
    return {"ok": True, "message": "回单重复，已冲抵过" if result["duplicate"] else "回单未冲抵", **result}

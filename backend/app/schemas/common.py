from typing import Any, Generic, Optional, TypeVar
from pydantic import BaseModel

T = TypeVar("T")


class MetaInfo(BaseModel):
    page: int = 1
    page_size: int = 50
    total: int = 0


class APIResponse(BaseModel, Generic[T]):
    success: bool = True
    data: T
    meta: Optional[MetaInfo] = None


def ok(data: Any, page: int = 1, page_size: int = 50, total: Optional[int] = None) -> dict[str, Any]:
    resp: dict[str, Any] = {"success": True, "data": data}
    if total is not None:
        resp["meta"] = {"page": page, "page_size": page_size, "total": total}
    return resp

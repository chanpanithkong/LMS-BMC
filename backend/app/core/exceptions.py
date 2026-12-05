from typing import Any, Dict, List, Optional
from fastapi import HTTPException, status


class AppException(HTTPException):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        message_km: Optional[str] = None,
        details: Optional[Any] = None,
    ):
        self.code = code
        self.message = message
        self.message_km = message_km or message
        self.details = details
        super().__init__(
            status_code=status_code,
            detail={
                "success": False,
                "error": {
                    "code": code,
                    "message": message,
                    "message_km": self.message_km,
                    "details": details,
                },
            },
        )


def bad_request(code: str, message: str, message_km: Optional[str] = None, details: Any = None) -> AppException:
    return AppException(status.HTTP_400_BAD_REQUEST, code, message, message_km, details)


def unauthorized(code: str = "ERR_TOKEN_EXPIRED", message: str = "Authentication required") -> AppException:
    return AppException(status.HTTP_401_UNAUTHORIZED, code, message, "តម្រូវឱ្យផ្ទៀងផ្ទាត់អត្តសញ្ញាណ")


def forbidden(message: str = "Insufficient permissions for this action") -> AppException:
    return AppException(
        status.HTTP_403_FORBIDDEN,
        "ERR_PERMISSION_DENIED",
        message,
        "អ្នកមិនមានសិទ្ធិគ្រប់គ្រាន់សម្រាប់ប្រតិបត្តិការនេះទេ",
    )


def not_found(resource: str = "Resource") -> AppException:
    return AppException(
        status.HTTP_404_NOT_FOUND,
        "ERR_RESOURCE_NOT_FOUND",
        f"{resource} not found",
        f"រកមិនឃើញ {resource}",
    )


def conflict(code: str, message: str, message_km: Optional[str] = None, details: Any = None) -> AppException:
    return AppException(status.HTTP_409_CONFLICT, code, message, message_km, details)


def unprocessable(code: str, message: str, message_km: Optional[str] = None, details: Optional[List[Dict[str, Any]]] = None) -> AppException:
    return AppException(status.HTTP_422_UNPROCESSABLE_ENTITY, code, message, message_km, details)

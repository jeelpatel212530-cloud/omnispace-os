"""The documents that the assistant answers from. Reading and searching them is in backend/knowledge.py."""

from __future__ import annotations

import base64
import binascii
from typing import Any, Dict, Literal, Optional, Tuple

from fastapi import APIRouter, Depends, Request

from backend.deps import _authorize, _handle_err, _session_email, knowledge, require_access
from backend.routers.body import Body, FileText

router = APIRouter(tags=["knowledge"], dependencies=[Depends(require_access)])
BASE = "/api/v1/knowledge/{target_tenant_id}"


class DocumentReq(Body):
    file_name: str
    file_base64: FileText
    audience: Literal["EVERYBODY", "STAFF"] = "EVERYBODY"


def _who(request: Request, tenant_id: str) -> Tuple[str, Optional[str]]:
    _, role = _authorize(request, tenant_id)
    return role, _session_email(request)


@router.get(BASE)
def list_documents(target_tenant_id: str, request: Request) -> Dict[str, Any]:
    try:
        return knowledge.list(target_tenant_id, *_who(request, target_tenant_id))
    except Exception as exc:
        _handle_err(exc)


@router.post(BASE)
def add_document(target_tenant_id: str, req: DocumentReq, request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        try:
            data = base64.b64decode(req.file_base64, validate=True)
        except binascii.Error:
            raise ValueError("The file did not arrive completely. Please choose it again.") from None
        return knowledge.add(target_tenant_id, role, email, req.file_name, data, req.audience)
    except Exception as exc:
        _handle_err(exc)


@router.delete(f"{BASE}/{{doc_id}}")
def delete_document(target_tenant_id: str, doc_id: str, request: Request) -> Dict[str, Any]:
    try:
        role, email = _who(request, target_tenant_id)
        return knowledge.delete(target_tenant_id, role, email, doc_id)
    except Exception as exc:
        _handle_err(exc)

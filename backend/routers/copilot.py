"""AI Co-Pilot, Predictive Analytics & 3-Tier Voice Recognition APIRouter (Step 5)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from backend.core import TenantIsolationError
from backend.deps import (
    OPS_ROLES,
    copilot_agent,
    hoarding_engine,
    require_mutation_auth,
    right_sizing_engine,
    voice_engine,
    _authorize,
    _handle_err,
    _require_role,
    _resolve_actor,
)

router = APIRouter(dependencies=[Depends(require_mutation_auth)])


class CopilotChatReq(BaseModel):
    tenant_id: str
    role: str
    prompt: str


class VoiceConfigUpdateReq(BaseModel):
    tenant_id: str
    role: str = "CENTRAL_ADMIN"
    enabled: Optional[bool] = None
    wake_word: Optional[str] = None
    continuous_listening_default: Optional[bool] = None
    language: Optional[str] = None
    speak_responses: Optional[bool] = None
    chimes_enabled: Optional[bool] = None
    speech_rate: Optional[float] = None
    stt_provider: Optional[str] = None
    tts_provider: Optional[str] = None
    stt_endpoint_url: Optional[str] = None
    tts_endpoint_url: Optional[str] = None
    stt_model: Optional[str] = None
    tts_voice: Optional[str] = None
    api_bearer_token: Optional[str] = None


class VoiceCommandReq(BaseModel):
    tenant_id: str
    role: str = "STANDARD_USER"
    transcript: str
    source: str = "VOICE_WEB"
    require_wake_word: bool = False
    space_id_context: Optional[str] = None
    alternatives: Optional[List[str]] = None
    allow_mutations: bool = True


class VoiceTranscribeReq(BaseModel):
    tenant_id: str
    role: str = "STANDARD_USER"
    audio_b64: str
    mime_type: str = "audio/webm"
    language: str = "en-US"


class VoiceSpeakReq(BaseModel):
    tenant_id: str
    role: str = "STANDARD_USER"
    text: str
    voice: Optional[str] = None


@router.post("/api/v1/copilot/chat")
def copilot_chat(req: CopilotChatReq, request: Request) -> Dict[str, Any]:
    try:
        tenant_id, role = _resolve_actor(request, req.tenant_id, req.role)
        refusal = voice_engine.typed_command_guard(req.prompt)
        if refusal:
            return {
                "tenant_id": tenant_id,
                "role": role,
                "prompt": req.prompt,
                "response": refusal,
                "tool_traces": [{"tool": "typed_command_guard", "rbac_status": "ALLOWED"}],
                "llm_provider": "built_in",
            }
        return copilot_agent.chat(tenant_id, role, req.prompt)
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/analytics/space-hoarding")
def run_hoarding(tenant_id: str = Query("horizon-univ"), request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    try:
        _authorize(request, tenant_id, OPS_ROLES)
        return hoarding_engine.analyze_and_release(tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/analytics/right-sizing")
def get_right_sizing(tenant_id: str = Query("horizon-univ"), request: Request = None) -> Dict[str, Any]:  # type: ignore[assignment]
    try:
        _authorize(request, tenant_id, OPS_ROLES)
        return right_sizing_engine.generate_recommendations(tenant_id)
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/voice/{target_tenant_id}/config")
def get_voice_config(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("STANDARD_USER"),
) -> Dict[str, Any]:
    try:
        resolved_tenant, _ = _resolve_actor(request, tenant_id, role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant voice configuration read denied.")
        return voice_engine.get_config(target_tenant_id, mask_secrets=True)
    except Exception as exc:
        _handle_err(exc)


@router.put("/api/v1/voice/{target_tenant_id}/config")
def update_voice_config(
    target_tenant_id: str, req: VoiceConfigUpdateReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant voice configuration update denied.")
        return voice_engine.update_config(
            target_tenant_id,
            resolved_role,
            req.model_dump(exclude={"tenant_id", "role"}, exclude_none=True),
        )
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/voice/{target_tenant_id}/command")
def execute_voice_command(
    target_tenant_id: str, req: VoiceCommandReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant voice command execution denied.")
        return voice_engine.execute_voice_command(
            target_tenant_id,
            resolved_role,
            req.transcript,
            source=req.source,
            require_wake_word=req.require_wake_word,
            space_id_context=req.space_id_context,
            alternatives=req.alternatives,
            allow_mutations=req.allow_mutations,
        )
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/voice/{target_tenant_id}/transcribe")
def transcribe_voice_audio(
    target_tenant_id: str, req: VoiceTranscribeReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant voice transcription denied.")
        return voice_engine.transcribe_audio(
            target_tenant_id,
            resolved_role,
            req.audio_b64,
            mime_type=req.mime_type,
            language=req.language,
        )
    except Exception as exc:
        _handle_err(exc)


@router.post("/api/v1/voice/{target_tenant_id}/speak")
def speak_voice_text(
    target_tenant_id: str, req: VoiceSpeakReq, request: Request
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, req.tenant_id, req.role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant voice TTS denied.")
        return voice_engine.synthesize_speech(
            target_tenant_id,
            resolved_role,
            req.text,
            voice=req.voice,
        )
    except Exception as exc:
        _handle_err(exc)


@router.get("/api/v1/voice/{target_tenant_id}/audit")
def get_voice_audit(
    target_tenant_id: str,
    request: Request,
    tenant_id: str = Query("horizon-univ"),
    role: str = Query("STANDARD_USER"),
    limit: int = Query(25, ge=1, le=60),
) -> Dict[str, Any]:
    try:
        resolved_tenant, resolved_role = _resolve_actor(request, tenant_id, role)
        if resolved_tenant != target_tenant_id:
            raise TenantIsolationError("Cross-tenant voice audit read denied.")
        _require_role(resolved_role, OPS_ROLES)
        return voice_engine.list_audit(target_tenant_id, limit=limit)
    except Exception as exc:
        _handle_err(exc)

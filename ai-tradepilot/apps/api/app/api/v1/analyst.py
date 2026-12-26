from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select, text

from app.analyst.context import build_context
from app.analyst.contracts import ChatRequest, ConversationRequest, ReportRequest, Scope
from app.analyst.ollama import scrub
from app.analyst.service import LOCK, owns, stream
from app.api.dependencies import Authenticated, Database, require_csrf
from app.core.exceptions import ApiError
from app.models import AIContext, AIConversation, AIGeneration, AIMessage, AIReport

router = APIRouter(prefix="/analyst", tags=["Local AI analyst"])
write = [Depends(require_csrf)]


def clean(request, active, content):
    state = request.app.state.settings
    telegram_token = state.telegram_bot_token
    sensitive = [
        telegram_token.get_secret_value() if telegram_token else None,
        state.postgres_password.get_secret_value(),
        state.redis_url.get_secret_value(),
        state.upstox_analytics_token.get_secret_value() if state.upstox_analytics_token else None,
        active.token,
        request.headers.get("x-csrf-token"),
    ]
    return scrub(content, sensitive)


def fields(row):
    return {
        "id": row.id,
        "title": row.title,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


@router.get("/health")
@router.get("/models")
async def health(request: Request, active: Authenticated):
    if request.app.state.settings.cloud:
        return {"status": "unavailable", "models": [], "default": ""}
    return await request.app.state.ollama.models()


@router.get("/conversations")
def conversations(db: Database, active: Authenticated):
    return [
        fields(row)
        for row in db.scalars(
            select(AIConversation)
            .where(
                AIConversation.user_id == active.user.id,
            )
            .order_by(AIConversation.updated_at.desc())
            .limit(100)
        )
    ]


@router.post("/conversations", dependencies=write, status_code=201)
def create(body: ConversationRequest, request: Request, db: Database, active: Authenticated):
    db.execute(text("SELECT pg_advisory_xact_lock(503208)"))
    count = db.scalar(
        select(func.count())
        .select_from(AIConversation)
        .where(
            AIConversation.user_id == active.user.id,
        )
    )
    if count >= 100:
        raise ApiError(409, "conversation_limit", "Delete a conversation before creating another.")
    row = AIConversation(user_id=active.user.id, title=clean(request, active, body.title))
    db.add(row)
    db.commit()
    return fields(row)


@router.delete("/conversations/{conversation_id}", dependencies=write, status_code=204)
def delete(conversation_id: UUID, db: Database, active: Authenticated):
    available = db.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": LOCK})
    if not available:
        raise ApiError(409, "analysis_busy", "Stop the current generation before deleting.")
    db.delete(owns(db, active.user.id, conversation_id))
    db.commit()
    return Response(status_code=204)


@router.get("/conversations/{conversation_id}/messages")
def messages(conversation_id: UUID, db: Database, active: Authenticated):
    owns(db, active.user.id, conversation_id)
    rows = db.scalars(
        select(AIMessage)
        .where(AIMessage.conversation_id == conversation_id)
        .order_by(AIMessage.created_at, AIMessage.id)
    )
    return [
        {
            "id": row.id,
            "role": row.role,
            "content": row.content,
            "created_at": row.created_at,
            "metadata": row.metadata_,
        }
        for row in rows
    ]


@router.get("/context")
def context(
    scope: Annotated[Scope, Query()], request: Request, db: Database, active: Authenticated
):
    return build_context(request.app.state, db, active.user.id, scope)


def streaming(request, owner, conversation, scope, question, report=False):
    return StreamingResponse(
        stream(request.app.state, owner, conversation, scope, question, report=report),
        media_type="application/x-ndjson",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store, no-transform"},
    )


@router.post("/conversations/{conversation_id}/chat", dependencies=write)
def chat(
    conversation_id: UUID, body: ChatRequest, request: Request, db: Database, active: Authenticated
):
    owns(db, active.user.id, conversation_id)
    return streaming(
        request, active.user.id, conversation_id, body, clean(request, active, body.question)
    )


@router.post("/reports", dependencies=write)
def report(body: ReportRequest, request: Request, active: Authenticated):
    return streaming(request, active.user.id, None, body, "Provide a complete market report.", True)


@router.get("/reports/{report_id}")
def saved_report(report_id: UUID, db: Database, active: Authenticated):
    row = db.scalar(
        select(AIReport).where(AIReport.id == report_id, AIReport.user_id == active.user.id)
    )
    if row is None:
        raise ApiError(404, "report_missing", "Market report was not found.")
    return {
        "id": row.id,
        "created_at": row.created_at,
        "context": db.get(AIContext, row.context_id).payload,
        **row.payload,
    }


@router.post("/generations/{generation_id}/cancel", dependencies=write)
def cancel(generation_id: UUID, db: Database, active: Authenticated):
    row = db.scalar(
        select(AIGeneration)
        .where(
            AIGeneration.id == generation_id,
            AIGeneration.user_id == active.user.id,
        )
        .with_for_update()
    )
    if row is None:
        raise ApiError(404, "analysis_missing", "Analyst generation was not found.")
    if row.status == "running":
        row.cancel_requested = True
    result = {"status": row.status, "cancel_requested": row.cancel_requested}
    db.commit()
    return result

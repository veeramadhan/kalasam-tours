import asyncio
import json
from contextlib import suppress
from datetime import UTC, datetime
from time import monotonic
from uuid import UUID

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.analyst.context import build_context
from app.analyst.ollama import GenerationError, fallback, plan_sections, render_sections
from app.core.exceptions import ApiError
from app.models import AIContext, AIConversation, AIGeneration, AIMessage, AIReport

LOCK = 503207
MAX_MESSAGES = 120


def owns(db, owner, conversation):
    row = db.scalar(
        select(AIConversation).where(
            AIConversation.id == conversation, AIConversation.user_id == owner
        )
    )
    if row is None:
        raise ApiError(404, "conversation_missing", "Analyst conversation was not found.")
    return row


def acquire(engine):
    connection = engine.connect()
    try:
        granted = connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": LOCK})
        connection.commit()
        if granted:
            return connection
    except Exception:
        connection.invalidate()
        raise
    connection.close()
    return None


def release(connection):
    try:
        connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": LOCK})
        connection.commit()
    except Exception:
        connection.invalidate()
        raise
    finally:
        connection.close()


def start(engine, owner, conversation, question, model, kind):
    with Session(engine, expire_on_commit=False) as db, db.begin():
        db.execute(
            update(AIGeneration)
            .where(AIGeneration.status == "running")
            .values(status="interrupted", completed_at=datetime.now(UTC))
        )
        history = []
        if conversation is not None:
            thread = owns(db, owner, conversation)
            count = db.scalar(
                select(func.count())
                .select_from(AIMessage)
                .where(AIMessage.conversation_id == conversation)
            )
            if count + 2 > MAX_MESSAGES:
                raise ApiError(409, "conversation_full", "Start a new analyst conversation.")
            history = list(
                reversed(
                    db.scalars(
                        select(AIMessage.content)
                        .where(
                            AIMessage.conversation_id == conversation,
                            AIMessage.role == "user",
                        )
                        .order_by(AIMessage.created_at.desc(), AIMessage.id)
                        .limit(2)
                    ).all()
                )
            )
            thread.updated_at = datetime.now(UTC)
            db.add(
                AIMessage(conversation_id=conversation, role="user", content=question, metadata_={})
            )
        run = AIGeneration(
            user_id=owner,
            conversation_id=conversation,
            status="running",
            model=model,
            kind=kind,
            cancel_requested=False,
            timing={},
        )
        db.add(run)
        db.flush()
        return run.id, [message[:300] for message in history]


def gather(state, owner, scope, run_id):
    with Session(state.engine) as db:
        context = build_context(state, db, owner, scope)
        audit = db.get(AIGeneration, run_id)
        record = AIContext(conversation_id=audit.conversation_id, user_id=owner, payload=context)
        db.add(record)
        db.flush()
        audit.context_id = record.id
        db.commit()
        return context


def cancelled(engine, run_id):
    with Session(engine) as db:
        return bool(
            db.scalar(select(AIGeneration.cancel_requested).where(AIGeneration.id == run_id))
        )


def finish(engine, run_id, status, detail=None, timing=None, answer=None):
    with Session(engine, expire_on_commit=False) as db, db.begin():
        audit = db.scalar(select(AIGeneration).where(AIGeneration.id == run_id).with_for_update())
        if audit.status != "running":
            return None
        if audit.cancel_requested:
            status, answer = "cancelled", None
        audit.status, audit.detail, audit.timing = status, detail, timing or {}
        audit.completed_at = datetime.now(UTC)
        if answer is None:
            return {"status": status}
        markdown = "\n\n".join(section["markdown"] for section in answer)
        metadata = {
            "status": status,
            "reason": detail,
            "model": audit.model,
            "sections": answer,
            "timing": audit.timing,
        }
        if audit.kind == "chat":
            db.add(
                AIMessage(
                    conversation_id=audit.conversation_id,
                    context_id=audit.context_id,
                    role="assistant",
                    content=markdown,
                    metadata_=metadata,
                )
            )
            db.get(AIConversation, audit.conversation_id).updated_at = audit.completed_at
            return {"status": status}
        report = AIReport(
            user_id=audit.user_id,
            context_id=audit.context_id,
            payload={**metadata, "markdown": markdown},
        )
        db.add(report)
        db.flush()
        return {"status": status, "report_id": str(report.id)}


def event(kind, **fields):
    return json.dumps({"type": kind, **fields}, ensure_ascii=False) + "\n"


async def stream(state, owner, conversation, scope, question, *, report=False):
    claim = asyncio.create_task(asyncio.to_thread(acquire, state.engine))
    try:
        connection = await asyncio.shield(claim)
    except asyncio.CancelledError:

        async def abandon_claim():
            acquired = await claim
            if acquired is not None:
                await asyncio.to_thread(release, acquired)

        await asyncio.shield(abandon_claim())
        raise
    if connection is None:
        yield event("error", code="analysis_busy", message="Another local analysis is running.")
        return
    run_id = None
    task = None
    try:
        model = scope.model or state.ollama.default
        run_id, history = await asyncio.to_thread(
            start,
            state.engine,
            owner,
            conversation,
            question,
            model,
            "report" if report else "chat",
        )
        yield event("started", generation_id=str(run_id))
        prepared = monotonic()
        context = await asyncio.to_thread(gather, state, owner, scope, run_id)
        context_ms = round((monotonic() - prepared) * 1000)
        yield event("context", context=context)
        if await asyncio.to_thread(cancelled, state.engine, run_id):
            await asyncio.to_thread(finish, state.engine, run_id, "cancelled")
            yield event("done", status="cancelled")
            return
        generation_started = monotonic()
        task = asyncio.create_task(
            state.ollama.generate(model, context, question, history, report=report)
        )
        yield event("progress", phase="ollama")
        updated = monotonic()
        while not task.done():
            await asyncio.wait({task}, timeout=0.5)
            if await asyncio.to_thread(cancelled, state.engine, run_id):
                task.cancel()
                with suppress(asyncio.CancelledError, GenerationError):
                    await task
                await asyncio.to_thread(finish, state.engine, run_id, "cancelled")
                yield event("done", status="cancelled")
                return
            if monotonic() - updated >= 4:
                yield event("progress", phase="ollama")
                updated = monotonic()
        detail = None
        status = "completed"
        try:
            plan, timing = task.result()
            sections = plan_sections(plan, context, question, report)
        except GenerationError as error:
            status, detail = "fallback", str(error)
            timing = {}
            sections = fallback(context, question, report)
        timing["context_ms"] = context_ms
        timing["generation_ms"] = round((monotonic() - generation_started) * 1000)
        answer = list(render_sections(sections))
        result = await asyncio.to_thread(
            finish, state.engine, run_id, status, detail, timing, answer
        )
        if result["status"] != "cancelled":
            for section in answer:
                yield event("section", **section)
        yield event("done", **result, reason=detail, model=model, timing=timing)
    except ApiError as error:
        if run_id:
            await asyncio.to_thread(finish, state.engine, run_id, "failed", error.code)
        yield event("error", code=error.code, message=str(error))
    finally:
        if task is not None and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError, GenerationError):
                await task

        async def cleanup():
            try:
                if isinstance(run_id, UUID):
                    await asyncio.to_thread(finish, state.engine, run_id, "interrupted")
            finally:
                await asyncio.to_thread(release, connection)

        # A client disconnect closes the stream. Persist cleanup outside the cancelled scope.
        await asyncio.shield(cleanup())

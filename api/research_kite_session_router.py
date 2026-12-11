"""Internal research-only session rotation, never reachable through Workbench."""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.responses import JSONResponse

from api.admin_auth import require_admin_api_key
from core.deployment_role import host_role
from services.research_kite_session import (
    SESSION_PATH,
    ResearchSessionUnavailable,
    accept_session,
)


def research_kite_session_router(*, provider_getter=None):
    router = APIRouter(dependencies=[Depends(require_admin_api_key)])

    @router.post(SESSION_PATH, include_in_schema=False)
    async def rotate(request: Request):
        if host_role() != "research":
            raise HTTPException(404, "Not found")
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > 2048:
                raise HTTPException(413, "Session request too large")
        import json

        try:
            payload = json.loads(raw)
            result = await asyncio.to_thread(
                accept_session,
                payload,
                **(
                    {"provider_getter": provider_getter}
                    if provider_getter is not None
                    else {}
                ),
            )
        except (ValueError, TypeError, UnicodeError) as error:
            message = (
                str(error)
                if isinstance(error, ResearchSessionUnavailable)
                else "Invalid session request"
            )
            raise HTTPException(503, message) from None
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    return router

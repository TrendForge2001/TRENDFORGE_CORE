"""Administrative endpoints for the password-gated Kite window."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool

from api.admin_auth import require_admin_api_key
from core.report_access import kite_token, kite_unlocked
from services import manual_kite_orders as orders


class UnlockWindow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: SecretStr


class PrepareOrder(BaseModel):
    model_config = ConfigDict(extra="forbid")
    unlock: str = Field(max_length=200)
    order: orders.OrderDraft


class ConfirmOrder(BaseModel):
    model_config = ConfigDict(extra="forbid")
    unlock: str = Field(max_length=200)
    intent_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    confirmed: StrictBool


def manual_kite_router(provider_getter):
    router = APIRouter(
        prefix="/workspace/kite/manual", dependencies=[Depends(require_admin_api_key)]
    )

    def authorize(unlock):
        if not kite_unlocked(unlock):
            raise HTTPException(401, "Unlock the Kite window again")
        if not orders.enabled():
            raise HTTPException(
                503,
                "Manual live placement requires both trading switches and verified Render storage",
            )

    @router.post("/unlock")
    def unlock(payload: UnlockWindow):
        try:
            token = kite_token(payload.password.get_secret_value())
        except ValueError:
            raise HTTPException(401, "Unable to unlock the Kite window") from None
        return JSONResponse({"unlock": token}, headers={"Cache-Control": "no-store"})

    @router.post("/review")
    def review(payload: PrepareOrder):
        authorize(payload.unlock)
        try:
            return orders.prepare(
                payload.order,
                provider_getter(),
                database=orders.database_path(),
                now=datetime.now(orders.TZ),
            )
        except ValueError:
            raise HTTPException(
                422, "Check the NSE symbol, quantity, limit tick and Kite account"
            ) from None
        except Exception:
            raise HTTPException(
                503, "Order review unavailable. Check Kite authentication."
            ) from None

    @router.post("/submit")
    def submit(payload: ConfirmOrder):
        authorize(payload.unlock)
        if not payload.confirmed:
            raise HTTPException(422, "Confirm the reviewed live order")
        try:
            return orders.submit(payload.intent_id, database=orders.database_path())
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        except Exception:
            raise HTTPException(
                503,
                "Submission outcome unavailable. Check the Kite order book "
                "before placing another order.",
            ) from None

    return router

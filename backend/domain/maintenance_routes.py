"""Hand out the pre-opening single-bead maintenance order for each shift."""
from datetime import date

from fastapi import APIRouter, Depends, Response

from core.access import allow
from core.db import transaction
from domain.maintenance import claim, order_for_shift

router = APIRouter(tags=["Shift maintenance orders"])


@router.post("/exhibits/{code}/maintenance-orders")
def open_order(code: str, response: Response, actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        order, created = claim(conn, code, actor["username"])
        response.status_code = 201 if created else 200
        return order


@router.get("/exhibits/{code}/maintenance-orders/current")
def current_order(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        return order_for_shift(conn, code)


@router.get("/exhibits/{code}/maintenance-orders/{shift_date}")
def dated_order(code: str, shift_date: date, _actor=Depends(allow())):
    with transaction() as conn:
        return order_for_shift(conn, code, shift_date)

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import settings
from app.dependencies import get_current_user, get_order_service, require_manager_or_admin
from app.models.order import OrderStatus
from app.models.user import User
from app.schemas.common import MessageResponse, PaginatedResponse
from app.schemas.order import OrderCreate, OrderItemOut, OrderOut, OrderStatusUpdate, SalesSummary
from app.services.order import OrderService

router = APIRouter(prefix="/orders", tags=["Orders"])
limiter = Limiter(key_func=get_remote_address)


def _map_order(order) -> OrderOut:
    return OrderOut(
        id=order.id,
        order_number=order.order_number,
        status=order.status,
        payment_method=order.payment_method,
        subtotal=order.subtotal,
        tax_amount=order.tax_amount,
        discount_amount=order.discount_amount,
        total=order.total,
        notes=order.notes,
        customer=order.customer,
        cashier_id=order.cashier_id,
        items=[OrderItemOut.from_orm_item(i) for i in order.items],
        created_at=order.created_at,
        updated_at=order.updated_at,
    )


@router.get("", response_model=PaginatedResponse[OrderOut])
@limiter.limit(settings.RATE_LIMIT_DEFAULT)
async def list_orders(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(settings.DEFAULT_PAGE_SIZE, ge=1, le=settings.MAX_PAGE_SIZE),
    status_filter: OrderStatus | None = Query(None, alias="status"),
    customer_id: uuid.UUID | None = Query(None),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    current_user: User = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
) -> PaginatedResponse[OrderOut]:
    """List orders. Cashiers only see their own; managers/admins see all."""
    from app.models.user import UserRole
    cashier_id = current_user.id if current_user.role == UserRole.CASHIER else None

    orders, total = await service.list_orders(
        page=page,
        page_size=page_size,
        status=status_filter,
        cashier_id=cashier_id,
        customer_id=customer_id,
        date_from=date_from,
        date_to=date_to,
    )
    pages = max(1, -(-total // page_size))
    return PaginatedResponse(
        items=[_map_order(o) for o in orders],
        total=total,
        page=page,
        page_size=page_size,
        pages=pages,
    )


@router.post("", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
@limiter.limit(settings.RATE_LIMIT_WRITE)
async def create_order(
    request: Request,
    data: OrderCreate,
    current_user: User = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
) -> OrderOut:
    """Create and complete a new sales order."""
    try:
        order = await service.create(data, current_user)
        return _map_order(order)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))


@router.get("/summary", response_model=SalesSummary)
@limiter.limit(settings.RATE_LIMIT_DEFAULT)
async def sales_summary(
    request: Request,
    date_from: datetime = Query(...),
    date_to: datetime = Query(...),
    _: User = Depends(require_manager_or_admin),
    service: OrderService = Depends(get_order_service),
) -> SalesSummary:
    """Sales summary report for a date range. Requires Manager or Admin role."""
    if date_from >= date_to:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="date_from must be before date_to")
    return await service.get_sales_summary(date_from, date_to)


@router.get("/{order_id}", response_model=OrderOut)
@limiter.limit(settings.RATE_LIMIT_DEFAULT)
async def get_order(
    request: Request,
    order_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
) -> OrderOut:
    order = await service.get_by_id(order_id)
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    # Cashiers can only view their own orders
    from app.models.user import UserRole
    if current_user.role == UserRole.CASHIER and order.cashier_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    return _map_order(order)


@router.patch("/{order_id}/status", response_model=OrderOut)
@limiter.limit(settings.RATE_LIMIT_WRITE)
async def update_order_status(
    request: Request,
    order_id: uuid.UUID,
    data: OrderStatusUpdate,
    _: User = Depends(require_manager_or_admin),
    service: OrderService = Depends(get_order_service),
) -> OrderOut:
    """Update order status (e.g. issue a refund). Requires Manager or Admin role."""
    order = await service.get_by_id(order_id)
    if not order:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    try:
        updated = await service.update_status(order, data.status, data.notes)
        return _map_order(updated)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))

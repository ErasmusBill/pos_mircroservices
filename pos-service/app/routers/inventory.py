import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import settings
from app.dependencies import get_current_user, get_product_service, require_manager_or_admin
from app.models.user import User
from app.schemas.product import InventorySummary, ProductOut, StockAdjustment
from app.services.product import ProductService

router = APIRouter(prefix="/inventory", tags=["Inventory"])
limiter = Limiter(key_func=get_remote_address)


@router.get("/summary", response_model=InventorySummary)
@limiter.limit(settings.RATE_LIMIT_DEFAULT)
async def inventory_summary(
    request: Request,
    _: User = Depends(get_current_user),
    service: ProductService = Depends(get_product_service),
) -> InventorySummary:
    """High-level inventory dashboard metrics."""
    return await service.get_inventory_summary()


@router.get("/low-stock", response_model=list[ProductOut])
@limiter.limit(settings.RATE_LIMIT_DEFAULT)
async def low_stock_alerts(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=settings.MAX_PAGE_SIZE),
    _: User = Depends(get_current_user),
    service: ProductService = Depends(get_product_service),
) -> list[ProductOut]:
    """List products at or below their low-stock threshold."""
    products, _ = await service.list_products(
        page=page, page_size=page_size, low_stock_only=True
    )
    return [ProductOut.model_validate(p) for p in products]


@router.patch("/{product_id}/adjust", response_model=ProductOut)
@limiter.limit(settings.RATE_LIMIT_WRITE)
async def adjust_stock(
    request: Request,
    product_id: uuid.UUID,
    data: StockAdjustment,
    _: User = Depends(require_manager_or_admin),
    service: ProductService = Depends(get_product_service),
) -> ProductOut:
    """
    Manually adjust stock quantity.
    Pass a positive `quantity` to add stock, negative to remove it.
    Requires Manager or Admin role.
    """
    product = await service.get_by_id(product_id)
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    try:
        updated = await service.adjust_stock(product, data.quantity, data.reason)
        return ProductOut.model_validate(updated)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))

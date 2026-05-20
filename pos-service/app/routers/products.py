import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import settings
from app.dependencies import get_current_user, get_product_service, require_admin, require_manager_or_admin
from app.models.user import User
from app.schemas.common import MessageResponse, PaginatedResponse
from app.schemas.product import ProductCreate, ProductOut, ProductUpdate
from app.services.product import ProductService

router = APIRouter(prefix="/products", tags=["Products"])
limiter = Limiter(key_func=get_remote_address)


@router.get("", response_model=PaginatedResponse[ProductOut])
@limiter.limit(settings.RATE_LIMIT_DEFAULT)
async def list_products(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(settings.DEFAULT_PAGE_SIZE, ge=1, le=settings.MAX_PAGE_SIZE),
    search: str | None = Query(None, max_length=100),
    category: str | None = Query(None, max_length=100),
    active_only: bool = Query(True),
    _: User = Depends(get_current_user),
    service: ProductService = Depends(get_product_service),
) -> PaginatedResponse[ProductOut]:
    """List products with optional search and filtering."""
    products, total = await service.list_products(
        page=page, page_size=page_size, search=search, category=category, active_only=active_only
    )
    pages = max(1, -(-total // page_size))  # ceil division
    return PaginatedResponse(
        items=[ProductOut.model_validate(p) for p in products],
        total=total,
        page=page,
        page_size=page_size,
        pages=pages,
    )


@router.get("/categories", response_model=list[str])
@limiter.limit(settings.RATE_LIMIT_DEFAULT)
async def list_categories(
    request: Request,
    _: User = Depends(get_current_user),
    service: ProductService = Depends(get_product_service),
) -> list[str]:
    """List all active product categories."""
    return await service.list_categories()


@router.get("/{product_id}", response_model=ProductOut)
@limiter.limit(settings.RATE_LIMIT_DEFAULT)
async def get_product(
    request: Request,
    product_id: uuid.UUID,
    _: User = Depends(get_current_user),
    service: ProductService = Depends(get_product_service),
) -> ProductOut:
    product = await service.get_by_id(product_id)
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    return ProductOut.model_validate(product)


@router.get("/barcode/{barcode}", response_model=ProductOut)
@limiter.limit(settings.RATE_LIMIT_DEFAULT)
async def get_product_by_barcode(
    request: Request,
    barcode: str,
    _: User = Depends(get_current_user),
    service: ProductService = Depends(get_product_service),
) -> ProductOut:
    """Look up a product by its barcode — useful for scanner integrations."""
    product = await service.get_by_barcode(barcode)
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    return ProductOut.model_validate(product)


@router.post("", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
@limiter.limit(settings.RATE_LIMIT_WRITE)
async def create_product(
    request: Request,
    data: ProductCreate,
    _: User = Depends(require_manager_or_admin),
    service: ProductService = Depends(get_product_service),
) -> ProductOut:
    """Create a new product. Requires Manager or Admin role."""
    try:
        product = await service.create(data)
        return ProductOut.model_validate(product)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))


@router.patch("/{product_id}", response_model=ProductOut)
@limiter.limit(settings.RATE_LIMIT_WRITE)
async def update_product(
    request: Request,
    product_id: uuid.UUID,
    data: ProductUpdate,
    _: User = Depends(require_manager_or_admin),
    service: ProductService = Depends(get_product_service),
) -> ProductOut:
    """Update product details. Requires Manager or Admin role."""
    product = await service.get_by_id(product_id)
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    try:
        updated = await service.update(product, data)
        return ProductOut.model_validate(updated)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))


@router.delete("/{product_id}", response_model=MessageResponse)
@limiter.limit(settings.RATE_LIMIT_WRITE)
async def delete_product(
    request: Request,
    product_id: uuid.UUID,
    _: User = Depends(require_admin),
    service: ProductService = Depends(get_product_service),
) -> MessageResponse:
    """Soft-delete a product. Requires Admin role."""
    product = await service.get_by_id(product_id)
    if not product:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    await service.delete(product)
    return MessageResponse(message="Product deactivated successfully")

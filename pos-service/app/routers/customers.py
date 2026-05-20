import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import settings
from app.dependencies import get_current_user, get_customer_service, require_manager_or_admin
from app.models.user import User
from app.schemas.common import MessageResponse, PaginatedResponse
from app.schemas.customer import CustomerCreate, CustomerOut, CustomerUpdate
from app.services.customer import CustomerService

router = APIRouter(prefix="/customers", tags=["Customers"])
limiter = Limiter(key_func=get_remote_address)


@router.get("", response_model=PaginatedResponse[CustomerOut])
@limiter.limit(settings.RATE_LIMIT_DEFAULT)
async def list_customers(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(settings.DEFAULT_PAGE_SIZE, ge=1, le=settings.MAX_PAGE_SIZE),
    search: str | None = Query(None, max_length=100),
    _: User = Depends(get_current_user),
    service: CustomerService = Depends(get_customer_service),
) -> PaginatedResponse[CustomerOut]:
    customers, total = await service.list_customers(page=page, page_size=page_size, search=search)
    pages = max(1, -(-total // page_size))
    return PaginatedResponse(
        items=[CustomerOut.model_validate(c) for c in customers],
        total=total,
        page=page,
        page_size=page_size,
        pages=pages,
    )


@router.get("/{customer_id}", response_model=CustomerOut)
@limiter.limit(settings.RATE_LIMIT_DEFAULT)
async def get_customer(
    request: Request,
    customer_id: uuid.UUID,
    _: User = Depends(get_current_user),
    service: CustomerService = Depends(get_customer_service),
) -> CustomerOut:
    customer = await service.get_by_id(customer_id)
    if not customer:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found")
    return CustomerOut.model_validate(customer)


@router.post("", response_model=CustomerOut, status_code=status.HTTP_201_CREATED)
@limiter.limit(settings.RATE_LIMIT_WRITE)
async def create_customer(
    request: Request,
    data: CustomerCreate,
    _: User = Depends(get_current_user),
    service: CustomerService = Depends(get_customer_service),
) -> CustomerOut:
    try:
        customer = await service.create(data)
        return CustomerOut.model_validate(customer)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))


@router.patch("/{customer_id}", response_model=CustomerOut)
@limiter.limit(settings.RATE_LIMIT_WRITE)
async def update_customer(
    request: Request,
    customer_id: uuid.UUID,
    data: CustomerUpdate,
    _: User = Depends(get_current_user),
    service: CustomerService = Depends(get_customer_service),
) -> CustomerOut:
    customer = await service.get_by_id(customer_id)
    if not customer:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found")
    try:
        updated = await service.update(customer, data)
        return CustomerOut.model_validate(updated)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))


@router.delete("/{customer_id}", response_model=MessageResponse)
@limiter.limit(settings.RATE_LIMIT_WRITE)
async def delete_customer(
    request: Request,
    customer_id: uuid.UUID,
    _: User = Depends(require_manager_or_admin),
    service: CustomerService = Depends(get_customer_service),
) -> MessageResponse:
    """Delete a customer record. Requires Manager or Admin role."""
    customer = await service.get_by_id(customer_id)
    if not customer:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer not found")
    await service.delete(customer)
    return MessageResponse(message="Customer deleted successfully")

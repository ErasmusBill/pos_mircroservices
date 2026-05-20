import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.models.order import OrderStatus, PaymentMethod
from app.schemas.auth import UserOut
from app.schemas.customer import CustomerOut


class OrderItemCreate(BaseModel):
    product_id: uuid.UUID
    quantity: int = Field(..., gt=0)


class OrderCreate(BaseModel):
    customer_id: uuid.UUID | None = None
    payment_method: PaymentMethod
    items: list[OrderItemCreate] = Field(..., min_length=1)
    discount_amount: Decimal = Field(Decimal("0"), ge=0, decimal_places=2)
    notes: str | None = Field(None, max_length=500)


class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    product_id: uuid.UUID
    product_name: str = ""
    product_sku: str = ""
    quantity: int
    unit_price: Decimal
    subtotal: Decimal

    @classmethod
    def from_orm_item(cls, item: object) -> "OrderItemOut":
        return cls(
            id=item.id,
            product_id=item.product_id,
            product_name=item.product.name if item.product else "",
            product_sku=item.product.sku if item.product else "",
            quantity=item.quantity,
            unit_price=item.unit_price,
            subtotal=item.subtotal,
        )


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    order_number: str
    status: OrderStatus
    payment_method: PaymentMethod
    subtotal: Decimal
    tax_amount: Decimal
    discount_amount: Decimal
    total: Decimal
    notes: str | None
    customer: CustomerOut | None
    cashier_id: uuid.UUID
    items: list[OrderItemOut]
    created_at: datetime
    updated_at: datetime


class OrderStatusUpdate(BaseModel):
    status: OrderStatus
    notes: str | None = Field(None, max_length=500)


class SalesSummary(BaseModel):
    period: str
    total_orders: int
    completed_orders: int
    refunded_orders: int
    gross_revenue: Decimal
    tax_collected: Decimal
    discounts_given: Decimal
    net_revenue: Decimal

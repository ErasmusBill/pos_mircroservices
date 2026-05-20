import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class ProductCreate(BaseModel):
    sku: str = Field(..., min_length=1, max_length=100)
    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = None
    category: str | None = Field(None, max_length=100)
    price: Decimal = Field(..., gt=0, decimal_places=2)
    cost: Decimal | None = Field(None, ge=0, decimal_places=2)
    stock_quantity: int = Field(0, ge=0)
    low_stock_threshold: int = Field(10, ge=0)
    barcode: str | None = Field(None, max_length=100)


class ProductUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = None
    category: str | None = Field(None, max_length=100)
    price: Decimal | None = Field(None, gt=0, decimal_places=2)
    cost: Decimal | None = Field(None, ge=0, decimal_places=2)
    low_stock_threshold: int | None = Field(None, ge=0)
    barcode: str | None = Field(None, max_length=100)
    is_active: bool | None = None


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    sku: str
    name: str
    description: str | None
    category: str | None
    price: Decimal
    cost: Decimal | None
    stock_quantity: int
    low_stock_threshold: int
    barcode: str | None
    is_active: bool
    is_low_stock: bool
    margin_pct: Decimal | None
    created_at: datetime
    updated_at: datetime


class StockAdjustment(BaseModel):
    quantity: int = Field(..., description="Positive to add stock, negative to remove")
    reason: str = Field(..., min_length=1, max_length=255)


class InventorySummary(BaseModel):
    total_products: int
    active_products: int
    low_stock_count: int
    out_of_stock_count: int
    total_stock_value: Decimal

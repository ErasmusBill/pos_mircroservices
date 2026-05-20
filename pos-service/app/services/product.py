import math
import uuid
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.product import Product
from app.schemas.product import InventorySummary, ProductCreate, ProductUpdate


class ProductService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def list_products(
        self,
        page: int = 1,
        page_size: int = 20,
        search: str | None = None,
        category: str | None = None,
        active_only: bool = True,
        low_stock_only: bool = False,
    ) -> tuple[list[Product], int]:
        query = select(Product)

        if active_only:
            query = query.where(Product.is_active == True)
        if search:
            query = query.where(Product.name.ilike(f"%{search}%") | Product.sku.ilike(f"%{search}%"))
        if category:
            query = query.where(Product.category == category)
        if low_stock_only:
            query = query.where(Product.stock_quantity <= Product.low_stock_threshold)

        count_result = await self.db.execute(select(func.count()).select_from(query.subquery()))
        total = count_result.scalar_one()

        query = query.order_by(Product.name).offset((page - 1) * page_size).limit(page_size)
        result = await self.db.execute(query)
        return result.scalars().all(), total

    async def get_by_id(self, product_id: uuid.UUID) -> Product | None:
        result = await self.db.execute(select(Product).where(Product.id == product_id))
        return result.scalar_one_or_none()

    async def get_by_sku(self, sku: str) -> Product | None:
        result = await self.db.execute(select(Product).where(Product.sku == sku))
        return result.scalar_one_or_none()

    async def get_by_barcode(self, barcode: str) -> Product | None:
        result = await self.db.execute(select(Product).where(Product.barcode == barcode))
        return result.scalar_one_or_none()

    async def create(self, data: ProductCreate) -> Product:
        if await self.get_by_sku(data.sku):
            raise ValueError(f"SKU '{data.sku}' already exists")
        if data.barcode and await self.get_by_barcode(data.barcode):
            raise ValueError(f"Barcode '{data.barcode}' already exists")

        product = Product(**data.model_dump())
        self.db.add(product)
        await self.db.flush()
        return product

    async def update(self, product: Product, data: ProductUpdate) -> Product:
        updates = data.model_dump(exclude_unset=True)

        if "barcode" in updates and updates["barcode"]:
            existing = await self.get_by_barcode(updates["barcode"])
            if existing and existing.id != product.id:
                raise ValueError(f"Barcode '{updates['barcode']}' already in use")

        for field, value in updates.items():
            setattr(product, field, value)

        await self.db.flush()
        return product

    async def delete(self, product: Product) -> None:
        """Soft delete — marks product inactive."""
        product.is_active = False
        await self.db.flush()

    async def adjust_stock(self, product: Product, quantity: int, reason: str) -> Product:
        new_qty = product.stock_quantity + quantity
        if new_qty < 0:
            raise ValueError(
                f"Insufficient stock. Available: {product.stock_quantity}, requested adjustment: {quantity}"
            )
        product.stock_quantity = new_qty
        await self.db.flush()
        return product

    async def get_inventory_summary(self) -> InventorySummary:
        result = await self.db.execute(
            select(
                func.count(Product.id).label("total"),
                func.count(Product.id).filter(Product.is_active == True).label("active"),
                func.count(Product.id).filter(
                    Product.is_active == True,
                    Product.stock_quantity <= Product.low_stock_threshold,
                    Product.stock_quantity > 0,
                ).label("low_stock"),
                func.count(Product.id).filter(
                    Product.is_active == True, Product.stock_quantity == 0
                ).label("out_of_stock"),
                func.coalesce(
                    func.sum(Product.price * Product.stock_quantity).filter(Product.is_active == True),
                    0,
                ).label("stock_value"),
            )
        )
        row = result.one()
        return InventorySummary(
            total_products=row.total,
            active_products=row.active,
            low_stock_count=row.low_stock,
            out_of_stock_count=row.out_of_stock,
            total_stock_value=Decimal(str(row.stock_value)),
        )

    async def list_categories(self) -> list[str]:
        result = await self.db.execute(
            select(Product.category).distinct().where(Product.category.isnot(None), Product.is_active == True)
        )
        return sorted([r[0] for r in result.all()])

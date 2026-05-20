import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.order import Order, OrderItem, OrderStatus, PaymentMethod
from app.models.product import Product
from app.models.user import User
from app.schemas.order import OrderCreate, SalesSummary


def _generate_order_number() -> str:
    import random, string
    ts = datetime.now(timezone.utc).strftime("%Y%m%d")
    suffix = "".join(random.choices(string.ascii_uppercase + string.digits, k=5))
    return f"ORD-{ts}-{suffix}"


class OrderService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def list_orders(
        self,
        page: int = 1,
        page_size: int = 20,
        status: OrderStatus | None = None,
        cashier_id: uuid.UUID | None = None,
        customer_id: uuid.UUID | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> tuple[list[Order], int]:
        query = select(Order)

        if status:
            query = query.where(Order.status == status)
        if cashier_id:
            query = query.where(Order.cashier_id == cashier_id)
        if customer_id:
            query = query.where(Order.customer_id == customer_id)
        if date_from:
            query = query.where(Order.created_at >= date_from)
        if date_to:
            query = query.where(Order.created_at <= date_to)

        count_result = await self.db.execute(select(func.count()).select_from(query.subquery()))
        total = count_result.scalar_one()

        query = query.order_by(Order.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        result = await self.db.execute(query)
        return result.scalars().all(), total

    async def get_by_id(self, order_id: uuid.UUID) -> Order | None:
        result = await self.db.execute(select(Order).where(Order.id == order_id))
        return result.scalar_one_or_none()

    async def create(self, data: OrderCreate, cashier: User) -> Order:
        # ── Validate & lock products ───────────────────────────────────────
        product_map: dict[uuid.UUID, Product] = {}
        for item_data in data.items:
            result = await self.db.execute(
                select(Product).where(Product.id == item_data.product_id, Product.is_active == True)
                .with_for_update()
            )
            product = result.scalar_one_or_none()
            if not product:
                raise ValueError(f"Product {item_data.product_id} not found or inactive")
            if product.stock_quantity < item_data.quantity:
                raise ValueError(
                    f"Insufficient stock for '{product.name}'. "
                    f"Available: {product.stock_quantity}, requested: {item_data.quantity}"
                )
            product_map[item_data.product_id] = product

        # ── Calculate totals ───────────────────────────────────────────────
        subtotal = Decimal("0")
        order_items: list[OrderItem] = []

        for item_data in data.items:
            product = product_map[item_data.product_id]
            item_subtotal = product.price * item_data.quantity
            subtotal += item_subtotal
            order_items.append(
                OrderItem(
                    product_id=product.id,
                    quantity=item_data.quantity,
                    unit_price=product.price,
                    subtotal=item_subtotal,
                )
            )

        discount = data.discount_amount
        taxable = max(subtotal - discount, Decimal("0"))
        tax = (taxable * Decimal(str(settings.TAX_RATE))).quantize(Decimal("0.01"))
        total = taxable + tax

        # ── Create order ───────────────────────────────────────────────────
        order = Order(
            order_number=_generate_order_number(),
            cashier_id=cashier.id,
            customer_id=data.customer_id,
            payment_method=data.payment_method,
            status=OrderStatus.COMPLETED,
            subtotal=subtotal,
            discount_amount=discount,
            tax_amount=tax,
            total=total,
            notes=data.notes,
            items=order_items,
        )
        self.db.add(order)

        # ── Decrement stock ────────────────────────────────────────────────
        for item_data in data.items:
            product_map[item_data.product_id].stock_quantity -= item_data.quantity

        # ── Award loyalty points ───────────────────────────────────────────
        if data.customer_id:
            result = await self.db.execute(
                select(Product).where(Product.id == data.customer_id)  # intentionally type-safe with UUID
            )
            from app.models.customer import Customer  # local import to avoid circular
            cust_result = await self.db.execute(
                select(Customer).where(Customer.id == data.customer_id)
            )
            customer = cust_result.scalar_one_or_none()
            if customer:
                points = int(float(total))
                customer.loyalty_points += points
                customer.total_spent += total  # type: ignore[assignment]

        await self.db.flush()
        return order

    async def update_status(self, order: Order, status: OrderStatus, notes: str | None = None) -> Order:
        valid_transitions = {
            OrderStatus.PENDING: {OrderStatus.COMPLETED, OrderStatus.CANCELLED},
            OrderStatus.COMPLETED: {OrderStatus.REFUNDED},
            OrderStatus.REFUNDED: set(),
            OrderStatus.CANCELLED: set(),
        }
        if status not in valid_transitions[order.status]:
            raise ValueError(
                f"Cannot transition from '{order.status.value}' to '{status.value}'"
            )

        if status == OrderStatus.REFUNDED:
            # Restock items
            for item in order.items:
                result = await self.db.execute(select(Product).where(Product.id == item.product_id))
                product = result.scalar_one_or_none()
                if product:
                    product.stock_quantity += item.quantity

        order.status = status
        if notes:
            order.notes = notes
        await self.db.flush()
        return order

    async def get_sales_summary(self, date_from: datetime, date_to: datetime) -> SalesSummary:
        result = await self.db.execute(
            select(
                func.count(Order.id).label("total"),
                func.count(Order.id).filter(Order.status == OrderStatus.COMPLETED).label("completed"),
                func.count(Order.id).filter(Order.status == OrderStatus.REFUNDED).label("refunded"),
                func.coalesce(func.sum(Order.total).filter(Order.status == OrderStatus.COMPLETED), 0).label("revenue"),
                func.coalesce(func.sum(Order.tax_amount).filter(Order.status == OrderStatus.COMPLETED), 0).label("tax"),
                func.coalesce(func.sum(Order.discount_amount).filter(Order.status == OrderStatus.COMPLETED), 0).label("discounts"),
            ).where(Order.created_at.between(date_from, date_to))
        )
        row = result.one()
        gross = Decimal(str(row.revenue))
        discounts = Decimal(str(row.discounts))
        return SalesSummary(
            period=f"{date_from.date()} to {date_to.date()}",
            total_orders=row.total,
            completed_orders=row.completed,
            refunded_orders=row.refunded,
            gross_revenue=gross,
            tax_collected=Decimal(str(row.tax)),
            discounts_given=discounts,
            net_revenue=gross - discounts,
        )

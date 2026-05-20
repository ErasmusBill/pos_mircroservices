import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.customer import Customer
from app.schemas.customer import CustomerCreate, CustomerUpdate

LOYALTY_POINTS_PER_UNIT = 1  # 1 point per currency unit spent


class CustomerService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def list_customers(
        self,
        page: int = 1,
        page_size: int = 20,
        search: str | None = None,
    ) -> tuple[list[Customer], int]:
        query = select(Customer)

        if search:
            query = query.where(
                Customer.name.ilike(f"%{search}%")
                | Customer.email.ilike(f"%{search}%")
                | Customer.phone.ilike(f"%{search}%")
            )

        count_result = await self.db.execute(select(func.count()).select_from(query.subquery()))
        total = count_result.scalar_one()

        query = query.order_by(Customer.name).offset((page - 1) * page_size).limit(page_size)
        result = await self.db.execute(query)
        return result.scalars().all(), total

    async def get_by_id(self, customer_id: uuid.UUID) -> Customer | None:
        result = await self.db.execute(select(Customer).where(Customer.id == customer_id))
        return result.scalar_one_or_none()

    async def create(self, data: CustomerCreate) -> Customer:
        if data.email:
            existing = await self.db.execute(select(Customer).where(Customer.email == data.email))
            if existing.scalar_one_or_none():
                raise ValueError(f"Email '{data.email}' already registered")
        if data.phone:
            existing = await self.db.execute(select(Customer).where(Customer.phone == data.phone))
            if existing.scalar_one_or_none():
                raise ValueError(f"Phone '{data.phone}' already registered")

        customer = Customer(**data.model_dump())
        self.db.add(customer)
        await self.db.flush()
        return customer

    async def update(self, customer: Customer, data: CustomerUpdate) -> Customer:
        updates = data.model_dump(exclude_unset=True)

        if "email" in updates and updates["email"]:
            existing = await self.db.execute(select(Customer).where(Customer.email == updates["email"]))
            ex = existing.scalar_one_or_none()
            if ex and ex.id != customer.id:
                raise ValueError(f"Email '{updates['email']}' already in use")

        if "phone" in updates and updates["phone"]:
            existing = await self.db.execute(select(Customer).where(Customer.phone == updates["phone"]))
            ex = existing.scalar_one_or_none()
            if ex and ex.id != customer.id:
                raise ValueError(f"Phone '{updates['phone']}' already in use")

        for field, value in updates.items():
            setattr(customer, field, value)

        await self.db.flush()
        return customer

    async def delete(self, customer: Customer) -> None:
        await self.db.delete(customer)
        await self.db.flush()

    async def award_loyalty_points(self, customer: Customer, amount_spent: float) -> int:
        points = int(amount_spent * LOYALTY_POINTS_PER_UNIT)
        customer.loyalty_points += points
        customer.total_spent += amount_spent  # type: ignore[assignment]
        await self.db.flush()
        return points

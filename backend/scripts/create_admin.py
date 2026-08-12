import asyncio

from sqlalchemy import select

from app.core.config import settings
from app.core.enums import (
    SubscriptionPlan,
    UserRole,
    UserStatus,
)
from app.core.security import hash_password
from app.database.session import AsyncSessionLocal
from app.models.user import User
from app.services.auth_service import (
    normalize_email,
    validate_password_strength,
)


async def create_admin() -> None:
    if settings.is_production and (
        settings.first_admin_password == "ChangeMe123!"
        or settings.first_admin_email.endswith(".local")
    ):
        raise RuntimeError(
            "Set a real FIRST_ADMIN_EMAIL and unique FIRST_ADMIN_PASSWORD "
            "before running the production admin creation script."
        )

    validate_password_strength(
        settings.first_admin_password
    )

    email = normalize_email(
        settings.first_admin_email
    )

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(User).where(
                User.email == email
            )
        )
        user = result.scalar_one_or_none()

        if user:
            user.role = UserRole.ADMIN
            user.status = UserStatus.ACTIVE
            user.plan = SubscriptionPlan.ULTIMATE
            user.password_hash = hash_password(
                settings.first_admin_password
            )
            print(
                "Existing user promoted to admin."
            )
        else:
            user = User(
                full_name=(
                    settings.first_admin_full_name
                ),
                email=email,
                password_hash=hash_password(
                    settings.first_admin_password
                ),
                role=UserRole.ADMIN,
                status=UserStatus.ACTIVE,
                plan=SubscriptionPlan.ULTIMATE,
                is_email_verified=True,
            )
            db.add(user)
            print("Administrator created.")

        await db.commit()

    print(f"Admin email: {email}")
    print(
        "Change FIRST_ADMIN_PASSWORD after "
        "the first successful sign-in."
    )


if __name__ == "__main__":
    asyncio.run(create_admin())

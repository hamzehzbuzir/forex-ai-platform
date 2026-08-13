from uuid import UUID

from fastapi import (
    APIRouter,
    HTTPException,
    Query,
    status,
)
from sqlalchemy import case, func, select

from app.api.deps import (
    CurrentAdmin,
    DatabaseSession,
)
from app.core.enums import (
    SubscriptionPlan,
    UserStatus,
)
from app.models.mt5_account import MT5Account
from app.models.user import User
from app.schemas.admin import (
    AdminSummaryResponse,
    AdminUserListResponse,
    AdminUserUpdate,
)
from app.schemas.user import UserResponse
from app.services.auth_service import (
    revoke_all_user_tokens,
)

router = APIRouter(
    prefix="/admin",
    tags=["Administration"],
)


@router.get(
    "/summary",
    response_model=AdminSummaryResponse,
)
async def admin_summary(
    _admin: CurrentAdmin,
    db: DatabaseSession,
) -> AdminSummaryResponse:
    # Conditional aggregation keeps this to a single round trip. Issuing one
    # COUNT per bucket meant eight sequential queries, each paying full
    # network latency to the managed database.
    def count_where(condition: object) -> object:
        return func.count(case((condition, 1)))

    result = await db.execute(
        select(
            func.count(User.id),
            count_where(
                User.status == UserStatus.ACTIVE
            ),
            count_where(
                User.status
                == UserStatus.SUSPENDED
            ),
            count_where(
                User.status == UserStatus.EXPIRED
            ),
            count_where(
                User.plan
                == SubscriptionPlan.STARTER
            ),
            count_where(
                User.plan == SubscriptionPlan.PRO
            ),
            count_where(
                User.plan
                == SubscriptionPlan.ULTIMATE
            ),
            select(func.count(MT5Account.id))
            .scalar_subquery()
            .label("mt5_accounts"),
        )
    )

    (
        total_users,
        active_users,
        suspended_users,
        expired_users,
        starter_users,
        pro_users,
        ultimate_users,
        mt5_accounts,
    ) = result.one()

    return AdminSummaryResponse(
        total_users=int(total_users),
        active_users=int(active_users),
        suspended_users=int(suspended_users),
        expired_users=int(expired_users),
        starter_users=int(starter_users),
        pro_users=int(pro_users),
        ultimate_users=int(ultimate_users),
        mt5_accounts=int(mt5_accounts),
    )


@router.get(
    "/users",
    response_model=AdminUserListResponse,
)
async def list_users(
    _admin: CurrentAdmin,
    db: DatabaseSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(
        default=20,
        ge=1,
        le=100,
    ),
    status_filter: UserStatus | None = None,
    plan_filter: SubscriptionPlan | None = None,
) -> AdminUserListResponse:
    conditions = []

    if status_filter:
        conditions.append(
            User.status == status_filter
        )

    if plan_filter:
        conditions.append(
            User.plan == plan_filter
        )

    count_result = await db.execute(
        select(func.count(User.id)).where(
            *conditions
        )
    )
    total = int(count_result.scalar_one())

    result = await db.execute(
        select(User)
        .where(*conditions)
        .order_by(User.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )

    users = list(result.scalars().all())

    return AdminUserListResponse(
        users=[
            UserResponse.model_validate(user)
            for user in users
        ],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/users/{user_id}",
    response_model=UserResponse,
)
async def get_user(
    user_id: UUID,
    _admin: CurrentAdmin,
    db: DatabaseSession,
) -> UserResponse:
    user = await db.get(User, user_id)

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )

    return UserResponse.model_validate(user)


@router.patch(
    "/users/{user_id}",
    response_model=UserResponse,
)
async def update_user(
    user_id: UUID,
    payload: AdminUserUpdate,
    admin: CurrentAdmin,
    db: DatabaseSession,
) -> UserResponse:
    user = await db.get(User, user_id)

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )

    values = payload.model_dump(
        exclude_unset=True
    )

    if (
        user.id == admin.id
        and values.get("status")
        in {
            UserStatus.SUSPENDED,
            UserStatus.EXPIRED,
        }
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "An administrator cannot disable "
                "their own active account."
            ),
        )

    for field_name, value in values.items():
        setattr(user, field_name, value)

    if (
        "status" in values
        and user.status != UserStatus.ACTIVE
    ):
        await revoke_all_user_tokens(
            db,
            user.id,
        )

    await db.commit()
    await db.refresh(user)

    return UserResponse.model_validate(user)

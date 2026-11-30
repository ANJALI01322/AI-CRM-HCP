from datetime import datetime

from fastapi import APIRouter, Depends
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.api.deps import Clock, RequestContext, client_clock, db_session, require_manager
from app.models import HCP, FollowUp, Interaction, User
from app.schemas.common import CamelModel

router = APIRouter(prefix="/team", tags=["Team"])


class RepActivity(CamelModel):
    user_id: int
    full_name: str
    role: str
    assigned_hcps: int
    interactions_last_30_days: int
    interactions_total: int
    last_activity: datetime | None
    open_follow_ups: int
    overdue_follow_ups: int


@router.get("/activity", response_model=list[RepActivity])
def team_activity(
    ctx: RequestContext = Depends(require_manager),
    db: Session = Depends(db_session),
    clock: Clock = Depends(client_clock),
):
    """Per-user activity across the manager's organization (managers only)."""
    users = db.scalars(
        select(User).where(User.org_id == ctx.org_id, User.is_active.is_(True)).order_by(User.full_name)
    ).all()

    hcps = dict(
        db.execute(
            select(HCP.assigned_user_id, func.count())
            .where(HCP.org_id == ctx.org_id)
            .group_by(HCP.assigned_user_id)
        ).all()
    )
    since30 = clock.days_ago(30)
    interaction_stats = {
        uid: (int(total or 0), int(last30 or 0), last_act)
        for uid, total, last30, last_act in db.execute(
            select(
                Interaction.user_id,
                func.count(),
                func.coalesce(func.sum(case((Interaction.occurred_at >= since30, 1), else_=0)), 0),
                func.max(Interaction.occurred_at),
            )
            .where(Interaction.org_id == ctx.org_id)
            .group_by(Interaction.user_id)
        ).all()
    }
    follow_up_stats = {
        uid: (int(open_cnt or 0), int(overdue_cnt or 0))
        for uid, open_cnt, overdue_cnt in db.execute(
            select(
                FollowUp.user_id,
                func.count(),
                func.coalesce(func.sum(case((FollowUp.due_date < clock.today, 1), else_=0)), 0),
            )
            .where(FollowUp.org_id == ctx.org_id, FollowUp.status == "open")
            .group_by(FollowUp.user_id)
        ).all()
    }
    return [
        RepActivity(
            user_id=u.id,
            full_name=u.full_name,
            role=u.role,
            assigned_hcps=hcps.get(u.id, 0),
            interactions_last_30_days=interaction_stats.get(u.id, (0, 0, None))[1],
            interactions_total=interaction_stats.get(u.id, (0, 0, None))[0],
            last_activity=interaction_stats.get(u.id, (0, 0, None))[2],
            open_follow_ups=follow_up_stats.get(u.id, (0, 0))[0],
            overdue_follow_ups=follow_up_stats.get(u.id, (0, 0))[1],
        )
        for u in users
    ]

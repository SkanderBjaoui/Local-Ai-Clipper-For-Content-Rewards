from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user, verify_csrf
from app.database import get_db
from app.models import User
from app.services import access
from app.templating import render

router = APIRouter(dependencies=[Depends(verify_csrf)])


@router.get("/")
def dashboard(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return render(request, "dashboard.html", user,
                  stats=access.user_stats(db, user),
                  projects=access.list_projects(db, user, limit=6),
                  clips=access.list_clips(db, user, limit=8))

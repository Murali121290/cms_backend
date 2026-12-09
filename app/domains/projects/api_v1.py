from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import List
from app import database
from app.domains.projects.schemas import ProjectCreate
from app.services import project_service
from app.domains.auth.permissions import require_role
from app.domains.auth.security import get_current_user, get_current_user_from_cookie

router = APIRouter()

@router.post("/")
def create_project(
    data: ProjectCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(database.get_db),
    # Only ProjectManager can create projects
    user = Depends(require_role("ProjectManager"))
):
    # require_role dependency already verifies the role and returns the user
    project = project_service.create_project(db, data)
    # "Project Created" email (only when configured + enabled in Transition Notifications)
    from app.domains.workflow.api_v1 import queue_project_created_email
    queue_project_created_email(background_tasks, getattr(project, "id", None))
    return project

@router.get("/")
def read_projects(
    skip: int = 0, 
    limit: int = 100, 
    db: Session = Depends(database.get_db),
    user = Depends(get_current_user)
):
    return project_service.get_projects(db, skip=skip, limit=limit)

@router.put("/{project_id}/status")
def update_project_status(
    project_id: int,
    status: str,
    db: Session = Depends(database.get_db),
    user = Depends(require_role("ProjectManager"))
):
    project = project_service.update_project_status(db, project_id, status)
    if not project:
         raise HTTPException(status_code=404, detail="Project not found")
    return project

@router.delete("/{project_id}")
def delete_project(
    project_id: int,
    db: Session = Depends(database.get_db),
    user = Depends(get_current_user_from_cookie)
):
    result = project_service.delete_project_v2(db, project_id)
    if not result:
        raise HTTPException(status_code=404, detail="Project not found")
    return {"message": "Project deleted successfully"}

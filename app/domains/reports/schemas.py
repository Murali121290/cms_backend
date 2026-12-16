"""Response models for /api/v2/reports/ops."""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class LensOut(BaseModel):
    lens: str
    as_user: Optional[str] = None
    team: Optional[str] = None
    label: str
    preview: bool = False


class LensesOut(BaseModel):
    username: str
    name: str
    is_admin: bool
    lenses: list[LensOut]
    previews: list[LensOut] = Field(default_factory=list)


class PersonOut(BaseModel):
    name: str
    role: str = ""
    team: str = ""


class StageOut(BaseModel):
    index: int
    name: str
    short: str
    team: str = ""
    owner: Optional[str] = None          # username, "__project_pm__" or None
    in_scope: bool = True
    workers: list[str] = Field(default_factory=list)


class StageTotalOut(BaseModel):
    total: int = 0
    delayed: int = 0
    waiting: int = 0
    hold: int = 0


class ProjectOut(BaseModel):
    code: str
    title: str = ""
    client: str = ""
    pm: Optional[str] = None
    hybrid_pm: Optional[str] = None
    due_date: Optional[str] = None
    project_type: str = ""
    project_group: str = ""
    project_status: str = ""
    total: Optional[int] = None          # aggregates over the whole project (not sent to operators)
    done: Optional[int] = None
    delayed: Optional[int] = None
    by_stage: dict[str, int] = Field(default_factory=dict)


class ChapterOut(BaseModel):
    id: Optional[int] = None
    project: str
    chapter: str
    title: str = ""
    client: str = ""
    pm: Optional[str] = None
    hybrid_pm: Optional[str] = None
    stage_index: int                     # == len(stages) when completed
    status: str                          # In progress | Delayed | Hold | Waiting | Completed
    assignee: Optional[str] = None
    delay_days: int = 0
    planned_start: Optional[str] = None
    planned_end: Optional[str] = None
    received: Optional[str] = None
    mss_pages: int = 0
    priority: str = ""
    department: str = ""
    project_type: str = ""
    project_group: str = ""
    project_status: str = ""
    workflow: str = ""
    track: str = "manuscript"   # manuscript | art | design | sample | …
    trial: bool = False         # on a trial project (sample job before award)
    history: list[Optional[str]] = Field(default_factory=list)   # per stage: username, "" (done, name hidden), None (not done)
    ends: dict[str, str] = Field(default_factory=dict)            # stage index -> actual end date


class OverviewOut(BaseModel):
    lens: LensOut
    viewer: str
    today: str
    stages: list[StageOut]
    stage_totals: Optional[list[StageTotalOut]] = None             # company-wide counts (manager / owner views)
    stage_completions: Optional[dict[str, dict[str, int]]] = None  # stage index -> {date: steps finished} (manager / owner)
    projects: list[ProjectOut]
    chapters: list[ChapterOut]
    people: dict[str, PersonOut]
    scope_people: list[str]


class StageSummaryOut(BaseModel):
    index: int
    name: str
    chapters: int
    mss_pages: int


class ScheduleProjectOut(BaseModel):
    code: str
    title: str = ""
    client: str = ""
    workflows: list[str] = Field(default_factory=list)


class ScheduleOptionsOut(BaseModel):
    clients: list[str]
    project_types: list[str]
    project_groups: list[str]
    project_statuses: list[str]
    stages: list[str]
    priorities: list[str]
    departments: list[str]
    workflows: list[str] = Field(default_factory=list)
    tracks: list[str] = Field(default_factory=list)   # tracks present (manuscript, art, design, sample)
    has_trial: bool = False                            # any trial project
    # for the cascading form: client / project -> workflow -> stage -> team
    projects: list[ScheduleProjectOut] = Field(default_factory=list)
    workflow_stages: dict[str, list[str]] = Field(default_factory=dict)
    stage_teams: dict[str, list[str]] = Field(default_factory=dict)


class SchedulesOut(BaseModel):
    today: str
    total: int
    total_mss_pages: int
    page: int
    page_size: int
    summary: list[StageSummaryOut]
    options: ScheduleOptionsOut
    stages: list[StageOut]
    rows: list[ChapterOut]
    people: dict[str, PersonOut]

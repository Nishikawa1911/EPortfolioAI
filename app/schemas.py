# schemas.py - сұраныс модельдері (pydantic). Өрістер 1-нұсқамен бірдей.
from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel


def to_dict(model: BaseModel) -> dict:
    return model.model_dump() if hasattr(model, "model_dump") else model.dict()


class RegisterIn(BaseModel):
    full_name: str
    email: str
    password: str
    group_name: str = ""


class LoginIn(BaseModel):
    email: str
    password: str


class ReviewIn(BaseModel):
    action: str  # confirm (мақұлдау) | revise (түзетуге қайтару) | reject (қабылдамау)
    score: Optional[float] = None
    comment: str = ""


class WeightsIn(BaseModel):
    science: float
    olympiad: float
    project: float
    social: float


class PracticeProfileIn(BaseModel):
    specialty: str = ""
    faculty: str = ""
    department: str = ""
    course: str = ""
    grp: str = ""
    semester: str = ""
    uni_supervisor: str = ""
    inst_id: int = 2
    org_name: str = ""
    org_kind: str = ""
    org_kind_full: str = ""
    org_head: str = ""
    org_supervisor: str = ""
    city: str = "Ақтөбе"
    start_date: str = ""
    end_date: str = ""
    intro_text: str = ""
    sec_history: str = ""
    sec_directions: str = ""
    sec_structure: str = ""
    sec_staff: str = ""
    main_sections: str = "[]"
    diary_part1: str = ""
    diary_part2: str = ""
    diary_part3: str = ""
    characteristic_text: str = ""
    dean: str = ""                   # 6-этап: 2-құжаттағы факультет деканы


class DiaryEntryIn(BaseModel):
    work_date: str
    entry_text: Optional[str] = None
    checked: Optional[bool] = None
    teacher_comment: Optional[str] = None
    student_id: Optional[int] = None  # тек оқытушы / әкімші үшін


class DocStatusIn(BaseModel):
    doc_no: int
    status: str = "draft"
    teacher_comment: str = ""
    student_id: Optional[int] = None  # тек оқытушы / әкімші үшін


class ValidationReviewIn(BaseModel):
    status: str  # agreed | disputed
    comment: str = ""
    score: Optional[float] = None  # оқытушы түзеткен сәйкестік көрсеткіші (0-100), міндетті емес


class AdminUserCreateIn(BaseModel):
    full_name: str
    email: str
    password: str
    role: str = "student"
    group_name: str = ""


class AdminUserUpdateIn(BaseModel):
    full_name: Optional[str] = None
    role: Optional[str] = None
    group_name: Optional[str] = None
    is_active: Optional[bool] = None
    password: Optional[str] = None
    email: Optional[str] = None      # 5-этап


class AssignmentsIn(BaseModel):
    student_ids: List[int]


class AiParamsIn(BaseModel):
    level_multipliers: Dict[str, float]
    bonus_step: float
    bonus_max: float


class SystemParamsIn(BaseModel):   # 5-этап: Validator параметрлері (әкімші)
    validate_on_upload: Optional[bool] = None
    validator_max_runs: Optional[int] = None
    reset: bool = False            # True - әкімші баптауын өшіріп, .env мәндеріне қайту


class PracticeTaskIn(BaseModel):    # 6-этап: практика тапсырмасы
    title: str
    description: str = ""
    due_date: str = ""
    student_id: Optional[int] = None  # тек оқытушы / әкімші үшін


class PracticeTaskUpdateIn(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    due_date: Optional[str] = None
    status: Optional[str] = None
    student_report: Optional[str] = None
    teacher_comment: Optional[str] = None

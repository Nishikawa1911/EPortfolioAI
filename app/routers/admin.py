# routers/admin.py - әкімші API (тек әкімші): салмақтар, пайдаланушылар, статистика, журнал, параметрлер
from fastapi import APIRouter, Depends

from ..constants import CATEGORY_NAMES
from ..database import connection
from ..deps import require_role
from ..schemas import AdminUserCreateIn, AdminUserUpdateIn, AiParamsIn, AssignmentsIn, SystemParamsIn, WeightsIn, to_dict
from ..services import admin_service
from ..state import get_evaluator

router = APIRouter(tags=["admin"])


@router.get("/api/admin/weights")
def get_weights(user: dict = Depends(require_role("admin"))):
    return {"weights": get_evaluator().category_weights, "names": CATEGORY_NAMES}


@router.put("/api/admin/weights")
def put_weights(data: WeightsIn, user: dict = Depends(require_role("admin"))):
    with connection() as conn:
        weights = admin_service.apply_weights(conn, get_evaluator(), to_dict(data), user["id"])
    return {"status": "ok", "weights": weights}


# ---------------- 4-этап: әкімші панелі ----------------
@router.get("/api/admin/users")
def admin_users(role: str = "", q: str = "", user: dict = Depends(require_role("admin"))):
    with connection() as conn:
        return {"users": admin_service.list_users(conn, role, q)}


@router.post("/api/admin/users")
def admin_create_user(data: AdminUserCreateIn, user: dict = Depends(require_role("admin"))):
    with connection() as conn:
        return {"user": admin_service.create_user(conn, user["id"], data.full_name, data.email, data.password,
                                                  data.role, data.group_name)}


@router.put("/api/admin/users/{user_id}")
def admin_update_user(user_id: int, data: AdminUserUpdateIn, user: dict = Depends(require_role("admin"))):
    with connection() as conn:
        return {"user": admin_service.update_user(conn, user["id"], user_id, data.full_name, data.role,
                                                  data.group_name, data.is_active, data.password, data.email)}


@router.get("/api/admin/teachers/{teacher_id}/students")
def admin_get_assignments(teacher_id: int, user: dict = Depends(require_role("admin"))):
    with connection() as conn:
        return admin_service.get_assignments(conn, teacher_id)


@router.put("/api/admin/teachers/{teacher_id}/students")
def admin_set_assignments(teacher_id: int, data: AssignmentsIn, user: dict = Depends(require_role("admin"))):
    with connection() as conn:
        return admin_service.set_assignments(conn, user["id"], teacher_id, data.student_ids)


@router.get("/api/admin/stats")
def admin_stats(user: dict = Depends(require_role("admin"))):
    with connection() as conn:
        return admin_service.system_stats(conn)


@router.get("/api/admin/logs")
def admin_logs(lines: int = 200, level: str = "", q: str = "", user: dict = Depends(require_role("admin"))):
    return admin_service.read_logs(lines, level, q)


@router.get("/api/admin/ai-settings")
def admin_ai_settings(user: dict = Depends(require_role("admin"))):
    return admin_service.ai_settings_view(get_evaluator())


@router.put("/api/admin/ai-settings")
def admin_put_ai_settings(data: AiParamsIn, user: dict = Depends(require_role("admin"))):
    with connection() as conn:
        admin_service.apply_ai_params(conn, get_evaluator(), to_dict(data), user["id"])
    return {"status": "ok", **admin_service.ai_settings_view(get_evaluator())}


# ---------------- 5-этап: баптау тарихы және жүйе параметрлері ----------------
@router.get("/api/admin/settings/history")
def admin_settings_history(key: str = "", limit: int = 100, user: dict = Depends(require_role("admin"))):
    with connection() as conn:
        return {"history": admin_service.settings_history(conn, key, limit)}


@router.get("/api/admin/system-params")
def admin_system_params(user: dict = Depends(require_role("admin"))):
    from ..database import load_system_params
    with connection() as conn:
        return {"params": load_system_params(conn)}


@router.put("/api/admin/system-params")
def admin_put_system_params(data: SystemParamsIn, user: dict = Depends(require_role("admin"))):
    with connection() as conn:
        if data.reset:
            return {"status": "ok", "params": admin_service.reset_system_params(conn, user["id"])}
        return {"status": "ok", "params": admin_service.apply_system_params(conn, to_dict(data), user["id"])}

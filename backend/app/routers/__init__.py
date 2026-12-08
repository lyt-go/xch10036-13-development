"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。

工作流路由含 /api/workflow/... 固定前缀，必须排在通用资源路由 /api/{module}
之前注册，否则 /api/workflow/pending 会被动态路径当成 {module}/{entry_id} 截走。
"""
from __future__ import annotations

from app.routers import resource, cross_ref
from app.workflow import router as workflow

ROUTERS = [workflow, resource, cross_ref]

"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import promise_follow, resource

# 承诺跟进是固定路径，必须排在带 /api/{module} 动态段的资源路由之前。
ROUTERS = [promise_follow, resource]

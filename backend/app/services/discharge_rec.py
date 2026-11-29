"""__NAME__领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class DischargeRecService(BaseModuleService):
    MODULE = "discharge_rec"
    ENTITY = "排放档案"
    OPERATION_TERM = "登记排放"
    LIST_FIELDS = ["排放时段", "时段标签", "保护区", "排放总量", "浓度均值", "超标时长", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["排放时段", "排放总量", "浓度均值"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"登记排放": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = []

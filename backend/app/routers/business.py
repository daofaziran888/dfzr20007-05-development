"""业务API路由：跨模块流程、预警检测、超标判定等核心业务接口。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.business_engine import (
    all_slot_balances,
    apply_discharge_quota,
    auto_create_alert_event,
    auto_create_eco_restore_from_rectify,
    auto_create_rectify_from_public_report,
    auto_create_rectify_order_from_discharge,
    auto_create_restore_check,
    check_discharge_exceedance,
    check_rectify_deadline,
    check_station_maintenance_overdue,
    check_water_quality_threshold,
    confirm_quota_zeroing,
    create_justice_case_from_patrol,
    create_pollution_source_from_patrol,
    create_sample_point_for_water_body,
    cross_module_dashboard,
    discharge_quota_detail,
    get_algae_trend_for_water_body,
    get_quota_receipt,
    get_station_context_for_water_quality,
    link_restore_check_to_water_quality,
    link_sediment_to_eco_restore,
    list_quota_receipts,
    modules_for_persona,
    persona_for_module,
    quota_slot_caps,
    request_quota_cancel,
    slot_balance,
    start_discharge,
)
from app.store import store

router = APIRouter(prefix="/api/biz", tags=["业务引擎"])


class QuotaActionPayload(BaseModel):
    """额度操作的执行人：值班员核准、现场岗归零确认。"""
    operator: str | None = None

# ============================================================
# 仪表板
# ============================================================


@router.get("/dashboard")
def biz_dashboard() -> dict[str, Any]:
    """跨模块业务数据仪表板。"""
    return cross_module_dashboard()


# ============================================================
# 角色操作准入
# ============================================================


@router.get("/persona/{module_key}")
def module_persona(module_key: str) -> dict[str, Any]:
    """查询模块所属角色。"""
    persona = persona_for_module(module_key)
    if persona is None:
        raise HTTPException(status_code=404, detail=f"未找到模块{module_key}的角色归属")
    return {"module": module_key, "persona": persona, "modules": sorted(modules_for_persona(persona))}


# ============================================================
# 流程1：水质检测 → 预警规则交叉校验
# ============================================================


@router.post("/check-quality-threshold/{quality_id}")
def check_quality_threshold(quality_id: int) -> dict[str, Any]:
    """对指定水质检测记录运行全部预警规则，返回触发情况。

    交叉模块：水质检测 × 预警规则 → 预警事件
    """
    quality_entry = store.find("water_quality", quality_id)
    if quality_entry is None:
        raise HTTPException(status_code=404, detail=f"水质检测记录{quality_id}不存在")

    alert_rules = store.rows("alert_rule")
    triggered = check_water_quality_threshold(quality_entry, alert_rules)

    events_created = []
    for rule in triggered:
        event = auto_create_alert_event(quality_entry, rule)
        events_created.append(event)

    return {
        "quality_id": quality_id,
        "rules_checked": len(alert_rules),
        "triggered_count": len(triggered),
        "triggered_rules": triggered,
        "events_created": events_created,
    }


# ============================================================
# 流程2：排放记录 → 超标判定 → 督办整改
# ============================================================


@router.post("/check-discharge-exceed/{discharge_id}")
def check_discharge_exceed(discharge_id: int) -> dict[str, Any]:
    """检测排放记录是否超标，超标则自动发起督办。

    交叉模块：排放记录 → 督办整改
    """
    discharge_entry = store.find("discharge_rec", discharge_id)
    if discharge_entry is None:
        raise HTTPException(status_code=404, detail=f"排放记录{discharge_id}不存在")

    exceeded = check_discharge_exceedance(discharge_entry)
    result = {
        "discharge_id": discharge_id,
        "exceeded": exceeded,
    }

    if exceeded:
        order = auto_create_rectify_order_from_discharge(discharge_entry)
        result["rectify_order_created"] = order

    return result


# ============================================================
# 流程3：巡河记录 → 排污溯源 / 执法案件
# ============================================================


@router.post("/process-patrol-finding/{patrol_id}")
def process_patrol_finding(patrol_id: int) -> dict[str, Any]:
    """处理巡河记录发现的问题，可能创建排污溯源或执法案件。

    交叉模块：巡河记录 → 排污溯源 | 执法案件
    """
    patrol_entry = store.find("river_patrol", patrol_id)
    if patrol_entry is None:
        raise HTTPException(status_code=404, detail=f"巡河记录{patrol_id}不存在")

    result = {"patrol_id": patrol_id, "finding": patrol_entry.get("发现问题", "")}

    # 创建排污溯源
    src = create_pollution_source_from_patrol(patrol_entry)
    if src:
        result["pollution_src_created"] = src

    # 创建执法案件
    case = create_justice_case_from_patrol(patrol_entry)
    if case:
        result["justice_case_created"] = case

    if not result.get("pollution_src_created") and not result.get("justice_case_created"):
        result["action"] = "no_action_needed"
        result["message"] = "巡河发现问题不严重，无需创建污染源或执法案件"

    return result


# ============================================================
# 流程4：督办整改 → 生态修复
# ============================================================


@router.post("/trigger-eco-restore/{rectify_id}")
def trigger_eco_restore(rectify_id: int) -> dict[str, Any]:
    """根据督办单内容判断是否需要生态修复，自动创建修复项目。

    交叉模块：督办整改 → 生态修复
    """
    rectify_entry = store.find("rectify_order", rectify_id)
    if rectify_entry is None:
        raise HTTPException(status_code=404, detail=f"督办单{rectify_id}不存在")

    deadline_info = check_rectify_deadline(rectify_entry)
    result = {
        "rectify_id": rectify_id,
        "deadline": deadline_info,
    }

    restore = auto_create_eco_restore_from_rectify(rectify_entry)
    if restore:
        result["eco_restore_created"] = restore
    else:
        result["eco_restore_created"] = None
        result["message"] = "督办内容不涉及生态问题，无需创建生态修复项目"

    return result


# ============================================================
# 流程5：生态修复 → 修复验收
# ============================================================


@router.post("/trigger-restore-check/{restore_id}")
def trigger_restore_check(restore_id: int) -> dict[str, Any]:
    """生态修复完成后自动创建验收报告及水质复测。

    交叉模块：生态修复 → 修复验收 → 水质复测
    """
    restore_entry = store.find("eco_restore", restore_id)
    if restore_entry is None:
        raise HTTPException(status_code=404, detail=f"修复项目{restore_id}不存在")

    result = {"restore_id": restore_id}

    check = auto_create_restore_check(restore_entry)
    if check:
        result["restore_check_created"] = check
        # 关联水质复测
        wq = link_restore_check_to_water_quality(check)
        if wq:
            result["water_quality_retest_created"] = wq
    else:
        result["message"] = "修复项目未完成，暂不生成验收"

    return result


# ============================================================
# 流程6：水体登记 → 采样布点 → 水质检测
# ============================================================


@router.post("/create-sample-point/{water_body_id}")
def create_sample_point(water_body_id: int) -> dict[str, Any]:
    """为已确认水体自动创建采样点。

    交叉模块：水体登记 → 采样布点
    """
    wb_entry = store.find("water_body", water_body_id)
    if wb_entry is None:
        raise HTTPException(status_code=404, detail=f"水体{water_body_id}不存在")

    sp = create_sample_point_for_water_body(wb_entry)
    if sp:
        return {"water_body_id": water_body_id, "sample_point_created": sp}
    else:
        return {
            "water_body_id": water_body_id,
            "sample_point_created": None,
            "message": "水体状态未确认，无法创建采样点",
        }


# ============================================================
# 流程7：监测站点 → 水质检测关联
# ============================================================


@router.get("/station-context/{station_name}")
def station_context(station_name: str) -> dict[str, Any]:
    """查询监测站点信息，供水质检测参考。

    交叉模块：监测站点 → 水质检测
    """
    context = get_station_context_for_water_quality(station_name)
    if context is None:
        raise HTTPException(status_code=404, detail=f"监测站点{station_name}不存在")
    return context


@router.get("/station-maintenance-overdue")
def station_maintenance_overdue() -> dict[str, Any]:
    """检查监测站点运维超期情况。"""
    overdue = check_station_maintenance_overdue()
    return {"overdue_stations": overdue, "total_overdue": len(overdue)}


# ============================================================
# 流程8：藻华防控 → 水质趋势
# ============================================================


@router.get("/algae-trend/{water_name}")
def algae_trend(water_name: str) -> dict[str, Any]:
    """获取指定水域的藻华防控趋势。

    交叉模块：藻华防控 → 水质检测
    """
    return get_algae_trend_for_water_body(water_name)


# ============================================================
# 流程9：底泥治理 → 生态修复
# ============================================================


@router.post("/link-sediment-restore/{sediment_id}")
def link_sediment_restore(sediment_id: int) -> dict[str, Any]:
    """底泥治理项目关联生态修复计划。

    交叉模块：底泥治理 → 生态修复
    """
    sediment_entry = store.find("sediment", sediment_id)
    if sediment_entry is None:
        raise HTTPException(status_code=404, detail=f"底泥治理项目{sediment_id}不存在")

    restore = link_sediment_to_eco_restore(sediment_entry)
    if restore:
        return {"sediment_id": sediment_id, "eco_restore_created": restore}
    else:
        return {
            "sediment_id": sediment_id,
            "eco_restore_created": None,
            "message": "底泥治理项目未确认，无法关联生态修复",
        }


# ============================================================
# 流程10：公众举报 → 督办整改
# ============================================================


@router.post("/process-public-report/{report_id}")
def process_public_report(report_id: int) -> dict[str, Any]:
    """公众举报受理后自动发起督办整改。

    交叉模块：公众举报 → 督办整改
    """
    report_entry = store.find("public_report", report_id)
    if report_entry is None:
        raise HTTPException(status_code=404, detail=f"举报记录{report_id}不存在")

    result = {"report_id": report_id}
    order = auto_create_rectify_from_public_report(report_entry)
    if order:
        result["rectify_order_created"] = order
    else:
        result["rectify_order_created"] = None
        result["message"] = "举报尚未受理，无法发起督办"

    return result


# ============================================================
# 流程11：湿地保护区 分时段排放额度（总量上限 + 额度回执）
# ============================================================


@router.get("/quota-caps")
def quota_caps() -> dict[str, Any]:
    """湿地保护区分时段总量上限配置。"""
    return {"caps": quota_slot_caps()}


@router.get("/quota-ledger")
def quota_ledger() -> dict[str, Any]:
    """湿地工作台余额：全部保护区×时段的占用、待释放与余额。"""
    return {"slots": all_slot_balances()}


@router.get("/quota-balance/{zone}/{slot}")
def quota_balance(zone: str, slot: str) -> dict[str, Any]:
    """按保护区和排放时段分别核算的合计占用与余额。"""
    return slot_balance(zone, slot)


@router.get("/quota-receipts")
def quota_receipts(status: str | None = None) -> dict[str, Any]:
    """额度回执清单，可按状态过滤（如只查有效回执）。"""
    receipts = list_quota_receipts(status)
    return {"receipts": receipts, "total": len(receipts)}


@router.get("/quota-receipt/{receipt_no}")
def quota_receipt(receipt_no: str) -> dict[str, Any]:
    """凭额度回执查询当时适用的保护等级和核定量。"""
    receipt = get_quota_receipt(receipt_no)
    if receipt is None:
        raise HTTPException(status_code=404, detail=f"额度回执{receipt_no}不存在")
    return receipt


@router.get("/discharge-quota/{discharge_id}")
def discharge_quota(discharge_id: int) -> dict[str, Any]:
    """排放详情：额度状态、回执、处理进度、时段余额与能否开工。"""
    detail = discharge_quota_detail(discharge_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"排放记录{discharge_id}不存在或已归档")
    return detail


@router.post("/discharge-quota/{discharge_id}/apply")
def discharge_quota_apply(
    discharge_id: int,
    payload: QuotaActionPayload | None = None,
) -> dict[str, Any]:
    """值班员核准排放额度并签发额度回执；余额不足则核准暂缓。"""
    approver = payload.operator if payload and payload.operator else "值班员"
    return apply_discharge_quota(discharge_id, approver=approver)


@router.post("/discharge-quota/{discharge_id}/cancel")
def discharge_quota_cancel(discharge_id: int) -> dict[str, Any]:
    """申请取消排放：回执转取消申请中，占用待归零确认后释放。"""
    return request_quota_cancel(discharge_id)


@router.post("/discharge-quota/{discharge_id}/zero-confirm")
def discharge_quota_zero_confirm(
    discharge_id: int,
    payload: QuotaActionPayload | None = None,
) -> dict[str, Any]:
    """现场岗归零确认：释放取消申请中的占用。"""
    confirmer = payload.operator if payload and payload.operator else "现场岗"
    return confirm_quota_zeroing(discharge_id, confirmer=confirmer)


@router.post("/discharge-quota/{discharge_id}/start")
def discharge_quota_start(discharge_id: int) -> dict[str, Any]:
    """尝试开工：排放记录凭有效额度回执放行。"""
    return start_discharge(discharge_id)


# ============================================================
# 督办整改期限检查
# ============================================================


@router.get("/check-rectify-deadline/{rectify_id}")
def check_rectify_deadline_api(rectify_id: int) -> dict[str, Any]:
    """检查指定督办单的整改期限。"""
    rectify_entry = store.find("rectify_order", rectify_id)
    if rectify_entry is None:
        raise HTTPException(status_code=404, detail=f"督办单{rectify_id}不存在")
    return {
        "rectify_id": rectify_id,
        "problem": rectify_entry.get("污染问题", ""),
        **check_rectify_deadline(rectify_entry),
    }
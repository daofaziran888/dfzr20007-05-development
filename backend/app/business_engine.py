"""水域生态治理调度平台 - 业务规则引擎

提供跨模块数据流转、业务规则判定、阈值校验、角色操作准入等核心业务能力。
所有跨模块流程在此统一管理，各领域服务通过此引擎完成联动。
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

# 使用延迟导入而非模块级导入，确保测试 reload 后引用最新数据
def _store():
    from app.store import store as _s
    return _s


# ============================================================
# 业务角色定义
# ============================================================

PERSONA_MODULES = {
    "环保专员": {
        "water_body", "alert_rule", "alert_event", "rectify_order",
        "restore_check", "river_patrol", "wetland", "justice_case", "public_report",
    },
    "检测员": {
        "sample_point", "water_quality", "pollution_src", "discharge_rec", "monitor_stn",
    },
    "治理队长": {
        "rectify_prog", "eco_restore", "algae_ctrl", "sediment",
    },
}


def persona_for_module(module_key: str) -> str | None:
    """返回模块对应的主要角色。"""
    for persona, modules in PERSONA_MODULES.items():
        if module_key in modules:
            return persona
    return None


def modules_for_persona(persona: str) -> set[str]:
    """返回角色可操作的模块集合。"""
    return PERSONA_MODULES.get(persona, set())


# ============================================================
# 预警规则引擎 - 水质超标检测
# ============================================================

def parse_numeric(value: Any) -> float | None:
    """将字符串或数字转为浮点数，转换失败返回 None。"""
    if value is None:
        return None
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


def check_water_quality_threshold(
    water_quality_entry: dict[str, Any],
    alert_rules: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """检测水质记录是否触发预警规则。

    交叉模块流程：水质检测 × 预警规则 → 预警事件
    对每条已确认的预警规则，逐一校验水质指标是否超标。
    返回触发的规则列表（含实际数值）。
    """
    triggered = []
    for rule in alert_rules:
        if rule.get("status") != "已确认":
            continue
        indicator = rule.get("指标名称", "")
        threshold_val = parse_numeric(rule.get("预警阈值"))
        if threshold_val is None:
            continue

        # 根据指标名称匹配水质中的字段
        indicator_map = {
            "pH值": "pH值",
            "溶解氧": "溶解氧",
            "氨氮浓度": "氨氮浓度",
            "藻类密度": "藻类密度",
        }
        field = indicator_map.get(indicator, indicator)
        actual_val = parse_numeric(water_quality_entry.get(field))
        if actual_val is None:
            continue

        # pH值特殊处理：正常范围 6-9，低于6或高于9视为异常
        if indicator == "pH值":
            if actual_val < threshold_val or actual_val > 9.0:
                triggered.append({
                    "rule_id": rule.get("id"),
                    "rule_indicator": indicator,
                    "threshold": threshold_val,
                    "actual_value": actual_val,
                    "trigger_level": rule.get("触发等级", "一般"),
                    "notify_target": rule.get("通知对象", ""),
                })
        elif indicator == "溶解氧":
            # 溶解氧：低于阈值视为异常（越低越差）
            if actual_val < threshold_val:
                triggered.append({
                    "rule_id": rule.get("id"),
                    "rule_indicator": indicator,
                    "threshold": threshold_val,
                    "actual_value": actual_val,
                    "trigger_level": rule.get("触发等级", "一般"),
                    "notify_target": rule.get("通知对象", ""),
                })
        else:
            # 其他指标：超过阈值触发（氨氮等越高越差）
            if actual_val > threshold_val:
                triggered.append({
                    "rule_id": rule.get("id"),
                    "rule_indicator": indicator,
                    "threshold": threshold_val,
                    "actual_value": actual_val,
                    "trigger_level": rule.get("触发等级", "一般"),
                    "notify_target": rule.get("通知对象", ""),
                })
    return triggered


def auto_create_alert_event(
    water_quality_entry: dict[str, Any],
    triggered_rule: dict[str, Any],
) -> dict[str, Any]:
    """根据水质超标自动生成预警事件。

    交叉模块流程：预警规则+水质检测 → 预警事件
    """
    rows = _store().rows("alert_event")
    event_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1

    event = {
        "id": event_id,
        "status": "草稿",
        "pending": True,
        "abnormal": True,
        "超标指标": triggered_rule["rule_indicator"],
        "实测数值": str(triggered_rule["actual_value"]),
        "所属水域": water_quality_entry.get("所属水域", water_quality_entry.get("水域名称", "未知")),
        "触发时刻": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "登记编号": f"ALER-{event_id:04d}",
        "负责人": water_quality_entry.get("负责人", "系统自动"),
        "生效版本": "v1",
        "备注说明": (
            f"自动触发：{triggered_rule['rule_indicator']}实测"
            f"{triggered_rule['actual_value']}，超出阈值{triggered_rule['threshold']}，"
            f"触发等级{triggered_rule['trigger_level']}"
        ),
    }
    rows.append(event)
    return event


# ============================================================
# 排污溯源 - 排放超标判定
# ============================================================

def check_discharge_exceedance(
    discharge_entry: dict[str, Any],
    exceed_thresholds: dict[str, float] | None = None,
) -> bool:
    """判断排放记录是否超标。

    交叉模块流程：排放记录 → 督办整改
    """
    if exceed_thresholds is None:
        exceed_thresholds = {
            "排放总量": 100.0,
            "浓度均值": 50.0,
            "超标时长": 2.0,
        }
    exceed = False
    for field, threshold in exceed_thresholds.items():
        val = parse_numeric(discharge_entry.get(field))
        if val is not None and val > threshold:
            exceed = True
            break
    return exceed


def auto_create_rectify_order_from_discharge(
    discharge_entry: dict[str, Any],
) -> dict[str, Any] | None:
    """排放超标时自动发起督办整改。

    交叉模块流程：排放记录超标 → 督办整改
    """
    if not check_discharge_exceedance(discharge_entry):
        return None

    rows = _store().rows("rectify_order")
    order_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1

    order = {
        "id": order_id,
        "status": "草稿",
        "pending": True,
        "abnormal": True,
        "污染问题": f"排放超标：总量{discharge_entry.get('排放总量', 'N/A')}，"
                   f"浓度均值{discharge_entry.get('浓度均值', 'N/A')}",
        "责任单位": discharge_entry.get("责任单位", "待确认"),
        "整改期限": (datetime.now() + timedelta(days=15)).strftime("%Y-%m-%d"),
        "执法依据": "《水污染防治法》第十条",
        "登记编号": f"RECT-{order_id:04d}",
        "负责人": discharge_entry.get("负责人", ""),
        "生效版本": "v1",
        "备注说明": f"由排放记录{discharge_entry.get('id')}超标自动发起",
        "_source_discharge_id": discharge_entry.get("id"),
    }
    rows.append(order)
    return order


# ============================================================
# 湿地保护区 分时段排放额度（总量上限 + 额度回执）
# ============================================================
#
# 业务背景：排放记录原本只有单笔超标判定，缺少湿地保护区分时段的
# 累计管控。这里按（保护区, 时段标签）配置总量上限，值班员为排放
# 时段核准排放额度并签发额度回执；已申请取消但现场岗尚未归零确认
# 的占用仍计入合计，直到归零确认后才释放。单笔超标判定不受影响。

# 分时段总量上限配置：(保护区, 时段标签) -> 时段上限（吨）
WETLAND_SLOT_CAPS: dict[tuple[str, str], float] = {
    ("洞庭湖国际重要湿地", "下午"): 10.0,
}

# 回执状态流转：有效 -> 取消申请中 -> 已归零
QUOTA_RECEIPT_ACTIVE = "有效"
QUOTA_RECEIPT_CANCELLING = "取消申请中"
QUOTA_RECEIPT_ZEROED = "已归零"

# 占用口径：有效与取消申请中（未归零释放）都计入合计占用
_OCCUPIED_STATES = (QUOTA_RECEIPT_ACTIVE, QUOTA_RECEIPT_CANCELLING)

# 额度回执台账（示例数据与 seed.py 中排放记录 5/6 对应：
# 下午时段上限10吨，已占用4吨+3吨，其中3吨取消申请中、现场岗归零确认迟到）
QUOTA_RECEIPTS: list[dict[str, Any]] = [
    {
        "回执编号": "QR-0001",
        "discharge_id": 5,
        "保护区": "洞庭湖国际重要湿地",
        "时段标签": "下午",
        "排放时段": "2026-11-28 14:00-18:00",
        "核定量": 4.0,
        "时段上限": 10.0,
        "保护等级": "国家级",
        "核准人": "值班员-王五",
        "核准时刻": "2026-11-28 13:30:00",
        "状态": QUOTA_RECEIPT_ACTIVE,
        "归零确认人": None,
        "归零时刻": None,
    },
    {
        "回执编号": "QR-0002",
        "discharge_id": 6,
        "保护区": "洞庭湖国际重要湿地",
        "时段标签": "下午",
        "排放时段": "2026-11-28 14:00-18:00",
        "核定量": 3.0,
        "时段上限": 10.0,
        "保护等级": "国家级",
        "核准人": "值班员-王五",
        "核准时刻": "2026-11-28 13:35:00",
        "状态": QUOTA_RECEIPT_CANCELLING,
        "归零确认人": None,
        "归零时刻": None,
    },
]


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def quota_slot_caps() -> list[dict[str, Any]]:
    """全部湿地保护区分时段总量上限配置。"""
    return [
        {"保护区": zone, "时段标签": slot, "时段上限": cap}
        for (zone, slot), cap in sorted(WETLAND_SLOT_CAPS.items())
    ]


def _slot_receipts(zone: str, slot: str) -> list[dict[str, Any]]:
    return [
        receipt for receipt in QUOTA_RECEIPTS
        if receipt.get("保护区") == zone and receipt.get("时段标签") == slot
    ]


def slot_balance(zone: str, slot: str) -> dict[str, Any]:
    """按（保护区, 排放时段）分别核算的合计占用与余额。

    已申请取消但现场岗未归零确认的占用仍计入合计，直到归零才释放。
    """
    cap = WETLAND_SLOT_CAPS.get((zone, slot))
    receipts = _slot_receipts(zone, slot)
    occupied = sum(
        float(receipt.get("核定量", 0))
        for receipt in receipts
        if receipt.get("状态") in _OCCUPIED_STATES
    )
    pending_release = sum(
        float(receipt.get("核定量", 0))
        for receipt in receipts
        if receipt.get("状态") == QUOTA_RECEIPT_CANCELLING
    )
    remaining = cap - occupied if cap is not None else None
    return {
        "保护区": zone,
        "时段标签": slot,
        "时段上限": cap,
        "已占用": round(occupied, 3),
        "待释放占用": round(pending_release, 3),
        "余额": round(remaining, 3) if remaining is not None else None,
        "下一笔可核准": round(max(remaining, 0.0), 3) if remaining is not None else None,
        "回执数": len(receipts),
    }


def all_slot_balances() -> list[dict[str, Any]]:
    """湿地工作台余额：全部保护区×时段（含只有回执未配上限的时段）。"""
    slots = set(WETLAND_SLOT_CAPS) | {
        (str(receipt.get("保护区")), str(receipt.get("时段标签")))
        for receipt in QUOTA_RECEIPTS
    }
    return [slot_balance(zone, slot) for (zone, slot) in sorted(slots)]


def _next_receipt_no() -> str:
    seq = 0
    for receipt in QUOTA_RECEIPTS:
        no = str(receipt.get("回执编号", ""))
        if no.startswith("QR-") and no[3:].isdigit():
            seq = max(seq, int(no[3:]))
    return f"QR-{seq + 1:04d}"


def _wetland_protection_level(zone: str) -> str:
    """核准时刻从湿地档案读取保护等级，快照进回执备查。"""
    for row in _store().rows("wetland"):
        if row.get("湿地名称") == zone:
            return str(row.get("保护等级", ""))
    return ""


def _record_progress(entry: dict[str, Any], step: str, detail: str) -> None:
    """在排放记录上追加处理进度，未释放占用的进度可在此查到。"""
    progress = entry.setdefault("_处理进度", [])
    progress.append({"时刻": _now(), "环节": step, "说明": detail})


def find_receipt_for_discharge(discharge_id: int) -> dict[str, Any] | None:
    """查排放记录当前关联的额度回执。"""
    for receipt in QUOTA_RECEIPTS:
        if receipt.get("discharge_id") == discharge_id:
            return receipt
    return None


def get_quota_receipt(receipt_no: str) -> dict[str, Any] | None:
    """凭额度回执编号查询：已完成排放可查到当时适用的保护等级和核定量。"""
    for receipt in QUOTA_RECEIPTS:
        if receipt.get("回执编号") == receipt_no:
            return receipt
    return None


def list_quota_receipts(status: str | None = None) -> list[dict[str, Any]]:
    """回执清单，可按状态过滤（如只查有效回执）。"""
    receipts = list(QUOTA_RECEIPTS)
    if status:
        receipts = [r for r in receipts if r.get("状态") == status]
    return receipts


def apply_discharge_quota(discharge_id: int, approver: str = "值班员") -> dict[str, Any]:
    """值班员为排放时段核准排放额度，签发额度回执。

    规则：同一（保护区, 时段）内，合计占用（含取消申请中未归零部分）
    加上本笔申请量不能超过分时段总量上限；余额不足则核准暂缓，
    并在该笔记录上留下处理进度。
    """
    entry = _store().find("discharge_rec", discharge_id)
    if entry is None:
        return {"ok": False, "message": f"排放记录{discharge_id}不存在或已归档",
                "receipt": None, "balance": None}

    zone = str(entry.get("保护区") or "").strip()
    slot = str(entry.get("时段标签") or "").strip()
    if not zone or not slot:
        return {"ok": False,
                "message": "该记录未关联湿地保护区和时段标签，不适用分时额度核准",
                "receipt": None, "balance": None}
    if (zone, slot) not in WETLAND_SLOT_CAPS:
        return {"ok": False,
                "message": f"{zone}{slot}时段未配置总量上限，无法核准",
                "receipt": None, "balance": slot_balance(zone, slot)}

    existing = find_receipt_for_discharge(discharge_id)
    if existing is not None and existing.get("状态") == QUOTA_RECEIPT_ACTIVE:
        return {"ok": True,
                "message": f"已核准，回执{existing['回执编号']}仍然有效",
                "receipt": existing, "balance": slot_balance(zone, slot)}
    if existing is not None and existing.get("状态") == QUOTA_RECEIPT_CANCELLING:
        return {"ok": False,
                "message": "取消申请待现场岗归零确认，占用释放后才能重新核准",
                "receipt": existing, "balance": slot_balance(zone, slot)}

    amount = parse_numeric(entry.get("排放总量"))
    if amount is None or amount <= 0:
        return {"ok": False, "message": "排放总量缺失或不合法，无法核准额度",
                "receipt": None, "balance": slot_balance(zone, slot)}

    balance = slot_balance(zone, slot)
    if balance["已占用"] + amount > float(balance["时段上限"]):
        entry["_额度状态"] = "核准暂缓"
        _record_progress(
            entry, "额度核准",
            f"{approver}核准暂缓：{zone}{slot}时段上限{balance['时段上限']}吨，"
            f"已占用{balance['已占用']}吨（含待释放{balance['待释放占用']}吨），"
            f"余额{balance['余额']}吨，本笔申请{amount}吨",
        )
        return {"ok": False,
                "message": (
                    f"时段余额不足，核准暂缓：上限{balance['时段上限']}吨，"
                    f"已占用{balance['已占用']}吨（含待释放{balance['待释放占用']}吨），"
                    f"余额{balance['余额']}吨，申请{amount}吨"
                ),
                "receipt": None, "balance": slot_balance(zone, slot)}

    receipt = {
        "回执编号": _next_receipt_no(),
        "discharge_id": discharge_id,
        "保护区": zone,
        "时段标签": slot,
        "排放时段": entry.get("排放时段", ""),
        "核定量": amount,
        "时段上限": balance["时段上限"],
        "保护等级": _wetland_protection_level(zone),
        "核准人": approver,
        "核准时刻": _now(),
        "状态": QUOTA_RECEIPT_ACTIVE,
        "归零确认人": None,
        "归零时刻": None,
    }
    QUOTA_RECEIPTS.append(receipt)
    entry["_额度回执"] = receipt["回执编号"]
    entry["_额度状态"] = "已核准"
    _record_progress(
        entry, "额度核准",
        f"{approver}核准{zone}{slot}时段排放额度{amount}吨，"
        f"取得回执{receipt['回执编号']}",
    )
    return {"ok": True,
            "message": f"额度已核准，取得回执{receipt['回执编号']}",
            "receipt": receipt, "balance": slot_balance(zone, slot)}


def request_quota_cancel(discharge_id: int) -> dict[str, Any]:
    """申请取消排放：回执转取消申请中，占用待现场岗归零确认后释放。"""
    entry = _store().find("discharge_rec", discharge_id)
    if entry is None:
        return {"ok": False, "message": f"排放记录{discharge_id}不存在或已归档",
                "receipt": None}
    receipt = find_receipt_for_discharge(discharge_id)
    if receipt is None:
        return {"ok": False, "message": "该记录没有额度回执，无需取消", "receipt": None}
    if receipt.get("状态") == QUOTA_RECEIPT_ZEROED:
        return {"ok": False, "message": "占用已归零释放，无需取消", "receipt": receipt}
    if receipt.get("状态") == QUOTA_RECEIPT_CANCELLING:
        return {"ok": True, "message": "取消申请已在处理中，待现场岗归零确认",
                "receipt": receipt}
    receipt["状态"] = QUOTA_RECEIPT_CANCELLING
    entry["_额度状态"] = "取消申请中"
    _record_progress(entry, "取消申请", "已申请取消排放，等待现场岗归零确认，占用暂未释放")
    return {"ok": True,
            "message": f"已申请取消，回执{receipt['回执编号']}待现场岗归零确认",
            "receipt": receipt}


def confirm_quota_zeroing(discharge_id: int, confirmer: str = "现场岗") -> dict[str, Any]:
    """现场岗归零确认：释放取消申请中的占用，合计占用随即核减。"""
    entry = _store().find("discharge_rec", discharge_id)
    if entry is None:
        return {"ok": False, "message": f"排放记录{discharge_id}不存在或已归档",
                "receipt": None}
    receipt = find_receipt_for_discharge(discharge_id)
    if receipt is None:
        return {"ok": False, "message": "该记录没有额度回执", "receipt": None}
    if receipt.get("状态") == QUOTA_RECEIPT_ZEROED:
        return {"ok": True, "message": "已归零，无需重复确认", "receipt": receipt,
                "balance": slot_balance(str(receipt.get("保护区")), str(receipt.get("时段标签")))}
    if receipt.get("状态") != QUOTA_RECEIPT_CANCELLING:
        return {"ok": False, "message": "该回执未申请取消，不能归零确认", "receipt": receipt}
    receipt["状态"] = QUOTA_RECEIPT_ZEROED
    receipt["归零确认人"] = confirmer
    receipt["归零时刻"] = _now()
    entry["_额度状态"] = "已归零释放"
    _record_progress(
        entry, "归零确认",
        f"{confirmer}确认现场排放归零，回执{receipt['回执编号']}占用已释放",
    )
    return {"ok": True,
            "message": f"{confirmer}已确认归零，回执{receipt['回执编号']}占用释放",
            "receipt": receipt,
            "balance": slot_balance(str(receipt.get("保护区")), str(receipt.get("时段标签")))}


def can_start_discharge(discharge_id: int) -> tuple[bool, str]:
    """排放记录凭额度回执判断能否开工。

    仍被授权执行的排放总量（全部有效回执核定量之和）不能超过时段上限。
    """
    entry = _store().find("discharge_rec", discharge_id)
    if entry is None:
        return False, f"排放记录{discharge_id}不存在或已归档"
    zone = str(entry.get("保护区") or "").strip()
    slot = str(entry.get("时段标签") or "").strip()
    if not zone or not slot:
        return True, "非湿地分时管控记录，无需额度回执"
    receipt = find_receipt_for_discharge(discharge_id)
    if receipt is None:
        return False, "无有效额度回执，不能开工"
    if receipt.get("状态") == QUOTA_RECEIPT_CANCELLING:
        return False, "回执已申请取消，待现场岗归零确认，不能开工"
    if receipt.get("状态") == QUOTA_RECEIPT_ZEROED:
        return False, "回执已归零释放，不能开工"
    cap = WETLAND_SLOT_CAPS.get((zone, slot))
    active_total = sum(
        float(r.get("核定量", 0))
        for r in _slot_receipts(zone, slot)
        if r.get("状态") == QUOTA_RECEIPT_ACTIVE
    )
    if cap is not None and active_total > cap:
        return False, f"时段授权总量{active_total}吨超过上限{cap}吨，暂停开工"
    return True, f"凭有效回执{receipt['回执编号']}可开工"


def start_discharge(discharge_id: int) -> dict[str, Any]:
    """尝试开工：凭有效额度回执放行，否则拒绝并在记录上留下进度。"""
    can_start, reason = can_start_discharge(discharge_id)
    entry = _store().find("discharge_rec", discharge_id)
    if not can_start:
        if entry is not None:
            _record_progress(entry, "尝试开工", f"开工被拒：{reason}")
        return {"ok": False, "message": reason,
                "receipt": find_receipt_for_discharge(discharge_id)}
    assert entry is not None
    entry["_开工状态"] = "已开工"
    _record_progress(entry, "开工", reason)
    return {"ok": True, "message": reason,
            "receipt": find_receipt_for_discharge(discharge_id)}


def discharge_quota_detail(discharge_id: int) -> dict[str, Any] | None:
    """排放详情页的额度视图：回执、处理进度、时段余额与能否开工。"""
    entry = _store().find("discharge_rec", discharge_id)
    if entry is None:
        return None
    zone = str(entry.get("保护区") or "").strip() or None
    slot = str(entry.get("时段标签") or "").strip() or None
    can_start, reason = can_start_discharge(discharge_id)
    return {
        "discharge_id": discharge_id,
        "登记编号": entry.get("登记编号"),
        "排放时段": entry.get("排放时段"),
        "保护区": zone,
        "时段标签": slot,
        "申请量": parse_numeric(entry.get("排放总量")),
        "额度状态": entry.get("_额度状态", "未申请"),
        "回执编号": entry.get("_额度回执"),
        "开工状态": entry.get("_开工状态", "未开工"),
        "receipt": find_receipt_for_discharge(discharge_id),
        "balance": slot_balance(zone, slot) if zone and slot else None,
        "can_start": can_start,
        "can_start_reason": reason,
        "处理进度": entry.get("_处理进度", []),
    }


# ============================================================
# 巡河记录 → 排污溯源/执法案件
# ============================================================

def create_pollution_source_from_patrol(
    patrol_entry: dict[str, Any],
) -> dict[str, Any] | None:
    """巡河发现问题时新建排污溯源记录。

    交叉模块流程：巡河记录 → 排污溯源
    """
    finding = patrol_entry.get("发现问题", "")
    if not finding or "正常" in finding:
        return None

    rows = _store().rows("pollution_src")
    src_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1

    src = {
        "id": src_id,
        "status": "草稿",
        "pending": True,
        "abnormal": True,
        "污染源名称": f"巡河发现-{patrol_entry.get('巡查河段', '未知河段')}",
        "排放口位置": patrol_entry.get("巡查河段", "未知"),
        "主要污染物": finding[:20],
        "排放规律": "间歇性排放",
        "登记编号": f"POLL-{src_id:04d}",
        "负责人": patrol_entry.get("负责人", ""),
        "生效版本": "v1",
        "备注说明": f"由巡河记录{patrol_entry.get('id')}发现",
        "_source_patrol_id": patrol_entry.get("id"),
    }
    rows.append(src)
    return src


def create_justice_case_from_patrol(
    patrol_entry: dict[str, Any],
) -> dict[str, Any] | None:
    """巡河发现严重问题时新建执法案件。

    交叉模块流程：巡河记录 → 执法案件
    """
    finding = patrol_entry.get("发现问题", "")
    if not finding or "违法" not in finding and "严重" not in finding:
        return None

    rows = _store().rows("justice_case")
    case_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1

    case = {
        "id": case_id,
        "status": "草稿",
        "pending": True,
        "abnormal": True,
        "案由描述": f"巡河发现:{finding[:40]}",
        "当事人": patrol_entry.get("当事人", "待确认"),
        "处罚依据": "《水污染防治法》",
        "处罚金额": 10.0,
        "登记编号": f"JUST-{case_id:04d}",
        "负责人": patrol_entry.get("负责人", ""),
        "生效版本": "v1",
        "备注说明": f"由巡河记录{patrol_entry.get('id')}发现问题",
        "_source_patrol_id": patrol_entry.get("id"),
    }
    rows.append(case)
    return case


# ============================================================
# 督办整改 → 整改进展/生态修复
# ============================================================

def check_rectify_deadline(rectify_order: dict[str, Any]) -> dict[str, Any]:
    """检查督办单整改期限。

    规则：已确认的督办单，若过期未完成整改，标记为超期。
    """
    deadline_str = rectify_order.get("整改期限", "")
    try:
        deadline = datetime.strptime(deadline_str, "%Y-%m-%d")
    except (ValueError, TypeError):
        return {"overdue": False, "days_remaining": None}

    days_remaining = (deadline - datetime.now()).days
    return {
        "overdue": days_remaining < 0,
        "days_remaining": days_remaining,
        "deadline": deadline_str,
    }


def auto_create_eco_restore_from_rectify(
    rectify_order: dict[str, Any],
) -> dict[str, Any] | None:
    """督办单涉及生态破坏时，触发生态修复项目。

    交叉模块流程：督办整改 → 生态修复
    """
    problem = rectify_order.get("污染问题", "")
    eco_keywords = ["生态", "植被", "水体", "栖息地", "湿地", "藻华", "底泥"]
    if not any(kw in problem for kw in eco_keywords):
        return None

    rows = _store().rows("eco_restore")
    restore_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1

    restore = {
        "id": restore_id,
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "修复水域": rectify_order.get("污染问题", "")[:20],
        "修复方案": f"对应督办{rectify_order.get('id')}的生态修复方案",
        "植被恢复": "沉水+挺水植物复合群落",
        "投放物种": "鲢鳙鱼苗500尾",
        "登记编号": f"ECO_-{restore_id:04d}",
        "负责人": rectify_order.get("负责人", ""),
        "生效版本": "v1",
        "备注说明": f"由督办单{rectify_order.get('id')}自动发起",
        "_source_rectify_id": rectify_order.get("id"),
    }
    rows.append(restore)
    return restore


# ============================================================
# 生态修复 → 修复验收
# ============================================================

def auto_create_restore_check(
    eco_restore_entry: dict[str, Any],
) -> dict[str, Any] | None:
    """生态修复项目完成后生成验收报告。

    交叉模块流程：生态修复 → 修复验收
    """
    if eco_restore_entry.get("status") != "已确认":
        return None

    rows = _store().rows("restore_check")
    check_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1

    check = {
        "id": check_id,
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "验收日期": datetime.now().strftime("%Y-%m-%d"),
        "水质复测": "待检测",
        "植被覆盖率": "0%",
        "生态评分": "0",
        "登记编号": f"REST-{check_id:04d}",
        "负责人": eco_restore_entry.get("负责人", ""),
        "生效版本": "v1",
        "备注说明": f"由修复项目{eco_restore_entry.get('id')}发起验收",
        "_source_eco_restore_id": eco_restore_entry.get("id"),
        "_restore_water": eco_restore_entry.get("修复水域", ""),
    }
    rows.append(check)
    return check


# ============================================================
# 修复验收 → 水质复测关联
# ============================================================

def link_restore_check_to_water_quality(
    restore_check_entry: dict[str, Any],
) -> dict[str, Any] | None:
    """为修复验收创建关联的水质复测记录。

    交叉模块流程：修复验收 → 水质检测
    """
    water_name = restore_check_entry.get("_restore_water", "") or \
        restore_check_entry.get("备注说明", "")
    rows = _store().rows("water_quality")
    wq_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1

    wq = {
        "id": wq_id,
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "采样日期": datetime.now().strftime("%Y-%m-%d"),
        "pH值": "0",
        "溶解氧": "0",
        "氨氮浓度": "0",
        "所属水域": water_name,
        "登记编号": f"WATE-{wq_id:04d}",
        "负责人": restore_check_entry.get("负责人", ""),
        "生效版本": "v1",
        "备注说明": f"修复验收{restore_check_entry.get('id')}关联的水质复测",
        "_source_restore_check_id": restore_check_entry.get("id"),
    }
    rows.append(wq)
    return wq


# ============================================================
# 监测站点 → 水质检测关联
# ============================================================

def get_station_context_for_water_quality(
    station_name: str,
) -> dict[str, Any] | None:
    """根据监测站点名称获取设备信息，供水质检测参考。

    交叉模块流程：监测站点 → 水质检测
    """
    for station in _store().rows("monitor_stn"):
        if station.get("站点名称") == station_name:
            return {
                "station_id": station.get("id"),
                "device_model": station.get("设备型号", ""),
                "install_date": station.get("安装日期", ""),
                "maintenance_cycle": station.get("运维周期", ""),
            }
    return None


def check_station_maintenance_overdue() -> list[dict[str, Any]]:
    """检查监测站点运维是否超期。

    规则：安装日期距今超过运维周期天数则视为需维护。
    """
    overdue_stations = []
    for station in _store().rows("monitor_stn"):
        install_date_str = station.get("安装日期", "")
        cycle_str = station.get("运维周期", "")
        try:
            install_date = datetime.strptime(install_date_str, "%Y-%m-%d")
            cycle_days = parse_numeric(cycle_str) or 90
        except (ValueError, TypeError):
            continue

        elapsed = (datetime.now() - install_date).days
        next_maintenance = timedelta(days=cycle_days)
        if elapsed > cycle_days:
            overdue_stations.append({
                "station_id": station.get("id"),
                "station_name": station.get("站点名称", ""),
                "install_date": install_date_str,
                "cycle_days": cycle_days,
                "days_overdue": elapsed - cycle_days,
            })
    return overdue_stations


# ============================================================
# 藻华防控 → 水质检测趋势
# ============================================================

def get_algae_trend_for_water_body(water_name: str) -> dict[str, Any]:
    """查询指定水域的藻华防控趋势，供水质检测分析。

    交叉模块流程：藻华防控 → 水质检测
    """
    algae_records = [
        r for r in _store().rows("algae_ctrl")
        if r.get("爆发水域") == water_name
    ]

    if not algae_records:
        return {"water_name": water_name, "record_count": 0, "latest_density": None}

    latest = max(algae_records, key=lambda r: r.get("id", 0))
    densities = [parse_numeric(r.get("藻类密度", 0)) or 0 for r in algae_records]
    total_salvage = sum(parse_numeric(r.get("打捞数量", 0)) or 0 for r in algae_records)

    return {
        "water_name": water_name,
        "record_count": len(algae_records),
        "latest_density": parse_numeric(latest.get("藻类密度")),
        "latest_level": latest.get("预警级别", ""),
        "avg_density": sum(densities) / len(densities) if densities else 0,
        "trend": "上升" if len(densities) >= 2 and densities[-1] > densities[-2] else "下降",
        "total_salvage": total_salvage,
    }


# ============================================================
# 底泥治理 → 生态修复
# ============================================================

def link_sediment_to_eco_restore(
    sediment_entry: dict[str, Any],
) -> dict[str, Any] | None:
    """底泥治理项目关联生态修复计划。

    交叉模块流程：底泥治理 → 生态修复
    """
    if sediment_entry.get("status") != "已确认":
        return None

    rows = _store().rows("eco_restore")
    restore_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1

    segment = sediment_entry.get("清淤河段", "")
    thickness = sediment_entry.get("淤泥厚度", "")

    restore = {
        "id": restore_id,
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "修复水域": segment,
        "修复方案": f"底泥清淤后生态恢复：{segment}，清淤厚度{thickness}",
        "植被恢复": "河岸带植被重建",
        "投放物种": "本地鱼类种群恢复",
        "登记编号": f"ECO_-{restore_id:04d}",
        "负责人": sediment_entry.get("负责人", ""),
        "生效版本": "v1",
        "备注说明": f"由底泥治理项目{sediment_entry.get('id')}关联发起",
        "_source_sediment_id": sediment_entry.get("id"),
    }
    rows.append(restore)
    return restore


# ============================================================
# 公众举报 → 督办整改
# ============================================================

def auto_create_rectify_from_public_report(
    public_report_entry: dict[str, Any],
) -> dict[str, Any] | None:
    """公众举报受理后自动发起督办整改。

    交叉模块流程：公众举报 → 督办整改
    """
    if public_report_entry.get("status") != "已确认":
        return None

    rows = _store().rows("rectify_order")
    order_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1

    report_content = public_report_entry.get("举报内容", "")
    conclusion = public_report_entry.get("处理结论", "")

    order = {
        "id": order_id,
        "status": "草稿",
        "pending": True,
        "abnormal": True,
        "污染问题": f"公众举报:{report_content[:30]}",
        "责任单位": conclusion[:20] if conclusion else "待确认",
        "整改期限": (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d"),
        "执法依据": "《环境保护法》",
        "登记编号": f"RECT-{order_id:04d}",
        "负责人": public_report_entry.get("负责人", ""),
        "生效版本": "v1",
        "备注说明": f"由公众举报{public_report_entry.get('id')}受理后发起",
        "_source_report_id": public_report_entry.get("id"),
    }
    rows.append(order)
    return order


# ============================================================
# 水体登记 → 采样布点 → 水质检测 关联
# ============================================================

def create_sample_point_for_water_body(
    water_body_entry: dict[str, Any],
) -> dict[str, Any] | None:
    """为已确认水体自动创建采样点。

    交叉模块流程：水体登记 → 采样布点
    """
    if water_body_entry.get("status") != "已确认":
        return None

    rows = _store().rows("sample_point")
    sp_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1

    water_name = water_body_entry.get("水域名称", "")
    basin = water_body_entry.get("所属流域", "")

    sp = {
        "id": sp_id,
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "点位坐标": f"{basin}-{sp_id:02d}",
        "采样深度": "表层0.5m",
        "监测指标": "pH值、溶解氧、氨氮浓度",
        "采样频次": "每周一次",
        "登记编号": f"SAMP-{sp_id:04d}",
        "负责人": water_body_entry.get("负责人", ""),
        "生效版本": "v1",
        "备注说明": f"由水体登记{water_body_entry.get('id')}自动创建采样点",
        "_source_water_body_id": water_body_entry.get("id"),
        "_water_name": water_name,
    }
    rows.append(sp)
    return sp


# ============================================================
# 行政区划/流域统计
# ============================================================

def basin_summary() -> list[dict[str, Any]]:
    """按流域汇总水体与污染数据。"""
    basins: dict[str, dict[str, Any]] = {}
    for wb in _store().rows("water_body"):
        basin = wb.get("所属流域", "未知流域")
        if basin not in basins:
            basins[basin] = {"basin": basin, "water_count": 0, "abnormal_count": 0}
        basins[basin]["water_count"] += 1
        if wb.get("abnormal"):
            basins[basin]["abnormal_count"] += 1
    return list(basins.values())


def cross_module_dashboard() -> dict[str, Any]:
    """生成跨模块仪表板数据。"""
    return {
        "cross_flows_configured": 10,
        "flows": [
            "water_body → sample_point → water_quality",
            "alert_rule × water_quality → alert_event",
            "alert_event → pollution_src → discharge_rec",
            "discharge_rec → rectify_order → rectify_prog",
            "rectify_order → eco_restore → restore_check",
            "river_patrol → pollution_src | justice_case",
            "algae_ctrl → water_quality",
            "monitor_stn → water_quality",
            "sediment → eco_restore",
            "public_report → rectify_order",
        ],
        "personas": {
            "环保专员": sorted(modules_for_persona("环保专员")),
            "检测员": sorted(modules_for_persona("检测员")),
            "治理队长": sorted(modules_for_persona("治理队长")),
        },
        "basin_summary": basin_summary(),
        "total_modules": len(_store().module_names()),
    }
"""湿地保护区分时段排放额度测试：总量上限、额度回执、归零释放与开工判断。

场景基线（种子数据）：洞庭湖国际重要湿地下午时段上限10吨，
排放记录5占4吨（回执QR-0001有效），排放记录6占3吨（回执QR-0002
已申请取消、现场岗归零确认迟到，占用未释放）。
"""
from __future__ import annotations

ZONE = "洞庭湖国际重要湿地"
SLOT = "下午"


def _make_discharge(store, amount="5", zone=ZONE, slot=SLOT):
    """通过领域服务登记一笔排放记录（第三笔5吨申请走同一入口）。"""
    from app.services.discharge_rec import DischargeRecService

    service = DischargeRecService()
    entry, missing = service.create_entry({
        "排放时段": "2026-11-28 14:00-18:00",
        "时段标签": slot,
        "保护区": zone,
        "排放总量": amount,
        "浓度均值": "20.0",
        "超标时长": "0",
        "登记编号": "DISC-NEW",
        "负责人": "林十一",
        "生效版本": "v1.0",
        "备注说明": "第三笔分时额度申请",
    })
    assert not missing
    return entry


class TestSlotBalance:
    """合计占用按保护区和排放时段分别核算。"""

    def test_seed_occupancy_includes_pending_release(self, engine):
        """4吨有效 + 3吨取消申请中（未归零）= 已占用7吨，余额3吨。"""
        balance = engine.slot_balance(ZONE, SLOT)
        assert balance["时段上限"] == 10.0
        assert balance["已占用"] == 7.0
        assert balance["待释放占用"] == 3.0
        assert balance["余额"] == 3.0
        assert balance["下一笔可核准"] == 3.0

    def test_occupancy_split_by_slot(self, engine):
        """其他时段不占下午时段的额度。"""
        balance = engine.slot_balance(ZONE, "上午")
        assert balance["已占用"] == 0.0
        assert balance["时段上限"] is None

    def test_occupancy_split_by_zone(self, engine):
        """其他保护区不占本保护区的额度。"""
        balance = engine.slot_balance("太湖湖滨湿地", SLOT)
        assert balance["已占用"] == 0.0

    def test_all_slot_balances_cover_seeded_slot(self, engine):
        slots = engine.all_slot_balances()
        target = [s for s in slots if s["保护区"] == ZONE and s["时段标签"] == SLOT]
        assert len(target) == 1
        assert target[0]["已占用"] == 7.0


class TestApplyQuota:
    """值班员核准排放额度。"""

    def test_apply_5t_rejected_while_zeroing_late(self, engine, store):
        """第三笔5吨：7+5>10，归零确认迟到，核准暂缓。"""
        entry = _make_discharge(store, "5")
        result = engine.apply_discharge_quota(entry["id"], approver="值班员-王五")
        assert result["ok"] is False
        assert result["receipt"] is None
        assert "余额" in result["message"]
        assert result["balance"]["已占用"] == 7.0
        # 未释放的占用要在该笔记录上查到处理进度
        progress = store.find("discharge_rec", entry["id"])["_处理进度"]
        assert any("核准暂缓" in p["说明"] and "待释放" in p["说明"] for p in progress)

    def test_apply_5t_approved_after_zeroing(self, engine, store):
        """3吨单归零确认后：占用4吨，5吨申请核准通过（4+5=9≤10）。"""
        entry = _make_discharge(store, "5")
        engine.confirm_quota_zeroing(6, confirmer="现场岗-郑十八")
        result = engine.apply_discharge_quota(entry["id"], approver="值班员-王五")
        assert result["ok"] is True
        receipt = result["receipt"]
        assert receipt["核定量"] == 5.0
        assert receipt["状态"] == "有效"
        assert receipt["保护等级"] == "国家级"  # 核准时湿地档案的保护等级快照
        assert receipt["时段上限"] == 10.0
        assert result["balance"]["已占用"] == 9.0
        assert result["balance"]["余额"] == 1.0
        # 记录上能查到回执编号
        assert store.find("discharge_rec", entry["id"])["_额度回执"] == receipt["回执编号"]

    def test_apply_idempotent_with_valid_receipt(self, engine):
        """已有有效回执的记录重复核准，直接返回原回执。"""
        result = engine.apply_discharge_quota(5)
        assert result["ok"] is True
        assert result["receipt"]["回执编号"] == "QR-0001"

    def test_apply_blocked_while_cancelling(self, engine):
        """取消申请中的记录不能重复核准。"""
        result = engine.apply_discharge_quota(6)
        assert result["ok"] is False
        assert "归零确认" in result["message"]

    def test_apply_requires_wetland_link(self, engine):
        """未关联保护区时段的记录不适用分时额度。"""
        result = engine.apply_discharge_quota(1)
        assert result["ok"] is False
        assert "不适用" in result["message"]


class TestCancelAndZeroing:
    """取消申请与现场岗归零确认。"""

    def test_cancel_marks_pending_release(self, engine, store):
        result = engine.request_quota_cancel(5)
        assert result["ok"] is True
        assert result["receipt"]["状态"] == "取消申请中"
        entry = store.find("discharge_rec", 5)
        assert entry["_额度状态"] == "取消申请中"
        assert any(p["环节"] == "取消申请" for p in entry["_处理进度"])

    def test_zero_confirm_releases_occupancy(self, engine, store):
        """归零确认后合计占用核减，余额回升。"""
        result = engine.confirm_quota_zeroing(6, confirmer="现场岗-郑十八")
        assert result["ok"] is True
        assert result["receipt"]["状态"] == "已归零"
        assert result["receipt"]["归零确认人"] == "现场岗-郑十八"
        assert result["balance"]["已占用"] == 4.0
        assert result["balance"]["待释放占用"] == 0.0
        assert result["balance"]["余额"] == 6.0
        entry = store.find("discharge_rec", 6)
        assert entry["_额度状态"] == "已归零释放"
        assert any(p["环节"] == "归零确认" for p in entry["_处理进度"])

    def test_zero_confirm_requires_cancelling_state(self, engine):
        """有效回执未申请取消，不能归零确认。"""
        result = engine.confirm_quota_zeroing(5)
        assert result["ok"] is False


class TestStartWork:
    """排放记录凭额度回执判断能否开工。"""

    def test_start_with_valid_receipt(self, engine, store):
        result = engine.start_discharge(5)
        assert result["ok"] is True
        assert "QR-0001" in result["message"]
        assert store.find("discharge_rec", 5)["_开工状态"] == "已开工"

    def test_start_rejected_without_receipt(self, engine, store):
        entry = _make_discharge(store, "5")
        result = engine.start_discharge(entry["id"])
        assert result["ok"] is False
        assert "无有效额度回执" in result["message"]
        # 开工被拒也要留处理进度
        progress = store.find("discharge_rec", entry["id"])["_处理进度"]
        assert any(p["环节"] == "尝试开工" for p in progress)

    def test_start_rejected_while_cancelling(self, engine):
        """取消申请中（归零迟到）的记录不能开工。"""
        can_start, reason = engine.can_start_discharge(6)
        assert can_start is False
        assert "归零确认" in reason

    def test_authorized_total_never_exceeds_cap(self, engine, store):
        """仍被授权执行的排放总量不能超过时段上限。"""
        entry = _make_discharge(store, "5")
        engine.apply_discharge_quota(entry["id"])  # 暂缓，不签发
        active_total = sum(
            float(r["核定量"]) for r in engine.QUOTA_RECEIPTS if r["状态"] == "有效"
        )
        assert active_total <= 10.0
        engine.confirm_quota_zeroing(6)
        engine.apply_discharge_quota(entry["id"])  # 核准通过
        active_total = sum(
            float(r["核定量"]) for r in engine.QUOTA_RECEIPTS if r["状态"] == "有效"
        )
        assert active_total == 9.0 <= 10.0


class TestReceiptHistory:
    """已完成的排放凭额度回执查当时适用的保护等级和核定量。"""

    def test_receipt_keeps_snapshot_after_level_change(self, engine, store):
        """湿地保护等级后续调整，不影响回执上的历史快照。"""
        entry = _make_discharge(store, "5")
        engine.confirm_quota_zeroing(6)
        result = engine.apply_discharge_quota(entry["id"])
        receipt_no = result["receipt"]["回执编号"]
        # 保护等级后来发生变化
        wetland = next(w for w in store.rows("wetland") if w["湿地名称"] == ZONE)
        wetland["保护等级"] = "省级"
        receipt = engine.get_quota_receipt(receipt_no)
        assert receipt["保护等级"] == "国家级"
        assert receipt["核定量"] == 5.0

    def test_receipt_lookup_unknown(self, engine):
        assert engine.get_quota_receipt("QR-9999") is None

    def test_list_valid_receipts(self, engine):
        valid = engine.list_quota_receipts(status="有效")
        assert {r["回执编号"] for r in valid} == {"QR-0001"}


class TestSingleExceedanceIntact:
    """单笔已有的超标判定继续生效，不受分时额度影响。"""

    def test_exceedance_unchanged(self, engine, store):
        assert engine.check_discharge_exceedance(store.find("discharge_rec", 1)) is True
        assert engine.check_discharge_exceedance(store.find("discharge_rec", 2)) is False
        # 新增分时管控记录单笔不超标
        assert engine.check_discharge_exceedance(store.find("discharge_rec", 5)) is False


class TestQuotaAPI:
    """通过HTTP接口走完整场景：先交5吨申请，再处理3吨单的归零。"""

    def test_full_scenario(self, client):
        # 两处工作台余额之湿地侧：上限10，占用7（含待释放3），余额3
        ledger = client.get("/api/biz/quota-ledger").json()["slots"]
        slot = next(s for s in ledger if s["保护区"] == ZONE and s["时段标签"] == SLOT)
        assert slot["已占用"] == 7.0 and slot["待释放占用"] == 3.0 and slot["余额"] == 3.0

        # 将5吨申请先交到排放详情页：登记第三笔排放记录
        created = client.post("/api/discharge_rec", json={"values": {
            "排放时段": "2026-11-28 14:00-18:00", "时段标签": "下午",
            "保护区": ZONE, "排放总量": "5", "浓度均值": "20.0",
            "超标时长": "0", "登记编号": "DISC-0007", "负责人": "林十一",
            "生效版本": "v1.0", "备注说明": "第三笔申请5吨",
        }}).json()
        assert created["ok"] is True
        new_id = created["entry"]["id"]

        # 归零确认迟到时核准5吨：余额不足，暂缓
        applied = client.post(
            f"/api/biz/discharge-quota/{new_id}/apply",
            json={"operator": "值班员-王五"},
        ).json()
        assert applied["ok"] is False
        assert applied["balance"]["余额"] == 3.0

        # 排放详情页能查到该笔的处理进度
        detail = client.get(f"/api/biz/discharge-quota/{new_id}").json()
        assert detail["额度状态"] == "核准暂缓"
        assert any("核准暂缓" in p["说明"] for p in detail["处理进度"])

        # 无有效回执，尝试开工被拒
        started = client.post(f"/api/biz/discharge-quota/{new_id}/start").json()
        assert started["ok"] is False

        # 把3吨单的归零响应提前：现场岗确认归零，占用释放
        zeroed = client.post(
            "/api/biz/discharge-quota/6/zero-confirm",
            json={"operator": "现场岗-郑十八"},
        ).json()
        assert zeroed["ok"] is True
        assert zeroed["balance"]["已占用"] == 4.0

        # 两处工作台余额再核对：湿地侧与排放详情侧一致
        ledger = client.get("/api/biz/quota-ledger").json()["slots"]
        slot = next(s for s in ledger if s["保护区"] == ZONE and s["时段标签"] == SLOT)
        assert slot["余额"] == 6.0
        detail = client.get(f"/api/biz/discharge-quota/{new_id}").json()
        assert detail["balance"]["余额"] == 6.0

        # 重新核准5吨：签发额度回执
        applied = client.post(
            f"/api/biz/discharge-quota/{new_id}/apply",
            json={"operator": "值班员-王五"},
        ).json()
        assert applied["ok"] is True
        receipt_no = applied["receipt"]["回执编号"]
        assert applied["receipt"]["保护等级"] == "国家级"
        assert applied["balance"]["下一笔可核准"] == 1.0

        # 凭有效回执开工
        started = client.post(f"/api/biz/discharge-quota/{new_id}/start").json()
        assert started["ok"] is True

        # 查有效回执：当时适用的保护等级和核定量
        receipt = client.get(f"/api/biz/quota-receipt/{receipt_no}").json()
        assert receipt["核定量"] == 5.0
        assert receipt["保护等级"] == "国家级"
        valid = client.get("/api/biz/quota-receipts?status=有效").json()
        assert receipt_no in {r["回执编号"] for r in valid["receipts"]}

    def test_hold_zeroing_keeps_5t_blocked(self, client):
        """扣住3吨单的归零响应：5吨始终无法核准、不能开工。"""
        created = client.post("/api/discharge_rec", json={"values": {
            "排放时段": "2026-11-28 14:00-18:00", "时段标签": "下午",
            "保护区": ZONE, "排放总量": "5", "浓度均值": "20.0",
            "超标时长": "0", "登记编号": "DISC-0008", "负责人": "林十一",
            "生效版本": "v1.0", "备注说明": "第三笔申请5吨",
        }}).json()
        new_id = created["entry"]["id"]
        applied = client.post(f"/api/biz/discharge-quota/{new_id}/apply").json()
        assert applied["ok"] is False
        started = client.post(f"/api/biz/discharge-quota/{new_id}/start").json()
        assert started["ok"] is False
        detail = client.get(f"/api/biz/discharge-quota/{new_id}").json()
        assert detail["can_start"] is False
        # 3吨单仍未释放
        slot = client.get(f"/api/biz/quota-balance/{ZONE}/下午").json()
        assert slot["待释放占用"] == 3.0

    def test_quota_caps_endpoint(self, client):
        caps = client.get("/api/biz/quota-caps").json()["caps"]
        assert {"保护区": ZONE, "时段标签": "下午", "时段上限": 10.0} in caps

    def test_receipt_not_found(self, client):
        response = client.get("/api/biz/quota-receipt/QR-9999")
        assert response.status_code == 404

    def test_discharge_quota_detail_not_found(self, client):
        response = client.get("/api/biz/discharge-quota/99999")
        assert response.status_code == 404

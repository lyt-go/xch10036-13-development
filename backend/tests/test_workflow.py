"""批量部署办理工作流测试：覆盖按桥受理、跨桥身份拦截、回执重开、
证据冲突位置更正、同次校验事件补签、可追查校验结果与中断幂等。

运行：cd backend && python -m pytest tests/test_workflow.py -q
"""
from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
TMPDIR = tempfile.mkdtemp(prefix="test_wf_db_")
os.environ["WORKBENCH_DB"] = os.path.join(TMPDIR, "workflow.sqlite3")

import pytest  # noqa: E402

from app.store import store  # noqa: E402
from app.workflow.seed import (  # noqa: E402
    A_BRIDGE,
    B_BRIDGE,
    ACTUAL_SERIAL_A1,
    ENGINEER,
    REVIEWER,
)
from app.workflow.service import DeployWorkflowService  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_databases():
    """每个用例前清空主仓库与工作流仓库，杜绝用例间状态污染。"""
    main_db_path = store.path
    wf_db_path = __import__("app.workflow.store", fromlist=["workflow_store"]).workflow_store.path
    for path in (main_db_path, wf_db_path):
        if os.path.exists(path):
            os.remove(path)
    # 重新初始化建表与种子数据
    from app import store as store_module
    from app.workflow import store as wf_store_module
    store_module.store.__init__()
    wf_store_module.workflow_store.__init__()
    yield


@pytest.fixture()
def svc():
    return DeployWorkflowService()


def _accept_a(svc: DeployWorkflowService):
    return svc.accept_ticket(
        1,
        [{"item_id": 1, "decision": "accept"}, {"item_id": 2, "decision": "accept"}],
        request_key="t-accept-a",
    )


def _drive_conflict(svc: DeployWorkflowService):
    """把 A 桥一号推进到「位置已更正、双腿待校验」状态。"""
    _accept_a(svc)
    event_id = next(
        item for item in svc.get_ticket(1)["items"] if item["device_no"] == "SENS-A1"
    )["event_id"]
    svc.submit_serial_check(event_id, ACTUAL_SERIAL_A1, request_key="t-serial")
    svc.confirm_position_correction(event_id, "A桥主跨L/4截面", request_key="t-fix")
    return event_id


class TestTicketAcceptance:
    def test_accept_by_bridge_group(self, svc):
        result = _accept_a(svc)
        assert result["ok"]
        assert result["ticket_status"] == "已受理"
        ticket = svc.get_ticket(1)
        assert {item["device_no"] for item in ticket["items"]} == {"SENS-A1", "SENS-A2"}
        assert all(item["status"] == "已受理" for item in ticket["items"])

    def test_accepted_devices_land_in_sensor_module_and_pending_list(self, svc):
        _accept_a(svc)
        sensor_nos = {row["传感器编号"] for row in store.rows("sensor_deploy")}
        assert {"SENS-A1", "SENS-A2"} <= sensor_nos
        pending_devices = {row["device_no"] for row in svc.list_pending(A_BRIDGE)}
        assert {"SENS-A1", "SENS-A2"} <= pending_devices

    def test_missing_point_cert_is_not_install_evidence(self, svc):
        # B 桥第三台只有缺测点证明且盗用 A 桥身份，必须整单拦下
        result = svc.accept_ticket(
            2,
            [
                {"item_id": 3, "decision": "accept"},
                {"item_id": 4, "decision": "accept"},
                {"item_id": 5, "decision": "accept"},
            ],
            request_key="t-accept-b-all",
        )
        assert result["ok"] is False
        assert "身份不符" in result["message"]
        ticket = svc.get_ticket(2)
        assert ticket["status"] == "待受理"
        assert all(item["status"] == "待受理" for item in ticket["items"])

    def test_reject_does_not_deploy(self, svc):
        result = svc.accept_ticket(
            2, [{"item_id": 5, "decision": "reject", "reason": "缺本桥安装依据"}],
            request_key="t-reject-b3",
        )
        assert result["ok"]
        item = next(i for i in svc.get_ticket(2)["items"] if i["device_no"] == "SENS-B3")
        assert item["status"] == "已退回"
        assert store.find_by_field("sensor_deploy", "传感器编号", "SENS-B3") is None

    def test_partial_acceptance_status(self, svc):
        result = svc.accept_ticket(
            2,
            [{"item_id": 3, "decision": "accept"}, {"item_id": 4, "decision": "accept"}],
            request_key="t-partial-b",
        )
        assert result["ok"] is True
        assert result["ticket_status"] == "部分受理"


class TestIdempotency:
    def test_accept_retry_returns_cached_response(self, svc):
        first = _accept_a(svc)
        second = svc.accept_ticket(
            1, [{"item_id": 1, "decision": "accept"}], request_key="t-accept-a"
        )
        assert second.get("replayed") is True
        assert second["ticket_status"] == first["ticket_status"]

    def test_supplement_retry_does_not_redeploy(self, svc):
        svc.accept_ticket(
            2,
            [{"item_id": 3, "decision": "accept"}, {"item_id": 4, "decision": "accept"}],
            request_key="t-b12",
        )
        evidence = [{
            "type": "安装回执", "bridge_name": B_BRIDGE,
            "position": "B桥跨中截面下游侧", "valid": True, "issue": "",
        }]
        first = svc.submit_supplement(5, evidence, request_key="t-sup")
        assert first["ok"]
        sensor_count = len(store.rows("sensor_deploy"))
        retry = svc.submit_supplement(5, evidence, request_key="t-sup")
        assert retry.get("replayed") is True
        assert len(store.rows("sensor_deploy")) == sensor_count

    def test_strain_confirm_retry_does_not_duplicate_result(self, svc):
        _accept_a(svc)
        pending = next(
            p for p in svc.list_pending(A_BRIDGE) if p["device_no"] == "SENS-A2"
        )
        first = svc.confirm_strain(
            pending["pending_id"], "96.4με", operator="周工", request_key="t-vr-a2"
        )
        retry = svc.confirm_strain(
            pending["pending_id"], "96.4με", operator="周工", request_key="t-vr-a2"
        )
        assert retry.get("replayed") is True
        assert retry["result"]["result_no"] == first["result"]["result_no"]


class TestConflictCorrection:
    def test_conflict_creates_two_legs_in_one_event(self, svc):
        event_id = _drive_conflict(svc)
        event = next(e for e in svc.trace_device("SENS-A1")["events"] if e["id"] == event_id)
        assert [leg["leg"] for leg in event["legs"]] == ["旧点位", "更正后点位"]
        assert event["serial_check"]["status"] == "登记方已确认"

    def test_old_receipt_signature_cannot_sign_new_point(self, svc):
        _drive_conflict(svc)
        pendings = svc.list_pending(A_BRIDGE)
        old_leg = next(p for p in pendings if p["leg"] == "旧点位")
        new_leg = next(p for p in pendings if p["leg"] == "更正后点位")
        # 旧点位带原工程师实测复核签认；新点位没有继承任何签认
        assert any(s["role"] == "原工程师" for s in old_leg["signatures"])
        assert new_leg["signatures"] == []
        assert new_leg["required_countersigners"] == ["现场复核人"]
        # 原工程师不能给新点位补签
        denied = svc.countersign(
            new_leg["pending_id"], role="原工程师", name=ENGINEER
        )
        assert denied["ok"] is False

    def test_reopen_old_receipt_allows_old_point_submission(self, svc):
        _drive_conflict(svc)
        view = svc.reopen_receipt(1)
        assert view["can_submit"] is True
        old_leg = next(leg for leg in view["legs"] if leg["leg"] == "旧点位")
        assert old_leg["can_submit"] is True

    def test_reopen_new_receipt_requires_countersign(self, svc):
        event_id = _drive_conflict(svc)
        event = next(e for e in svc.trace_device("SENS-A1")["events"] if e["id"] == event_id)
        new_receipt_id = next(
            leg["receipt_id"] for leg in event["legs"] if leg["leg"] == "更正后点位"
        )
        view = svc.reopen_receipt(new_receipt_id)
        assert view["can_submit"] is False
        assert view["missing_countersigners"] == ["现场复核人"]

    def test_position_correction_requires_serial_check(self, svc):
        _accept_a(svc)
        event_id = next(
            item for item in svc.get_ticket(1)["items"] if item["device_no"] == "SENS-A1"
        )["event_id"]
        denied = svc.confirm_position_correction(event_id, "A桥主跨L/4截面")
        assert denied["ok"] is False

    def test_correction_idempotent(self, svc):
        event_id = _drive_conflict(svc)
        retry = svc.confirm_position_correction(
            event_id, "A桥主跨L/4截面", request_key="t-fix"
        )
        assert retry.get("replayed") is True
        installs = svc.trace_device("SENS-A1")["installs"]
        assert len([i for i in installs if i["install_no"] == "INS-SENS-A1-FIX"]) == 1


class TestStrainVerification:
    def test_first_confirm_with_missing_countersign_is_trackable_pending(self, svc):
        _drive_conflict(svc)
        new_leg = next(
            p for p in svc.list_pending(A_BRIDGE) if p["leg"] == "更正后点位"
        )
        result = svc.confirm_strain(
            new_leg["pending_id"], "205.6με", operator=REVIEWER, request_key="t-vr-new"
        )
        assert result["result"]["outcome"] == "待补核"
        assert result["result"]["result_no"].startswith("VR-")
        # 待补核读数不进入主模块应变清单
        assert not any(
            row["记录编号"].endswith(result["result"]["result_no"].replace("VR-", ""))
            for row in store.rows("strain_data")
        )

    def test_resubmit_blocked_until_countersign_done(self, svc):
        _drive_conflict(svc)
        new_leg = next(
            p for p in svc.list_pending(A_BRIDGE) if p["leg"] == "更正后点位"
        )
        svc.confirm_strain(
            new_leg["pending_id"], "205.6με", operator=REVIEWER, request_key="t-vr-new"
        )
        denied = svc.confirm_strain(
            new_leg["pending_id"], "206.0με", operator=REVIEWER, request_key="t-vr-new2"
        )
        assert denied["ok"] is False
        svc.countersign(
            new_leg["pending_id"], role="现场复核人", name=REVIEWER, request_key="t-cs"
        )
        accepted = svc.confirm_strain(
            new_leg["pending_id"], "206.1με", operator=REVIEWER, request_key="t-vr-new3"
        )
        assert accepted["result"]["outcome"] == "已受理"
        # 受理读数进入主模块并关联传感器
        wf_rows = [
            row for row in store.rows("strain_data")
            if row["记录编号"].startswith("STRA-WF")
        ]
        assert any(row["传感器编号"] == "SENS-A1" for row in wf_rows)

    def test_uncontested_device_verifies_normally(self, svc):
        _accept_a(svc)
        pending = next(p for p in svc.list_pending(A_BRIDGE) if p["device_no"] == "SENS-A2")
        result = svc.confirm_strain(
            pending["pending_id"], "96.4με", operator="周工", request_key="t-vr-a2"
        )
        assert result["result"]["outcome"] == "已受理"

    def test_old_point_readings_stay_with_old_install(self, svc):
        _drive_conflict(svc)
        trace = svc.trace_device("SENS-A1")
        old_reading = next(r for r in trace["readings"] if r["reading_no"] == "RD-A1-OLD")
        old_install = next(
            i for i in trace["installs"] if i["id"] == old_reading["install_id"]
        )
        assert old_install["install_no"] == "INS-A1-OLD"
        new_install = next(
            i for i in trace["installs"] if i["install_no"] == "INS-SENS-A1-FIX"
        )
        assert old_install["superseded_by"] == new_install["id"]


class TestSupplement:
    def test_invalid_supplement_keeps_item_pending(self, svc):
        svc.accept_ticket(
            2,
            [{"item_id": 3, "decision": "accept"}, {"item_id": 4, "decision": "accept"}],
            request_key="t-b12",
        )
        result = svc.submit_supplement(
            5,
            [{
                "type": "缺测点证明", "bridge_name": B_BRIDGE,
                "position": "B桥跨中截面下游侧", "valid": False, "issue": "仍缺依据",
            }],
            request_key="t-sup-bad",
        )
        assert result["ok"] is False
        item = next(i for i in svc.get_ticket(2)["items"] if i["device_no"] == "SENS-B3")
        assert item["status"] == "待补证"
        # 补证失败没有生成任何部署
        assert store.find_by_field("sensor_deploy", "传感器编号", "SENS-B3") is None

    def test_valid_supplement_accepts_and_creates_pending(self, svc):
        svc.accept_ticket(
            2,
            [{"item_id": 3, "decision": "accept"}, {"item_id": 4, "decision": "accept"}],
            request_key="t-b12",
        )
        result = svc.submit_supplement(
            5,
            [{
                "type": "安装回执", "bridge_name": B_BRIDGE,
                "position": "B桥跨中截面下游侧", "valid": True, "issue": "",
            }],
            request_key="t-sup-ok",
        )
        assert result["ok"] and result["status"] == "已受理"
        assert store.find_by_field("sensor_deploy", "传感器编号", "SENS-B3") is not None
        assert any(p["device_no"] == "SENS-B3" for p in svc.list_pending(B_BRIDGE))

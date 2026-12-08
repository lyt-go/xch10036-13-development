"""批量部署办理工作流的初始场景数据。

场景设定（与需求叙述一一对应）：
- A 桥＝珠江跨海大桥：一号设备 SENS-A1 已有旧回执，现场存在两份冲突安装证据；
  二号设备 SENS-A2 交付材料无争议。
- B 桥＝长江公路大桥：B1/B2 材料齐全；第三台 B3 只附缺测点证明，
  且证明材料盗用 A 桥身份，受理时必须拦下并退回补证。
"""
from __future__ import annotations

from typing import Any

A_BRIDGE = "珠江跨海大桥"
B_BRIDGE = "长江公路大桥"

ENGINEER = "周启明"   # 原工程师：已签领一号旧点位的实测复核
REVIEWER = "郑复核"   # 现场复核人：发现两份安装证据冲突
REGISTRAR = "冯岚"    # 当前登记方：有权完成位置纠偏

ACTUAL_SERIAL_A1 = "SN-A1-9527"  # 原工程师现场校核出的实际序列号


def build_workflow_seed() -> dict[str, list[dict[str, Any]]]:
    # ---- 一号设备的旧安装实例、旧回执与历史读数（受理前已存在） ----
    old_install = {
        "id": 1, "kind": "install",
        "install_no": "INS-A1-OLD", "device_no": "SENS-A1",
        "serial_no": "SN-A1-001", "bridge_name": A_BRIDGE,
        "position": "A桥主跨L/2截面", "status": "已安装",
        "superseded_by": None, "sensor_id": None,
        "reading_ids": [1], "created_at": "2026-09-01 09:00",
    }
    old_receipt = {
        "id": 1, "kind": "receipt",
        "receipt_no": "RC-A1-OLD", "device_no": "SENS-A1",
        "bridge_name": A_BRIDGE, "position": "A桥主跨L/2截面",
        "install_id": 1, "status": "已签领", "event_id": None,
        "correction_of": None,
        "signatures": [
            {
                "role": "原工程师", "name": ENGINEER, "scope": "实测复核",
                "point_scope": "A桥主跨L/2截面", "signed_at": "2026-09-01 10:30",
            }
        ],
    }
    old_reading = {
        "id": 1, "kind": "reading",
        "reading_no": "RD-A1-OLD", "install_id": 1, "device_no": "SENS-A1",
        "value": "145.2με", "collected_at": "2026-09-01 08:00",
        "status": "已核定", "verify_result_id": None,
    }

    # ---- 两张按桥分组的批量办理单（均待受理） ----
    ticket_a = {
        "id": 1, "kind": "ticket",
        "ticket_no": "DPJ-A-2026-001", "bridge_name": A_BRIDGE,
        "status": "待受理", "submitter": "检测班组-赵班长",
        "created_at": "2026-12-05 09:00",
        "item_ids": [1, 2], "remark": "A桥批量部署送交，一号存在现场证据冲突",
    }
    ticket_b = {
        "id": 2, "kind": "ticket",
        "ticket_no": "DPJ-B-2026-001", "bridge_name": B_BRIDGE,
        "status": "待受理", "submitter": "检测班组-钱班长",
        "created_at": "2026-12-05 09:20",
        "item_ids": [3, 4, 5], "remark": "B桥批量部署送交，第三台材料待核",
    }

    item_a1 = {
        "id": 1, "kind": "ticket_item",
        "ticket_id": 1, "line_no": 1, "device_no": "SENS-A1",
        "device_type": "应变计", "bridge_name": A_BRIDGE,
        "intended_position": "A桥主跨L/2截面",
        "status": "待受理", "old_receipt_id": 1,
        "evidence": [
            {
                "evidence_no": "EV-A1-1", "type": "安装回执",
                "bridge_name": A_BRIDGE, "position": "A桥主跨L/2截面",
                "valid": True, "issue": "",
            },
            {
                "evidence_no": "EV-A1-2", "type": "现场复核记录",
                "bridge_name": A_BRIDGE, "position": "A桥主跨L/4截面",
                "valid": True,
                "issue": "与旧回执点位冲突，记录实际序列号 " + ACTUAL_SERIAL_A1,
                "actual_serial": ACTUAL_SERIAL_A1,
            },
        ],
        "reject_reasons": [], "install_id": None, "sensor_id": None,
        "pending_ids": [], "event_id": None,
    }
    item_a2 = {
        "id": 2, "kind": "ticket_item",
        "ticket_id": 1, "line_no": 2, "device_no": "SENS-A2",
        "device_type": "应变计", "bridge_name": A_BRIDGE,
        "intended_position": "A桥主跨L/2截面下游侧",
        "status": "待受理", "old_receipt_id": None,
        "evidence": [
            {
                "evidence_no": "EV-A2-1", "type": "安装回执",
                "bridge_name": A_BRIDGE, "position": "A桥主跨L/2截面下游侧",
                "valid": True, "issue": "",
            }
        ],
        "reject_reasons": [], "install_id": None, "sensor_id": None,
        "pending_ids": [], "event_id": None,
    }
    item_b1 = {
        "id": 3, "kind": "ticket_item",
        "ticket_id": 2, "line_no": 1, "device_no": "SENS-B1",
        "device_type": "应变计", "bridge_name": B_BRIDGE,
        "intended_position": "B桥跨中截面上游侧",
        "status": "待受理", "old_receipt_id": None,
        "evidence": [
            {
                "evidence_no": "EV-B1-1", "type": "安装回执",
                "bridge_name": B_BRIDGE, "position": "B桥跨中截面上游侧",
                "valid": True, "issue": "",
            }
        ],
        "reject_reasons": [], "install_id": None, "sensor_id": None,
        "pending_ids": [], "event_id": None,
    }
    item_b2 = {
        "id": 4, "kind": "ticket_item",
        "ticket_id": 2, "line_no": 2, "device_no": "SENS-B2",
        "device_type": "加速度计", "bridge_name": B_BRIDGE,
        "intended_position": "B桥主缆锚固端",
        "status": "待受理", "old_receipt_id": None,
        "evidence": [
            {
                "evidence_no": "EV-B2-1", "type": "安装回执",
                "bridge_name": B_BRIDGE, "position": "B桥主缆锚固端",
                "valid": True, "issue": "",
            }
        ],
        "reject_reasons": [], "install_id": None, "sensor_id": None,
        "pending_ids": [], "event_id": None,
    }
    item_b3 = {
        "id": 5, "kind": "ticket_item",
        "ticket_id": 2, "line_no": 3, "device_no": "SENS-B3",
        "device_type": "应变计", "bridge_name": B_BRIDGE,
        "intended_position": "B桥跨中截面下游侧",
        "status": "待受理", "old_receipt_id": None,
        "evidence": [
            {
                "evidence_no": "EV-B3-1", "type": "缺测点证明",
                # 材料来源却是 A 桥：不能抢用 A 桥身份
                "bridge_name": A_BRIDGE, "position": "A桥主跨L/2截面",
                "valid": False,
                "issue": "缺测点证明不能作为本桥安装依据，且材料归属A桥，身份不符",
            }
        ],
        "reject_reasons": [], "install_id": None, "sensor_id": None,
        "pending_ids": [], "event_id": None,
    }

    return {
        "install": [old_install],
        "receipt": [old_receipt],
        "reading": [old_reading],
        "ticket": [ticket_a, ticket_b],
        "ticket_item": [item_a1, item_a2, item_b1, item_b2, item_b3],
        "verify_event": [],
        "pending": [],
        "verify_result": [],
    }

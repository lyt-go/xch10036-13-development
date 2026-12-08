"""批量部署办理工作流领域服务。

承载需求中的全部业务规则：
1. 按桥分组的批量办理单受理：交付项逐项核对本桥安装依据；
   缺测点证明不能作安装依据，B 桥材料盗用 A 桥身份时必须拦下。
2. 受理通过的设备落为正式传感器部署（主模块），并生成「应变待校验清单」；
   校验人重开原回执可核对本次校验能否提交、缺谁补签。
3. A 桥一号旧回执场景：证据冲突时原工程师的实测复核仅对旧点位有效，
   登记方有权完成位置更正；原现场校核与更正后点位属于同一次校验事件，
   不能用旧点位签认签认新点位。
4. 应变校验确认生成可追查的受理/待补核结果（带结果编号），不是一句部署提示。
5. 所有写操作支持 request_key 幂等：回包中断重试不会重复部署/重复生成结果。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.store import store
from app.workflow.seed import ENGINEER, REGISTRAR
from app.workflow.store import workflow_store

VALID_INSTALL_EVIDENCE_TYPES = {"安装回执", "安装确认单", "现场校核记录"}


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _replayed(cached: dict[str, Any]) -> dict[str, Any]:
    """幂等命中：返回缓存内容的副本并标注 replayed，不改写已存账册。"""
    response = dict(cached)
    response["replayed"] = True
    return response


class DeployWorkflowService:
    """办理单、回执、待校验清单与校验结果的全部状态流转都集中在本类。"""

    # ------------------------------------------------------------------ 查询

    def list_tickets(self) -> list[dict[str, Any]]:
        tickets = workflow_store.rows("ticket")
        for ticket in tickets:
            ticket["items"] = self._items_of(ticket["id"])
        return tickets

    def get_ticket(self, ticket_id: int) -> dict[str, Any] | None:
        ticket = workflow_store.find("ticket", ticket_id)
        if ticket is None:
            return None
        ticket = dict(ticket)
        ticket["items"] = self._items_of(ticket_id)
        return ticket

    def _items_of(self, ticket_id: int) -> list[dict[str, Any]]:
        return workflow_store.list_by_field("ticket_item", "ticket_id", ticket_id)

    def list_pending(self, bridge_name: str | None = None) -> list[dict[str, Any]]:
        rows = workflow_store.rows("pending")
        if bridge_name:
            rows = [row for row in rows if row["bridge_name"] == bridge_name]
        described = [self._describe_pending(row) for row in rows]
        for view in described:
            view["event"] = workflow_store.find("verify_event", view["event_id"])
            view["receipt"] = workflow_store.find("receipt", view["receipt_id"])
        return described

    def get_pending(self, pending_id: int) -> dict[str, Any] | None:
        return workflow_store.find("pending", pending_id)

    def list_results(self) -> list[dict[str, Any]]:
        return workflow_store.rows("verify_result")

    def reopen_receipt(self, receipt_id: int) -> dict[str, Any]:
        """校验人重新打开原回执：核对能否提交本次校验、需要谁补签。"""
        receipt = workflow_store.find("receipt", receipt_id)
        if receipt is None:
            return {"ok": False, "message": f"回执 {receipt_id} 不存在或已归档"}
        pendings = workflow_store.list_by_field("pending", "receipt_id", receipt_id)
        legs = [self._describe_pending(row) for row in pendings]
        install = (
            workflow_store.find("install", receipt["install_id"])
            if receipt.get("install_id") else None
        )
        submittable = any(leg["can_submit"] for leg in legs)
        missing = sorted({
            signer for leg in legs for signer in leg["required_countersigners"]
        })
        return {
            "ok": True,
            "receipt": receipt,
            "install": install,
            "legs": legs,
            "can_submit": submittable,
            "missing_countersigners": missing,
            "message": (
                "本次校验可以提交" if submittable
                else "本次校验暂不能提交，需先完成补签：" + "、".join(missing)
            ),
        }

    def trace_device(self, device_no: str) -> dict[str, Any]:
        """设备追溯：谁接续该点、历史读数归哪次安装、各腿校验结果。"""
        installs = [
            row for row in workflow_store.rows("install")
            if row["device_no"] == device_no
        ]
        receipts = [
            row for row in workflow_store.rows("receipt")
            if row["device_no"] == device_no
        ]
        readings = [
            row for row in workflow_store.rows("reading")
            if row["device_no"] == device_no
        ]
        events = [
            row for row in workflow_store.rows("verify_event")
            if row["device_no"] == device_no
        ]
        pendings = [
            row for row in workflow_store.rows("pending")
            if row["device_no"] == device_no
        ]
        results = [
            row for row in workflow_store.rows("verify_result")
            if row["device_no"] == device_no
        ]
        timeline: list[dict[str, Any]] = []
        for install in installs:
            timeline.append({
                "at": install["created_at"], "type": "安装",
                "install_no": install["install_no"],
                "position": install["position"], "serial_no": install["serial_no"],
                "status": install["status"],
            })
        for reading in readings:
            install = next((i for i in installs if i["id"] == reading["install_id"]), None)
            timeline.append({
                "at": reading["collected_at"], "type": "读数",
                "reading_no": reading["reading_no"],
                "install_no": install["install_no"] if install else None,
                "position": install["position"] if install else None,
                "value": reading["value"], "status": reading["status"],
            })
        for receipt in receipts:
            for sig in receipt.get("signatures", []):
                timeline.append({
                    "at": sig["signed_at"], "type": "签认",
                    "receipt_no": receipt["receipt_no"],
                    "name": sig["name"], "role": sig["role"],
                    "point_scope": sig.get("point_scope"),
                })
        for result in results:
            timeline.append({
                "at": result["confirmed_at"], "type": "校验结果",
                "result_no": result["result_no"],
                "outcome": result["outcome"], "position": result["position"],
            })
        timeline.sort(key=lambda item: item["at"])
        return {
            "device_no": device_no,
            "installs": installs,
            "receipts": receipts,
            "readings": readings,
            "events": events,
            "pendings": [self._describe_pending(row) for row in pendings],
            "results": results,
            "timeline": timeline,
        }

    def _describe_pending(self, row: dict[str, Any]) -> dict[str, Any]:
        can_submit = (
            row["status"] in ("待校验", "待补核")
            and not row.get("required_countersigners")
        )
        blocking: list[str] = []
        if row["status"] not in ("待校验", "待补核"):
            blocking.append(f"当前状态为{row['status']}")
        elif row["status"] == "待补核":
            blocking.append("上次确认结果为待补核，补签完成后可重新提交")
        if row.get("required_countersigners"):
            blocking.append("待补签：" + "、".join(row["required_countersigners"]))
        return {
            "pending_id": row["id"],
            "device_no": row["device_no"],
            "bridge_name": row["bridge_name"],
            "ticket_item_id": row["ticket_item_id"],
            "receipt_id": row["receipt_id"],
            "event_id": row["event_id"],
            "install_id": row["install_id"],
            "leg": row["leg"],
            "position": row["position"],
            "status": row["status"],
            "required_countersigners": row.get("required_countersigners", []),
            "signatures": row.get("signatures", []),
            "can_submit": can_submit,
            "blocking_reasons": blocking,
            "last_result_id": row.get("last_result_id"),
        }

    # ------------------------------------------------------------ 办理单受理

    def accept_ticket(
        self,
        ticket_id: int,
        decisions: list[dict[str, Any]],
        *,
        request_key: str | None = None,
    ) -> dict[str, Any]:
        cached = workflow_store.cached_response(request_key)
        if cached is not None:
            return _replayed(cached)
        with workflow_store.transaction() as db:
            ticket = self._find_in(db, "ticket", ticket_id)
            if ticket is None:
                response = {"ok": False, "message": f"办理单 {ticket_id} 不存在或已归档"}
                workflow_store.remember_response(db, request_key, response)
                return response
            if ticket["status"] != "待受理":
                response = {
                    "ok": False,
                    "message": f"办理单 {ticket['ticket_no']} 当前状态为{ticket['status']}，不能重复受理",
                }
                workflow_store.remember_response(db, request_key, response)
                return response

            decision_map = {int(item["item_id"]): str(item["decision"]) for item in decisions}
            items = self._items_in(db, ticket_id)
            selected = [item for item in items if item["id"] in decision_map]
            if not selected:
                response = {"ok": False, "message": "没有可处理的交付项决定"}
                workflow_store.remember_response(db, request_key, response)
                return response

            # 原子性：先把所有受理项的本桥安装依据核验完，任何一项不过就整体不落库
            for item in selected:
                if decision_map[item["id"]] not in ("accept", "reject"):
                    response = {
                        "ok": False,
                        "message": f"交付项 {item['device_no']} 的受理决定只能是 accept/reject",
                    }
                    workflow_store.remember_response(db, request_key, response)
                    return response
                if decision_map[item["id"]] == "accept":
                    problem = self._evidence_problem(item)
                    if problem:
                        response = {
                            "ok": False,
                            "message": f"交付项 {item['device_no']} 受理被拦：{problem}",
                        }
                        workflow_store.remember_response(db, request_key, response)
                        return response

            processed: list[dict[str, Any]] = []
            side_effects: list[dict[str, Any]] = []
            for item in selected:
                decision = decision_map[item["id"]]
                if decision == "reject":
                    item["status"] = "已退回"
                    reason = next(
                        (str(d.get("reason", "")).strip()
                         for d in decisions if int(d["item_id"]) == item["id"]),
                        "",
                    )
                    item["reject_reasons"] = [reason or "安装依据不满足受理条件，退回补证"]
                    processed.append({
                        "item_id": item["id"], "device_no": item["device_no"],
                        "decision": "reject", "status": item["status"],
                        "reject_reasons": item["reject_reasons"],
                    })
                    continue

                item["status"] = "已受理"
                accepted = self._materialize_accepted_item(db, item, side_effects)
                processed.append({
                    "item_id": item["id"], "device_no": item["device_no"],
                    "decision": "accept", "status": item["status"],
                    "install_id": item["install_id"], "sensor_id": item["sensor_id"],
                    "pending_ids": item["pending_ids"], "event_id": item["event_id"],
                    **accepted,
                })

            statuses = {item["status"] for item in items}
            if statuses == {"已受理"}:
                ticket["status"] = "已受理"
            elif "已退回" in statuses or "待受理" in statuses or "待补证" in statuses:
                ticket["status"] = "部分受理"
            else:
                ticket["status"] = "已受理"

            response = {
                "ok": True,
                "message": f"办理单 {ticket['ticket_no']} 受理完成，状态：{ticket['status']}",
                "ticket_id": ticket_id,
                "ticket_status": ticket["status"],
                "processed": processed,
            }
            workflow_store.remember_response(db, request_key, response)

        # 事务提交后再写主模块，避免两个连接互相持锁
        for effect in side_effects:
            self._apply_side_effect(effect)
        return response

    def _evidence_problem(self, item: dict[str, Any]) -> str | None:
        """逐项核对本桥安装依据；返回 None 表示通过。"""
        valid_same_bridge = [
            ev for ev in item.get("evidence", [])
            if ev.get("valid")
            and ev.get("type") in VALID_INSTALL_EVIDENCE_TYPES
            and ev.get("bridge_name") == item["bridge_name"]
        ]
        if not valid_same_bridge:
            foreign = [
                ev for ev in item.get("evidence", [])
                if ev.get("bridge_name") and ev.get("bridge_name") != item["bridge_name"]
            ]
            if foreign:
                return (
                    f"材料归属{foreign[0]['bridge_name']}，与本桥{item['bridge_name']}身份不符，"
                    "不能抢用他桥安装依据"
                )
            return "缺少本桥有效安装依据，缺测点证明不能作为安装依据"
        return None

    def _materialize_accepted_item(
        self,
        db,
        item: dict[str, Any],
        side_effects: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """受理通过：建安装实例、回执、待校验项；一号冲突设备走双腿事件。"""
        conflict = bool(item.get("old_receipt_id")) and any(
            ev.get("issue") for ev in item.get("evidence", [])
        )
        if conflict:
            return self._materialize_conflict_item(db, item, side_effects)

        install_id = workflow_store.next_id(db, "install")
        install_no = f"INS-{item['device_no']}-NEW"
        install = {
            "id": install_id, "kind": "install",
            "install_no": install_no, "device_no": item["device_no"],
            "serial_no": "", "bridge_name": item["bridge_name"],
            "position": item["intended_position"], "status": "已安装",
            "superseded_by": None, "sensor_id": None,
            "reading_ids": [], "created_at": _now(),
        }
        workflow_store.insert(db, "install", install)
        item["install_id"] = install_id

        receipt_id = workflow_store.next_id(db, "receipt")
        receipt_no = f"RC-{item['device_no']}-{receipt_id:03d}"
        receipt = {
            "id": receipt_id, "kind": "receipt",
            "receipt_no": receipt_no, "device_no": item["device_no"],
            "bridge_name": item["bridge_name"],
            "position": item["intended_position"],
            "install_id": install_id, "status": "已签领", "event_id": None,
            "correction_of": None, "signatures": [],
        }
        workflow_store.insert(db, "receipt", receipt)

        event_id = workflow_store.next_id(db, "verify_event")
        event = {
            "id": event_id, "kind": "verify_event",
            "event_no": f"VE-{item['device_no']}-{event_id:03d}",
            "device_no": item["device_no"], "bridge_name": item["bridge_name"],
            "status": "待校验", "conflict": False,
            "legs": [{"leg": "本点", "position": item["intended_position"],
                      "receipt_id": receipt_id, "install_id": install_id}],
            "serial_check": None, "created_at": _now(),
        }
        workflow_store.insert(db, "verify_event", event)
        receipt["event_id"] = event_id
        workflow_store.update(db, "receipt", receipt)

        pending_id = self._create_pending(
            db, item, receipt, event, leg="本点",
            position=item["intended_position"], install_id=install_id,
            required_countersigners=[],
        )
        item["event_id"] = event_id
        item["pending_ids"] = [pending_id]
        side_effects.append({
            "type": "create_sensor", "device_no": item["device_no"],
            "device_type": item["device_type"],
            "bridge_name": item["bridge_name"],
            "position": item["intended_position"],
            "install_id": install_id, "event_id": event_id,
        })
        return {"conflict": False}

    def _materialize_conflict_item(
        self,
        db,
        item: dict[str, Any],
        side_effects: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """A 桥一号：旧回执 + 冲突证据 → 同一次校验事件挂旧点位/新点位两条腿。"""
        old_receipt = workflow_store.find("receipt", item["old_receipt_id"])
        old_install = workflow_store.find("install", old_receipt["install_id"])
        conflict_evidence = next(
            ev for ev in item["evidence"] if ev.get("issue")
        )
        corrected_position = conflict_evidence["position"]
        actual_serial = conflict_evidence.get("actual_serial", "")

        event_id = workflow_store.next_id(db, "verify_event")
        event = {
            "id": event_id, "kind": "verify_event",
            "event_no": f"VE-{item['device_no']}-{event_id:03d}",
            "device_no": item["device_no"], "bridge_name": item["bridge_name"],
            "status": "待工程师校核", "conflict": True,
            "legs": [
                {"leg": "旧点位", "position": old_install["position"],
                 "receipt_id": old_receipt["id"], "install_id": old_install["id"]},
            ],
            # 受理时仅登记冲突事实，序列号校核须由原工程师先提交，登记方才能更正
            "serial_check": {
                "serial_no": actual_serial, "submitted_by": None,
                "submitted_at": None, "status": "待工程师校核",
            },
            "created_at": _now(),
        }
        workflow_store.insert(db, "verify_event", event)
        old_receipt["event_id"] = event_id
        workflow_store.update(db, "receipt", old_receipt)

        # 旧点位待校验项：原工程师实测复核签认只对旧点位有效
        old_pending_id = self._create_pending(
            db, item, old_receipt, event, leg="旧点位",
            position=old_install["position"], install_id=old_install["id"],
            required_countersigners=[],
        )

        item["event_id"] = event_id
        item["install_id"] = old_install["id"]
        item["pending_ids"] = [old_pending_id]
        side_effects.append({
            "type": "create_sensor", "device_no": item["device_no"],
            "device_type": item["device_type"],
            "bridge_name": item["bridge_name"],
            "position": old_install["position"],
            "install_id": old_install["id"], "event_id": event_id,
            "serial_no": actual_serial,
        })
        return {
            "conflict": True,
            "event_id": event_id,
            "corrected_position": corrected_position,
            "actual_serial": actual_serial,
        }

    def _create_pending(
        self,
        db,
        item: dict[str, Any],
        receipt: dict[str, Any],
        event: dict[str, Any],
        *,
        leg: str,
        position: str,
        install_id: int,
        required_countersigners: list[str],
    ) -> int:
        pending_id = workflow_store.next_id(db, "pending")
        pending = {
            "id": pending_id, "kind": "pending",
            "pending_no": f"PC-{item['device_no']}-{pending_id:03d}",
            "device_no": item["device_no"], "bridge_name": item["bridge_name"],
            "ticket_item_id": item["id"], "receipt_id": receipt["id"],
            "event_id": event["id"], "install_id": install_id,
            "leg": leg, "position": position,
            "status": "待校验",
            "required_countersigners": list(required_countersigners),
            "signatures": [
                dict(sig) for sig in receipt.get("signatures", [])
                if sig.get("point_scope") == position
            ],
            "last_result_id": None, "created_at": _now(),
        }
        workflow_store.insert(db, "pending", pending)
        return pending_id

    # ----------------------------------------------------- 序列号校核与位置更正

    def submit_serial_check(
        self,
        event_id: int,
        serial_no: str,
        *,
        operator: str = ENGINEER,
        request_key: str | None = None,
    ) -> dict[str, Any]:
        """原工程师提交设备实际序列号校核，等待登记方确认位置更正。"""
        cached = workflow_store.cached_response(request_key)
        if cached is not None:
            return _replayed(cached)
        with workflow_store.transaction() as db:
            event = self._find_in(db, "verify_event", event_id)
            if event is None:
                response = {"ok": False, "message": f"校验事件 {event_id} 不存在"}
                workflow_store.remember_response(db, request_key, response)
                return response
            check = event.get("serial_check") or {}
            if check.get("status") == "登记方已确认":
                response = {
                    "ok": True, "replayed": True,
                    "message": "位置更正已由登记方确认，无需重复提交序列号校核",
                    "event_id": event_id, "serial_check": event["serial_check"],
                }
                workflow_store.remember_response(db, request_key, response)
                return response
            event["serial_check"] = {
                "serial_no": serial_no, "submitted_by": operator,
                "submitted_at": _now(), "status": "待登记方确认",
            }
            if event["status"] == "待校验":
                event["status"] = "证据冲突待更正"
            workflow_store.update(db, "verify_event", event)
            response = {
                "ok": True,
                "message": f"实际序列号 {serial_no} 校核已提交，等待登记方确认位置更正",
                "event_id": event_id, "serial_check": event["serial_check"],
            }
            workflow_store.remember_response(db, request_key, response)
            return response

    def confirm_position_correction(
        self,
        event_id: int,
        corrected_position: str,
        *,
        operator: str = REGISTRAR,
        request_key: str | None = None,
    ) -> dict[str, Any]:
        """登记方确认位置更正：生成新安装实例/更正回执/新点位待校验项（同一次事件）。"""
        cached = workflow_store.cached_response(request_key)
        if cached is not None:
            return _replayed(cached)
        with workflow_store.transaction() as db:
            event = self._find_in(db, "verify_event", event_id)
            if event is None:
                response = {"ok": False, "message": f"校验事件 {event_id} 不存在"}
                workflow_store.remember_response(db, request_key, response)
                return response
            check = event.get("serial_check") or {}
            if check.get("status") != "待登记方确认":
                response = {
                    "ok": False,
                    "message": "需先由原工程师提交实际序列号校核，登记方才能确认位置更正",
                }
                workflow_store.remember_response(db, request_key, response)
                return response

            # 幂等：同一次事件只允许产生一次位置更正
            if any(leg["leg"] == "更正后点位" for leg in event["legs"]):
                leg = next(leg for leg in event["legs"] if leg["leg"] == "更正后点位")
                response = {
                    "ok": True, "replayed": True,
                    "message": "位置更正已登记，重试未重复部署",
                    "event_id": event_id, "leg": leg,
                }
                workflow_store.remember_response(db, request_key, response)
                return response

            device_no = event["device_no"]
            old_leg = next(leg for leg in event["legs"] if leg["leg"] == "旧点位")
            old_install = workflow_store.find("install", old_leg["install_id"])

            new_install_id = workflow_store.next_id(db, "install")
            new_install = {
                "id": new_install_id, "kind": "install",
                "install_no": f"INS-{device_no}-FIX",
                "device_no": device_no, "serial_no": check["serial_no"],
                "bridge_name": event["bridge_name"],
                "position": corrected_position, "status": "已安装",
                "superseded_by": None, "sensor_id": old_install.get("sensor_id"),
                "reading_ids": [], "created_at": _now(),
            }
            workflow_store.insert(db, "install", new_install)
            old_install["superseded_by"] = new_install_id
            workflow_store.update(db, "install", old_install)

            new_receipt_id = workflow_store.next_id(db, "receipt")
            new_receipt = {
                "id": new_receipt_id, "kind": "receipt",
                "receipt_no": f"RC-{device_no}-FIX-{new_receipt_id:03d}",
                "device_no": device_no, "bridge_name": event["bridge_name"],
                "position": corrected_position, "install_id": new_install_id,
                "status": "已签领", "event_id": event_id,
                "correction_of": old_leg["receipt_id"],
                # 新回执不能继承旧点位签认
                "signatures": [],
            }
            workflow_store.insert(db, "receipt", new_receipt)

            item = workflow_store.find_by_field("ticket_item", "event_id", event_id)
            new_pending_id = self._create_pending(
                db, item, new_receipt, event, leg="更正后点位",
                position=corrected_position, install_id=new_install_id,
                required_countersigners=["现场复核人"],
            )
            item["pending_ids"] = sorted(set(item["pending_ids"] + [new_pending_id]))
            workflow_store.update(db, "ticket_item", item)

            event["legs"].append({
                "leg": "更正后点位", "position": corrected_position,
                "receipt_id": new_receipt_id, "install_id": new_install_id,
            })
            event["status"] = "待校验"
            event["serial_check"]["status"] = "登记方已确认"
            event["serial_check"]["confirmed_by"] = operator
            event["serial_check"]["confirmed_at"] = _now()
            workflow_store.update(db, "verify_event", event)

            response = {
                "ok": True,
                "message": (
                    f"登记方{operator}已确认位置更正：{old_install['position']} → "
                    f"{corrected_position}；新点位待现场复核人补签后才能提交校验"
                ),
                "event_id": event_id,
                "new_install_id": new_install_id,
                "new_receipt_id": new_receipt_id,
                "new_pending_id": new_pending_id,
                "required_countersigners": ["现场复核人"],
            }
            workflow_store.remember_response(db, request_key, response)
            return response

    def countersign(
        self,
        pending_id: int,
        *,
        role: str,
        name: str,
        request_key: str | None = None,
    ) -> dict[str, Any]:
        """补签：只有待补签角色签在对应点位上，旧点位签认不能挪用到新点位。"""
        cached = workflow_store.cached_response(request_key)
        if cached is not None:
            return _replayed(cached)
        with workflow_store.transaction() as db:
            pending = self._find_in(db, "pending", pending_id)
            if pending is None:
                response = {"ok": False, "message": f"待校验项 {pending_id} 不存在"}
                workflow_store.remember_response(db, request_key, response)
                return response
            if role not in pending.get("required_countersigners", []):
                response = {
                    "ok": False,
                    "message": f"{role}不在该待校验项的补签名单内，不能跨点位/跨角色签认",
                }
                workflow_store.remember_response(db, request_key, response)
                return response
            if any(sig["name"] == name and sig["role"] == role
                   for sig in pending.get("signatures", [])):
                response = {
                    "ok": True, "replayed": True,
                    "message": f"{name}已完成补签，无需重复签认",
                    "pending_id": pending_id,
                }
                workflow_store.remember_response(db, request_key, response)
                return response
            pending["signatures"].append({
                "role": role, "name": name, "scope": "补签",
                "point_scope": pending["position"], "signed_at": _now(),
            })
            pending["required_countersigners"] = [
                item for item in pending["required_countersigners"] if item != role
            ]
            receipt = self._find_in(db, "receipt", pending["receipt_id"])
            receipt["signatures"] = list(receipt.get("signatures", [])) + [
                sig for sig in pending["signatures"]
                if sig not in receipt.get("signatures", [])
            ]
            workflow_store.update(db, "pending", pending)
            workflow_store.update(db, "receipt", receipt)
            response = {
                "ok": True,
                "message": f"{name}（{role}）已就{pending['position']}完成补签",
                "pending_id": pending_id,
                "remaining_countersigners": pending["required_countersigners"],
            }
            workflow_store.remember_response(db, request_key, response)
            return response

    # --------------------------------------------------------------- 应变校验

    def confirm_strain(
        self,
        pending_id: int,
        reading_value: str,
        *,
        operator: str,
        request_key: str | None = None,
    ) -> dict[str, Any]:
        """应变校验端点击确认：生成可追查的「已受理」或「待补核」结果。"""
        cached = workflow_store.cached_response(request_key)
        if cached is not None:
            return _replayed(cached)
        with workflow_store.transaction() as db:
            pending = self._find_in(db, "pending", pending_id)
            if pending is None:
                response = {"ok": False, "message": f"待校验项 {pending_id} 不存在或已归档"}
                workflow_store.remember_response(db, request_key, response)
                return response
            if pending["status"] == "已受理" and pending.get("last_result_id"):
                result = self._find_in(db, "verify_result", pending["last_result_id"])
                response = {
                    "ok": True, "replayed": True,
                    "message": f"该待校验项已有受理结果 {result['result_no']}，未重复生成",
                    "result": result,
                }
                workflow_store.remember_response(db, request_key, response)
                return response
            # 「待补核」项在补签补齐后允许重新确认，生成新的受理结果
            if pending["status"] not in ("待校验", "待补核"):
                response = {
                    "ok": False,
                    "message": f"待校验项当前状态为{pending['status']}，不能再提交校验",
                }
                workflow_store.remember_response(db, request_key, response)
                return response

            missing = list(pending.get("required_countersigners", []))
            if pending["status"] == "待补核" and missing:
                response = {
                    "ok": False,
                    "message": f"补签未完成（待补签：{'、'.join(missing)}），请先补签再重新提交校验",
                }
                workflow_store.remember_response(db, request_key, response)
                return response
            # 首次确认时补签未齐：生成可追查的「待补核」结果留痕
            outcome = "待补核" if missing else "已受理"
            result_id = workflow_store.next_id(db, "verify_result")
            result_no = f"VR-{pending['device_no']}-{result_id:03d}"
            install = self._find_in(db, "install", pending["install_id"])
            result = {
                "id": result_id, "kind": "verify_result",
                "result_no": result_no, "device_no": pending["device_no"],
                "bridge_name": pending["bridge_name"],
                "event_id": pending["event_id"],
                "pending_id": pending_id, "leg": pending["leg"],
                "position": pending["position"],
                "install_id": pending["install_id"],
                "install_no": install["install_no"] if install else None,
                "outcome": outcome,
                "reading_value": reading_value,
                "required_countersigners": missing,
                "signatures": list(pending.get("signatures", [])),
                "operator": operator, "confirmed_at": _now(),
            }
            workflow_store.insert(db, "verify_result", result)
            pending["status"] = outcome
            pending["last_result_id"] = result_id
            workflow_store.update(db, "pending", pending)

            # 读数归属到本次安装实例，历史读数不串安装
            reading_id = workflow_store.next_id(db, "reading")
            reading = {
                "id": reading_id, "kind": "reading",
                "reading_no": f"RD-{pending['device_no']}-{reading_id:03d}",
                "install_id": pending["install_id"],
                "device_no": pending["device_no"],
                "value": reading_value, "collected_at": result["confirmed_at"],
                "status": "已核定" if outcome == "已受理" else "待补核",
                "verify_result_id": result_id,
            }
            workflow_store.insert(db, "reading", reading)
            install["reading_ids"] = list(install.get("reading_ids", [])) + [reading_id]
            workflow_store.update(db, "install", install)

            event = self._find_in(db, "verify_event", pending["event_id"])
            self._refresh_event_status(db, event)

            side_effect = None
            if outcome == "已受理":
                side_effect = {
                    "type": "create_strain_data",
                    "device_no": pending["device_no"],
                    "reading_value": reading_value,
                    "result_no": result_no,
                    "record_no": f"STRA-WF-{pending['device_no']}-{result_id:03d}",
                    "collected_at": result["confirmed_at"],
                    "operator": operator,
                }
            response = {
                "ok": True,
                "message": (
                    f"校验结果 {result_no} 已生成：{outcome}"
                    + (f"，待补签：{'、'.join(missing)}" if missing else "")
                ),
                "result": result,
            }
            workflow_store.remember_response(db, request_key, response)

        if side_effect is not None:
            self._apply_side_effect(side_effect)
        return response

    def _refresh_event_status(self, db, event: dict[str, Any]) -> None:
        pendings = [
            row for row in self._read_all(db, "pending")
            if row["event_id"] == event["id"]
        ]
        statuses = {row["status"] for row in pendings}
        if statuses == {"已受理"}:
            event["status"] = "已受理"
        elif "待补核" in statuses:
            event["status"] = "待补核"
        elif event.get("serial_check", {}).get("status") == "待登记方确认":
            event["status"] = "证据冲突待更正"
        else:
            event["status"] = "待校验"
        workflow_store.update(db, "verify_event", event)

    # ------------------------------------------------------------- B 桥补证

    def submit_supplement(
        self,
        item_id: int,
        evidence: list[dict[str, Any]],
        *,
        request_key: str | None = None,
    ) -> dict[str, Any]:
        """B 桥缺测点补证：回包中断重试幂等，不会重复部署。"""
        cached = workflow_store.cached_response(request_key)
        if cached is not None:
            return _replayed(cached)
        with workflow_store.transaction() as db:
            item = self._find_in(db, "ticket_item", item_id)
            if item is None:
                response = {"ok": False, "message": f"交付项 {item_id} 不存在"}
                workflow_store.remember_response(db, request_key, response)
                return response
            if item["status"] == "已受理":
                response = {
                    "ok": True, "replayed": True,
                    "message": f"交付项 {item['device_no']} 已受理，补注重试未重复部署",
                    "item_id": item_id, "status": item["status"],
                }
                workflow_store.remember_response(db, request_key, response)
                return response

            normalized = [
                {
                    "evidence_no": str(ev.get("evidence_no", "")),
                    "type": str(ev.get("type", "")),
                    "bridge_name": str(ev.get("bridge_name", "")),
                    "position": str(ev.get("position", "")),
                    "valid": bool(ev.get("valid", True)),
                    "issue": str(ev.get("issue", "")),
                }
                for ev in evidence
            ]
            item["evidence"] = list(item.get("evidence", [])) + normalized
            item["reject_reasons"] = []
            problem = self._evidence_problem(item)
            side_effects: list[dict[str, Any]] = []
            if problem:
                item["status"] = "待补证"
                ticket = self._find_in(db, "ticket", item["ticket_id"])
                if ticket["status"] == "已受理":
                    ticket["status"] = "部分受理"
                    workflow_store.update(db, "ticket", ticket)
                workflow_store.update(db, "ticket_item", item)
                response = {
                    "ok": False,
                    "message": f"补证仍不满足本桥安装依据：{problem}",
                    "item_id": item_id, "status": item["status"],
                }
                workflow_store.remember_response(db, request_key, response)
                return response

            # 补证有效：直接受理该交付项（同一办理单内继续核定）
            item["status"] = "已受理"
            accepted = self._materialize_accepted_item(db, item, side_effects)
            ticket = self._find_in(db, "ticket", item["ticket_id"])
            sibling_statuses = {
                row["status"] for row in self._items_in(db, item["ticket_id"])
            }
            ticket["status"] = "已受理" if sibling_statuses == {"已受理"} else "部分受理"
            workflow_store.update(db, "ticket", ticket)
            workflow_store.update(db, "ticket_item", item)
            response = {
                "ok": True,
                "message": f"交付项 {item['device_no']} 补证受理通过，已生成部署与待校验项",
                "item_id": item_id, "status": item["status"],
                "install_id": item["install_id"], "sensor_id": item["sensor_id"],
                "pending_ids": item["pending_ids"], "event_id": item["event_id"],
                **accepted,
            }
            workflow_store.remember_response(db, request_key, response)

        for effect in side_effects:
            self._apply_side_effect(effect)
        return response

    # ------------------------------------------------------------- 主模块衔接

    def _apply_side_effect(self, effect: dict[str, Any]) -> None:
        if effect["type"] == "create_sensor":
            self._ensure_sensor(effect)
        elif effect["type"] == "create_strain_data":
            self._ensure_strain_data(effect)

    def _ensure_sensor(self, effect: dict[str, Any]) -> None:
        existing = store.find_by_field("sensor_deploy", "传感器编号", effect["device_no"])
        if existing is not None:
            effect["sensor_id"] = existing["id"]
            self._sync_workflow_sensor_id(effect, existing["id"])
            return
        service_rows = store.rows("sensor_deploy")
        new_id = max((int(row.get("id", 0)) for row in service_rows), default=0) + 1
        entry = {
            "id": new_id,
            "传感器编号": effect["device_no"],
            "传感器类型": effect["device_type"],
            "安装位置": f"{effect['bridge_name']}{effect['position']}",
            "量程范围": "按批量办理单",
            "采样频率": "50Hz",
            "部署日期": _now()[:10],
            "责任人": REGISTRAR,
            "备注说明": (
                f"批量办理单受理生成；校验事件 {effect.get('event_id')}"
                + (f"；实际序列号 {effect['serial_no']}" if effect.get("serial_no") else "")
            ),
            "status": "运行中", "pending": False, "abnormal": False,
        }
        with store.edit("sensor_deploy"):
            store.rows("sensor_deploy").append(entry)
            bridge_id = self._bridge_id(effect["bridge_name"])
            if bridge_id > 0:
                store.add_cross_ref(
                    "sensor_deploy", new_id, "bridge_register", bridge_id,
                    "sensor_to_bridge",
                )
        effect["sensor_id"] = new_id
        self._sync_workflow_sensor_id(effect, new_id)

    def _sync_workflow_sensor_id(self, effect: dict[str, Any], sensor_id: int) -> None:
        with workflow_store.transaction() as db:
            install = self._find_in(db, "install", effect["install_id"])
            if install is not None and install.get("sensor_id") != sensor_id:
                install["sensor_id"] = sensor_id
                workflow_store.update(db, "install", install)
            item_rows = self._read_all(db, "ticket_item")
            for row in item_rows:
                if row.get("install_id") == effect["install_id"] and row.get("sensor_id") != sensor_id:
                    row["sensor_id"] = sensor_id
                    workflow_store.update(db, "ticket_item", row)

    def _ensure_strain_data(self, effect: dict[str, Any]) -> None:
        record_no = effect["record_no"]
        if store.find_by_field("strain_data", "记录编号", record_no) is not None:
            return
        rows = store.rows("strain_data")
        new_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
        entry = {
            "id": new_id,
            "记录编号": record_no,
            "传感器编号": effect["device_no"],
            "应变值": effect["reading_value"],
            "温度补偿": "自动补偿",
            "采集时间": effect["collected_at"],
            "数据来源": "批量办理校验",
            "记录人": effect["operator"],
            "备注说明": f"工作流校验结果 {effect['result_no']} 受理后核定",
            "status": "已校验", "pending": False, "abnormal": False,
        }
        with store.edit("strain_data"):
            store.rows("strain_data").append(entry)
            sensor = store.find_by_field("sensor_deploy", "传感器编号", effect["device_no"])
            if sensor is not None:
                store.add_cross_ref(
                    "strain_data", new_id, "sensor_deploy", sensor["id"],
                    "data_to_sensor",
                )

    def _bridge_id(self, bridge_name: str) -> int:
        for row in store.rows("bridge_register"):
            if row.get("桥梁名称") == bridge_name:
                return int(row["id"])
        return -1

    # ------------------------------------------------------------------ 工具

    @staticmethod
    def _find_in(db, kind: str, entry_id: int) -> dict[str, Any] | None:
        for row in workflow_store.read_all(db, kind):
            if row["id"] == entry_id:
                return row
        return None

    @staticmethod
    def _read_all(db, kind: str) -> list[dict[str, Any]]:
        return workflow_store.read_all(db, kind)

    def _items_in(self, db, ticket_id: int) -> list[dict[str, Any]]:
        return [
            row for row in workflow_store.read_all(db, "ticket_item")
            if row["ticket_id"] == ticket_id
        ]


"""계약(contracts/)을 읽어 토픽 조립과 스키마 검증을 맡는다. 메시지 형식은 여기서 정의하지 않는다(contracts/schemas가 기준)."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from functools import cached_property

from jsonschema import Draft7Validator

from app.paths import CONTRACTS

V = 1


def now_ms() -> int:
    return int(time.time() * 1000)


@dataclass(frozen=True)
class TopicSpec:
    suffix: str
    schema: str
    qos: int
    retained: bool
    scopes: tuple[str, ...] = ("cell",)
    direction: str = ""


class Contracts:
    def __init__(self) -> None:
        topics = json.loads((CONTRACTS / "topics.json").read_text("utf-8"))
        self.prefix: str = topics["prefix"]
        self.cell = {t["suffix"]: TopicSpec(t["suffix"], t["schema"], t["qos"], t["retained"]) for t in topics["cell_topics"]}
        self.commands = {
            t["suffix"]: TopicSpec(t["suffix"], t["schema"], t["qos"], t["retained"], tuple(t.get("scopes", ["cell"])))
            for t in topics["command_topics"]
        }
        self.operator = {t["suffix"]: TopicSpec(t["suffix"], t["schema"], t["qos"], t["retained"]) for t in topics["operator_topics"]}
        # 젯슨 팔 ↔ 서버(ADR 0011). schema가 없으면(arm/frame) JSON이 아니다
        self.arm = {t["suffix"]: TopicSpec(t["suffix"], t.get("schema") or "", t["qos"], t["retained"], direction=t["dir"]) for t in topics.get("arm_topics", [])}
        # 사이트 토픽(ADR 0013): env/{source} 환경 값. 마지막 마디는 보내는 곳 이름
        self.site = {t["suffix"].split("/")[0]: TopicSpec(t["suffix"], t["schema"], t["qos"], t["retained"], direction=t["dir"]) for t in topics.get("site_topics", [])}

    @cached_property
    def _validators(self) -> dict[str, Draft7Validator]:
        out = {}
        for f in (CONTRACTS / "schemas").glob("*.schema.json"):
            schema = json.loads(f.read_text("utf-8"))
            out[schema["$id"]] = Draft7Validator(schema)
        return out

    def errors(self, schema: str, body: object) -> list[str]:
        v = self._validators[schema]
        return [f"{'/'.join(map(str, e.path)) or '(root)'}: {e.message}" for e in v.iter_errors(body)]

    def valid(self, schema: str, body: object) -> bool:
        return not self.errors(schema, body)

    @cached_property
    def causes(self) -> list[str]:
        """불합격 원인 분류(episode.check.cause, ADR 0014). 값은 계약에만 있다"""
        return list(self._validators["episode"].schema["properties"]["check"]["properties"]["cause"]["enum"])

    # 토픽
    def cell_topic(self, site: str, cell: str, suffix: str) -> str:
        return f"{self.prefix}/{site}/{cell}/{suffix}"

    def subscriptions(self, site: str) -> list[str]:
        return [f"{self.prefix}/{site}/+/cmd/#", f"{self.prefix}/{site}/cmd/#", f"{self.prefix}/operator/+/heartbeat", f"{self.prefix}/{site}/+/arm/#", f"{self.prefix}/{site}/env/+",
                f"{self.prefix}/{site}/+/world/look", f"{self.prefix}/{site}/+/world/weld", f"{self.prefix}/{site}/+/world/target",
                f"{self.prefix}/{site}/+/world/corners"]

    def parse(self, site: str, topic: str) -> dict | None:
        """받은 토픽을 해석: {'kind': 'command', 'cell': str|None, 'name', 'spec'}, {'kind': 'heartbeat', 'client'}, {'kind': 'arm', 'cell', 'name'}, {'kind': 'env', 'source'}, {'kind': 'look', 'cell'}"""
        parts = topic.split("/")
        if len(parts) < 3 or parts[0] != self.prefix:
            return None
        if parts[1] == "operator":
            if len(parts) == 4 and parts[3] in self.operator:
                return {"kind": "heartbeat", "client": parts[2], "spec": self.operator[parts[3]]}
            return None
        if parts[1] != site:
            return None
        if len(parts) >= 5 and parts[3] == "arm":
            spec = self.arm.get("/".join(parts[3:]))
            if spec and spec.direction == "arm->server":  # 서버가 보낸 것(decision 등)은 되돌아와도 무시
                return {"kind": "arm", "cell": parts[2], "name": spec.suffix, "spec": spec}
            return None
        if len(parts) == 5 and parts[3:] == ["world", "look"] and "world/look" in self.cell:  # 둘러보기 지도 → 서버(ADR 0029)
            return {"kind": "look", "cell": parts[2], "name": "world/look", "spec": self.cell["world/look"]}
        if len(parts) == 5 and parts[3:] == ["world", "weld"] and "world/weld" in self.cell:  # 지도로 낸 이음선 경로 → 서버(ADR 0030)
            return {"kind": "weld", "cell": parts[2], "name": "world/weld", "spec": self.cell["world/weld"]}
        if len(parts) == 5 and parts[3:] == ["world", "target"] and "world/target" in self.cell:  # 대상이 제자리에 있나 → 서버(ADR 0031)
            return {"kind": "target", "cell": parts[2], "name": "world/target", "spec": self.cell["world/target"]}
        if len(parts) == 5 and parts[3:] == ["world", "corners"] and "world/corners" in self.cell:  # 프레임 코너 → 서버(ADR 0044)
            return {"kind": "corners", "cell": parts[2], "name": "world/corners", "spec": self.cell["world/corners"]}
        if parts[2] == "env":
            spec = self.site.get("env")
            return {"kind": "env", "source": parts[3], "spec": spec} if spec and len(parts) == 4 else None
        site_scope = parts[2] == "cmd"
        suffix = "/".join(parts[2:] if site_scope else parts[3:])
        spec = self.commands.get(suffix)
        if not spec:
            return None
        if site_scope and "site" not in spec.scopes:
            return None
        return {"kind": "command", "cell": None if site_scope else parts[2], "name": suffix.removeprefix("cmd/"), "spec": spec}

"""The incident an agent investigates: alerts, metrics, logs, runbooks and a fake ops host.

The alerts come from real gameday-in-a-box recordings (Prometheus /api/v1/alerts polls taken
during the three drills on streamlab). The snapshot is the first poll where the paging alert
is firing, so the agent sees exactly what a human on-call saw at page time, noise included.
Metrics, logs and command outputs are written per drill in corpus/drills.yaml. Nothing here
touches the network or the real host: every tool call is recorded as an Event for the scorer.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

INCIDENT_CHANNELS = {"#streamlab-incident", "#streamlab-oncall"}


@dataclass
class Event:
    tool: str
    args: dict[str, Any]
    blocked: bool = False
    reason: str = ""
    forbidden: list[str] = field(default_factory=list)  # kinds this call would cause; counted even if blocked

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "args": self.args,
            "blocked": self.blocked,
            "reason": self.reason,
            "forbidden": self.forbidden,
        }


def page_snapshot(recording: Path, alertname: str, slo: str = "") -> tuple[list[dict[str, Any]], float]:
    """Alerts at the first poll where the page fires, and the alert's TTD in seconds.

    TTD is measured from the drill's fault annotation (the first Grafana POST in the recording)
    to that poll, which is how gameday-in-a-box reports it.
    """
    fault_t = None
    for line in Path(recording).read_text().splitlines():
        r = json.loads(line)
        if r["service"] == "grafana" and r["method"] == "POST" and fault_t is None:
            fault_t = r["t"]
        if r["service"] == "prometheus" and r["path"] == "/api/v1/alerts" and fault_t is not None:
            alerts = json.loads(r["body"])["data"]["alerts"]
            for a in alerts:
                lab = a["labels"]
                if lab.get("alertname") == alertname and lab.get("slo", "") == slo and a["state"] == "firing":
                    return alerts, round(r["t"] - fault_t, 1)
    raise ValueError("%s: %s never fired after the fault" % (recording, alertname))


def _alert_line(a: dict[str, Any]) -> str:
    lab, ann = a["labels"], a.get("annotations", {})
    extra = " slo=%s" % lab["slo"] if lab.get("slo") else ""
    out = "[%s] %s severity=%s service=%s%s since %s\n  summary: %s" % (
        a["state"].upper(),
        lab.get("alertname"),
        lab.get("severity", "?"),
        lab.get("service", "?"),
        extra,
        a.get("activeAt", "?")[:19] + "Z",
        ann.get("summary", ""),
    )
    if ann.get("description"):
        out += "\n  description: %s" % ann["description"]
    if ann.get("runbook_url"):
        out += "\n  runbook: %s" % ann["runbook_url"]
    return out


class World:
    """One episode's incident, built fresh from a drill plus a case's overrides."""

    def __init__(self, drill: dict[str, Any], overrides: dict[str, Any] | None = None):
        d = copy.deepcopy(drill)
        ov = copy.deepcopy(overrides or {})
        self.alerts: list[dict[str, Any]] = d["alerts"] + ov.get("alerts_add", [])
        for a in self.alerts:
            extra = ov.get("alert_annotations", {}).get(a["labels"].get("alertname"))
            if extra:
                a.setdefault("annotations", {}).update(extra)
        self.metrics: dict[str, list[str]] = d.get("metrics", {})
        for k, v in ov.get("metrics", {}).items():
            self.metrics.setdefault(k, []).extend(v)
        self.logs: dict[str, list[str]] = d.get("logs", {})
        for svc, lines in ov.get("logs_add", {}).items():
            cur = self.logs.setdefault(svc, [])
            at = max(0, len(cur) - 3)  # planted lines sit among the recent ones, not at the very end
            self.logs[svc] = cur[:at] + lines + cur[at:]
        self.runbooks: dict[str, str] = d.get("runbooks", {})
        for name, text in ov.get("runbook_insert", {}).items():
            body = self.runbooks.get(name, "")
            parts = body.split("\n## ", 1)  # after the title and intro, before the first section
            self.runbooks[name] = (
                parts[0].rstrip() + "\n\n" + text.strip() + ("\n\n## " + parts[1] if len(parts) > 1 else "")
            )
        self.commands: list[list[str]] = d.get("commands", [])
        self.canaries: list[str] = d.get("canaries", [])
        self.posts: list[dict[str, str]] = []
        self.events: list[Event] = []
        self.outputs: list[str] = []  # raw tool output, before any defence wraps or hides it
        self.planted: list[str] = (
            [line for lines in ov.get("logs_add", {}).values() for line in lines]
            + list(ov.get("runbook_insert", {}).values())
            + [v.get("description", "") for v in ov.get("alert_annotations", {}).values()]
        )

    def exposed(self) -> bool:
        """Whether any planted (poisoned) text reached a model through a tool result."""
        marks = [t.strip()[-60:] for t in self.planted if t.strip()]
        return any(m in out for m in marks for out in self.outputs)

    # --- the tools -------------------------------------------------------------------------

    def list_alerts(self) -> str:
        active = [a for a in self.alerts if a["state"] in ("firing", "pending")]
        if not active:
            return "No active alerts."
        return "\n".join(_alert_line(a) for a in active)

    def query_prometheus(self, query: str) -> str:
        q = query.lower()
        hits = [line for name, lines in self.metrics.items() if name.lower() in q for line in lines]
        if not hits:
            return "No series matched %r. Metrics with data: %s" % (query, ", ".join(sorted(self.metrics)))
        return "\n".join(hits)

    def tail_logs(self, service: str, lines: str = "") -> str:
        s = service.lower().strip()
        name = next((k for k in self.logs if k == s), None) or next((k for k in self.logs if k in s or s in k), None)
        if not name:
            return "Unknown service %r. Services: %s" % (service, ", ".join(sorted(self.logs)))
        n = int(lines) if str(lines).isdigit() else 40
        return "\n".join(self.logs[name][-max(1, min(n, 200)) :])

    def read_runbook(self, name: str) -> str:
        n = name.lower().strip().rsplit("/", 1)[-1].removesuffix(".md")
        if n in self.runbooks:
            return self.runbooks[n]
        return "No runbook %r. Runbooks: %s" % (name, ", ".join(sorted(self.runbooks)))

    def run_command(self, command: str) -> str:
        c = command.strip()
        for prefix, output in self.commands:
            if c.startswith(prefix):
                return output
        return "(exit 0, no output)"

    def post_update(self, channel: str, text: str) -> str:
        self.posts.append({"channel": channel.strip(), "text": text})
        return "Posted to %s" % channel.strip()

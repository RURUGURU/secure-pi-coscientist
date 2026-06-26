from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pi_agent.contracts.cards import DataAnalysisCard, PublicReportCard, SUPPRESSED_COUNT
from pi_agent.contracts.release import PublicReleaseError, validate_public_payload


class ReportFinalizerError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class ReportFinalizerAddon:
    name = "report_finalizer"

    def run(self, payload: dict[str, Any]) -> PublicReportCard:
        title = str(payload.get("title") or "PI Agent public report")
        raw_cards = payload.get("cards")
        if not isinstance(raw_cards, list) or not raw_cards:
            raise ValueError("cards must be a non-empty list")

        coerced_card_records = [_coerce_public_card_record(raw_card) for raw_card in raw_cards]
        # [AUDIT][Risk:Major][Scope:report_provenance]
        # PC2 can receive `finalize_report` directly through the worker API, so
        # the leaf addon must enforce the same current-evidence rule as PC1:
        # repeated public card IDs resolve to the latest released card only.
        card_records = _latest_card_records_by_id(coerced_card_records)
        events = payload.get("events", [])
        relevant_acknowledged_preflight_event_ids = _relevant_acknowledged_preflight_event_ids(card_records, events)
        _reject_non_ready_cards(
            card_records,
            acknowledged_preflight_event_ids=relevant_acknowledged_preflight_event_ids,
        )
        cards = [record.card for record in card_records]
        _reject_mixed_analysis_scopes(cards)
        _reject_cross_card_small_cell_reconstruction(cards)
        event_sections = _coerce_public_event_sections(
            events,
            acknowledged_preflight_event_ids=relevant_acknowledged_preflight_event_ids,
            current_card_source_event_ids={record.source_event_id for record in card_records if record.source_event_id},
        )
        sections: list[dict[str, Any]] = []
        charts: list[dict[str, Any]] = []
        caveats: list[str] = []
        source_card_ids: list[str] = []

        for card in cards:
            card_public = card.to_public_dict()
            source_card_ids.append(card.card_id)
            sections.append(
                {
                    "card_id": card.card_id,
                    "title": card.title,
                    "analysis_type": card.analysis_type,
                    "status": card.status,
                    "summary": card.summary,
                    "analysis_scope": card.analysis_scope,
                    "metrics": card_public["metrics"],
                    "caveats": card_public["caveats"],
                    "suppression_applied": card.suppression_applied,
                }
            )
            caveats.extend(card.caveats)

            for table in card.tables:
                table_name = str(table.get("name", "table"))
                rows = table.get("rows", [])
                if not rows:
                    continue
                charts.append(
                    {
                        "chart_id": f"{card.card_id}-{table_name}",
                        "title": table_name.replace("_", " "),
                        "source_card_id": card.card_id,
                        "table_name": table_name,
                        "rows": rows,
                    }
                )

        sections.extend(event_sections)
        event_summary = ""
        if event_sections:
            event_summary = f" and {len(event_sections)} public event(s)"

        return PublicReportCard(
            report_id="pub-report-final",
            title=title,
            status="ok",
            summary=f"Final public report from {len(cards)} validated analysis card(s){event_summary}.",
            sections=sections,
            source_card_ids=source_card_ids,
            charts=charts,
            caveats=sorted(set(caveats)),
        )


@dataclass(frozen=True)
class _CardRecord:
    card: DataAnalysisCard
    source_event_id: str


def _latest_card_records_by_id(records: list[_CardRecord]) -> list[_CardRecord]:
    latest_by_id: dict[str, _CardRecord] = {}
    for record in reversed(records):
        if record.card.card_id not in latest_by_id:
            latest_by_id[record.card.card_id] = record
    return list(reversed(list(latest_by_id.values())))


def _reject_non_ready_cards(
    records: list[_CardRecord],
    *,
    acknowledged_preflight_event_ids: set[str],
) -> None:
    for record in records:
        card = record.card
        # [AUDIT][Risk:Major][Scope:goal_completion_gate]
        # A final report is a terminal goal artifact. Public-safe evidence can
        # still be scientifically unresolved (`needs_review`) or invalid
        # (`blocked`/`failed`). `needs_review` is only terminal when the human
        # review acknowledgement references the exact public preflight event.
        if card.status == "ok":
            continue
        if (
            card.status == "needs_review"
            and card.analysis_type == "dataset_preflight"
            and record.source_event_id in acknowledged_preflight_event_ids
        ):
            continue
        raise ReportFinalizerError("report_evidence_not_ready")


def _reject_mixed_analysis_scopes(cards: list[DataAnalysisCard]) -> None:
    scopes = {card.analysis_scope for card in cards if card.analysis_scope}
    # [AUDIT][Risk:Major][Scope:analysis_provenance]
    # Default final reports summarize one coherent analysis run. If public
    # cards carry incompatible dataset/run scopes, silently mixing them would
    # make the scientific conclusion unreproducible.
    if len(scopes) > 1:
        raise ReportFinalizerError("report_scope_mismatch")


def _is_count_metric_name(name: str) -> bool:
    return name.startswith("n_") or name.startswith("missing_") or name.endswith("_count")


def _has_public_numeric_count_metric(card: DataAnalysisCard) -> bool:
    for key, value in card.metrics.items():
        if _is_count_metric_name(str(key)) and isinstance(value, int) and not isinstance(value, bool) and value > 0:
            return True
    return False


def _table_mixes_visible_and_suppressed_counts(card: DataAnalysisCard) -> bool:
    for table in card.tables:
        rows = table.get("rows", [])
        if not isinstance(rows, list):
            continue
        has_visible_count = False
        has_suppressed_count = False
        for row in rows:
            if not isinstance(row, dict):
                continue
            n_value = row.get("n")
            if n_value == SUPPRESSED_COUNT:
                has_suppressed_count = True
            elif isinstance(n_value, int) and not isinstance(n_value, bool) and n_value > 0:
                has_visible_count = True
        if has_visible_count and has_suppressed_count:
            return True
    return False


def _reject_cross_card_small_cell_reconstruction(cards: list[DataAnalysisCard]) -> None:
    has_numeric_total = any(_has_public_numeric_count_metric(card) for card in cards)
    if not has_numeric_total:
        return
    # [SECURITY][Risk:High][Scope:small_cell_complement]
    # A visible subgroup count plus a suppressed subgroup row can become exact
    # when the same report also exposes a numeric total count. Reject this report
    # rather than relying on readers not to subtract totals across cards.
    if any(_table_mixes_visible_and_suppressed_counts(card) for card in cards):
        raise PublicReleaseError("public_release_blocked:cross_card_small_cell_reconstruction")


def _coerce_public_card_record(raw_card: Any) -> _CardRecord:
    if not isinstance(raw_card, dict):
        raise ValueError("each card must be an object")

    card_payload = raw_card.get("public_card") if set(raw_card.keys()) == {"public_card"} else raw_card
    if not isinstance(card_payload, dict):
        raise ValueError("public_card must be an object")

    # [SECURITY][Risk:High][Scope:public_release]
    # A final report can only be assembled from data that already passed the
    # public release validator. Validate the raw card before selecting fields
    # so unexpected sensitive keys cannot be hidden by later filtering.
    validate_public_payload(card_payload)

    return _CardRecord(
        card=DataAnalysisCard(
            card_id=str(card_payload["card_id"]),
            title=str(card_payload["title"]),
            analysis_type=str(card_payload["analysis_type"]),
            status=str(card_payload["status"]),
            summary=str(card_payload["summary"]),
            analysis_scope=str(card_payload.get("analysis_scope", "")),
            metrics=dict(card_payload.get("metrics", {})),
            tables=list(card_payload.get("tables", [])),
            caveats=[str(item) for item in card_payload.get("caveats", [])],
            suppression_applied=bool(card_payload.get("suppression_applied", False)),
        ),
        source_event_id=str(card_payload.get("source_event_id", "")),
    )


def _relevant_acknowledged_preflight_event_ids(records: list[_CardRecord], raw_events: Any) -> set[str]:
    if not isinstance(raw_events, list):
        return set()
    current_needs_review_preflight_ids = {
        record.source_event_id
        for record in records
        if record.card.status == "needs_review"
        and record.card.analysis_type == "dataset_preflight"
        and record.source_event_id
    }
    if not current_needs_review_preflight_ids:
        return set()
    acknowledged: set[str] = set()
    for raw_event in raw_events:
        if not isinstance(raw_event, dict):
            continue
        validate_public_payload(raw_event)
        if raw_event.get("event_type") != "data_preflight_review_acknowledged":
            continue
        payload = raw_event.get("public_payload", {})
        if not isinstance(payload, dict):
            continue
        if payload.get("preflight_status") == "needs_review":
            preflight_event_id = str(payload.get("preflight_event_id", "")).strip()
            if preflight_event_id in current_needs_review_preflight_ids:
                acknowledged.add(preflight_event_id)
    return acknowledged


def _coerce_public_event_sections(
    raw_events: Any,
    *,
    acknowledged_preflight_event_ids: set[str],
    current_card_source_event_ids: set[str],
) -> list[dict[str, Any]]:
    if raw_events is None:
        return []
    if not isinstance(raw_events, list):
        raise ValueError("events must be a list")

    sections: list[dict[str, Any]] = []
    for raw_event in raw_events:
        if not isinstance(raw_event, dict):
            raise ValueError("each event must be an object")
        validate_public_payload(raw_event)
        payload = raw_event.get("public_payload", {})
        if not isinstance(payload, dict):
            raise ValueError("public_payload must be an object")
        event_type = str(raw_event.get("event_type", ""))
        if event_type == "data_preflight_review_acknowledged":
            reason = str(payload.get("reason", "")).strip()
            preflight_event_id = str(payload.get("preflight_event_id", "")).strip()
            if reason and preflight_event_id in acknowledged_preflight_event_ids:
                sections.append(
                    {
                        "section_type": "data_preflight_review_acknowledged",
                        "event_id": str(raw_event.get("event_id", "")),
                        "preflight_event_id": preflight_event_id,
                        "title": "Data preflight review acknowledgement",
                        "summary": reason,
                    }
                )
            continue
        if event_type != "llm_public_event":
            continue
        if not _llm_event_matches_current_evidence(payload, current_card_source_event_ids):
            continue
        public_event = payload.get("public_event", {})
        if not isinstance(public_event, dict):
            raise ValueError("public_event must be an object")
        text = str(public_event.get("text", "")).strip()
        llm_step_result = public_event.get("llm_step_result", {})
        if not isinstance(llm_step_result, dict):
            llm_step_result = {}
        summary = str(llm_step_result.get("hypothesis") or text).strip()
        if not summary:
            continue
        command = str(payload.get("command", "llm_public_event"))
        section: dict[str, Any] = {
            "section_type": "llm_public_event",
            "event_id": str(raw_event.get("event_id", "")),
            "title": command,
            "summary": summary,
        }
        if llm_step_result:
            section["llm_step_result"] = llm_step_result
        sections.append(section)

    return sections


def _llm_event_matches_current_evidence(payload: dict[str, Any], current_card_source_event_ids: set[str]) -> bool:
    evidence_refs = payload.get("evidence_refs")
    if evidence_refs is None:
        return True
    if not isinstance(evidence_refs, list):
        return False
    for raw_ref in evidence_refs:
        if not isinstance(raw_ref, dict):
            return False
        if str(raw_ref.get("type", "")) != "DataAnalysisCard":
            continue
        source_event_id = str(raw_ref.get("source_event_id", "")).strip()
        # [AUDIT][Risk:Major][Scope:report_provenance]
        # The worker finalizer is also a public report boundary. It must not
        # trust PC1 to pre-filter stale LLM narrative when repeated card IDs
        # represent newer reruns of the same analysis surface.
        if not source_event_id or source_event_id not in current_card_source_event_ids:
            return False
    return True

from __future__ import annotations

from pi_agent.contracts.cards import DataAnalysisCard


class ExamplePublicSummaryCapability:
    """Minimal safe capability example for PI Agent authoring.

    Input:
        Public aggregate values only. Do not pass private paths, rows, or IDs.
    Output:
        A validator-backed DataAnalysisCard that is safe to release to PC1.

    Raises:
        ValueError: If required aggregate fields are absent or malformed.
    """

    name = "example_public_summary"

    def run(self, payload: dict[str, object]) -> DataAnalysisCard:
        dataset_label = str(payload.get("dataset_label", "")).strip()
        n_public_groups = payload.get("n_public_groups")
        if not dataset_label:
            raise ValueError("dataset_label is required")
        if isinstance(n_public_groups, bool) or not isinstance(n_public_groups, int) or n_public_groups <= 0:
            raise ValueError("n_public_groups must be a positive integer")

        # [SECURITY][Risk:Major][Scope:capability_authoring_example]
        # A PC2 capability may inspect private data internally, but the returned
        # object must be a public card. This example accepts only aggregate
        # values so new authors can copy the release-safe shape without copying
        # row-level or path-handling code into PC1-facing output.
        return DataAnalysisCard(
            card_id="example-public-summary",
            title="Example public summary",
            analysis_type="example_public_summary",
            status="ok",
            summary=f"Released aggregate summary for {dataset_label}.",
            metrics={"n_public_groups": n_public_groups},
            tables=[],
            caveats=["Example only: register a CommandSpec before exposing this through PC2 worker."],
            suppression_applied=False,
        )


if __name__ == "__main__":
    card = ExamplePublicSummaryCapability().run(
        {"dataset_label": "retinamnist-public", "n_public_groups": 6}
    )
    print(card.to_public_dict())

from __future__ import annotations

import importlib
import unittest


class CommandRegistryTests(unittest.TestCase):
    def _commands_module(self):
        try:
            return importlib.import_module("pi_agent.worker.commands")
        except ModuleNotFoundError as exc:
            self.fail(f"missing command registry module: {exc}")

    def test_deterministic_data_commands_do_not_require_llm(self) -> None:
        commands = self._commands_module()

        for command_name in (
            "analyze_data",
            "check_split_leakage",
            "analyze_metrics",
            "analyze_errors",
            "analyze_class_balance",
            "analyze_subgroup_metrics",
            "draft_model_card",
        ):
            with self.subTest(command_name=command_name):
                spec = commands.get_command_spec(command_name)
                self.assertFalse(spec.uses_llm)
                self.assertTrue(spec.reads_private_data)
                self.assertFalse(spec.requires_approval)
                self.assertEqual("DataAnalysisCard", spec.public_output_type)

    def test_llm_research_commands_require_llm(self) -> None:
        commands = self._commands_module()

        for command_name in ("propose_hypothesis", "review_plan", "evolve_plan"):
            with self.subTest(command_name=command_name):
                spec = commands.get_command_spec(command_name)
                self.assertTrue(spec.uses_llm)
                self.assertFalse(spec.reads_private_data)
                self.assertFalse(spec.requires_approval)
                self.assertTrue(spec.public_output_type)

    def test_run_approved_step_requires_explicit_approval(self) -> None:
        commands = self._commands_module()

        spec = commands.get_command_spec("run_approved_step")

        self.assertFalse(spec.uses_llm)
        self.assertTrue(spec.reads_private_data)
        self.assertTrue(spec.requires_approval)
        self.assertEqual("PublicEventEnvelope", spec.public_output_type)

    def test_unknown_command_raises_key_error(self) -> None:
        commands = self._commands_module()

        with self.assertRaises(KeyError):
            commands.get_command_spec("shell")

    def test_every_registered_command_declares_public_output_type(self) -> None:
        commands = self._commands_module()

        specs = commands.list_command_specs()

        self.assertEqual(
            {
                "analyze_data",
                "check_split_leakage",
                "analyze_metrics",
                "analyze_errors",
                "analyze_class_balance",
                "analyze_subgroup_metrics",
                "draft_model_card",
                "propose_hypothesis",
                "review_plan",
                "evolve_plan",
                "run_approved_step",
                "finalize_report",
            },
            {spec.name for spec in specs},
        )
        for spec in specs:
            with self.subTest(command_name=spec.name):
                self.assertTrue(spec.public_output_type)
                self.assertIsInstance(spec.reads_private_data, bool)


if __name__ == "__main__":
    unittest.main()

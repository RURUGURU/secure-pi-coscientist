from __future__ import annotations

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


class PC2DeploymentTemplateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(__file__).resolve().parents[1]
        self.deploy_dir = self.root / "deploy" / "pc2"

    def test_pc2_deployment_templates_exist(self) -> None:
        expected = {
            ".env.example",
            "docker-compose.gpu.yml",
            "pi-agent-worker.service",
            "pi-agent-worker.user.service",
            "quickstart-user-service.sh",
            "run-worker-from-env.sh",
            "run-worker-tmux.sh",
            "README.ko.md",
        }

        self.assertEqual(expected, {path.name for path in self.deploy_dir.iterdir() if path.is_file()})

    def test_llama_compose_is_gpu_and_loopback_only(self) -> None:
        compose = (self.deploy_dir / "docker-compose.gpu.yml").read_text(encoding="utf-8")
        env_example = (self.deploy_dir / ".env.example").read_text(encoding="utf-8")

        self.assertIn("LLAMA_CPP_IMAGE=ghcr.io/ggml-org/llama.cpp:server-cuda", env_example)
        self.assertIn("image: ${LLAMA_CPP_IMAGE}", compose)
        self.assertIn("gpus: all", compose)
        self.assertIn("network_mode: host", compose)
        self.assertIn('"127.0.0.1"', compose)
        self.assertIn("pi-agent-llama-gpu", compose)
        self.assertNotIn("0.0.0.0", compose)
        self.assertNotIn("PI_AGENT_WORKER_TOKEN", compose)

    def test_worker_service_uses_env_file_and_wrapper(self) -> None:
        service = (self.deploy_dir / "pi-agent-worker.service").read_text(encoding="utf-8")

        self.assertIn("EnvironmentFile=/etc/secure-pi-coscientist/pc2-worker.env", service)
        self.assertIn("run-worker-from-env.sh", service)
        self.assertIn("Restart=on-failure", service)
        self.assertNotIn("--dataset-manifest", service)
        self.assertNotIn("--metrics-file", service)
        self.assertNotIn("--public-artifact", service)

    def test_worker_user_service_uses_home_env_file_and_wrapper(self) -> None:
        service = (self.deploy_dir / "pi-agent-worker.user.service").read_text(encoding="utf-8")

        self.assertIn("EnvironmentFile=%h/secure-pi-coscientist/.runtime/worker.env", service)
        self.assertIn("%h/secure-pi-coscientist/deploy/pc2/run-worker-from-env.sh", service)
        self.assertIn("Restart=on-failure", service)
        self.assertNotIn("User=pi-agent", service)
        self.assertNotIn("--token", service)
        self.assertNotIn("--dataset-manifest", service)
        self.assertNotIn("--metrics-file", service)
        self.assertNotIn("--public-artifact", service)

    def test_worker_wrapper_keeps_registry_paths_out_of_process_argv(self) -> None:
        wrapper = (self.deploy_dir / "run-worker-from-env.sh").read_text(encoding="utf-8")

        self.assertIn("export PI_DATASET_MANIFESTS", wrapper)
        self.assertIn("export PI_METRICS_FILES", wrapper)
        self.assertIn("export PI_PUBLIC_ARTIFACTS", wrapper)
        self.assertIn("scripts/run_secure_worker.py", wrapper)
        self.assertIn("--host", wrapper)
        self.assertIn("--port", wrapper)
        self.assertNotIn("--dataset-manifest", wrapper)
        self.assertNotIn("--metrics-file", wrapper)
        self.assertNotIn("--public-artifact", wrapper)

    def test_tmux_wrapper_uses_env_file_without_token_flags(self) -> None:
        wrapper = (self.deploy_dir / "run-worker-tmux.sh").read_text(encoding="utf-8")

        self.assertIn("tmux new-session", wrapper)
        self.assertIn("run-worker-from-env.sh", wrapper)
        self.assertIn("PI_AGENT_PC2_ENV_FILE", wrapper)
        self.assertNotIn("--token", wrapper)
        self.assertNotIn("--dataset-manifest", wrapper)
        self.assertNotIn("--metrics-file", wrapper)
        self.assertNotIn("--public-artifact", wrapper)

    def test_env_example_uses_placeholders_not_live_secrets_or_ips(self) -> None:
        env_example = (self.deploy_dir / ".env.example").read_text(encoding="utf-8")

        self.assertIn("PI_AGENT_WORKER_TOKEN=<replace-with-random-session-token>", env_example)
        self.assertIn("PI_AGENT_PC2_BIND_HOST=<pc2-private-ip>", env_example)
        self.assertIn("PI_ALLOWED_CLIENTS=<pc1-private-ip>", env_example)
        self.assertIn("PI_DATASET_MANIFESTS=", env_example)
        self.assertIn("PI_METRICS_FILES=", env_example)
        self.assertIn("PI_PUBLIC_ARTIFACTS=", env_example)
        self.assertNotIn("100.90.151.127", env_example)
        self.assertNotIn("leejg124", env_example)

    def test_docs_link_to_pc2_deployment_template(self) -> None:
        readme = (self.root / "README.md").read_text(encoding="utf-8")
        korean_hub = (self.root / "docs" / "README.ko.md").read_text(encoding="utf-8")
        two_machine = (self.root / "docs" / "two_machine_setup.ko.md").read_text(encoding="utf-8")

        self.assertIn("deploy/pc2/README.ko.md", readme)
        self.assertIn("../deploy/pc2/README.ko.md", korean_hub)
        self.assertIn("../deploy/pc2/README.ko.md", two_machine)

    def test_prepare_pc2_runtime_creates_env_and_user_service_without_secrets(self) -> None:
        with TemporaryDirectory() as temp_dir:
            runtime_dir = Path(temp_dir) / "runtime"
            systemd_dir = Path(temp_dir) / "systemd"

            result = subprocess.run(
                [
                    "python3",
                    str(self.root / "scripts" / "prepare_pc2_runtime.py"),
                    "--repo-dir",
                    str(self.root),
                    "--runtime-dir",
                    str(runtime_dir),
                    "--user-systemd-dir",
                    str(systemd_dir),
                ],
                text=True,
                capture_output=True,
                check=False,
            )

            self.assertEqual(0, result.returncode, result.stderr)
            self.assertIn("pc2_runtime_prepare=ok", result.stdout)
            env_file = runtime_dir / "worker.env"
            service_file = systemd_dir / "pi-agent-worker.service"
            self.assertTrue(env_file.exists())
            self.assertTrue(service_file.exists())
            self.assertIn("PI_AGENT_WORKER_TOKEN=<replace-with-random-session-token>", env_file.read_text())
            self.assertIn(f"PI_AGENT_PYTHON={sys.executable}", env_file.read_text())
            self.assertIn("run-worker-from-env.sh", service_file.read_text())
            self.assertIn(str(self.root), env_file.read_text())
            self.assertIn(str(runtime_dir / "worker.env"), service_file.read_text())
            self.assertNotIn("100.90.151.127", result.stdout)
            self.assertNotIn("leejg124", result.stdout)

    def test_prepare_pc2_runtime_can_generate_private_env_without_printing_token(self) -> None:
        with TemporaryDirectory() as temp_dir:
            runtime_dir = Path(temp_dir) / "runtime"
            systemd_dir = Path(temp_dir) / "systemd"

            result = subprocess.run(
                [
                    "python3",
                    str(self.root / "scripts" / "prepare_pc2_runtime.py"),
                    "--repo-dir",
                    str(self.root),
                    "--runtime-dir",
                    str(runtime_dir),
                    "--user-systemd-dir",
                    str(systemd_dir),
                    "--bind-host",
                    "100.64.0.20",
                    "--allowed-client",
                    "100.64.0.10",
                    "--generate-token",
                    "--with-example-registry",
                    "--enable-user-service",
                    "--dry-run-systemctl",
                ],
                text=True,
                capture_output=True,
                check=False,
            )

            self.assertEqual(0, result.returncode, result.stderr)
            self.assertIn("env_has_generated_token=true", result.stdout)
            self.assertIn("env_has_example_registry=true", result.stdout)
            self.assertIn("systemctl_daemon_reload=skipped_dry_run:systemctl --user daemon-reload", result.stdout)
            self.assertIn("systemctl_enable=skipped_dry_run:systemctl --user enable pi-agent-worker.service", result.stdout)

            env_file = runtime_dir / "worker.env"
            env_text = env_file.read_text()
            self.assertIn("PI_AGENT_PC2_BIND_HOST=100.64.0.20", env_text)
            self.assertIn("PI_ALLOWED_CLIENTS=100.64.0.10", env_text)
            self.assertIn("retinamnist-public=", env_text)
            self.assertIn("baseline-metrics=", env_text)
            self.assertNotIn("<replace-with-random-session-token>", env_text)

            token_line = next(line for line in env_text.splitlines() if line.startswith("PI_AGENT_WORKER_TOKEN="))
            generated_token = token_line.split("=", 1)[1]
            self.assertGreaterEqual(len(generated_token), 32)
            self.assertNotIn(generated_token, result.stdout)

    def test_quickstart_user_service_wrapper_uses_temp_paths_without_printing_token(self) -> None:
        with TemporaryDirectory() as temp_dir:
            runtime_dir = Path(temp_dir) / "runtime"
            systemd_dir = Path(temp_dir) / "systemd"

            result = subprocess.run(
                [
                    str(self.deploy_dir / "quickstart-user-service.sh"),
                    "--repo-dir",
                    str(self.root),
                    "--runtime-dir",
                    str(runtime_dir),
                    "--user-systemd-dir",
                    str(systemd_dir),
                    "--bind-host",
                    "127.0.0.1",
                    "--allowed-client",
                    "127.0.0.1",
                    "--python-path",
                    "/usr/bin/python3",
                    "--dry-run-systemctl",
                ],
                text=True,
                capture_output=True,
                check=False,
            )

            self.assertEqual(0, result.returncode, result.stderr)
            self.assertIn("pc2_runtime_prepare=ok", result.stdout)
            self.assertIn("systemctl_enable=skipped_dry_run:systemctl --user enable pi-agent-worker.service", result.stdout)
            self.assertTrue((runtime_dir / "worker.env").exists())
            self.assertTrue((systemd_dir / "pi-agent-worker.service").exists())

            env_text = (runtime_dir / "worker.env").read_text()
            self.assertIn("PI_AGENT_PYTHON=/usr/bin/python3", env_text)
            token_line = next(line for line in env_text.splitlines() if line.startswith("PI_AGENT_WORKER_TOKEN="))
            generated_token = token_line.split("=", 1)[1]
            self.assertGreaterEqual(len(generated_token), 32)
            self.assertNotIn(generated_token, result.stdout)


if __name__ == "__main__":
    unittest.main()

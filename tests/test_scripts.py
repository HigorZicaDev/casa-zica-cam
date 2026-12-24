"""Testes locais dos scripts shell, unidade systemd e limpeza por data."""

import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
LIMPAR_SCRIPT = SCRIPTS_DIR / "limpar-videos.sh"
UNIT_FILE = REPO_ROOT / "systemd/casa-zica-cam.service"


class ScriptValidationTests(unittest.TestCase):
    def test_bash_syntax_all_scripts(self):
        scripts = sorted(SCRIPTS_DIR.glob("*.sh"))
        self.assertGreaterEqual(len(scripts), 4)
        for script in scripts:
            with self.subTest(script=script.name):
                res = subprocess.run(
                    ["/usr/bin/bash", "-n", str(script)],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(
                    res.returncode,
                    0,
                    f"Erro de sintaxe em {script.name}: {res.stderr}",
                )

    def test_scripts_are_executable(self):
        for script in sorted(SCRIPTS_DIR.glob("*.sh")):
            with self.subTest(script=script.name):
                mode = script.stat().st_mode
                self.assertTrue(
                    bool(mode & stat.S_IXUSR),
                    f"{script.name} não possui permissão de execução (+x)",
                )

    def test_systemd_unit_and_cross_file_contracts(self):
        unit = UNIT_FILE.read_text(encoding="utf-8")
        instalar = (SCRIPTS_DIR / "instalar.sh").read_text(encoding="utf-8")
        status = (SCRIPTS_DIR / "status.sh").read_text(encoding="utf-8")
        limpar = LIMPAR_SCRIPT.read_text(encoding="utf-8")
        gravador = (REPO_ROOT / "src/gravador.py").read_text(encoding="utf-8")

        for directive in [
            "User=casa-zica-cam",
            "Group=casa-zica-cam",
            "UMask=0027",
            "Environment=TZ=America/Sao_Paulo",
            "Environment=LANG=C.UTF-8",
            "Environment=CASA_ZICA_CAM_DIR=/var/lib/casa-zica-cam",
            "LoadCredential=rtsp:/etc/casa-zica-cam.url",
            "ProtectSystem=strict",
            "ProtectHome=tmpfs",
            "BindPaths=/var/lib/casa-zica-cam",
            "ReadWritePaths=/var/lib/casa-zica-cam",
            "ExecStart=/usr/bin/python3 -I -u /usr/local/libexec/casa-zica-cam/gravador.py run",
            "Restart=always",
            "RestartSec=15",
            "TimeoutStopSec=60",
            "WantedBy=multi-user.target",
        ]:
            self.assertIn(directive, unit)

        self.assertIn("/etc/casa-zica-cam.conf", gravador)
        self.assertIn("/etc/casa-zica-cam.conf", instalar)
        self.assertIn("/etc/casa-zica-cam.conf", limpar)
        self.assertIn("cred=/etc/casa-zica-cam.url", instalar)
        self.assertIn("casa-zica-cam.service", instalar)
        self.assertIn("casa-zica-cam.service", status)
        self.assertIn("/usr/local/libexec/casa-zica-cam/gravador.py", status)

    def test_no_legacy_or_personal_hardcodes_remain(self):
        import re

        legacy = ["camera-" + "a28", "/srv/" + "casa-zica-cam"]
        code_files = [
            REPO_ROOT / ".env.example",
            REPO_ROOT / "src/gravador.py",
            UNIT_FILE,
            *sorted(SCRIPTS_DIR.glob("*.sh")),
        ]
        all_tracked = [
            REPO_ROOT / "README.md",
            REPO_ROOT / "LICENSE",
            REPO_ROOT / "tests/test_gravador.py",
            *code_files,
        ]
        for path in all_tracked:
            text = path.read_text(encoding="utf-8")
            for term in legacy:
                with self.subTest(file=str(path.relative_to(REPO_ROOT)), term=term):
                    self.assertNotIn(term, text)

        for path in code_files:
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=str(path.relative_to(REPO_ROOT)), check="no_home_user"):
                self.assertIsNone(re.search(r"/home/[a-zA-Z0-9_.-]+/", text))
            with self.subTest(file=str(path.relative_to(REPO_ROOT)), check="no_email"):
                self.assertIsNone(
                    re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)
                )
            with self.subTest(file=str(path.relative_to(REPO_ROOT)), check="no_host_ip"):
                ips = re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", text)
                allowed_cidrs = {"10.0.0.0", "172.16.0.0", "192.168.0.0"}
                self.assertEqual([ip for ip in ips if ip not in allowed_cidrs], [])

    def test_license_file_present(self):
        lic = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License", lic)

    def test_systemd_analyze_verify_unit(self):
        if not Path("/usr/bin/systemd-analyze").is_file():
            self.skipTest("systemd-analyze não disponível neste ambiente.")
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            p.chmod(0o755)
            unit = p / "casa-zica-cam.service"
            unit.write_text(UNIT_FILE.read_text(encoding="utf-8"), encoding="utf-8")
            unit.chmod(0o644)
            res = subprocess.run(
                ["/usr/bin/systemd-analyze", "verify", str(unit)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)

    def test_gitignore_and_env_example_security(self):
        gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        for entry in (".env", "*.url", "*.mp4"):
            self.assertIn(entry, gitignore)

        env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
        self.assertIn("URLCAMERA=", env_example)
        self.assertNotIn("rtsp://", env_example)

    def test_instalar_help_works_without_root(self):
        res = subprocess.run(
            ["/usr/bin/bash", str(SCRIPTS_DIR / "instalar.sh"), "--help"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("--usuario=USUARIO", res.stdout)
        self.assertIn("--dir=CAMINHO", res.stdout)
        self.assertIn("--tz=FUSO", res.stdout)

    def test_admin_scripts_reject_non_root(self):
        if os.geteuid() == 0:
            self.skipTest("Teste de guarda não-root ignorado ao executar como root.")

        cases = [
            ("instalar.sh", ["--verificar"]),
            ("status.sh", []),
        ]
        for name, args in cases:
            with self.subTest(script=name):
                res = subprocess.run(
                    ["/usr/bin/bash", str(SCRIPTS_DIR / name), *args],
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(res.returncode, 0)
                combined = res.stdout + res.stderr
                self.assertIn("sudo", combined.lower())


class LimparVideosTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name) / "Vídeos" / "casa-zica-cam"
        self.base.mkdir(parents=True)

    def run_limpar(self, *args, env_extra=None):
        env = os.environ.copy()
        env.pop("CASA_ZICA_CAM_DIR", None)
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            ["/usr/bin/bash", str(LIMPAR_SCRIPT), *args],
            capture_output=True,
            text=True,
            env=env,
        )

    def test_deletes_only_target_date_videos_and_empty_folder(self):
        d23 = self.base / "2026-12-23"
        d24 = self.base / "2026-12-24"
        d25 = self.base / "2026-12-25"
        captura = self.base / ".captura"
        for d in (d23, d24, d25, captura):
            d.mkdir()

        keep_23 = d23 / "23-00-00.mp4"
        del_1 = d24 / "00-00-01.mp4"
        del_2 = d24 / "01-00-00.mp4"
        del_3 = d24 / "01-00-00-02.mp4"
        keep_25 = d25 / "00-00-00.mp4"
        active = captura / "2026-12-24_12-00-00.mp4"

        for f in (keep_23, del_1, del_2, del_3, keep_25, active):
            f.write_bytes(b"mp4data" * 100)

        res = self.run_limpar("--data=24/12/2026", f"--dir={self.base}")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Removidos 3 vídeo(s)", res.stdout)
        self.assertIn("Pasta vazia removida", res.stdout)

        self.assertFalse(d24.exists())
        self.assertTrue(keep_23.exists())
        self.assertTrue(keep_25.exists())
        self.assertTrue(active.exists())

    def test_preserves_non_mp4_files_and_keeps_folder(self):
        d24 = self.base / "2026-12-24"
        d24.mkdir()
        video = d24 / "14-00-00.mp4"
        note = d24 / "anotacao.txt"
        video.write_bytes(b"video")
        note.write_text("manter", encoding="utf-8")

        res = self.run_limpar("--data=24/12/2026", f"--dir={self.base}")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(video.exists())
        self.assertTrue(note.exists())
        self.assertTrue(d24.exists())
        self.assertIn("Pasta mantida", res.stdout)

    def test_dry_run_and_simular_do_not_delete(self):
        d24 = self.base / "2026-12-24"
        d24.mkdir()
        video = d24 / "08-00-00.mp4"
        video.write_bytes(b"0" * 2048)

        for flag in ("--dry-run", "--simular"):
            with self.subTest(flag=flag):
                res = self.run_limpar("--data=24/12/2026", f"--dir={self.base}", flag)
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertIn("[SIMULAÇÃO]", res.stdout)
                self.assertTrue(video.exists())

    def test_space_separated_args_env_dir_and_quiet(self):
        d24 = self.base / "2026-12-24"
        d24.mkdir()
        (d24 / "10-00-00.mp4").write_bytes(b"abc")

        res = self.run_limpar(
            "--data",
            "24/12/2026",
            "--quiet",
            env_extra={"CASA_ZICA_CAM_DIR": str(self.base)},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "")
        self.assertFalse(d24.exists())

    def test_missing_date_dir_is_idempotent(self):
        res = self.run_limpar("--data=24/12/2026", f"--dir={self.base}")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Nenhum diretório encontrado", res.stdout)

    def test_help_flag(self):
        res = self.run_limpar("--help")
        self.assertEqual(res.returncode, 0)
        self.assertIn("--data=DD/MM/AAAA", res.stdout)

    def test_rejects_invalid_dates_and_arguments(self):
        invalid_invocations = [
            [f"--dir={self.base}"],
            ["--data=2026-12-24", f"--dir={self.base}"],
            ["--data=24-12-2026", f"--dir={self.base}"],
            ["--data=31/02/2026", f"--dir={self.base}"],
            ["--data=32/12/2026", f"--dir={self.base}"],
            ["--data=00/01/2026", f"--dir={self.base}"],
            ["--data=../2026-12-24", f"--dir={self.base}"],
            ["--data=24/12/2026", "--opcao-inexistente", f"--dir={self.base}"],
        ]
        for args in invalid_invocations:
            with self.subTest(args=args):
                res = self.run_limpar(*args)
                self.assertEqual(res.returncode, 2, f"Esperava código 2 para {args}")

    def test_refuses_symlinks(self):
        outside = self.base.parent / "fora"
        outside.mkdir()
        victim = outside / "00-00-00.mp4"
        victim.write_bytes(b"protegido")

        # Pasta de data como symlink deve ser recusada
        (self.base / "2026-12-24").symlink_to(outside)
        res = self.run_limpar("--data=24/12/2026", f"--dir={self.base}")
        self.assertEqual(res.returncode, 1)
        self.assertTrue(victim.exists())
        (self.base / "2026-12-24").unlink()

        # Arquivo .mp4 como symlink dentro da pasta real não deve ser apagado
        d24 = self.base / "2026-12-24"
        d24.mkdir()
        sym_video = d24 / "00-00-00.mp4"
        sym_video.symlink_to(victim)
        res = self.run_limpar("--data=24/12/2026", f"--dir={self.base}")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(sym_video.is_symlink())
        self.assertTrue(victim.exists())

    def test_permission_denied_handled_cleanly(self):
        if os.geteuid() == 0:
            self.skipTest("Teste de permissão ignorado ao executar como root.")

        d24 = self.base / "2026-12-24"
        d24.mkdir()
        video = d24 / "09-00-00.mp4"
        video.write_bytes(b"dados")
        d24.chmod(0o555)
        self.addCleanup(lambda: d24.exists() and d24.chmod(0o755))

        # Simulação só precisa de leitura e deve funcionar
        dry = self.run_limpar("--data=24/12/2026", f"--dir={self.base}", "--dry-run")
        self.assertEqual(dry.returncode, 0, dry.stderr)

        # Exclusão sem permissão de escrita deve falhar com aviso claro de sudo
        real = self.run_limpar("--data=24/12/2026", f"--dir={self.base}")
        self.assertEqual(real.returncode, 1)
        self.assertIn("sudo", real.stderr.lower())
        self.assertTrue(video.exists())


if __name__ == "__main__":
    unittest.main()

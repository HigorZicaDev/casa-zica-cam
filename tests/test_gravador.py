"""Teste local do gravador.py: não acessa a câmera nem os diretórios do serviço."""

import importlib.util
import io
import os
import subprocess
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "cam", Path(__file__).resolve().parents[1] / "src/gravador.py"
)
cam = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cam)

VALID_URL = "rtsp://192.168.1.50:554/user=admin_password=segredo123_channel=1_stream=0.sdp"


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # Usa caminho com acento (Vídeos) para validar UTF-8 de ponta a ponta no Python e FFmpeg.
        self.root = Path(tmp.name) / "Vídeos" / "casa-zica-cam"
        self.root.mkdir(parents=True)
        self.stage = cam.staging(self.root)
        self.stage.mkdir()

    def test_check_valid_and_invalid_urls(self):
        valid_urls = [
            VALID_URL,
            "rtsp://admin:segredo123@192.168.0.10:554/h264Preview_01_main",
            "rtsp://10.0.0.25/stream1",
            "rtsp://user:p%40ss@172.16.5.12:8554/cam/realmonitor?channel=1&subtype=0",
            "rtsp://172.31.255.1:554/live/ch0",
            "rtsp://192.168.50.10:554/user=a_pass=x#1",
        ]
        for good in valid_urls:
            with self.subTest(valid_url=good):
                cam.check(good)

        invalid_urls = [
            "",
            "http://192.168.1.50:554/stream",
            "file:///etc/passwd",
            "rtsp://8.8.8.8:554/stream",
            "rtsp://1.1.1.1:554/stream",
            "rtsp://127.0.0.1:554/stream",
            "rtsp://169.254.169.254:554/latest/meta-data",
            "rtsp://0.0.0.0:554/stream",
            "rtsp://172.32.0.1:554/stream",
            "rtsp://camera.example.com:554/stream",
            "rtsp://192.168.1.50:0/stream",
            "rtsp://192.168.1.50:65536/stream",
            "rtsp://192.168.1.50:abc/stream",
            "rtsp://@192.168.1.50:554/stream",
            "rtsp://192.168.1.50:554",
            "rtsp://192.168.1.50:554/",
            "rtsp://192.168.1.50:554/com espaco",
            "rtsp://192.168.1.50:554/com'aspa",
            r"rtsp://192.168.1.50:554/com\barra",
            "rtsp://192.168.1.50:554/stream\nfile '/etc/passwd'",
            "rtsp://192.168.1.50:554/stream\r\n",
        ]
        for bad in invalid_urls:
            with self.subTest(url=bad):
                with self.assertRaises(SystemExit) as ctx:
                    cam.check(bad)
                if bad:
                    self.assertNotIn(bad, str(ctx.exception))

    def test_playlist_format(self):
        data = cam.playlist(VALID_URL).decode("utf-8")
        self.assertEqual(
            data,
            f"ffconcat version 1.0\nfile '{VALID_URL}'\n"
            "option rtsp_transport tcp\noption timeout 15000000\n",
        )

    def test_resolve_root_precedence(self):
        conf = self.root / "casa-zica-cam.conf"
        conf_dir = self.root / "from_conf"
        env_dir = self.root / "from_env"
        conf.write_text(f"# config\nCASA_ZICA_CAM_DIR={conf_dir}\n", encoding="utf-8")

        # 1. Override direto em cam.ROOT tem prioridade máxima
        with (
            patch.object(cam, "ROOT", self.root),
            patch.dict(os.environ, {"CASA_ZICA_CAM_DIR": str(env_dir)}, clear=False),
        ):
            self.assertEqual(cam.resolve_root(conf_path=conf), self.root)

        # 2. Variável de ambiente CASA_ZICA_CAM_DIR vence arquivo de configuração
        with (
            patch.object(cam, "ROOT", None),
            patch.dict(os.environ, {"CASA_ZICA_CAM_DIR": str(env_dir)}, clear=False),
        ):
            self.assertEqual(cam.resolve_root(conf_path=conf), env_dir)

        # 3. Arquivo de configuração quando env não está definida
        with (
            patch.object(cam, "ROOT", None),
            patch.dict(os.environ, {}, clear=True),
        ):
            self.assertEqual(cam.resolve_root(conf_path=conf), conf_dir)

        # 4. Arquivo de configuração como symlink é ignorado por segurança
        sym_conf = self.root / "sym.conf"
        sym_conf.symlink_to(conf)
        fake_home = self.root / "fake_home"
        (fake_home / "Videos").mkdir(parents=True)
        with (
            patch.object(cam, "ROOT", None),
            patch.dict(os.environ, {}, clear=True),
            patch.object(Path, "home", return_value=fake_home),
        ):
            self.assertEqual(
                cam.resolve_root(conf_path=sym_conf),
                fake_home / "Videos" / "casa-zica-cam",
            )

        # 5. Fallback respeita ~/Vídeos quando existir
        (fake_home / "Vídeos").mkdir()
        with (
            patch.object(cam, "ROOT", None),
            patch.dict(os.environ, {}, clear=True),
            patch.object(Path, "home", return_value=fake_home),
        ):
            self.assertEqual(
                cam.resolve_root(conf_path=self.root / "nao-existe.conf"),
                fake_home / "Vídeos" / "casa-zica-cam",
            )

    def test_load_env_url_variants(self):
        env_file = self.root / ".env"

        # Comentários, linhas vazias, outras chaves e valor simples com '#' na senha
        url_with_hash = "rtsp://192.168.1.50:554/user=a_pass=x#1"
        env_file.write_text(
            f"# comentário\n\nOUTRA=123\nURLCAMERA={url_with_hash}\n",
            encoding="utf-8",
        )
        self.assertEqual(cam.load_env_url(env_file), url_with_hash)

        # Aspas duplas e prefixo export
        env_file.write_text(f'export URLCAMERA="{VALID_URL}"\n', encoding="utf-8")
        self.assertEqual(cam.load_env_url(env_file), VALID_URL)

        # Aspas simples
        env_file.write_text(f"URLCAMERA='{VALID_URL}'\n", encoding="utf-8")
        self.assertEqual(cam.load_env_url(env_file), VALID_URL)

        # Valor vazio retorna None
        env_file.write_text("URLCAMERA=\n", encoding="utf-8")
        self.assertIsNone(cam.load_env_url(env_file))

        # Link simbólico é ignorado por segurança
        real_env = self.root / "real.env"
        real_env.write_text(f"URLCAMERA={VALID_URL}\n", encoding="utf-8")
        sym_env = self.root / "sym.env"
        sym_env.symlink_to(real_env)
        self.assertIsNone(cam.load_env_url(sym_env))

    def test_read_url_env_precedence_and_fallback(self):
        env_file = self.root / ".env"
        env_file.write_text(f"URLCAMERA={VALID_URL}\n", encoding="utf-8")

        # Lê do arquivo .env informado
        self.assertEqual(cam.read_url(env_path=env_file), VALID_URL)

        # Lê da variável de ambiente URLCAMERA quando env_path é None
        with patch.dict(os.environ, {"URLCAMERA": VALID_URL}, clear=False):
            self.assertEqual(cam.read_url(), VALID_URL)

        # Rejeita URL inválida (IP público) no .env sem vazar o conteúdo
        bad_url = "rtsp://8.8.8.8:554/segredo_invalido"
        env_file.write_text(f"URLCAMERA={bad_url}\n", encoding="utf-8")
        with self.assertRaises(SystemExit) as ctx:
            cam.read_url(env_path=env_file)
        self.assertNotIn("segredo_invalido", str(ctx.exception))

        # Sem valor no .env e sem TTY falha com instrução clara
        env_file.write_text("URLCAMERA=\n", encoding="utf-8")
        with patch.object(cam.sys.stdin, "isatty", return_value=False):
            with self.assertRaises(SystemExit) as ctx:
                cam.read_url(env_path=env_file)
            self.assertIn("URLCAMERA", str(ctx.exception))

        # Sem valor no .env e com TTY recorre ao getpass
        with (
            patch.object(cam.sys.stdin, "isatty", return_value=True),
            patch.object(cam.getpass, "getpass", return_value=VALID_URL),
        ):
            self.assertEqual(cam.read_url(env_path=env_file), VALID_URL)

    def test_date_collision_expiration(self):
        for day, stamp in [
            ("2026-12-23", "23-00-01"),
            ("2026-12-24", "00-00-00"),
            ("2026-12-24", "00-00-00"),
        ]:
            p = self.stage / f"{day}_{stamp}.mp4"
            p.write_bytes(b"data")
            cam.publish(self.root, p)
        self.assertTrue((self.root / "2026-12-24/00-00-00-02.mp4").exists())
        other = self.root / "2026-12-24/pessoal.mp4"
        other.touch()
        old = self.root / "2026-12-23/23-00-01.mp4"
        for f in (old, other):
            os.utime(f, (time.time() - 86500,) * 2)
        cam.maintain(self.root)
        self.assertTrue(other.exists())
        self.assertFalse(old.exists())
        self.assertFalse((self.root / "2026-12-23").exists())
        self.assertEqual(len(list(cam.entries(self.root))), 2)

    def test_symlink_protections(self):
        # .captura como symlink deve falhar
        other_root = self.root / "alt_root"
        other_root.mkdir()
        real_dir = self.root / "real_dir"
        real_dir.mkdir()
        (other_root / ".captura").symlink_to(real_dir)
        with self.assertRaises(RuntimeError):
            cam.staging(other_root)

        # Pasta de data como symlink deve falhar em publish
        (self.root / "2026-12-25").symlink_to(real_dir)
        p = self.stage / "2026-12-25_10-00-00.mp4"
        p.write_bytes(b"data")
        with self.assertRaises(RuntimeError):
            cam.publish(self.root, p)

        # Arquivo symlink dentro da pasta de data é ignorado por entries()
        day_dir = self.root / "2026-12-26"
        day_dir.mkdir()
        target = self.root / "externo.mp4"
        target.write_bytes(b"ext")
        (day_dir / "10-00-00.mp4").symlink_to(target)
        self.assertEqual(list(cam.entries(self.root)), [])

    def test_maintain_cap_idle_vs_active(self):
        day = self.root / "2026-12-24"
        day.mkdir()
        now = time.time()
        f1 = day / "01-00-00.mp4"
        f2 = day / "02-00-00.mp4"
        f3 = day / "03-00-00.mp4"
        f1.write_bytes(b"a" * 600)
        f2.write_bytes(b"b" * 600)
        f3.write_bytes(b"c" * 600)
        os.utime(f1, (now - 300, now - 300))
        os.utime(f2, (now - 200, now - 200))
        os.utime(f3, (now - 100, now - 100))

        # Em captura (idle=False): não apaga arquivos com menos de 24h, apenas sinaliza False
        with patch.object(cam, "CAP", 1500), patch.object(cam, "GB", 400), patch.object(
            cam, "FLOOR", 0
        ):
            self.assertFalse(cam.maintain(self.root, idle=False))
            self.assertTrue(f1.exists() and f2.exists() and f3.exists())

            # Em partida/ociosidade (idle=True): remove o mais antigo até <= CAP - GB (1100)
            self.assertTrue(cam.maintain(self.root, idle=True))
            self.assertFalse(f1.exists())
            self.assertFalse(f2.exists())
            self.assertTrue(f3.exists())

    def test_maintain_incompleto_expiration(self):
        old_inc = self.stage / "2026-12-22_10-00-00.0123456789.incompleto"
        new_inc = self.stage / "2026-12-23_10-00-00.abcdef0123.incompleto"
        other = self.stage / "outro.incompleto"
        for f in (old_inc, new_inc, other):
            f.write_bytes(b"x")
        os.utime(old_inc, (time.time() - 86500,) * 2)
        os.utime(other, (time.time() - 86500,) * 2)

        with patch.object(cam, "FLOOR", 0):
            cam.maintain(self.root)
        self.assertFalse(old_inc.exists())
        self.assertTrue(new_inc.exists())
        self.assertTrue(other.exists())

    def test_orphan(self):
        p = self.stage / "2026-12-23_14-00-02.mp4"
        p.write_bytes(b"corte")
        cam.recover(self.root)
        self.assertEqual(len(list(self.stage.glob("*.incompleto"))), 1)
        self.assertFalse(list(cam.entries(self.root)))

    def test_recover_valid_mp4_publishes(self):
        valid_mp4 = self.stage / "2026-12-24_08-15-00.mp4"
        subprocess.run(
            [
                "/usr/bin/ffmpeg",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=160x120:rate=10",
                "-f",
                "lavfi",
                "-i",
                "sine=sample_rate=8000",
                "-t",
                "1",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                str(valid_mp4),
            ],
            check=True,
        )
        cam.recover(self.root)
        self.assertFalse(valid_mp4.exists())
        self.assertTrue((self.root / "2026-12-24/08-15-00.mp4").exists())
        self.assertEqual(list(self.stage.glob("*.incompleto")), [])

    def test_status_output(self):
        day = self.root / "2026-12-24"
        day.mkdir()
        (day / "09-00-00.mp4").write_bytes(b"123456")
        (self.stage / "2026-12-24_10-00-00.mp4").write_bytes(b"9999")
        (self.stage / "2026-12-23_10-00-00.0123456789.incompleto").write_bytes(b"x")

        buf = io.StringIO()
        with patch.object(cam, "ROOT", self.root), redirect_stdout(buf):
            cam.status()
        out = buf.getvalue()
        self.assertIn(f"Diretório: {self.root}", out)
        self.assertIn("Finalizados: 1", out)
        self.assertIn("Em captura: 2026-12-24_10-00-00.mp4 4 bytes", out)
        self.assertIn("Incompletos: 1", out)

    def test_main_cli_guards(self):
        with patch.object(cam.sys, "argv", ["gravador.py", "invalido"]):
            with self.assertRaises(SystemExit):
                cam.main()

        with (
            patch.object(cam.sys, "argv", ["gravador.py", "run"]),
            patch.dict(os.environ, {}, clear=True),
        ):
            with self.assertRaises(SystemExit):
                cam.main()

        with (
            patch.object(cam.sys, "argv", ["gravador.py", "run"]),
            patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": str(self.root)}, clear=True),
            patch.object(cam.os, "geteuid", return_value=0),
        ):
            with self.assertRaises(SystemExit):
                cam.main()

    def test_space(self):
        with patch.object(cam, "FLOOR", 10**20):
            self.assertFalse(cam.maintain(self.root))

    def test_ffmpeg(self):
        # Acelera o relógio de corte para 5 s; substitui só a fonte por um arquivo local.
        sample = self.root / "sample.mkv"
        subprocess.run(
            [
                "/usr/bin/ffmpeg",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=320x240:rate=12",
                "-f",
                "lavfi",
                "-i",
                "sine=sample_rate=8000",
                "-t",
                "16",
                "-c:v",
                "libx264",
                "-g",
                "12",
                "-c:a",
                "pcm_alaw",
                str(sample),
            ],
            check=True,
        )
        start_process = subprocess.Popen

        def paced(args, **kw):
            if args[0] == "/usr/bin/ffmpeg":
                args[args.index("-protocol_whitelist") + 1] += ",file"
                args.insert(args.index("-i"), "-re")
                kw["stderr"] = None
            return start_process(args, **kw)

        data = f"ffconcat version 1.0\nfile 'file:{sample}'\n".encode()
        with (
            patch.object(cam, "FLOOR", 0),
            patch.object(subprocess, "Popen", paced),
            patch.object(cam, "recover", wraps=cam.recover) as recovery,
        ):
            active = []

            def finish(root):
                active.extend(cam.entries(root))

            recovery.side_effect = finish
            self.assertEqual(cam.record(self.root, data, segment=5), 0)
            self.assertGreaterEqual(len(active), 2)
        cam.recover(self.root)
        self.assertFalse(list(cam.pending(self.root)))
        for _, _, p in cam.entries(self.root):
            codecs = subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=codec_name",
                    "-of",
                    "csv=p=0",
                    str(p),
                ]
            )
            self.assertEqual(set(codecs.splitlines()), {b"h264", b"aac"})


if __name__ == "__main__":
    unittest.main()

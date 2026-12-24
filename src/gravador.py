#!/usr/bin/python3
"""Casa Zica Cam: gravador local contínuo para câmeras IP via RTSP."""

import datetime as dt
import getpass
import ipaddress
import json
import os
import re
import secrets
import shutil
import signal
import subprocess as sp
import sys
import time
from pathlib import Path

GB = 10**9
CAP, FLOOR = 40 * GB, 50 * GB

CONF_PATH = Path("/etc/casa-zica-cam.conf")
ROOT = None
PRIVATE_NETS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
)
DAY = re.compile(r"\d{4}-\d\d-\d\d")
MP4 = re.compile(r"\d\d-\d\d-\d\d(?:-\d+)?\.mp4")
TEMP = re.compile(r"(\d{4}-\d\d-\d\d)_(\d\d-\d\d-\d\d)\.mp4")
STOP = False


def request_stop(*_):
    global STOP
    STOP = True


def _read_key_from_file(path, key_name):
    """Lê uma chave simples KEY=VALUE de um arquivo regular (ignora symlinks)."""
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        return None
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() != key_name:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1].strip()
        if value:
            return value
    return None


def resolve_root(conf_path=None):
    """Resolve o diretório de gravações via override, ambiente, /etc/casa-zica-cam.conf ou padrão."""
    if ROOT is not None:
        return Path(ROOT)
    env_dir = os.environ.get("CASA_ZICA_CAM_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    cfg = CONF_PATH if conf_path is None else Path(conf_path)
    val = _read_key_from_file(cfg, "CASA_ZICA_CAM_DIR")
    if val:
        return Path(val)
    home = Path.home()
    videos = home / "Vídeos" if (home / "Vídeos").is_dir() else home / "Videos"
    return videos / "casa-zica-cam"


def load_env_url(env_path=None):
    """Lê URLCAMERA do ambiente ou de um arquivo .env sem imprimir o valor."""
    if env_path is None:
        env_val = os.environ.get("URLCAMERA", "").strip()
        if env_val:
            return env_val
        candidates = [
            Path(__file__).resolve().parents[1] / ".env",
            Path.cwd() / ".env",
        ]
    else:
        candidates = [Path(env_path)]
    seen = set()
    for path in candidates:
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        val = _read_key_from_file(path, "URLCAMERA")
        if val:
            return val
    return None


def read_url(env_path=None):
    url = load_env_url(env_path=env_path)
    if url is not None:
        check(url)
        return url
    if not sys.stdin.isatty():
        sys.exit("Execute em terminal interativo ou configure URLCAMERA no .env.")
    url = getpass.getpass("Cole a URL RTSP completa já validada (oculta): ")
    check(url)
    return url


def check(url):
    """Valida URL RTSP em IP de rede local (RFC 1918), bloqueando injeção no ffconcat."""
    err = (
        "URL RTSP inválida. Use rtsp:// com IP de rede local "
        "(192.168.x.x, 10.x.x.x ou 172.16-31.x.x), sem aspas, espaços ou barras invertidas."
    )
    if (
        not isinstance(url, str)
        or not url
        or len(url) > 2048
        or not url.startswith("rtsp://")
        or not re.fullmatch(r"[!-~]+", url)
        or "'" in url
        or "\\" in url
    ):
        sys.exit(err)

    rest = url[7:]
    if "/" not in rest:
        sys.exit(err)
    authority, path = rest.split("/", 1)
    if not authority or not path:
        sys.exit(err)

    if "@" in authority:
        userinfo, hostport = authority.rsplit("@", 1)
        if not userinfo or not hostport:
            sys.exit(err)
    else:
        hostport = authority

    if ":" in hostport:
        host, port_str = hostport.rsplit(":", 1)
        if not port_str.isdigit() or not 1 <= int(port_str) <= 65535:
            sys.exit(err)
    else:
        host = hostport

    try:
        ip = ipaddress.IPv4Address(host)
    except ipaddress.AddressValueError:
        sys.exit(err)

    if not any(ip in net for net in PRIVATE_NETS):
        sys.exit(err)


def playlist(url):
    check(url)
    return (
        "ffconcat version 1.0\nfile '" + url + "'\noption rtsp_transport tcp\n"
        "option timeout 15000000\n"
    ).encode()


def entries(root):
    """Somente arquivos gerenciados, sem percorrer links ou pastas de terceiros."""
    for d in root.iterdir():
        if d.is_symlink() or not d.is_dir() or not DAY.fullmatch(d.name):
            continue
        for p in d.iterdir():
            if MP4.fullmatch(p.name) and not p.is_symlink() and p.is_file():
                st = p.stat()
                yield st.st_mtime, st.st_size, p


def staging(root):
    path = root / ".captura"
    if path.is_symlink():
        raise RuntimeError("Área temporária inválida")
    return path


def pending(root):
    tmp = staging(root)
    if tmp.exists():
        for p in tmp.iterdir():
            if TEMP.fullmatch(p.name) and not p.is_symlink() and p.is_file():
                yield p


def publish(root, p):
    match = TEMP.fullmatch(p.name)
    if not match or p.is_symlink() or not p.is_file():
        return
    day, stamp = match.groups()
    folder = root / day
    if folder.is_symlink():
        raise RuntimeError("Pasta de data inválida")
    folder.mkdir(mode=0o750, exist_ok=True)
    # Um hard link no mesmo ext4 evita tanto sobrescrita como cópia do vídeo.
    for n in range(1, 10000):
        name = stamp + ("" if n == 1 else f"-{n:02d}") + ".mp4"
        dest = folder / name
        try:
            os.link(p, dest)
        except FileExistsError:
            if dest.is_symlink() or not dest.samefile(p):
                continue
        p.unlink()
        print("Finalizado:", dest, flush=True)
        return
    raise RuntimeError("Excesso de colisões")


def recover(root):
    # Somente com o FFmpeg parado. Verifica também arquivos de queda anterior.
    for p in list(pending(root)):
        try:
            probe = sp.run(
                [
                    "/usr/bin/ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=codec_name",
                    "-of",
                    "csv=p=0",
                    str(p),
                ],
                check=False,
                stdout=sp.PIPE,
                stderr=sp.DEVNULL,
                timeout=8,
            )
        except sp.TimeoutExpired:
            sys.exit("FFprobe não respondeu. Inspecione .captura.")
        if probe.returncode == 0 and {b"h264", b"aac"} <= set(
            probe.stdout.splitlines()
        ):
            publish(root, p)
        else:
            print("MP4 incompleto isolado:", p.name, flush=True)
            p.rename(p.with_suffix("." + secrets.token_hex(5) + ".incompleto"))


def temporary_size(root):
    return sum(
        p.stat().st_size
        for p in staging(root).iterdir()
        if not p.is_symlink() and p.is_file()
    )


def maintain(root, idle=False):
    keep = []
    cutoff = time.time() - 86400
    for t, n, p in sorted(entries(root)):
        if t < cutoff:
            p.unlink()
            try:
                p.parent.rmdir()
            except OSError:
                pass
        else:
            keep.append((t, n, p))
    # Resíduos de queda ficam isolados por até 24 h.
    for p in staging(root).glob("*.incompleto"):
        if (
            not p.is_symlink()
            and p.is_file()
            and re.fullmatch(
                r"\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d\.[a-f0-9]{10}\.incompleto", p.name
            )
            and p.stat().st_mtime < cutoff
        ):
            p.unlink()
    size = sum(n for _, n, _ in keep) + temporary_size(root)
    if idle and size >= CAP:
        print("Limite de 40 GB: reduzindo a retenção para voltar a 39 GB.")
        for _, n, p in keep:
            if size <= CAP - GB:
                break
            p.unlink()
            size -= n
    return size < CAP and shutil.disk_usage(root).free > FLOOR


def record(folder, data, pilot=False, seconds=120, segment=3600):
    tmp = staging(folder)
    name = folder / "teste.mp4" if pilot else tmp / "%Y-%m-%d_%H-%M-%S.mp4"
    index = tmp / "fechados.txt"
    if not pilot:
        index.unlink(missing_ok=True)
    args = [
        "/usr/bin/ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-n",
        "-f",
        "concat",
        "-safe",
        "0",
        "-protocol_whitelist",
        "pipe,rtsp,tcp,udp,rtp",
        "-i",
        "pipe:0",
        "-map",
        "0:v:0",
        "-map",
        "0:a:0",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "64k",
    ]
    if pilot:
        args += ["-t", str(seconds), "-movflags", "+faststart"]
    else:
        args += [
            "-f",
            "segment",
            "-segment_time",
            str(segment),
            "-segment_atclocktime",
            "1",
            "-strftime",
            "1",
            "-reset_timestamps",
            "1",
            "-segment_format",
            "mp4",
            "-segment_list_type",
            "flat",
            "-segment_list_size",
            "12",
            "-segment_list",
            str(index),
        ]
    # Não registrar stderr bruto: o FFmpeg pode incluir a URL.
    proc = sp.Popen(
        args + [str(name)], stdin=sp.PIPE, stdout=sp.DEVNULL, stderr=sp.DEVNULL
    )
    started = last = time.monotonic()
    prev = None
    cleanup = started + 300
    try:
        proc.stdin.write(data)
        proc.stdin.close()
        while not STOP and proc.poll() is None:
            time.sleep(1 if pilot else 5)
            now = time.monotonic()
            if pilot:
                if now - started > seconds + 60:
                    sys.exit("Teste excedeu o prazo. Verifique a câmera e a rede.")
                continue
            if index.exists():
                for line in index.read_text().splitlines():
                    if TEMP.fullmatch(line):
                        publish(folder, tmp / line)
            current = sorted((p.name, p.stat().st_size) for p in pending(folder))
            if current and current != prev:
                prev, last = current, now
            if now - last > 120:
                sys.exit("Sem progresso por 120 s. Solicitando reinício.")
            if now >= cleanup:
                maintain(folder)
                cleanup = now + 300
            total = sum(n for _, n, _ in entries(folder)) + temporary_size(folder)
            if total >= CAP or shutil.disk_usage(folder).free <= FLOOR:
                sys.exit("Limite de armazenamento. Encerrando antes de reavaliar.")
        return proc.poll()
    finally:
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
            try:
                proc.wait(18)
            except sp.TimeoutExpired:
                proc.kill()
                proc.wait()

        if not pilot:
            recover(folder)


def pilot():
    folder = (
        Path.home() / "camera-recordings" / "test" / ("piloto-" + secrets.token_hex(4))
    )
    folder.mkdir(parents=True)
    if shutil.disk_usage(folder).free < GB:
        sys.exit("Teste cancelado: menos de 1 GB disponível.")
    data = playlist(read_url())
    print("Gravando 120 s em", folder, flush=True)
    if record(folder, data, True) != 0 or STOP:
        sys.exit(
            "Teste interrompido. Confira URL, credenciais, rede e disponibilidade de áudio e vídeo."
        )
    path = folder / "teste.mp4"
    info = json.loads(
        sp.check_output(
            [
                "/usr/bin/ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration,size:stream=codec_name,width,height,sample_rate",
                "-of",
                "json",
                str(path),
            ]
        )
    )
    print(json.dumps(info, indent=2))
    duration = float(info["format"]["duration"])
    if not 118 <= duration <= 125 or not {"h264", "aac"} <= {
        s["codec_name"] for s in info["streams"]
    }:
        sys.exit("Duração ou codecs fora do esperado. Não ative o serviço.")
    print(
        "Projeção: %.2f GB/dia. Reproduza o arquivo antes de instalar."
        % (path.stat().st_size / duration * 86400 / GB)
    )


def status(root=None):
    target = resolve_root() if root is None else Path(root)
    if target.is_symlink() or not target.is_dir():
        sys.exit(f"Diretório de gravações não encontrado ou inválido: {target}")
    rows = sorted(entries(target))
    print("Diretório:", target)
    print(
        "Finalizados:",
        len(rows),
        f"| GB: {sum(n for _, n, _ in rows) / GB:.3f} | Livres: {shutil.disk_usage(target).free / GB:.2f} GB",
    )
    if rows:
        print("Primeiro:", rows[0][2], "Último:", rows[-1][2])
    for p in pending(target):
        s = p.stat()
        print(
            "Em captura:",
            p.name,
            s.st_size,
            "bytes; escrita:",
            dt.datetime.fromtimestamp(s.st_mtime),
        )
    print("Incompletos:", len(list(staging(target).glob("*.incompleto"))))


def main():
    mode = sys.argv[1:]
    if mode == ["status"]:
        return status()
    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    if mode == ["test"]:
        os.umask(0o077)
        return pilot()
    if (
        mode != ["run"]
        or "CREDENTIALS_DIRECTORY" not in os.environ
        or os.geteuid() == 0
    ):
        sys.exit("Use test ou status. run é exclusivo do serviço.")
    root = resolve_root()
    if root.is_symlink() or not root.is_dir():
        sys.exit(f"Diretório de gravações inválido: {root}")
    os.umask(0o027)
    staging(root).mkdir(mode=0o700, exist_ok=True)
    recover(root)
    data = playlist(
        (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "rtsp").read_text().strip()
    )
    if not maintain(root, idle=True):
        print("Pausado: confira os limites de 40 GB gravados e 50 GB livres.")
        for _ in range(60):
            if STOP:
                return
            time.sleep(1)
        return
    print("Iniciando captura; confirme crescimento dos arquivos com status.")
    rc = record(root, data)
    if not STOP:
        sys.exit(f"Captura encerrada (código {rc}); nova tentativa pelo systemd.")


if __name__ == "__main__":
    main()

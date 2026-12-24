#!/usr/bin/env bash
# Casa Zica Cam | Instalador e atualizador independente do serviço casa-zica-cam.service
set -Eeuo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
cd -- "$(dirname -- "$0")/.."

unit=casa-zica-cam.service
unit_dest=/etc/systemd/system/$unit
cred=/etc/casa-zica-cam.url
conf=/etc/casa-zica-cam.conf
app=/usr/local/libexec/casa-zica-cam
account=casa-zica-cam

mode=""
reader="${SUDO_USER:-}"
data="${CASA_ZICA_CAM_DIR:-}"
tz=""

usage() {
    cat <<'EOF'
Uso: sudo bash scripts/instalar.sh (--verificar | --aplicar) [opções]

Instala ou atualiza o serviço systemd casa-zica-cam.service para qualquer
usuário Linux e diretório de gravações.

Ações (informe exatamente uma):
  --verificar           Valida pré-requisitos e caminhos sem alterar o sistema.
  --aplicar             Instala/atualiza o serviço, credencial e permissões.

Opções:
  --usuario=USUARIO     Usuário Linux que terá permissão de leitura nos vídeos
                        (padrão: usuário que invocou sudo).
  --dir=CAMINHO         Diretório onde os vídeos serão gravados
                        (padrão: ~/Vídeos/casa-zica-cam ou ~/Videos/casa-zica-cam,
                         ou o caminho já salvo em /etc/casa-zica-cam.conf).
  --tz=FUSO             Fuso horário do serviço (padrão: fuso atual do sistema).
  -h, --help            Exibe esta ajuda.
EOF
}

die() { echo "Interrompido: $*" >&2; exit 1; }

read_conf_value() {
    local file="$1"
    local target_key="$2"
    [[ -f "$file" && ! -L "$file" ]] || return 0
    local line key val
    while IFS= read -r line || [[ -n "$line" ]]; do
        line="${line#"${line%%[![:space:]]*}"}"
        [[ -z "$line" || "$line" == \#* || "$line" != *=* ]] && continue
        key="${line%%=*}"
        val="${line#*=}"
        if [[ "$key" == "$target_key" ]]; then
            printf '%s\n' "$val"
            return 0
        fi
    done < "$file"
}

detect_timezone() {
    local detected=""
    if [[ -f /etc/timezone && ! -L /etc/timezone ]]; then
        detected=$(head -n 1 /etc/timezone | tr -d '[:space:]')
    fi
    if [[ -z "$detected" ]] && command -v timedatectl >/dev/null 2>&1; then
        detected=$(timedatectl show -p Timezone --value 2>/dev/null | tr -d '[:space:]' || true)
    fi
    if [[ -z "$detected" && -L /etc/localtime ]]; then
        local target
        target=$(readlink -f /etc/localtime 2>/dev/null || true)
        if [[ "$target" == */zoneinfo/* ]]; then
            detected="${target#*/zoneinfo/}"
        fi
    fi
    printf '%s\n' "${detected:-UTC}"
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --verificar|--aplicar)
            [[ -z "$mode" ]] || die 'Informe apenas --verificar ou --aplicar.'
            mode="$1"
            shift
            ;;
        --usuario=*)
            reader="${1#*=}"
            shift
            ;;
        --usuario)
            [[ $# -ge 2 ]] || die 'Falta o valor para --usuario.'
            reader="$2"
            shift 2
            ;;
        --dir=*)
            data="${1#*=}"
            shift
            ;;
        --dir)
            [[ $# -ge 2 ]] || die 'Falta o valor para --dir.'
            data="$2"
            shift 2
            ;;
        --tz=*)
            tz="${1#*=}"
            shift
            ;;
        --tz)
            [[ $# -ge 2 ]] || die 'Falta o valor para --tz.'
            tz="$2"
            shift 2
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            die "Opção desconhecida: $1. Use --help para ver o uso."
            ;;
    esac
done

[[ $EUID == 0 ]] || die 'Execute com sudo: sudo bash scripts/instalar.sh --verificar'
[[ -n "$mode" ]] || die 'Escolha --verificar ou --aplicar.'

if [[ -z "$reader" ]]; then
    reader=$(read_conf_value "$conf" "CASA_ZICA_CAM_USER")
fi
[[ -n "$reader" && "$reader" != root ]] || die 'Execute com sudo a partir do seu usuário comum ou informe --usuario=USUARIO.'
[[ "$reader" =~ ^[a-z_][a-z0-9_-]*\$?$ ]] || die "Nome de usuário inválido: $reader"
id "$reader" &>/dev/null || die "Usuário Linux não encontrado: $reader"

home_dir=$(getent passwd "$reader" | cut -d: -f6)
[[ -n "$home_dir" && -d "$home_dir" && ! -L "$home_dir" ]] || die "Diretório home do usuário $reader não encontrado ou inválido."

if [[ -z "$data" ]]; then
    data=$(read_conf_value "$conf" "CASA_ZICA_CAM_DIR")
fi
if [[ -z "$data" ]]; then
    if [[ -d "$home_dir/Vídeos" && ! -L "$home_dir/Vídeos" ]]; then
        data="$home_dir/Vídeos/casa-zica-cam"
    else
        data="$home_dir/Videos/casa-zica-cam"
    fi
fi

data="${data%/}"
[[ -n "$data" && "$data" == /* && "$data" != "/" ]] || die "Diretório de gravações inválido: $data"
[[ "$data" != *$'\n'* && "$data" != *$'\r'* ]] || die 'Diretório de gravações não pode conter quebras de linha.'
[[ "/$data/" != */../* && "/$data/" != */./* ]] || die "Diretório de gravações não pode conter '..' ou '.': $data"

parent=$(dirname -- "$data")
if [[ -z "$tz" ]]; then
    tz=$(detect_timezone)
fi
[[ "$tz" =~ ^[A-Za-z0-9_./+-]+$ ]] || die "Fuso horário inválido: $tz"

for bin in /usr/bin/{ffmpeg,ffprobe,python3}; do
    [[ -x $bin ]] || die "Falta $bin (instale ffmpeg e python3)."
done

[[ -s systemd/casa-zica-cam.service && -s src/gravador.py ]] || die 'Pacote incompleto.'
python3 -IB -c 'import ast,pathlib; ast.parse(pathlib.Path("src/gravador.py").read_text(encoding="utf-8"))'

[[ ! -L $parent ]] || die "Pasta pai inválida (link simbólico): $parent"
[[ ! -e $parent || -d $parent ]] || die "$parent existe mas não é um diretório."
[[ ! -L $data ]] || die "Pasta de destino inválida (link simbólico): $data"
[[ ! -e $data || -d $data ]] || die "$data existe mas não é um diretório."
[[ ! -L $app ]] || die 'Pasta da aplicação inválida (link simbólico).'
[[ ! -L $unit_dest ]] || die 'Unidade systemd inválida (link simbólico).'
[[ ! -L $cred ]] || die 'Arquivo de credencial inválido (link simbólico).'
[[ ! -L $conf ]] || die 'Arquivo de configuração inválido (link simbólico).'

space_target="$data"
while [[ ! -d "$space_target" ]]; do
    space_target=$(dirname -- "$space_target")
done
[[ $(df -B1 --output=avail "$space_target" | tail -1) -ge 90000000000 ]] || die "Menos de 90 GB livres em $space_target."

validate_url_file() {
    local file="$1"
    python3 -IB - "$file" <<'PY'
import importlib.util, sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("cam", Path("src/gravador.py"))
cam = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cam)

url = Path(sys.argv[1]).read_text(encoding="utf-8").strip()
cam.check(url)
PY
}

cred_status="pendente (será criada a partir do .env ou solicitada em --aplicar)"
if [[ -f $cred ]]; then
    [[ -s $cred ]] || die "$cred está vazio."
    [[ $(stat -c '%u:%a' "$cred") == 0:600 ]] || die "Confira dono e modo de $cred (root, 0600)."
    validate_url_file "$cred"
    cred_status="presente e válida ($cred)"
fi

echo "Ambiente compatível. Leitor: $reader. Destino: $data. Fuso: $tz. Credencial: $cred_status."
if [[ $mode == --verificar ]]; then
    echo 'Somente verificação. Nada alterado.'
    exit 0
fi

# Garante credencial /etc/casa-zica-cam.url (root:root 0600) sem imprimir a URL
if [[ ! -f $cred ]]; then
    url=""
    if [[ -f .env && ! -L .env ]]; then
        url=$(python3 -IB - <<'PY'
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("cam", Path("src/gravador.py"))
cam = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cam)

val = cam.load_env_url(Path(".env"))
if val:
    cam.check(val)
    print(val, end="")
PY
        )
    fi
    if [[ -z $url ]]; then
        [[ -t 0 ]] || die "Credencial ausente em $cred e sem URLCAMERA no .env. Execute em terminal interativo ou crie $cred (root:root 0600)."
        read -r -s -p "Cole a URL RTSP completa da câmera (oculta): " url
        echo ""
    fi
    tmp_cred=$(mktemp /etc/.casa-zica-cam.url.XXXXXX)
    chmod 0600 "$tmp_cred"
    chown root:root "$tmp_cred"
    printf '%s\n' "$url" > "$tmp_cred"
    unset url
    if ! validate_url_file "$tmp_cred"; then
        rm -f -- "$tmp_cred"
        die 'URL RTSP inválida.'
    fi
    mv -f -- "$tmp_cred" "$cred"
fi

# Garante conta de sistema, grupo leitor e diretórios
if ! id "$account" &>/dev/null; then
    useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$account"
fi
usermod -aG "$account" "$reader"

install -d -m 0755 "$app"
install -m 0644 src/gravador.py "$app/gravador.py"

if [[ ! -d $parent ]]; then
    if [[ "$parent" == "$home_dir" || "$parent" == "$home_dir/"* ]]; then
        install -d -m 0755 -o "$reader" -g "$reader" "$parent"
    else
        install -d -m 0755 "$parent"
    fi
fi

if [[ ! -d $data ]]; then
    install -d -m 0750 -o "$account" -g "$account" "$data"
else
    chown "$account:$account" "$data"
    chmod 0750 "$data"
fi

# Salva configuração não sensível para status.sh e limpar-videos.sh
tmp_conf=$(mktemp /etc/.casa-zica-cam.conf.XXXXXX)
chmod 0644 "$tmp_conf"
chown root:root "$tmp_conf"
{
    printf '# Configuração gerada por scripts/instalar.sh (sem segredos)\n'
    printf 'CASA_ZICA_CAM_DIR=%s\n' "$data"
    printf 'CASA_ZICA_CAM_USER=%s\n' "$reader"
} > "$tmp_conf"
mv -f -- "$tmp_conf" "$conf"

# Gera unidade systemd com o diretório e fuso configurados
tmp_unit=$(mktemp /etc/systemd/system/.casa-zica-cam.service.XXXXXX)
python3 -IB - systemd/casa-zica-cam.service "$tmp_unit" "$data" "$tz" <<'PY'
import sys
from pathlib import Path

src, dst, data_dir, tz = sys.argv[1:5]
lines = Path(src).read_text(encoding="utf-8").splitlines()
out = []
for line in lines:
    if line.startswith("Environment=TZ="):
        out.append(f"Environment=TZ={tz}")
    elif line.startswith("Environment=CASA_ZICA_CAM_DIR="):
        out.append(f"Environment=CASA_ZICA_CAM_DIR={data_dir}")
    elif line.startswith("BindPaths="):
        out.append(f"BindPaths={data_dir}")
    elif line.startswith("ReadWritePaths="):
        out.append(f"ReadWritePaths={data_dir}")
    else:
        out.append(line)
Path(dst).write_text("\n".join(out) + "\n", encoding="utf-8")
PY
chmod 0644 "$tmp_unit"
chown root:root "$tmp_unit"
mv -f -- "$tmp_unit" "$unit_dest"

systemctl daemon-reload
systemctl restart "$unit"

initial=$(systemctl show -p NRestarts --value "$unit")
echo 'Confirmando crescimento da gravação (até 90 s)...'
last=0
for ((i=0; i<45; i++)); do
    sleep 2
    systemctl is-active --quiet "$unit" || die "Serviço $unit não permaneceu ativo. Confira: sudo journalctl -u $unit -n 20"
    [[ $(systemctl show -p NRestarts --value "$unit") == "$initial" ]] || die "Serviço $unit reiniciou durante a validação. Confira: sudo journalctl -u $unit -n 20"
    bytes=$(find "$data/.captura" -maxdepth 1 -name '*.mp4' -type f -printf '%s\n' 2>/dev/null | sort -rn | head -1 || :)
    bytes=${bytes:-0}
    if (( last > 0 && bytes > last && bytes > 65536 )); then
        echo "Captura crescendo em $data. Para ativar no boot: sudo systemctl enable $unit"
        exit 0
    fi
    last=$bytes
done

die "Arquivo de captura não cresceu dentro de 90 s. Confira: sudo journalctl -u $unit -n 20"

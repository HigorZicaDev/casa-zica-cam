#!/usr/bin/env bash
# Casa Zica Cam | Limpeza manual de vídeos por data
#
# Uso:
#   sudo bash scripts/limpar-videos.sh --data=24/12/2026
#   sudo bash scripts/limpar-videos.sh --data=24/12/2026 --dry-run
#
# Arquitetura preparada para automação futura (cron / systemd timer):
#   - Execução não interativa, idempotente e com PATH explícito.
#   - Códigos de saída padronizados:
#       0 = concluído com sucesso (ou pasta da data inexistente/sem vídeos)
#       1 = erro operacional ou de permissão/segurança
#       2 = erro de argumentos ou data inválida
#   - Exemplo futuro de cron (NÃO instalado automaticamente):
#       0 3 * * * /caminho/scripts/limpar-videos.sh --data="$(date -d 'yesterday' +\%d/\%m/\%Y)" --quiet

set -Eeuo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin

CONF_FILE="/etc/casa-zica-cam.conf"
BASE_DIR="${CASA_ZICA_CAM_DIR:-}"
DATA_ARG=""
DRY_RUN=0
QUIET=0

read_conf_dir() {
    local file="$1"
    [[ -f "$file" && ! -L "$file" ]] || return 0
    local line key val
    while IFS= read -r line || [[ -n "$line" ]]; do
        line="${line#"${line%%[![:space:]]*}"}"
        [[ -z "$line" || "$line" == \#* || "$line" != *=* ]] && continue
        key="${line%%=*}"
        val="${line#*=}"
        if [[ "$key" == "CASA_ZICA_CAM_DIR" ]]; then
            printf '%s\n' "$val"
            return 0
        fi
    done < "$file"
}

resolve_default_base_dir() {
    local from_conf
    from_conf=$(read_conf_dir "$CONF_FILE")
    if [[ -n "$from_conf" ]]; then
        printf '%s\n' "$from_conf"
        return 0
    fi

    local user_home="${HOME:-}"
    if [[ -n "${SUDO_USER:-}" && "${SUDO_USER}" != "root" ]]; then
        local sudo_home
        sudo_home=$(getent passwd "$SUDO_USER" 2>/dev/null | cut -d: -f6 || true)
        [[ -n "$sudo_home" ]] && user_home="$sudo_home"
    fi

    if [[ -n "$user_home" && -d "$user_home/Vídeos" && ! -L "$user_home/Vídeos" ]]; then
        printf '%s\n' "$user_home/Vídeos/casa-zica-cam"
    elif [[ -n "$user_home" ]]; then
        printf '%s\n' "$user_home/Videos/casa-zica-cam"
    else
        printf '%s\n' "/var/lib/casa-zica-cam"
    fi
}

usage() {
    cat <<'EOF'
Uso: limpar-videos.sh --data=DD/MM/AAAA [opções]

Remove todos os arquivos de vídeo (.mp4) salvos na pasta correspondente à data
informada (ex.: --data=24/12/2026 -> <pasta-de-gravacoes>/2026-12-24/)
e remove a pasta da data caso fique vazia.

Opções:
  --data=DD/MM/AAAA     Data dos vídeos a apagar (obrigatória).
  --dir=CAMINHO         Diretório base das gravações (padrão: variável de ambiente
                        CASA_ZICA_CAM_DIR, /etc/casa-zica-cam.conf ou
                        ~/Vídeos/casa-zica-cam / ~/Videos/casa-zica-cam).
  --dry-run, --simular  Apenas lista o que seria removido, sem apagar nada.
  -q, --quiet           Reduz saída informativa (ideal para uso futuro em cron).
  -h, --help            Exibe esta ajuda.
EOF
}

log() {
    if (( QUIET == 0 )); then
        printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
    fi
}

die() {
    local code=1
    if [[ $# -ge 2 && $1 =~ ^[0-9]+$ ]]; then
        code=$1
        shift
    fi
    printf 'Erro: %s\n' "$*" >&2
    exit "$code"
}

parse_args() {
    local dir_from_arg=0
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --data=*)
                DATA_ARG="${1#*=}"
                shift
                ;;
            --data)
                [[ $# -ge 2 ]] || die 2 "Falta o valor para --data (formato DD/MM/AAAA)."
                DATA_ARG="$2"
                shift 2
                ;;
            --dir=*)
                BASE_DIR="${1#*=}"
                dir_from_arg=1
                shift
                ;;
            --dir)
                [[ $# -ge 2 ]] || die 2 "Falta o valor para --dir."
                BASE_DIR="$2"
                dir_from_arg=1
                shift 2
                ;;
            --dry-run|--simular)
                DRY_RUN=1
                shift
                ;;
            -q|--quiet)
                QUIET=1
                shift
                ;;
            -h|--help)
                usage
                exit 0
                ;;
            *)
                die 2 "Opção desconhecida: $1. Use --help para ver o uso."
                ;;
        esac
    done

    [[ -n "$DATA_ARG" ]] || die 2 "Informe a data com --data=DD/MM/AAAA (ex.: --data=24/12/2026)."

    if (( dir_from_arg == 0 )) && [[ -z "$BASE_DIR" ]]; then
        BASE_DIR=$(resolve_default_base_dir)
    fi
    [[ -n "$BASE_DIR" ]] || die 2 "O diretório base (--dir) não pode ser vazio."

    BASE_DIR="${BASE_DIR%/}"
    BASE_DIR="${BASE_DIR:-/}"
}

validate_and_convert_date() {
    local input="$1"
    if [[ ! "$input" =~ ^([0-9]{2})/([0-9]{2})/([0-9]{4})$ ]]; then
        die 2 "Data inválida: '$input'. Use o formato DD/MM/AAAA (ex.: 24/12/2026)."
    fi

    local dd="${BASH_REMATCH[1]}"
    local mm="${BASH_REMATCH[2]}"
    local yyyy="${BASH_REMATCH[3]}"
    local expected="${yyyy}-${mm}-${dd}"
    local parsed

    if ! parsed=$(LC_ALL=C date -d "$expected" '+%Y-%m-%d' 2>/dev/null); then
        die 2 "Data inexistente no calendário: '$input'."
    fi

    if [[ "$parsed" != "$expected" ]]; then
        die 2 "Data inexistente no calendário: '$input'."
    fi

    printf '%s\n' "$expected"
}

validate_paths() {
    local base="$1"
    local target="$2"

    [[ ! -L "$base" ]] || die 1 "Diretório base não pode ser link simbólico: $base"
    [[ -d "$base" ]] || die 1 "Diretório base não encontrado: $base"
    [[ ! -L "$target" ]] || die 1 "Pasta da data não pode ser link simbólico: $target"

    if [[ ! -e "$target" ]]; then
        return 10
    fi

    [[ -d "$target" ]] || die 1 "O caminho da data não é um diretório: $target"
    [[ -r "$target" ]] || die 1 "Sem permissão de leitura em $target. No servidor, execute com sudo."

    if (( DRY_RUN == 0 )) && [[ ! -w "$target" ]]; then
        die 1 "Sem permissão de escrita em $target. No servidor, execute com sudo."
    fi

    return 0
}

format_mb() {
    awk -v b="$1" 'BEGIN { printf "%.2f MB", b / 1000000 }'
}

cleanup_date_videos() {
    local target="$1"
    local display_date="$2"
    local count=0
    local total_bytes=0
    local file size

    while IFS= read -r -d '' file; do
        size=$(stat -c '%s' -- "$file")
        count=$((count + 1))
        total_bytes=$((total_bytes + size))
        if (( DRY_RUN == 1 )); then
            log "[SIMULAÇÃO] Removeria: $file ($size bytes)"
        else
            rm -- "$file"
        fi
    done < <(find "$target" -mindepth 1 -maxdepth 1 -type f -name '*.mp4' -print0 | LC_ALL=C sort -z)

    if (( DRY_RUN == 1 )); then
        log "[SIMULAÇÃO] Total para $display_date ($target): $count vídeo(s), $(format_mb "$total_bytes"). Nenhum arquivo foi apagado."
        return 0
    fi

    local dir_status=""
    if rmdir -- "$target" 2>/dev/null; then
        dir_status=" Pasta vazia removida."
    elif [[ -d "$target" ]]; then
        dir_status=" Pasta mantida (há outros arquivos ou permissão insuficiente no diretório pai)."
    fi

    if (( count == 0 )); then
        log "Nenhum vídeo (.mp4) encontrado para $display_date ($target).${dir_status}"
    else
        log "Removidos $count vídeo(s) ($(format_mb "$total_bytes")) de $display_date ($target).${dir_status}"
    fi
}

main() {
    parse_args "$@"

    local iso_date
    iso_date=$(validate_and_convert_date "$DATA_ARG")
    local target_dir="${BASE_DIR}/${iso_date}"

    local status=0
    validate_paths "$BASE_DIR" "$target_dir" || status=$?
    if (( status == 10 )); then
        log "Nenhum diretório encontrado para $DATA_ARG ($target_dir). Nada a apagar."
        exit 0
    fi

    cleanup_date_videos "$target_dir" "$DATA_ARG"
}

main "$@"

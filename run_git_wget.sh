#!/usr/bin/env bash
# run_git_wget.sh
# Pipeline pro stahování přes git clone a wget (rekurzivní scraping)
#
# Spuštění:
#   ./run_git_wget.sh
#   ./run_git_wget.sh --dry-run
#   ./run_git_wget.sh --sources=moje_sources.txt
#   BASE_DIR=/jiná/cesta ./run_git_wget.sh
#   UPSTREAM_DIR=/kam/klony ./run_git_wget.sh   # záznamy s base=upstream
#   ./run_git_wget.sh --only=first1k            # jen záznamy, jejichž dir obsahuje „first1k"

set -euo pipefail

# ── Konfigurace ────────────────────────────────────────────────────────────────
BASE_DIR="${BASE_DIR:-$(pwd)/downloads}"
# Celé klony velkých zdrojů (GRETIL, Kanripo, CBETA…) patří mimo repo:
# do downloads/ (a do LFS) jde jen vybraný, normalizovaný text.
UPSTREAM_DIR="${UPSTREAM_DIR:-$HOME/wlp-upstream}"
SOURCES_FILE="${SOURCES_FILE:-git_wget_sources.txt}"
DRY_RUN=false
ONLY=""

# ── Argument parsing ───────────────────────────────────────────────────────────
for arg in "$@"; do
  case $arg in
    --dry-run)      DRY_RUN=true ;;
    --sources=*)    SOURCES_FILE="${arg#*=}" ;;
    --base=*)       BASE_DIR="${arg#*=}" ;;
    --only=*)       ONLY="${arg#*=}" ;;
    *) echo "Neznámý argument: $arg"; exit 1 ;;
  esac
done

# ── Kontrola závislostí ────────────────────────────────────────────────────────
check_dep() {
  if ! command -v "$1" &>/dev/null; then
    echo "CHYBA: '$1' není nainstalováno. Instalace: brew install $1"
    exit 1
  fi
}
check_dep git
check_dep wget

echo "══════════════════════════════════════════════════"
echo "  Git/Wget Pipeline"
echo "══════════════════════════════════════════════════"
echo "  Base dir:    $BASE_DIR"
echo "  Upstream:    $UPSTREAM_DIR"
echo "  Sources:     $SOURCES_FILE"
echo "  Dry-run:     $DRY_RUN"
echo ""

# ── Parser ─────────────────────────────────────────────────────────────────────
# Načte git_wget_sources.txt a volá handle_git / handle_wget pro každý záznam.

handle_git() {
  local url="$1" dir="$2" branch="$3" depth="$4" commit="$5" base="$6" sparse="$7"
  local root="$BASE_DIR"
  [ "$base" = "upstream" ] && root="$UPSTREAM_DIR"
  local dest="$root/$dir"

  if [ "$DRY_RUN" = true ]; then
    local depth_flag=""
    [ -n "$depth" ] && depth_flag="--depth $depth"
    local branch_flag=""
    [ -n "$branch" ] && branch_flag="-b $branch"
    echo "[DRY] git clone $depth_flag $branch_flag $url $dest${commit:+ @ $commit}${sparse:+ (jen: $sparse)}"
    return
  fi

  # připnutý commit: ingest musí jít zopakovat nad stejnými daty
  if [ -n "$commit" ]; then
    mkdir -p "$dest"
    [ -d "$dest/.git" ] || git -C "$dest" init -q
    git -C "$dest" remote get-url origin &>/dev/null || git -C "$dest" remote add origin "$url"
    echo "  → $url @ $commit"
    echo "           → $dest"
    if [ -n "$sparse" ]; then
      # řídký checkout: z velkého repa se stáhnou jen soubory vyjmenovaných cest
      local -a paths
      read -r -a paths <<< "$sparse"   # dělí na mezerách, hvězdičky nerozvíjí
      git -C "$dest" sparse-checkout set --no-cone "${paths[@]}"
      git -C "$dest" fetch -q --depth 1 --filter=blob:none origin "$commit"
    else
      git -C "$dest" fetch -q --depth 1 origin "$commit"
    fi
    git -C "$dest" checkout -q --detach "$commit"
    return
  fi

  mkdir -p "$(dirname "$dest")"

  if [ -d "$dest/.git" ]; then
    echo "  → update: $dir"
    git -C "$dest" pull --ff-only
  else
    echo "  → clone: $url"
    echo "           → $dest"
    local args=()
    [ -n "$depth"  ] && args+=("--depth" "$depth")
    [ -n "$branch" ] && args+=("-b" "$branch")
    git clone "${args[@]}" "$url" "$dest"
  fi
}

handle_wget() {
  local url="$1" dir="$2" accept="$3" extra_args="$4" user_agent="$5"
  local dest="$BASE_DIR/$dir"

  # Sestav args jako array — bezpečné pro hodnoty s mezerami
  local wget_args=()
  [ -n "$accept"     ] && wget_args+=("--accept=$accept")
  [ -n "$user_agent" ] && wget_args+=("--user-agent=$user_agent")
  # extra_args: jednoduchá přepínače bez hodnot (--recursive, --no-parent…)
  # Rozdělení je bezpečné — neobsahují hodnoty s mezerami
  # shellcheck disable=SC2206
  [ -n "$extra_args" ] && wget_args+=($extra_args)
  wget_args+=(--no-host-directories --cut-dirs=10 --directory-prefix="$dest")

  if [ "$DRY_RUN" = true ]; then
    echo "[DRY] wget ${wget_args[*]} $url"
    return
  fi

  mkdir -p "$dest"
  echo "  → wget: $url"
  echo "          → $dest"

  wget "${wget_args[@]}" "$url" || {
    echo "  WARN: wget skončil s chybou (ignoruji)"
  }
}

# ── Hlavní smyčka ──────────────────────────────────────────────────────────────
parse_and_run() {
  local type="" url="" dir="" branch="" depth="" commit="" base="" sparse="" accept="" args="" user_agent=""
  local total=0 ok=0 failed=0

  flush() {
    [ -z "$type" ] && return
    if [ -n "$ONLY" ] && [[ "$dir" != *"$ONLY"* ]]; then
      type=""; url=""; dir=""; branch=""; depth=""; commit=""; base=""; sparse=""; accept=""; args=""; user_agent=""
      return
    fi
    total=$((total + 1))
    echo ""
    echo "── [$total] $type: $dir ────────────────────────────"
    case "$type" in
      git)
        if handle_git "$url" "$dir" "$branch" "$depth" "$commit" "$base" "$sparse"; then
          ok=$((ok + 1))
        else
          echo "  CHYBA: selhalo"
          failed=$((failed + 1))
        fi
        ;;
      wget)
        if handle_wget "$url" "$dir" "$accept" "$args" "$user_agent"; then
          ok=$((ok + 1))
        else
          echo "  CHYBA: selhalo"
          failed=$((failed + 1))
        fi
        ;;
      *)
        echo "  CHYBA: neznámý type=$type"
        failed=$((failed + 1))
        ;;
    esac
    # reset
    type=""; url=""; dir=""; branch=""; depth=""; commit=""; base=""; sparse=""; accept=""; args=""; user_agent=""
  }

  while IFS= read -r raw || [ -n "$raw" ]; do
    local line
    line="$(echo "$raw" | sed 's/[[:space:]]*$//')"  # rtrim

    # prázdný řádek nebo komentář → flush
    if [ -z "$line" ] || [[ "$line" == \#* ]]; then
      flush
      continue
    fi

    local key val
    key="${line%%=*}"
    val="${line#*=}"

    case "$key" in
      type)   type="$val" ;;
      url)    url="$val" ;;
      dir)    dir="$val" ;;
      branch) branch="$val" ;;
      depth)  depth="$val" ;;
      commit) commit="$val" ;;
      base)   base="$val" ;;
      sparse) sparse="$val" ;;
      accept)     accept="$val" ;;
      args)       args="$val" ;;
      user_agent) user_agent="$val" ;;
    esac
  done < "$SOURCES_FILE"

  flush  # poslední záznam

  echo ""
  echo "══════════════════════════════════════════════════"
  printf "  Hotovo: %d OK, %d selhalo, celkem %d\n" "$ok" "$failed" "$total"
  echo "══════════════════════════════════════════════════"
}

parse_and_run

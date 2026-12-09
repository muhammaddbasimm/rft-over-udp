#!/usr/bin/env bash
set -euo pipefail

usage() {
    echo "Usage: sudo bash $0 FILE CSV [client options]"
    echo "Set DELAY_MS, LOSS, DUPLICATE, REORDER, or CORRUPT to configure netem on both ends."
}

case ${1:-} in
    -h|--help) usage; exit 0 ;;
esac
if (( $# < 2 || EUID != 0 )); then
    usage >&2
    exit 2
fi

script_dir=$(cd -- "$(dirname -- "$0")" && pwd)
file=$1
csv=$2
shift 2

delay=${DELAY_MS:-0}
loss=${LOSS:-0}
duplicate=${DUPLICATE:-0}
reorder=${REORDER:-0}
corrupt=${CORRUPT:-0}

bash "$script_dir/set_netem.sh" --delay-ms "$delay" --loss "$loss" \
    --duplicate "$duplicate" --reorder "$reorder" --corrupt "$corrupt"
trap 'bash "$script_dir/set_netem.sh" --clear' EXIT
ip netns exec rft-client python3 "$script_dir/../client.py" "$file" "$@" \
    --server 10.200.1.2 --csv "$csv" --tag "delay_ms=$delay" --tag "loss=$loss" \
    --tag "duplicate=$duplicate" --tag "reorder=$reorder" --tag "corrupt=$corrupt"

#!/usr/bin/env bash
set -euo pipefail

usage() {
    echo "Usage: sudo bash $0 [--delay-ms MS] [--loss PCT] [--duplicate PCT] [--reorder PCT] [--corrupt PCT] | --clear"
}

delay=0 loss=0 duplicate=0 reorder=0 corrupt=0 clear=0
while (( $# )); do
    case $1 in
        -h|--help) usage; exit 0 ;;
        --clear)
            if (( $# != 1 )) || [[ $delay$loss$duplicate$reorder$corrupt != 00000 ]]; then
                usage >&2
                exit 2
            fi
            clear=1
            shift
            ;;
        --delay-ms|--loss|--duplicate|--reorder|--corrupt)
            if [[ ! ${2:-} =~ ^[0-9]+([.][0-9]+)?$ ]]; then
                echo "$1 requires a nonnegative number." >&2
                exit 2
            fi
            case $1 in
                --delay-ms) delay=$2 ;;
                --loss) loss=$2 ;;
                --duplicate) duplicate=$2 ;;
                --reorder) reorder=$2 ;;
                --corrupt) corrupt=$2 ;;
            esac
            shift 2
            ;;
        *) usage >&2; exit 2 ;;
    esac
done

if (( EUID != 0 )); then
    usage >&2
    exit 2
fi

if ! awk -v d="$delay" -v l="$loss" -v u="$duplicate" -v r="$reorder" -v c="$corrupt" \
    'BEGIN { exit (l > 100 || u > 100 || r > 100 || c > 100 || (r > 0 && d == 0)) }'; then
    echo "Percentages must be 0 to 100, and reordering requires a positive delay." >&2
    exit 2
fi

ip -n rft-client link show dev rft-c >/dev/null
ip -n rft-server link show dev rft-s >/dev/null

apply_netem() {
    local ns=$1 dev=$2 qdiscs
    qdiscs=$(ip netns exec "$ns" tc qdisc show dev "$dev")
    if [[ $qdiscs == "qdisc netem 1: root "* ]]; then
        ip netns exec "$ns" tc qdisc del dev "$dev" root handle 1:
    fi
    if (( ! clear )); then
        ip netns exec "$ns" tc qdisc add dev "$dev" root handle 1: netem \
            delay "${delay}ms" loss "${loss}%" duplicate "${duplicate}%" \
            reorder "${reorder}%" corrupt "${corrupt}%"
    fi
}

apply_netem rft-client rft-c
apply_netem rft-server rft-s

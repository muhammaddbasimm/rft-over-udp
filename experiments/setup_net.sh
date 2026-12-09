#!/usr/bin/env bash
set -euo pipefail

script_dir=$(cd -- "$(dirname -- "$0")" && pwd)

case ${1:-up} in
    up|down) action=${1:-up} ;;
    -h|--help) echo "Usage: sudo bash $0 [up|down]"; exit 0 ;;
    *) echo "Usage: sudo bash $0 [up|down]" >&2; exit 2 ;;
esac
if (( $# > 1 || EUID != 0 )); then
    echo "Usage: sudo bash $0 [up|down]" >&2
    exit 2
fi
command -v ip >/dev/null
command -v tc >/dev/null

if [[ $action == down ]]; then
    for ns in rft-client rft-server; do
        if [[ -e /run/netns/$ns ]]; then
            ip netns del "$ns"
        fi
    done
    exit 0
fi

for ns in rft-client rft-server; do
    if [[ -e /run/netns/$ns ]]; then
        echo "$ns already exists. Use 'down' before recreating the link." >&2
        exit 1
    fi
done

created=()
cleanup() {
    for ns in "${created[@]}"; do
        ip netns del "$ns" || true
    done
}
trap cleanup EXIT

ip netns add rft-client
created+=(rft-client)
ip netns add rft-server
created+=(rft-server)
ip -n rft-client link add rft-c type veth peer name rft-s netns rft-server

ip -n rft-client addr add 10.200.1.1/30 dev rft-c
ip -n rft-server addr add 10.200.1.2/30 dev rft-s
ip -n rft-client link set lo up
ip -n rft-server link set lo up
ip -n rft-client link set rft-c up
ip -n rft-server link set rft-s up
bash "$script_dir/set_netem.sh"

trap - EXIT
echo "Ready: rft-client (10.200.1.1) <-> rft-server (10.200.1.2)"

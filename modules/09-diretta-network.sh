#!/bin/bash
#
# 09-diretta-network — Diretta NIC: stable name and ONE shared MTU (jumbo frames)
#
# The MTU belongs to the physical link between this PC and the Diretta target,
# so DirettaRendererUPnP, slim2Diretta and Tune Server (Diretta build) all use
# the same value. It is chosen here, once; modules 10, 11 and 14 reuse it
# without asking. Run this module on its own to change it later:
#   sudo ./setup.sh --only diretta-network
# The new MTU is applied by systemd-udevd at the next boot.
#

set -euo pipefail

log_step "Diretta network (MTU / jumbo frames)"

if ! ask_yes_no "Configure the Diretta network (stable NIC name and MTU, shared by every Diretta application)?" Y DIRETTA_NET; then
    log_info "Skipping Diretta network."
    return 0 2>/dev/null || exit 0
fi

_dn_iface=$(diretta_pick_iface DIRETTA_NIC_PICK) || {
    log_error "No physical ethernet interface found — cannot configure the Diretta network."
    exit 1
}

# Without "keep": an MTU already set is shown and the user may change it.
ensure_diretta_mtu_link "$_dn_iface"
ensure_diretta_nm_connection "$_dn_iface"

if [[ "${DRY_RUN:-0}" -eq 0 ]]; then
    log_info "Diretta NIC ${_dn_iface}: MTU $(diretta_current_mtu || true) — used by DRUP, slim2Diretta and Tune Server. Applied at next boot."
fi

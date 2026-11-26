#!/bin/bash
# Turn this instance into a NAT for the private application subnets.
# Runs at every boot (livefolio-nat.service) and is safe to run again.
#
# Forwards only TCP 443 from the application subnets, rewrites the source address to
# this instance's own, and drops everything else that is not part of an existing
# connection. Read: /etc/livefolio/nat.conf (APP_CIDRS="10.40.20.0/24 10.40.21.0/24").
set -euo pipefail

# shellcheck source=/dev/null
source /etc/livefolio/nat.conf

echo 1 >/proc/sys/net/ipv4/ip_forward
echo "net.ipv4.ip_forward = 1" >/etc/sysctl.d/90-livefolio-nat.conf

IFACE=$(ip -o -4 route show to default | awk '{print $5}' | head -n 1)
if [ -z "$IFACE" ]; then
  echo "livefolio-nat: no default route yet" >&2
  exit 1
fi

iptables -t nat -F POSTROUTING
iptables -F FORWARD
iptables -P FORWARD DROP

# Return traffic of connections the backend started.
iptables -A FORWARD -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
for cidr in $APP_CIDRS; do
  iptables -t nat -A POSTROUTING -o "$IFACE" -s "$cidr" -p tcp --dport 443 -j MASQUERADE
  iptables -A FORWARD -i "$IFACE" -o "$IFACE" -s "$cidr" -p tcp --dport 443 -m conntrack --ctstate NEW -j ACCEPT
done

echo "livefolio-nat: forwarding TCP 443 from $APP_CIDRS through $IFACE"

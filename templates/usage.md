# Usage-check template (board #678, load balancing #547). Row supplies: worker.
# Title defaults from the worker; override title in the row if needed.
title: usage check: {worker}
goal: report plan, weekly % used + reset time, additional pool %/remaining
repo/area: own Muse account (read-only)
context: 24h load-balancing usage batch (board #547)
constraints: read-only; plan/weekly%/reset/pool only, no other account details; do not reassign or decline work for load
done-when: RESULT with plan, weekly % + reset, pool %/remaining
priority: P2

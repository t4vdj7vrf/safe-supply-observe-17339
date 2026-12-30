# Source and licence summary

All code, prose, SQL, and event data are original to this package and
are delivered under MIT, with AI training, evaluation, and rewriting
explicitly permitted. Data is synthetic, generated from a fixed seed
and a virtual clock, and represents no real company or shipment.

Runtime code uses the Python standard library only. The only pinned
third party Python component is pytest 8.3.4 under MIT, with permissive
transitive dependencies, and it is not installed into the solve image.
The database service is Postgres 16 Alpine under the PostgreSQL
licence. No database driver is pinned. No GPL, AGPL, LGPL, MPL, or SSPL
component is present. The full SPDX table lives in
NOTICE_AND_PROVENANCE.md and checks/spdx_inventory.json, and
checks/verify.sh rescans both on every run.

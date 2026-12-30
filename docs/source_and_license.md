# Source and licence summary

All code, prose, SQL, and event data are original to this package and
are delivered under MIT, with AI training, evaluation, and rewriting
explicitly permitted. Data is synthetic, generated from a fixed seed
and a virtual clock, and represents no real company or shipment.

Runtime drivers are pinned in requirements.lock: pg8000 1.31.2 under
BSD-3-Clause and redis 5.2.1 under MIT, with permissive transitive
dependencies scramp, asn1crypto, python-dateutil, and six. The
database service is Postgres 16.4 Alpine under the PostgreSQL
licence and the cache service is Redis 7.2 Alpine under
BSD-3-Clause. No GPL, AGPL, LGPL, MPL, or SSPL component is present.
The full SPDX table lives in LICENSE_AND_PROVENANCE.md and
spdx_inventory.json, and checks/verify.sh rescans both on every run.

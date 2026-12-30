# Licence and provenance

## Origin

Every line of code, prose, SQL, and synthetic event data in this
package was written originally for this task. The supply chain events
are generated locally from a fixed seed and a virtual clock by
workspace/supply_observe/seed.py. No real supplier, warehouse,
carrier, order, shipment, or person is represented. No production
data, personal data, credential, or third party content is included.

## Licence of this package

The package is delivered under the MIT licence in LICENSE. The grant
explicitly covers use for AI model training and evaluation, and
permits rewriting and derivative processing, under the MIT terms.

## Third party components

The runtime installs two direct drivers from requirements.lock at
image build time: pg8000 for Postgres and redis for the cache. Their
transitive dependencies are pinned in the same lockfile. The compose
stack runs the pinned Postgres 16.4 Alpine and Redis 7.2 Alpine
service images on an internal network.

| Component | Version | SPDX licence | Role |
| --- | --- | --- | --- |
| CPython | 3.12.7 | PSF-2.0 | Runtime and standard library |
| pg8000 | 1.31.2 | BSD-3-Clause | Direct Postgres driver |
| redis | 5.2.1 | MIT | Direct Redis client |
| scramp | 1.5.0 | MIT-0 | pg8000 dependency |
| asn1crypto | 1.5.1 | MIT | scramp dependency |
| python-dateutil | 2.9.0.post0 | Apache-2.0 OR BSD-3-Clause | pg8000 dependency |
| six | 1.17.0 | MIT | python-dateutil dependency |
| python base image | 3.12.7-slim-bookworm | PSF-2.0 and Debian licences | Container base |
| Postgres | 16.4-alpine | PostgreSQL | Database service in compose |
| Redis server | 7.2-alpine | BSD-3-Clause | Cache service in compose |
| Alpine base | 3.x | MIT and BSD style licences | Service image base |

No GPL, AGPL, LGPL, MPL, or SSPL component is used, pinned, vendored,
or required. spdx_inventory.json carries the machine readable copy
of this table, and checks/verify.sh rescans requirements.lock
against a copyleft denylist on every run.

## Reproducing the seed

Run python3 -m supply_observe.seed inside workspace to regenerate
the seed manifest. The manifest hash in data/seed_manifest.json must
match the regenerated value, which is how a reviewer confirms the
data was synthetic and deterministic rather than copied from a live
system.

# Notice and provenance

## Origin

Every line of code, prose, and synthetic event data in this package was
written originally for this task. The supply chain events are generated
locally from a fixed seed and a virtual clock by
workspace/supply_observe/seed.py. No real supplier, warehouse, carrier,
order, shipment, or person is represented. No production data, personal
data, credential, or third party content is included.

## Licence of this package

The package is delivered under the MIT licence in LICENSE. The grant
explicitly covers use for AI model training and evaluation, and permits
rewriting and derivative processing, under the MIT terms.

## Third party components

The runtime code uses only the Python 3.12 standard library. The single
pinned third party dependency is an optional test runner, never needed
by the pipeline itself and not installed into the solve image. The
database service is the pinned Postgres 16 Alpine image, initialised
from db/init. No Postgres driver is pinned or vendored: storage_pg owns
the schema and parameterised statements, and a deployment injects a
permissively licensed driver only if it wants live writes.

| Component | Version | SPDX licence | Role |
| --- | --- | --- | --- |
| CPython | 3.12.7 | PSF-2.0 | Runtime and standard library |
| pytest | 8.3.4 | MIT | Optional test runner in the image |
| iniconfig | transitive | MIT | pytest dependency |
| packaging | transitive | Apache-2.0 OR BSD-2-Clause | pytest dependency |
| pluggy | transitive | MIT | pytest dependency |
| Pygments | transitive | BSD-2-Clause | pytest dependency |
| python base image | 3.12.7-slim-bookworm | PSF-2.0 and Debian licences | Container base |
| Postgres | 16-alpine | PostgreSQL | Database service in compose |
| Alpine base | 3.x | MIT and BSD style licences | Database image base |

No GPL, AGPL, LGPL, MPL, or SSPL component is used, pinned, vendored, or
required. checks/spdx_inventory.json carries the machine readable copy
of this table, and checks/verify.sh rescans the pinned requirements
against a copyleft denylist on every run.

## Reproducing the seed

Run python3 -m supply_observe.seed inside workspace to regenerate the
seed manifest. The manifest hash in data/seed_manifest.json must match
the regenerated value, which is how a reviewer confirms the data was
synthetic and deterministic rather than copied from a live system.

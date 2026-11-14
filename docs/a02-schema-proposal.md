# A02 PostgreSQL schema and migrations

Local implementation notes and design review for [A02, issue #14](https://github.com/mohamad-alaalami/LiveFolio/issues/14)
and the database portion of [P05, issue #5](https://github.com/mohamad-alaalami/LiveFolio/issues/5).
The current [architecture](../ARCHITECTURE.md) and [contracts](../CONTRACTS.md)
require a second review before implementing migrations and adopting shared interfaces.

## Proposed tables

| Table | Proposed fields and constraints |
| --- | --- |
| `users` | Internal UUID primary key and Cognito identity with a unique pair of issuer and subject. The API resolves this identity from a verified token. Effective role mapping follows the Cognito authorization contract. |
| `portfolios` | UUID primary key, unique non-null owner foreign key, unique canonical subdomain, JSONB draft, nullable JSONB slots 1 and 2, nullable active slot, and publication and disable flags. The slots and pointer live in the same row so publication changes commit together. |
| `projects` | UUID primary key, non-null portfolio foreign key, regular or live kind, and the current successful deployment reference for a live project. Stable project IDs identify resources across portfolio edits. Confirm which GitHub and build fields the platform must persist before adding columns. |
| `deployments` | UUID primary key, non-null project foreign key, and the resolved Git commit and immutable image reference for successful builds. Every deployment attempt gets a distinct record. The runtime handoff defines external job and deployment references and which system supplies them. |

Use a check constraint to permit only active slot 1, slot 2, or null. A
non-null pointer must refer to a populated slot. Slot 2 cannot exist without
slot 1, and a populated slot requires an active pointer. Public visibility
requires a populated active slot and a portfolio that is published and enabled.
Unpublish clears the publication flag and preserves both saved snapshots
for later editing or rollback. Confirm the behavior of rollback while
unpublished before exposing it through the API.

Each project belongs to a portfolio and each deployment to a project. Use
a composite foreign key from the project ID and its current deployment
pointer to the deployment's project ID, deployment ID, and artifact flag. This prevents a
project from selecting another project's deployment. Update the pointer
only after the authorized runtime reports a successful deployment. Failed
attempts leave the pointer as it was. The API still needs owner-scoped
queries and authorization checks for reads and writes. Foreign keys enforce
relationships and cannot authenticate a caller.

The draft and each published snapshot contain the editor sections and
project presentation fields. Each published snapshot copies the fields it
renders so draft edits cannot change the public page. Stable project IDs in
the snapshot connect eligible visitors to the current runtime through an
authorized lookup. A project removed from the draft can still have a display
entry in a published snapshot. Confirm project retirement and public preview
eligibility before choosing a delete policy. Store references to S3 objects
and ECR images. Secret values stay in Secrets Manager.

## Publish and rollback

- Publish with a single owner-scoped `UPDATE` inside the caller's
  transaction. PostgreSQL locks the updated row. The slot calculation and
  snapshot copy use that row, and draft writes update the same row.
- On first publication, save the validated snapshot in slot 1 and mark it
  active. For each subsequent publish, replace the inactive slot and flip
  the pointer in the same transaction.
- Rollback requires both slots to be populated. Switch the pointer in one
  transaction and leave deployment pointers alone.
- If a request fails, roll back the whole transaction. Public reads should
  select the visibility flags, pointer, and snapshot together.

The target sequence is A → B → rollback A → B′ → rollback A → C → D.
It leaves D active and C as the other published version.

## Proposed migration and verification path

A02 uses Alembic migrations with Psycopg 3 and PostgreSQL transactional
DDL. Local verification uses PostgreSQL 17. Run migrations once as an explicit release step with migration
credentials. Keep the application role limited to its runtime permissions.
Use synthetic fixtures and a disposable PostgreSQL database for local and CI
checks. Confirm the database major version and connection configuration with
Dokmak, then confirm the release and CI commands with Mohamad. Review
data-removing changes separately once an environment holds real portfolios.

Acceptance checks for the first migration:

- Upgrade an empty database, run upgrade again, and verify both invocations
  leave the same schema revision.
- Create two users, two portfolios, two projects on one portfolio, and
  multiple deployments on a project. Reject duplicate Cognito identities,
  duplicate portfolio owners, and duplicate canonical subdomains.
- Reject orphaned project and deployment references, cross-project current
  deployment pointers, and pointers to empty or out-of-range slots.
- Use two different owner identities to verify owner-scoped access. Test
  denial of cross-owner reads and writes once the A03 authorization layer
  supplies authenticated identity.
- Exercise the full publication sequence, reject rollback with one snapshot,
  and exercise overlapping publishes from separate transactions. Verify that
  draft edits, unpublish, and a failed redeploy preserve the correct state.
- Compare the published presentation before and after rollback while
  checking that the current successful deployment stays the same.

## UNDEFINED items for review

| Decision | Review needed |
| --- | --- |
| Draft and snapshot JSON keys, canonical subdomain rules, rollback while unpublished, and project retirement | Application and P05 review |
| Internal versus runtime-issued project and deployment IDs, plus success/failure ownership | Hijazi and the application owner |
| PostgreSQL version, connection configuration, and separation of migration and application credentials | Dokmak and the application owner |
| Explicit migration entry point, release order, and required PostgreSQL integration checks | Mohamad and the application owner |

The initial migration and database integration tests live in `apps/api`.
The PostgreSQL schema is exercised locally before any AWS release.
Review the open integration decisions before wiring the migrated tables into
production APIs or connecting to RDS.

# User Manual

How to create cases and runs is described in the user guide for researchers: [English](user-guide/en.md), [Spanish](user-guide/es.md). This page only summarises roles and basic administration.

After signing in you land on **Cases**. The former Studies page (upload of a single T1w image processed by the legacy anatomical preprocessing, technical PDF and public PDF links) was removed in LEGACY-01; it was only used for tests.

## Users And Roles

- `researcher`: creates cases and runs, sees only their own cases, checks their quota and downloads their own results and reports.
- `admin`: sees all cases, creates/deactivates users, defines quotas, views the operational dashboard and manages implementations and presets.

There is no open public registration. Users are created from an admin account.

## Basic Administration

To create the first admin, use:

```bash
make create-admin EMAIL=admin@example.org
```

After that, the admin can create `researcher` or `admin` users from the GUI, assign storage quotas and deactivate/soft-delete users.

The admin dashboard shows the queue of step attempts, recently failed steps, services, disk usage, users and cases by the status of their latest run. It is meant for operational diagnosis; it does not replace reviewing the step logs if a run fails.

Multiple upload, a GUI retention screen and formal clinical review are left for later phases.

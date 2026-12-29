# Put tested code live from staging

For a team that keeps two copies of a project, staging and production, on one lakehouse. It moves code that was tested in staging to production, after three groups of tests pass and a person signs.

Most projects do not need this. To put a Git version live, and go back if it is wrong, follow [Put a version live](../guides/put-a-version-live.md).

It needs Dagster and Nessie, so it works on a lake and not on a puddle or a pond. You use it from Observatory or through the [HTTP API](http-api.md#staging).

## Set it up

1. Name both environments in `phlo.yaml`, under [`environments`](configuration.md#environments). Each has its own Dagster code location and Nessie branch. If you do not call them `staging` and `prod`, say which is which under `promotion`.

2. Make one Git worktree for each. A worktree is a second folder of the same repository. Both must be free of uncommitted changes, and production must be an earlier version of the same history as staging.

3. Give the API these settings:

    | Setting | Value |
    | --- | --- |
    | `PHLO_PROMOTION_PROD_WORKTREE` | The folder of the production worktree |
    | `PHLO_PROMOTION_STAGING_WORKTREE` | The folder of the staging worktree |
    | `PHLO_PROMOTION_PROD_REF` | The Nessie branch of production, as in `phlo.yaml` |
    | `PHLO_PROMOTION_STAGING_REF` | The Nessie branch of staging, as in `phlo.yaml` |
    | `PHLO_PROMOTION_DAGSTER_LOCATION` | The Dagster code location of production, as in `phlo.yaml` |
    | `PHLO_PROMOTION_DAGSTER_CHECK_JOBS` | The names of the three test jobs, in the order tests, contracts, audits |
    | `PHLO_STAGING_SINGLE_REPLICA` | `true`: you promise that only one copy of the API runs |
    | `WEB_CONCURRENCY` | `1` |

4. Add the three test jobs, as below.

### Add the test jobs

You choose which of your tests must pass. They run against staging, so do not pick a test that writes to production or to anything shared.

Put this in `domains/shared/promotion_checks.py`, with your own test folders:

```python
from pathlib import Path

import dagster as dg
from phlo_dagster.promotion_checks import build_promotion_check_jobs

defs = dg.Definitions(
    jobs=build_promotion_check_jobs(
        project_root=Path(__file__).resolve().parents[2],
        check_paths={
            "tests": ("tests/unit",),
            "contracts": ("tests/contracts",),
            "audits": ("tests/audits",),
        },
    ),
)
```

This makes the jobs `phlo_promotion_tests`, `phlo_promotion_contracts` and `phlo_promotion_audits`. Set `PHLO_PROMOTION_DAGSTER_CHECK_JOBS` to those three names. Install `pytest` where Dagster runs, reload the staging code location, and check that Dagster lists the jobs.

## Put it live

In each request, `env` is the name of the staging environment. Each `POST` also needs an `Idempotency-Key` header: a text you make up, so that sending the request twice does the work once.

1. **See what would change.** `GET /api/v1/staging/promotions/candidate?env=staging` gives a `candidate_id`, the changed files, and what is still missing. The id belongs to this exact code and data. If either changes, you get a new one and start again.

2. **Run the tests.** `POST /api/v1/staging/promotions/candidate/checks?env=staging` needs the `lakehouse:operate` permission.

    ```json
    {"candidate_id": "<candidate_id>"}
    ```

3. **Sign.** Approve `staging.promote` for this `candidate_id`. This gives a signature id. If the lakehouse [asks for a second sign-in step](auth-and-access.md#ask-for-a-second-sign-in-step), you need to have done that in the last 5 minutes.

4. **Put it live.** `POST /api/v1/staging/promotions?env=staging` needs the `project:write` permission. The reason must be the one you signed.

    ```json
    {
      "candidate_id": "<candidate_id>",
      "signature_id": "<signature id>",
      "justification": "<the reason>",
      "confirm": true
    }
    ```

phlo moves the production worktree to the tested version and reloads production in Dagster. It moves **code only**. The tables in production change when the next run builds them.

## When it refuses

| It says no when | Do this |
| --- | --- |
| A worktree has uncommitted changes | Commit or remove them |
| Production has commits that staging lacks | Merge production into staging, and test again |
| A changed file is a link, a Git submodule, a password file or a generated file | Take it out of Git |
| A test failed, or ran for earlier code | Run the tests again |
| The code changed while the tests ran | Start again with the new `candidate_id` |
| You used an `Idempotency-Key` again for something else (`409`) | Use a new key |

## Make staging a copy of production again

This throws away every table change that exists only in staging. It cannot be undone from here.

`POST /api/v1/staging/resync?env=staging` needs the `lakehouse:operate` permission and an `Idempotency-Key`:

```json
{
  "expected_prod_hash": "<production's current Nessie hash>",
  "expected_staging_hash": "<staging's current Nessie hash>",
  "confirm": true
}
```

Both hashes are in the answer of step 1. If one is out of date, the request fails with `409` and nothing changes. Git is not touched.
